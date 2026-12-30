"""본문을 HTML로 쓴 글(blog.html)을 인덱싱할 글자로 바꾼다.

blog-v2와 investment는 글 폴더에 blog.html을 두고 index.md에 `<!-- blog html -->`를 넣으면
그 자리에 HTML을 끼워 보여준다. index.md만 읽으면 이런 글은 본문이 비어 있다.
"""

import html
import re
from html.parser import HTMLParser

BLOG_HTML_FILE = "blog.html"

_MARKER = re.compile(r"^[ \t]*<!--\s*blog[\s_-]?html\s*-->[ \t]*$", re.MULTILINE)

_HEADINGS = {f"h{n}": "#" * n for n in range(1, 7)}
_BLOCKS = {
    "address", "article", "aside", "blockquote", "button", "dd", "details", "div", "dl", "dt",
    "figcaption", "figure", "footer", "header", "main", "nav", "ol", "p", "pre", "section",
    "summary", "table", "ul",
}
# svg 글자는 그림의 짧은 라벨이라 문장이 되지 않는다
_SKIPPED = {"head", "style", "svg"}

# 주석을 함께 찾아 걸러야 주석 속 따옴표를 문자열의 시작으로 잘못 보지 않는다
_JS_TOKEN = re.compile(
    r"//[^\n]*|/\*.*?\*/"
    r"|'(?:\\.|[^'\\\n])*'"
    r'|"(?:\\.|[^"\\\n])*"'
    r"|`(?:\\.|[^`\\])*`",
    re.DOTALL,
)
# 문자열 안의 태그와 `${…}`. 문자열을 이어 붙이거나 겹쳐 쓰면 앞뒤가 잘린 채로 남는다
_JS_MARKUP = re.compile(
    r"\$\{[^}]*(?:\}|$)|^[^{}<>]*\}"
    r'|</?[a-zA-Z][^>]*(?:>|$)|^[^<>]*">'
)
_HANGUL = re.compile("[가-힣]")


def has_blog_html_marker(markdown: str) -> bool:
    return _MARKER.search(markdown) is not None


def insert_blog_html(markdown: str, blog_html: str) -> str:
    """본문의 마커 자리에 blog.html의 글자를 넣는다. 블로그처럼 첫 번째 마커만 쓴다."""
    text = blog_html_to_markdown(blog_html)
    return _MARKER.sub("", _MARKER.sub(lambda _: text, markdown, count=1)).strip()


def blog_html_to_markdown(blog_html: str) -> str:
    """청킹이 제목에서 나뉘도록 제목·목록·표를 마크다운 모양으로 남긴다."""
    parser = _MarkdownExtractor()
    parser.feed(blog_html)
    parser.close()
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in "".join(parser.parts).split("\n")]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def _script_text(script: str) -> str:
    """스크립트가 화면에 그리는 문장을 뽑는다.

    표나 단계 설명을 스크립트가 그리는 글이 많다. 한글 문자열이 있는 줄은 그 줄의 문자열을
    모두 남긴다. `['DNS', '무료', '권한 DNS…']`에서 이름이나 숫자만 빠지면 뜻이 통하지 않는다.
    """
    by_line: dict[int, list[str]] = {}
    for match in _JS_TOKEN.finditer(script):
        token = match.group()
        if token[0] == "/":
            continue
        text = _JS_MARKUP.sub(" ", token[1:-1])
        text = html.unescape(re.sub(r"\\(.)", lambda m: " " if m[1] == "n" else m[1], text))
        text = " ".join(text.split())
        if text:
            by_line.setdefault(script.count("\n", 0, match.start()), []).append(text)
    return "\n".join(" | ".join(line) for line in by_line.values() if _HANGUL.search("".join(line)))


class _MarkdownExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._open: list[str] = []  # 안에 있는 동안 글자를 다르게 다루는 태그

    def _break(self, separator: str) -> None:
        # 표의 칸 안에서 줄을 바꾸면 한 행이 여러 줄로 흩어진다
        self.parts.append(" " if "td" in self._open or "th" in self._open else separator)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in _SKIPPED or tag in ("script", "pre", "td", "th"):
            self._open.append(tag)
        if tag in _HEADINGS:
            self._break(f"\n\n{_HEADINGS[tag]} ")
        elif tag == "li":
            self._break("\n- ")
        elif tag in ("br", "tr"):
            self._break("\n")
        elif tag in _BLOCKS:
            self._break("\n\n")
        elif "pre" not in self._open and self.parts and self.parts[-1][-1:].isalnum():
            # `코스피<b>2,978</b>`처럼 화면에서만 떨어져 보이는 글자가 붙지 않게 한다
            self.parts.append(" ")

    def handle_endtag(self, tag: str) -> None:
        if tag in self._open:
            while self._open.pop() != tag:
                pass
        if tag in ("td", "th"):
            self.parts.append(" | ")
        elif tag in _HEADINGS or tag in _BLOCKS:
            self._break("\n\n")

    def handle_data(self, data: str) -> None:
        if _SKIPPED.intersection(self._open):
            return
        if "script" in self._open:
            self.parts.append(f"\n\n{_script_text(data)}\n\n")
        elif "pre" in self._open:
            self.parts.append(data)
        else:
            self.parts.append(re.sub(r"\s+", " ", data))
