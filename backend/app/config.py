from functools import lru_cache
from urllib.parse import quote_plus

from pydantic_settings import BaseSettings

# 키를 확인하지 않는 모델 서버에 대신 보내는 값. 빈 키로는 OpenAI 클라이언트를 만들 수 없다.
LLM_API_KEY_PLACEHOLDER = "not-needed"


class Settings(BaseSettings):
    # OpenAI
    openai_api_key: str = ""
    openai_model: str = "gpt-4.1-nano"
    embedding_model: str = "text-embedding-3-small"

    # OpenAI 호환 모델 서버(LM Studio 등). 주소가 비어 있으면 OpenAI 를 쓴다.
    # OPENAI_BASE_URL·OPENAI_API_BASE 로 바꾸지 않는다. 라이브러리가 직접 읽어 주소만 바뀌고
    # 모델 서버에 필요한 옵션(embedder.py, chain.py)이 빠진다.
    llm_base_url: str = ""
    llm_api_key: str = ""

    # /chat 의 질문 고쳐 쓰기·검색·답 쓰기를 모두 합친 제한 시간.
    # 앞단 프록시의 요청 제한(60초)보다 짧아야 안내 문구를 돌려줄 수 있다.
    chat_timeout_seconds: float = 50

    # ChromaDB
    chroma_host: str = "localhost"
    chroma_port: int = 8000

    # RAG
    chunk_size: int = 1000
    chunk_overlap: int = 200
    top_k: int = 5
    use_hybrid_search: bool = False

    # 멀티 블로그 Collection 설정
    blog_collections: dict[str, str] = {
        "blog-v2": "IT 블로그",
        "investment": "투자 블로그",
        "inspireme": "명언",
    }

    # inspireme API URL (인덱싱 시 사용)
    inspireme_api_url: str = "http://localhost:8080"
    # inspireme-be /api/* 내부 토큰 (X-Internal-Token). inspireme-be 의 INTERNAL_API_TOKEN 과 같은 값
    inspireme_internal_token: str = ""

    # Index API auth
    rag_index_token: str = ""

    # LangSmith
    langsmith_api_key: str = ""

    # Logging
    log_level: str = "INFO"

    # MySQL
    mysql_host: str = "localhost"
    mysql_port: int = 3306
    mysql_database: str = "ai_chatbot"
    mysql_user: str = "ai_chatbot"
    mysql_password: str = ""

    @property
    def database_url(self) -> str:
        return (
            f"mysql+aiomysql://{self.mysql_user}:{quote_plus(self.mysql_password)}"
            f"@{self.mysql_host}:{self.mysql_port}/{self.mysql_database}"
        )

    model_config = {"env_file": ".env"}


@lru_cache
def get_settings() -> Settings:
    return Settings()
