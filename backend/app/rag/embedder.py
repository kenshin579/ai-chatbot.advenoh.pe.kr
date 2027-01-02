from langchain_openai import OpenAIEmbeddings

from app.config import LLM_API_KEY_PLACEHOLDER


def create_embeddings(
    model: str = "text-embedding-3-small",
    base_url: str = "",
    api_key: str = "",
) -> OpenAIEmbeddings:
    """임베딩 모델을 생성한다.

    Args:
        model: 임베딩 모델 이름
        base_url: OpenAI 호환 모델 서버 주소 (비어 있으면 OpenAI 사용)
        api_key: 모델 서버 토큰 (base_url 이 있을 때만 사용)
    """
    if not base_url:
        return OpenAIEmbeddings(model=model)

    return OpenAIEmbeddings(
        model=model,
        base_url=base_url,
        # 넘기지 않으면 라이브러리가 OPENAI_API_KEY 를 읽어 모델 서버로 보낸다.
        api_key=api_key or LLM_API_KEY_PLACEHOLDER,
        # 켜 두면 글자 대신 토큰 번호를 보내는데 LM Studio 는 이를 거절한다.
        check_embedding_ctx_length=False,
        chunk_size=64,
        timeout=60,
    )
