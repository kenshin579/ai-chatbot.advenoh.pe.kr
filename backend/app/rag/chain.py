from langchain_classic.chains import create_history_aware_retriever, create_retrieval_chain
from langchain_classic.chains.combine_documents import create_stuff_documents_chain
from langchain_chroma import Chroma
from langchain_core.prompts import ChatPromptTemplate, MessagesPlaceholder
from langchain_core.retrievers import RetrieverLike
from langchain_openai import ChatOpenAI

from app.config import LLM_API_KEY_PLACEHOLDER
from app.prompts.templates import INSPIREME_SYSTEM_PROMPT, INSPIREME_SYSTEM_PROMPT_EN, SYSTEM_PROMPT


def _create_llm(model: str, base_url: str, api_key: str) -> ChatOpenAI:
    if not base_url:
        return ChatOpenAI(model=model, temperature=0)

    return ChatOpenAI(
        model=model,
        temperature=0,
        base_url=base_url,
        # 넘기지 않으면 라이브러리가 OPENAI_API_KEY 를 읽어 모델 서버로 보낸다.
        api_key=api_key or LLM_API_KEY_PLACEHOLDER,
        reasoning_effort="none",  # 생각하는 과정을 끈다
    )


def create_rag_chain(
    vector_store: Chroma,
    model: str,
    top_k: int = 5,
    retriever: RetrieverLike | None = None,
    blog_id: str | None = None,
    language: str | None = None,
    base_url: str = "",
    api_key: str = "",
):
    """대화 히스토리를 지원하는 RAG 체인을 생성한다.

    Args:
        vector_store: ChromaDB 벡터 저장소
        model: LLM 모델 이름
        top_k: 검색 결과 수
        retriever: 커스텀 검색기 (None이면 기본 시맨틱 검색 사용)
        language: 응답 언어 (None이면 한국어 기본)
        base_url: OpenAI 호환 모델 서버 주소 (비어 있으면 OpenAI 사용)
        api_key: 모델 서버 토큰 (base_url 이 있을 때만 사용)
    """
    llm = _create_llm(model, base_url, api_key)

    if retriever is None:
        retriever = vector_store.as_retriever(search_kwargs={"k": top_k})

    # 대화 히스토리를 고려한 질문 재작성 체인
    contextualize_prompt = ChatPromptTemplate.from_messages([
        ("system", "대화 히스토리와 최신 사용자 질문을 고려하여, "
         "대화 히스토리 없이도 이해할 수 있는 독립적인 질문으로 재작성하세요. "
         "질문을 답변하지 마세요. 재작성이 필요 없으면 그대로 반환하세요."),
        MessagesPlaceholder("chat_history"),
        ("human", "{input}"),
    ])
    history_aware_retriever = create_history_aware_retriever(
        llm, retriever, contextualize_prompt
    )

    # blog_id + language에 따라 프롬프트 분기
    if blog_id == "inspireme":
        system_prompt = INSPIREME_SYSTEM_PROMPT_EN if language == "en" else INSPIREME_SYSTEM_PROMPT
    else:
        system_prompt = SYSTEM_PROMPT

    # QA 체인
    qa_prompt = ChatPromptTemplate.from_messages([
        ("system", system_prompt),
        MessagesPlaceholder("chat_history"),
        ("human", "{input}"),
    ])
    question_answer_chain = create_stuff_documents_chain(llm, qa_prompt)

    return create_retrieval_chain(history_aware_retriever, question_answer_chain)
