import logging
import re
from pathlib import Path

import yaml
from langchain_core.documents import Document

from app.rag.blog_html import BLOG_HTML_FILE, has_blog_html_marker, insert_blog_html

logger = logging.getLogger(__name__)


def parse_frontmatter(content: str) -> tuple[dict, str]:
    """YAML frontmatter를 파싱하여 metadata와 본문을 분리한다."""
    pattern = r"^---\s*\n(.*?)\n---\s*\n(.*)$"
    match = re.match(pattern, content, re.DOTALL)
    if not match:
        return {}, content

    try:
        metadata = yaml.safe_load(match.group(1)) or {}
    except (yaml.YAMLError, ValueError):
        # YAML 파싱 오류 또는 날짜 형식 오류 시 빈 메타데이터 반환
        metadata = {}

    body = match.group(2)
    return metadata, body


def build_post_url(relative_path: str, blog_id: str) -> str:
    """블로그 글의 URL을 생성한다. 답변의 "참고 글" 링크가 된다.

    blog-v2는 주소에 카테고리가 없고 investment는 있다.
    go/enums-in-go/index.md → https://blog.advenoh.pe.kr/enums-in-go
    etf/etf-tax-summary/index.md → https://investment.advenoh.pe.kr/etf/etf-tax-summary
    """
    post_dir = Path(relative_path).parent
    if blog_id == "blog-v2":
        return f"https://blog.advenoh.pe.kr/{post_dir.name}"
    if blog_id == "investment":
        return f"https://investment.advenoh.pe.kr/{post_dir.as_posix()}"
    return f"/{post_dir.name}"


def load_blog_documents(contents_dir: str, blog_id: str) -> list[Document]:
    """블로그 Markdown 파일을 로드하고 frontmatter를 metadata로 파싱한다.

    본문을 HTML로 쓴 글은 같은 폴더의 blog.html을 마커 자리에 넣어 읽는다.
    """
    contents_path = Path(contents_dir)
    if not contents_path.exists():
        raise FileNotFoundError(f"Contents directory not found: {contents_dir}")

    documents = []
    for md_file in sorted(contents_path.rglob("index.md")):
        try:
            content = md_file.read_text(encoding="utf-8")
            metadata, body = parse_frontmatter(content)
            blog_html_file = md_file.with_name(BLOG_HTML_FILE)
            if has_blog_html_marker(body) and blog_html_file.exists():
                body = insert_blog_html(body, blog_html_file.read_text(encoding="utf-8"))
        except Exception as e:
            logger.warning("문서 로드 실패", extra={"file": str(md_file), "error": str(e)})
            continue

        # contents/ 기준 상대 경로
        relative_path = str(md_file.relative_to(contents_path))
        # 카테고리는 디렉토리 구조에서 추출 (예: go/, java/)
        parts = Path(relative_path).parts
        category = parts[0] if len(parts) > 1 else ""

        # ChromaDB는 빈 리스트를 허용하지 않으므로 필터링
        tags = metadata.get("tags", [])
        doc_metadata = {
            "blog_id": blog_id,
            "title": metadata.get("title", md_file.stem),
            "date": str(metadata.get("date", "")),
            "description": metadata.get("description", ""),
            "category": category,
            "source": relative_path,
            "url": build_post_url(relative_path, blog_id),
        }
        # tags가 비어있지 않은 경우에만 추가 (모두 문자열로 변환)
        if tags:
            doc_metadata["tags"] = [str(tag) for tag in tags]

        documents.append(Document(page_content=body, metadata=doc_metadata))

    return documents
