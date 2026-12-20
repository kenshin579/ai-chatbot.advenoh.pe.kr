import pytest
from chromadb.errors import InvalidArgumentError, NotFoundError
from langchain_core.documents import Document

from app.rag import vector_store
from app.rag.vector_store import VectorStoreManager


class _RecordingStore:
    def __init__(self):
        self.calls = []

    def add_documents(self, documents):
        self.calls.append(len(documents))


class TestIndexDocuments:
    """문서 전체를 한 번에 넣으면 ChromaDB 가 OOMKilled 된다 (#46)."""

    def _manager(self, monkeypatch):
        store = _RecordingStore()
        manager = VectorStoreManager("localhost", 8000, embeddings=None)
        monkeypatch.setattr(manager, "get_store", lambda blog_id: store)
        return manager, store

    def test_adds_in_batches(self, monkeypatch):
        monkeypatch.setattr(vector_store, "INDEX_BATCH_SIZE", 2)
        manager, store = self._manager(monkeypatch)
        docs = [Document(page_content=str(i)) for i in range(5)]

        indexed = manager.index_documents("inspireme", docs)

        assert indexed == 5
        assert store.calls == [2, 2, 1]

    def test_empty_documents_makes_no_call(self, monkeypatch):
        manager, store = self._manager(monkeypatch)

        assert manager.index_documents("inspireme", []) == 0
        assert store.calls == []


class _FakeCollection:
    def __init__(self, client, name):
        self._client = client
        self._name = name

    def modify(self, name):
        if name in self._client.collections:
            raise RuntimeError(f"Collection {name} already exists")
        self._client.collections[name] = self._client.collections.pop(self._name)
        self._client.calls.append(("rename", self._name, name))


class _FakeClient:
    """Collection 이름 → 문서 목록을 들고 있는 chromadb client 대역."""

    def __init__(self, collections):
        self.collections = collections
        self.calls = []

    def delete_collection(self, name):
        if name not in self.collections:
            raise NotFoundError(f"Collection {name} does not exist")
        del self.collections[name]
        self.calls.append(("delete", name))

    def get_collection(self, name):
        return _FakeCollection(self, name)


class _FakeStore:
    """fail_after 번째 배치부터 실패하는 Chroma 대역."""

    def __init__(self, client, name, fail_after):
        self._client = client
        self._name = name
        self._fail_after = fail_after
        self._batches = 0
        client.collections.setdefault(name, [])

    def add_documents(self, documents):
        if self._fail_after is not None and self._batches >= self._fail_after:
            raise RuntimeError("429")
        self._batches += 1
        self._client.collections[self._name].extend(d.page_content for d in documents)
        self._client.calls.append(("add", self._name, len(documents)))


class TestReplaceDocuments:
    """재인덱싱이 실패해도 기존 검색 데이터가 남아야 한다 (#53)."""

    def _manager(self, monkeypatch, collections, fail_after=None):
        monkeypatch.setattr(vector_store, "INDEX_BATCH_SIZE", 2)
        client = _FakeClient(collections)
        manager = VectorStoreManager("localhost", 8000, embeddings=None)
        manager._client = client
        monkeypatch.setattr(
            manager, "get_store", lambda name: _FakeStore(client, name, fail_after)
        )
        return manager, client

    def _docs(self, count=3):
        return [Document(page_content=f"new{i}") for i in range(count)]

    def test_swaps_after_all_batches_are_loaded(self, monkeypatch):
        manager, client = self._manager(monkeypatch, {"blog-v2": ["old"], "investment": ["x"]})

        assert manager.replace_documents("blog-v2", self._docs()) == 3

        assert client.collections == {"blog-v2": ["new0", "new1", "new2"], "investment": ["x"]}
        assert client.calls == [
            ("add", "blog-v2-next", 2),
            ("add", "blog-v2-next", 1),
            ("delete", "blog-v2"),
            ("rename", "blog-v2-next", "blog-v2"),
        ]

    def test_creates_collection_on_first_run(self, monkeypatch):
        manager, client = self._manager(monkeypatch, {})

        manager.replace_documents("blog-v2", self._docs(1))

        assert client.collections == {"blog-v2": ["new0"]}

    def test_load_failure_keeps_existing_and_removes_staging(self, monkeypatch):
        manager, client = self._manager(monkeypatch, {"blog-v2": ["old"]}, fail_after=1)

        with pytest.raises(RuntimeError, match="429"):
            manager.replace_documents("blog-v2", self._docs())

        assert client.collections == {"blog-v2": ["old"]}

    def test_cleanup_failure_does_not_hide_load_error(self, monkeypatch):
        manager, client = self._manager(monkeypatch, {"blog-v2": ["old"]}, fail_after=1)
        delete = client.delete_collection

        def fail_when_exists(name):
            if name in client.collections:
                raise ConnectionError("chroma down")
            delete(name)

        monkeypatch.setattr(client, "delete_collection", fail_when_exists)

        with pytest.raises(RuntimeError, match="429"):
            manager.replace_documents("blog-v2", self._docs())

        assert client.collections["blog-v2"] == ["old"]

    def test_empty_documents_fails_without_touching_collections(self, monkeypatch):
        manager, client = self._manager(monkeypatch, {"blog-v2": ["old"]})

        with pytest.raises(ValueError):
            manager.replace_documents("blog-v2", [])

        assert client.collections == {"blog-v2": ["old"]}
        assert client.calls == []

    def test_leftover_staging_is_discarded(self, monkeypatch):
        manager, client = self._manager(
            monkeypatch, {"blog-v2": ["old"], "blog-v2-next": ["partial"]}
        )

        manager.replace_documents("blog-v2", self._docs(1))

        assert client.collections == {"blog-v2": ["new0"]}

    def test_rename_failure_keeps_new_documents_in_staging(self, monkeypatch):
        manager, client = self._manager(monkeypatch, {"blog-v2": ["old"]})

        def fail(_self, name):
            raise RuntimeError("rename failed")

        monkeypatch.setattr(_FakeCollection, "modify", fail)

        with pytest.raises(RuntimeError, match="rename failed"):
            manager.replace_documents("blog-v2", self._docs(1))

        assert client.collections == {"blog-v2-next": ["new0"]}


class TestDeleteCollection:
    def _manager(self, error):
        class Client:
            def delete_collection(self, name):
                raise error

        manager = VectorStoreManager("localhost", 8000, embeddings=None)
        manager._client = Client()
        return manager

    @pytest.mark.parametrize("error", [NotFoundError, InvalidArgumentError])
    def test_missing_collection_is_skipped(self, error):
        """없는 Collection 을 지울 때의 오류는 ChromaDB 서버 버전마다 다르다 (1.x / 0.5.x)."""
        self._manager(error("Collection blog-v2 does not exist")).delete_collection("blog-v2")

    def test_other_errors_are_raised(self):
        """남은 임시 Collection 을 못 지웠는데 넘어가면 옛 문서와 새 문서가 섞인다."""
        with pytest.raises(ConnectionError):
            self._manager(ConnectionError("down")).delete_collection("blog-v2")
