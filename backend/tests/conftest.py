import json
import os
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import chromadb
import pytest

# OpenAI 클라이언트는 키가 없으면 만들 때 바로 실패한다. 테스트는 OpenAI 를 부르지 않으므로
# 키가 없는 환경(GitHub Actions)에서도 돌도록 가짜 값을 기본으로 둔다.
os.environ.setdefault("OPENAI_API_KEY", "test")

from app.api.routes import get_vector_store_manager
from app.config import Settings, get_settings
from app.main import app
from app.rag import vector_store

EMBEDDINGS = "/v1/embeddings"
CHAT = "/v1/chat/completions"


class FakeModelServer:
    """OpenAI 호환 API 를 흉내 내고 받은 요청을 기록하는 서버."""

    HANG_SECONDS = 5

    def __init__(self):
        self.requests = []  # {"path", "authorization", "body"}
        self.status = 200
        self.hang_on = None  # 이 경로의 요청은 release 전까지(최대 HANG_SECONDS) 답하지 않는다
        self.release = threading.Event()

        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                outer.requests.append({
                    "path": self.path,
                    "authorization": self.headers.get("Authorization"),
                    "body": body,
                })
                if self.path == outer.hang_on:
                    outer.release.wait(outer.HANG_SECONDS)
                self._reply(outer.status, outer.respond(self.path, body))

            def _reply(self, status, payload):
                data = json.dumps(payload).encode()
                try:
                    self.send_response(status)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(data)))
                    # 클라이언트가 기다렸다 다시 시도하지 않게 해 테스트를 짧게 끝낸다.
                    self.send_header("x-should-retry", "false")
                    self.end_headers()
                    self.wfile.write(data)
                except (BrokenPipeError, ConnectionResetError):
                    pass  # 제한 시간이 지나 클라이언트가 먼저 끊은 경우

            def log_message(self, *_args):
                pass

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self._server.server_port}/v1"
        threading.Thread(target=self._server.serve_forever, daemon=True).start()

    def respond(self, path, body):
        if self.status != 200:
            return {"error": {"message": "model server error"}}
        if path == EMBEDDINGS:
            return {
                "object": "list",
                "model": body["model"],
                "data": [
                    {"object": "embedding", "index": i, "embedding": [0.1, 0.2, 0.3]}
                    for i in range(len(body["input"]))
                ],
                "usage": {"prompt_tokens": 1, "total_tokens": 1},
            }
        return {
            "id": "chatcmpl-1",
            "object": "chat.completion",
            "created": 0,
            "model": body["model"],
            "choices": [{
                "index": 0,
                "finish_reason": "stop",
                "message": {"role": "assistant", "content": "가짜 답변"},
            }],
            "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
        }

    def bodies(self, path):
        return [r["body"] for r in self.requests if r["path"] == path]

    def close(self):
        self.release.set()
        self._server.shutdown()
        self._server.server_close()


@pytest.fixture
def model_server():
    server = FakeModelServer()
    yield server
    server.close()


@pytest.fixture
def use_settings(monkeypatch):
    """앱의 설정을 바꾸고 ChromaDB 를 메모리 안의 것으로 바꾼다. VectorStoreManager 를 돌려준다."""
    client = chromadb.EphemeralClient()
    monkeypatch.setattr(vector_store.chromadb, "HttpClient", lambda **_kw: client)

    def apply(**values):
        # 메모리 안의 ChromaDB 는 프로세스가 공유하므로 컬렉션 이름을 테스트마다 다르게 둔다.
        blog_id = f"test-{uuid.uuid4().hex}"
        settings = Settings(_env_file=None, blog_collections={blog_id: "테스트"}, **values)
        app.dependency_overrides[get_settings] = lambda: settings
        return blog_id, get_vector_store_manager(settings)

    yield apply
    app.dependency_overrides.clear()
