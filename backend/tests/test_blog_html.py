from app.rag.blog_html import (
    blog_html_to_markdown,
    has_blog_html_marker,
    insert_blog_html,
)


def page(body: str) -> str:
    return f"<!DOCTYPE html><html><head><title>제목</title><style>p{{}}</style></head><body>{body}</body></html>"


class TestMarker:
    def test_marker_must_be_alone_on_its_line(self):
        assert has_blog_html_marker("앞\n\n<!-- blog html -->\n\n뒤")
        assert has_blog_html_marker("<!--blog-html-->")
        assert not has_blog_html_marker("본문에서 `<!-- blog html -->`를 설명한다")

    def test_insert_keeps_surrounding_markdown(self):
        result = insert_blog_html("앞\n\n<!-- blog html -->\n\n뒤", page("<p>본문</p>"))
        assert result == "앞\n\n본문\n\n뒤"

    def test_backslash_in_html_is_not_a_regex_escape(self):
        assert insert_blog_html("<!-- blog html -->", page(r"<p>C:\1\g</p>")) == r"C:\1\g"


class TestBlogHtmlToMarkdown:
    def test_headings_and_lists(self):
        html = page('<h2 id="a">큰 <b>제목</b></h2><p>문장\n이다.</p><ul><li>하나</li><li>둘</li></ul><h3>작은</h3>')
        assert blog_html_to_markdown(html) == "## 큰 제목\n\n문장 이다.\n\n- 하나\n- 둘\n\n### 작은"

    def test_table_row_stays_on_one_line(self):
        html = page("<table><tr><th>이름</th><th>값</th></tr><tr><td>코스피<br><p>말일</p></td><td>+21.8%</td></tr></table>")
        assert blog_html_to_markdown(html) == "이름 | 값 |\n코스피 말일 | +21.8% |"

    def test_pre_keeps_line_breaks(self):
        assert blog_html_to_markdown(page("<pre><code>a: 1\nb: 2</code></pre>")) == "a: 1\nb: 2"

    def test_words_split_by_inline_tags_are_not_glued(self):
        html = page("<div>코스피<b>2,978 → 2,155</b></div><p><b>원화</b>는 S&amp;P500</p>")
        assert blog_html_to_markdown(html) == "코스피 2,978 → 2,155\n\n원화는 S&P500"

    def test_head_style_and_svg_are_skipped(self):
        html = page("<style>p{color:red}</style><p>본문</p><svg><g><text>라벨</text></g></svg><p>다음</p>")
        assert blog_html_to_markdown(html) == "본문\n\n다음"


class TestScriptText:
    def test_row_keeps_names_and_numbers_beside_korean(self):
        html = page("<script>const G=[['DNS',1,'S&amp;P500 +4.6%','권한 DNS']];\nel.addEventListener('click',f)</script>")
        assert blog_html_to_markdown(html) == "DNS | S&P500 +4.6% | 권한 DNS"

    def test_comments_are_not_text(self):
        html = page("<script>// 사용자's 설명\n/* '숨은 글' */\nconst a='보이는 글'</script>")
        assert blog_html_to_markdown(html) == "보이는 글"

    def test_markup_and_template_code_are_removed(self):
        html = page('<script>x=`<b class="k">지켜볼 것</b> ${a[0]}<i>끝</i>`;\ny=\'<li class="\'+c+\'">확인\'</script>')
        assert blog_html_to_markdown(html) == "지켜볼 것 끝\n확인"

    def test_escaped_quote_does_not_end_the_string(self):
        assert blog_html_to_markdown(page(r"<script>a='Let\'s Encrypt 인증서\n발급'</script>")) == "Let's Encrypt 인증서 발급"
