import pytest
from html_to_markdown import ContentNotFoundError, to_markdown

from rag_retrieval.infrastructure.markdown_chunker import MarkdownChunker

ROOT = ("article", "doc")


def _page(body: str) -> str:
    return f"<html><nav>Menu</nav><article class='doc'>{body}</article></html>"


def _convert(body: str) -> str:
    return to_markdown(_page(body), ROOT)


def test_only_the_named_element_is_converted() -> None:
    assert _convert("<h1>Title</h1><p>Text.</p>") == "# Title\n\nText.\n"


def test_an_element_can_be_named_by_its_id() -> None:
    page = "<main id='content'><p>In.</p></main><p>Out.</p>"
    assert to_markdown(page, ("main", "content")) == "In.\n"


def test_a_page_without_the_element_is_refused() -> None:
    with pytest.raises(ContentNotFoundError):
        to_markdown("<html><p>Moved.</p></html>", ROOT)


def test_a_highlighted_code_block_keeps_its_lines_and_language() -> None:
    body = (
        '<div class="highlight"><pre class="chroma"><code class="language-python">'
        '<span class="line"><span class="ln">1</span><span>def</span> f():\n</span>'
        '<span class="line"><span class="ln">2</span>    return &#34;a&#34;\n</span>'
        "</code></pre></div>"
    )
    assert _convert(body) == '```python\ndef f():\n    return "a"\n```\n'


def test_sphinx_names_the_language_on_an_outer_element() -> None:
    body = '<div class="highlight-toml notranslate"><pre>a = 1\n</pre></div>'
    assert _convert(body) == "```toml\na = 1\n```\n"


def test_a_block_holding_a_fence_gets_a_longer_one() -> None:
    assert _convert("<pre>```\nx\n```</pre>") == "````\n```\nx\n```\n````\n"


def test_the_other_client_languages_can_be_left_out() -> None:
    body = (
        '<pre><code class="language-go">go</code></pre>'
        '<pre><code class="language-python">py</code></pre>'
    )
    converted = to_markdown(_page(body), ROOT, frozenset({"go"}))
    assert converted == "```python\npy\n```\n"


def test_inline_code_links_and_line_breaks_become_text() -> None:
    body = "<p>Use <code>Depends()</code>,\n  see <a href='/x'>this</a>.<br>Done.</p>"
    assert _convert(body) == "Use `Depends()`, see this.\nDone.\n"


def test_navigation_scripts_and_permalinks_are_dropped() -> None:
    body = (
        "<h2>Name<a class='headerlink' href='#n'>¶</a></h2>"
        "<script>evil()</script><button>Copy</button><nav>Next</nav><p>Kept.</p>"
    )
    assert _convert(body) == "## Name\n\nKept.\n"


def test_lists_keep_their_items_even_without_closing_tags() -> None:
    body = "<ul><li>one<li>two</ul><ol><li><p>first</p><ul><li>in</ul></ol><p>end"
    assert _convert(body) == "- one\n- two\n\n1. first\n- in\n\nend\n"


def test_a_code_block_inside_a_list_is_not_indented() -> None:
    body = "<ul><li>Run:<pre>uv sync\n</pre></li></ul>"
    assert _convert(body) == "- Run:\n\n```\nuv sync\n```\n"


def test_a_table_becomes_rows() -> None:
    body = (
        "<table><thead><tr><th>Name</th><th>Default</th></tr></thead>"
        "<tbody><tr><td><code>k</code></td><td>2</td></tr></tbody></table>"
    )
    assert _convert(body) == "| Name | Default |\n| --- | --- |\n| `k` | 2 |\n"


def test_a_table_used_to_number_code_lines_is_only_its_code() -> None:
    body = (
        "<table><tr><td class='linenos'><pre>1</pre></td>"
        "<td><pre>x = 1</pre></td></tr></table>"
    )
    assert _convert(body) == "```\nx = 1\n```\n"


def test_the_chunker_keeps_a_converted_block_whole() -> None:
    code = "\n".join(f"line_{n} = {n}" for n in range(300))
    chunks = MarkdownChunker().split(_convert(f"<h1>T</h1><pre>{code}</pre>"))
    assert any(code in chunk for chunk in chunks)
