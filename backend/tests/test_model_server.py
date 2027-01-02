"""LLM_BASE_URL 로 OpenAI 호환 모델 서버를 쓸 때 실제로 나가는 요청을 가짜 서버로 확인한다."""

import httpx
import pytest
from langchain_core.documents import Document
from langchain_core.runnables import RunnableLambda
from langchain_openai import OpenAIEmbeddings

from app.main import app
from app.rag.chain import create_rag_chain
from app.rag.embedder import create_embeddings
from tests.conftest import CHAT, EMBEDDINGS

OPENAI_KEY = "sk-openai-secret"


@pytest.fixture(autouse=True)
def openai_key(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", OPENAI_KEY)


async def _ask(blog_id, **body):
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as ac:
        return await ac.post("/chat", json={"blog_id": blog_id, "question": "그건 뭐야?", **body})


class TestModelServer:
    async def test_chat_uses_only_model_server(self, model_server, use_settings):
        blog_id, manager = use_settings(
            llm_base_url=model_server.url,
            llm_api_key="local-token",
            openai_model="local-chat",
            embedding_model="local-embedding",
        )
        manager.index_documents(
            blog_id,
            [Document(page_content="본문", metadata={"url": "https://a.test/1", "title": "글"})],
        )
        model_server.requests.clear()

        resp = await _ask(
            blog_id,
            chat_history=[
                {"role": "human", "content": "도커가 뭐야?"},
                {"role": "ai", "content": "컨테이너 도구다."},
            ],
        )

        assert resp.status_code == 200
        assert resp.json()["answer"] == "가짜 답변"
        assert resp.json()["sources"] == [{"title": "글", "url": "https://a.test/1"}]

        # 질문 고쳐 쓰기 → 검색 → 답 쓰기
        assert [r["path"] for r in model_server.requests] == [CHAT, EMBEDDINGS, CHAT]
        assert {r["authorization"] for r in model_server.requests} == {"Bearer local-token"}
        for body in model_server.bodies(CHAT):
            assert body["model"] == "local-chat"
            assert body["reasoning_effort"] == "none"
        [embedding] = model_server.bodies(EMBEDDINGS)
        assert embedding["model"] == "local-embedding"
        assert embedding["input"] == ["가짜 답변"]  # 고쳐 쓴 질문이 글자 그대로 간다

    async def test_openai_key_is_not_sent_without_token(self, model_server, use_settings):
        blog_id, _ = use_settings(llm_base_url=model_server.url)

        assert (await _ask(blog_id)).status_code == 200
        assert len(model_server.requests) == 2
        for request in model_server.requests:
            assert request["authorization"].startswith("Bearer ")
            assert OPENAI_KEY not in request["authorization"]

    async def test_works_without_openai_key(self, monkeypatch, model_server, use_settings):
        monkeypatch.delenv("OPENAI_API_KEY")
        blog_id, _ = use_settings(llm_base_url=model_server.url)

        assert (await _ask(blog_id)).status_code == 200

    def test_indexing_sends_text_in_batches_of_64(self, model_server, use_settings):
        blog_id, manager = use_settings(llm_base_url=model_server.url)

        manager.index_documents(blog_id, [Document(page_content=f"글 {i}") for i in range(65)])

        inputs = [body["input"] for body in model_server.bodies(EMBEDDINGS)]
        assert [len(texts) for texts in inputs] == [64, 1]
        assert inputs[1] == ["글 64"]

    def test_embedding_request_has_time_limit(self, model_server):
        assert create_embeddings("m", model_server.url).request_timeout == 60


class TestOpenAI:
    """LLM_BASE_URL 이 비어 있으면 요청이 예전과 같아야 한다."""

    def test_embeddings_are_unchanged(self):
        # 토큰을 넣어도 주소가 없으면 쓰지 않는다.
        created = create_embeddings("text-embedding-3-small", "", "local-token")

        clients = {"client", "async_client"}
        expected = OpenAIEmbeddings(model="text-embedding-3-small")
        assert created.model_dump(exclude=clients) == expected.model_dump(exclude=clients)
        assert created.openai_api_key.get_secret_value() == OPENAI_KEY
        assert created.check_embedding_ctx_length is True

    async def test_chat_request_is_unchanged(self, monkeypatch, model_server):
        # OpenAI 대신 가짜 서버가 받게 해 요청 본문을 본다.
        monkeypatch.setenv("OPENAI_API_BASE", model_server.url)
        chain = create_rag_chain(
            None, "gpt-4.1-nano", retriever=RunnableLambda(lambda _q: []), api_key="local-token"
        )

        await chain.ainvoke({"input": "질문", "chat_history": []})

        [request] = model_server.requests
        assert request["authorization"] == f"Bearer {OPENAI_KEY}"
        messages = request["body"].pop("messages")
        assert messages[-1] == {"role": "user", "content": "질문"}
        assert request["body"] == {"model": "gpt-4.1-nano", "temperature": 0.0, "stream": False}
