import asyncio
import subprocess
import threading
import time

import httpx
import openai
import pytest
from fastapi.testclient import TestClient
from langchain_core.documents import Document

from app.api import routes
from app.api.routes import get_vector_store_manager, verify_index_token
from app.main import app
from app.rag.vector_store import VectorStoreManager
from tests.conftest import CHAT, EMBEDDINGS


@pytest.fixture
def client():
    return TestClient(app)


class TestHealthEndpoint:
    def test_health_returns_ok(self, client):
        response = client.get("/health")
        assert response.status_code == 200
        assert response.json() == {"status": "ok"}


class TestChatEndpoint:
    def test_invalid_blog_id_returns_400(self, client):
        response = client.post(
            "/chat",
            json={
                "blog_id": "invalid-blog",
                "question": "테스트 질문",
            },
        )
        assert response.status_code == 400
        assert "Unknown blog_id" in response.json()["detail"]

    def test_missing_question_returns_422(self, client):
        response = client.post(
            "/chat",
            json={"blog_id": "blog-v2"},
        )
        assert response.status_code == 422


class TestIndexEndpoint:
    def test_no_auth_returns_401(self, client):
        response = client.post("/index/blog-v2")
        assert response.status_code == 401

    def test_invalid_token_returns_401(self, client):
        response = client.post(
            "/index/blog-v2",
            headers={"Authorization": "Bearer wrong-token"},
        )
        assert response.status_code in (401, 500)  # 500 if token not configured


class _SlowManager:
    """동기 호출이 오래 걸리는 VectorStoreManager 대역."""

    def __init__(self, block_seconds: float):
        self.block_seconds = block_seconds

    def replace_documents(self, blog_id, documents):
        time.sleep(self.block_seconds)
        return len(documents)


class TestIndexDoesNotBlockEventLoop:
    """재인덱싱 중에도 /health 가 응답해야 liveness 에 죽지 않는다 (#42)."""

    async def test_health_responds_during_reindex(self, monkeypatch):
        block = 1.0

        async def fake_load(_url, _token=""):
            return [Document(page_content="명언")]

        monkeypatch.setattr(routes, "load_inspireme_documents", fake_load)
        app.dependency_overrides[get_vector_store_manager] = lambda: _SlowManager(block)
        app.dependency_overrides[verify_index_token] = lambda: "token"
        try:
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as ac:
                # 기준 시각은 reindex 전에 잡는다. 루프가 막히면 아래 sleep 자체가
                # 늦게 깨어나므로, sleep 뒤에 재면 막힌 구간을 놓친다.
                start = time.monotonic()
                reindex = asyncio.create_task(ac.post("/index/inspireme"))
                await asyncio.sleep(0.1)  # 핸들러가 동기 작업에 들어가게 한다

                health = await ac.get("/health")
                elapsed = time.monotonic() - start

                resp = await reindex
        finally:
            app.dependency_overrides.clear()

        assert health.status_code == 200
        assert elapsed < block / 2
        assert resp.status_code == 200
        assert resp.json()["indexed_chunks"] == 1


class TestChatDoesNotBlockEventLoop:
    """답을 만드는 동안에도 /health 가 응답해야 한다."""

    async def _health_during_chat(self, blog_id, release):
        """/chat 이 멈춰 있는 동안 /health 를 부른다. (/health 까지 걸린 시간, /chat 응답)을 돌려준다."""
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as ac:
            start = time.monotonic()
            chat = asyncio.create_task(ac.post("/chat", json={"blog_id": blog_id, "question": "질문"}))
            await asyncio.sleep(0.5)  # 핸들러가 답을 기다리는 데까지 가게 한다

            health = await ac.get("/health")
            elapsed = time.monotonic() - start
            assert health.status_code == 200
            assert not chat.done()

            release()
            return elapsed, await chat

    @pytest.mark.parametrize("path", [EMBEDDINGS, CHAT])
    async def test_health_responds_while_model_is_slow(self, model_server, use_settings, path):
        blog_id, _ = use_settings(llm_base_url=model_server.url)
        model_server.hang_on = path

        elapsed, resp = await self._health_during_chat(blog_id, model_server.release.set)

        assert elapsed < model_server.HANG_SECONDS / 2
        assert [r["path"] for r in model_server.requests] == [EMBEDDINGS, CHAT]
        assert resp.status_code == 200

    async def test_health_responds_while_chroma_is_slow(self, monkeypatch, model_server, use_settings):
        blog_id, _ = use_settings(llm_base_url=model_server.url)
        block = 5
        released = threading.Event()
        get_store = VectorStoreManager.get_store

        def slow_get_store(self, blog_id):
            released.wait(block)
            return get_store(self, blog_id)

        monkeypatch.setattr(VectorStoreManager, "get_store", slow_get_store)

        elapsed, resp = await self._health_during_chat(blog_id, released.set)

        assert elapsed < block / 2
        assert resp.status_code == 200


class TestChatModelFailure:
    """모델 서버가 답하지 못하면 503 과 안내 문구를 돌려주고 원인을 로그에 남긴다."""

    async def _assert_unavailable(self, caplog, blog_id, cause):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as ac:
            resp = await ac.post("/chat", json={"blog_id": blog_id, "question": "질문"})

        assert resp.status_code == 503
        assert resp.json() == {"detail": "지금은 답할 수 없어요. 잠시 뒤에 다시 물어봐 주세요."}
        [record] = [r for r in caplog.records if r.name == "app.api.routes"]
        assert isinstance(record.exc_info[1], cause)

    async def test_connection_failure(self, caplog, model_server, use_settings):
        blog_id, _ = use_settings(llm_base_url=model_server.url)
        model_server.close()

        await self._assert_unavailable(caplog, blog_id, openai.APIConnectionError)

    @pytest.mark.parametrize("status", [400, 429, 500])
    async def test_error_response(self, caplog, model_server, use_settings, status):
        blog_id, _ = use_settings(llm_base_url=model_server.url)
        model_server.status = status

        await self._assert_unavailable(caplog, blog_id, openai.APIStatusError)

    @pytest.mark.parametrize("path", [EMBEDDINGS, CHAT])
    async def test_timeout(self, caplog, model_server, use_settings, path):
        blog_id, _ = use_settings(llm_base_url=model_server.url, chat_timeout_seconds=0.5)
        model_server.hang_on = path

        start = time.monotonic()
        try:
            await self._assert_unavailable(caplog, blog_id, TimeoutError)
            assert time.monotonic() - start < model_server.HANG_SECONDS / 2
        finally:
            model_server.release.set()

        # 검색에서 시간을 다 썼으면 답 쓰기를 시작하지 않는다.
        assert len(model_server.requests) == (1 if path == EMBEDDINGS else 2)

    async def test_other_errors_stay_500(self, monkeypatch, model_server, use_settings):
        """모델 서버와 상관없는 오류까지 안내 문구로 덮지 않는다."""
        blog_id, _ = use_settings(llm_base_url=model_server.url)

        def fail(_self, _blog_id):
            raise RuntimeError("chroma down")

        monkeypatch.setattr(VectorStoreManager, "get_store", fail)

        transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as ac:
            resp = await ac.post("/chat", json={"blog_id": blog_id, "question": "질문"})

        assert resp.status_code == 500


class _RecordingManager:
    """호출을 기록하는 VectorStoreManager 대역. 다른 메서드를 부르면 AttributeError 가 난다."""

    def __init__(self, error: Exception | None = None):
        self.error = error
        self.replaced = []

    def replace_documents(self, blog_id, documents):
        if self.error:
            raise self.error
        self.replaced.append((blog_id, [d.page_content for d in documents]))
        return len(documents)


class TestIndexKeepsDataOnFailure:
    """재인덱싱이 실패하면 기존 컬렉션을 건드리지 않고 5xx 로 끝난다 (#53)."""

    @pytest.fixture
    def index(self):
        """가짜 매니저로 POST /index/{blog_id} 를 부른다."""

        def call(manager, blog_id):
            app.dependency_overrides[get_vector_store_manager] = lambda: manager
            app.dependency_overrides[verify_index_token] = lambda: "token"
            return TestClient(app, raise_server_exceptions=False).post(f"/index/{blog_id}")

        yield call
        app.dependency_overrides.clear()

    @pytest.mark.parametrize("blog_id", ["blog-v2", "investment"])
    def test_blog_documents_are_replaced(self, monkeypatch, index, blog_id):
        monkeypatch.setattr(routes.subprocess, "run", lambda *_a, **_kw: None)
        monkeypatch.setattr(
            routes, "load_blog_documents", lambda _dir, _id: [Document(page_content="새 글")]
        )
        manager = _RecordingManager()

        resp = index(manager, blog_id)

        assert resp.status_code == 200
        assert resp.json() == {"status": "ok", "blog_id": blog_id, "indexed_chunks": 1}
        assert manager.replaced == [(blog_id, ["새 글"])]

    def test_clone_failure(self, monkeypatch, index):
        def fail(*_args, **_kwargs):
            raise subprocess.CalledProcessError(128, "git clone")

        monkeypatch.setattr(routes.subprocess, "run", fail)
        manager = _RecordingManager()

        assert index(manager, "blog-v2").status_code == 500
        assert manager.replaced == []

    def test_inspireme_api_failure(self, monkeypatch, index):
        async def fail(_url, _token=""):
            raise httpx.ConnectError("down")

        monkeypatch.setattr(routes, "load_inspireme_documents", fail)
        manager = _RecordingManager()

        assert index(manager, "inspireme").status_code == 500
        assert manager.replaced == []

    def test_embedding_failure(self, monkeypatch, index):
        async def fake_load(_url, _token=""):
            return [Document(page_content="명언")]

        monkeypatch.setattr(routes, "load_inspireme_documents", fake_load)

        resp = index(_RecordingManager(error=RuntimeError("429")), "inspireme")

        assert resp.status_code == 500
