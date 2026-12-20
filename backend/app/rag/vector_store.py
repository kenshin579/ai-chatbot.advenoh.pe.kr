import logging

import chromadb
from chromadb.errors import InvalidArgumentError, NotFoundError
from langchain_chroma import Chroma
from langchain_core.documents import Document
from langchain_openai import OpenAIEmbeddings

logger = logging.getLogger(__name__)

# 한 번에 ChromaDB 로 보내는 문서 수. 수천 개를 한 요청으로 넣으면 chromadb 파드가
# memory limit(1Gi)을 넘겨 OOMKilled 된다 (inspireme 6293개에서 재현, #46).
INDEX_BATCH_SIZE = 500

# 재인덱싱할 때 새 문서를 먼저 쌓아 두는 임시 Collection 이름의 접미사.
STAGING_SUFFIX = "-next"


class VectorStoreManager:
    """ChromaDB 기반 벡터 저장소 관리자. blog_id별 Collection을 분리 관리한다."""

    def __init__(self, host: str, port: int, embeddings: OpenAIEmbeddings):
        self._host = host
        self._port = port
        self.embeddings = embeddings
        self._client: chromadb.HttpClient | None = None

    @property
    def client(self) -> chromadb.HttpClient:
        """ChromaDB 클라이언트를 lazy 초기화한다."""
        if self._client is None:
            self._client = chromadb.HttpClient(host=self._host, port=self._port)
        return self._client

    def get_store(self, blog_id: str) -> Chroma:
        """blog_id에 해당하는 Collection을 Chroma wrapper로 반환한다."""
        return Chroma(
            client=self.client,
            collection_name=blog_id,
            embedding_function=self.embeddings,
        )

    def index_documents(self, blog_id: str, documents: list[Document]) -> int:
        """문서를 해당 Collection에 인덱싱한다. 인덱싱된 청크 수를 반환한다."""
        store = self.get_store(blog_id)
        for start in range(0, len(documents), INDEX_BATCH_SIZE):
            store.add_documents(documents[start : start + INDEX_BATCH_SIZE])
        return len(documents)

    def replace_documents(self, blog_id: str, documents: list[Document]) -> int:
        """Collection의 문서를 새 문서로 바꾼다. 적재가 실패하면 기존 문서가 그대로 남는다."""
        if not documents:
            raise ValueError(f"No documents to index: {blog_id}")

        staging = f"{blog_id}{STAGING_SUFFIX}"
        self.delete_collection(staging)  # 이전 실행이 중간에 죽으며 남긴 것
        try:
            indexed = self.index_documents(staging, documents)
        except Exception:
            try:
                self.delete_collection(staging)
            except Exception:
                logger.warning("임시 Collection 정리 실패", extra={"blog_id": blog_id}, exc_info=True)
            raise

        # 같은 이름이 있으면 이름을 바꿀 수 없어 기존 것을 먼저 지운다. 여기부터는 실패해도
        # 임시 Collection 을 지우지 않는다. 새 문서가 거기에만 있을 수 있다.
        self.delete_collection(blog_id)
        self.client.get_collection(name=staging).modify(name=blog_id)
        return indexed

    def delete_collection(self, blog_id: str) -> None:
        """Collection을 삭제한다. 없으면 넘어간다."""
        try:
            self.client.delete_collection(name=blog_id)
        except (NotFoundError, InvalidArgumentError):  # 없을 때 서버 0.5.x 는 후자를 준다
            logger.debug("Collection 삭제 스킵 (존재하지 않음)", extra={"blog_id": blog_id})

    def list_collections(self) -> list[str]:
        """사용 가능한 Collection 목록을 반환한다."""
        collections = self.client.list_collections()
        return [c.name for c in collections]
