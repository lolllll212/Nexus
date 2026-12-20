"""The web_markdown tool: HTML in, Markdown out, plus the dork query builder.

``web_fetch`` returns plain text, which loses the shape of a page: no
headings, no link targets, no code fences, no tables. The tool this file
covers keeps that shape, and it can also aim a search at one site or one
kind of file with Google's advanced-search operators.

The network is never touched: the fetch and the search are monkeypatched, so
these tests are about the conversion and the wiring, not about the internet.
"""

from __future__ import annotations

import pytest

from nexus.infrastructure.adapters.execution import extended_tools as ext
from nexus.infrastructure.adapters.execution.web_markdown import (
    build_dork_query,
    extract_dork_operators,
    extract_title,
    html_to_markdown,
    render_search_markdown,
)

PAGE = """
<html>
<head><title>Guide</title><style>p { color: red }</style></head>
<body>
  <h1>Guide</h1>
  <p>A <strong>quick</strong> reference with a <a href="/syntax">syntax page</a>.</p>
  <h2>Basics</h2>
  <ul>
    <li>Headings with <code>#</code></li>
    <li>Lists like <em>this</em>
      <ul><li>nested item</li></ul>
    </li>
  </ul>
  <blockquote><p>Quoted somebody else.</p></blockquote>
  <pre><code class="language-python">def greet(name):
    return f"Hello {name}"
</code></pre>
  <table>
    <tr><th>Feature</th><th>Supported</th></tr>
    <tr><td>Tables</td><td>Yes</td></tr>
  </table>
  <p><img src="/img/a.png" alt="A picture"></p>
  <script>track();</script>
</body>
</html>
"""


# ── the converter ────────────────────────────────────────────────────────
def test_headings_become_markdown_headings() -> None:
    markdown = html_to_markdown(PAGE)

    assert "# Guide" in markdown
    assert "## Basics" in markdown


def test_paragraphs_keep_their_emphasis_and_their_links() -> None:
    markdown = html_to_markdown(PAGE, "https://example.com/guide")

    assert "**quick**" in markdown
    assert "*this*" in markdown
    # The link target is resolved against the page it came from.
    assert "[syntax page](https://example.com/syntax)" in markdown


def test_lists_keep_their_nesting() -> None:
    markdown = html_to_markdown(PAGE)

    assert "- Headings with `#`" in markdown
    assert "  - nested item" in markdown, "a nested item must stay under its parent"


def test_code_blocks_keep_their_language_and_their_indentation() -> None:
    markdown = html_to_markdown(PAGE)

    assert "```python" in markdown
    assert '    return f"Hello {name}"' in markdown
    assert markdown.count("```") == 2, "one fence, not one per line"


def test_tables_become_gfm_tables() -> None:
    markdown = html_to_markdown(PAGE)

    assert "| Feature | Supported |" in markdown
    assert "| --- | --- |" in markdown
    assert "| Tables | Yes |" in markdown


def test_blockquotes_and_images() -> None:
    markdown = html_to_markdown(PAGE, "https://example.com/guide")

    assert "> Quoted somebody else." in markdown
    assert "![A picture](https://example.com/img/a.png)" in markdown


def test_scripts_and_styles_are_not_content() -> None:
    markdown = html_to_markdown(PAGE)

    assert "track()" not in markdown
    assert "color: red" not in markdown


def test_the_title_is_available_on_its_own() -> None:
    assert extract_title(PAGE) == "Guide"
    assert extract_title("<html><body><p>no title</p></body></html>") == ""


def test_a_malformed_document_does_not_raise() -> None:
    assert isinstance(html_to_markdown("<p>unclosed <b>bold"), str)


def test_a_page_without_a_base_url_keeps_its_relative_links() -> None:
    markdown = html_to_markdown("<a href='/x'>x</a>")

    assert "[x](/x)" in markdown


# ── the dork query builder ───────────────────────────────────────────────
def test_the_operators_are_appended_to_the_query() -> None:
    query = build_dork_query("tutorial", site="example.com", filetype="pdf")

    assert "tutorial" in query
    assert "site:example.com" in query
    assert "filetype:pdf" in query


def test_an_operator_the_query_already_carries_is_not_repeated() -> None:
    query = build_dork_query("site:example.com docs", site="other.com")

    assert query.count("site:") == 2, "one from the text, one from the field"
    assert "site:example.com" in query
    assert "site:other.com" in query


def test_an_exact_phrase_is_quoted() -> None:
    query = build_dork_query("error correction", exact="surface code")

    assert '"surface code"' in query


def test_exclusions_become_minus_terms() -> None:
    assert "-quora" in build_dork_query("tutorial", exclude="quora")
    assert "-pinterest" in build_dork_query("tutorial", exclude=["quora", "pinterest"])
    assert "-quora" in build_dork_query("tutorial", exclude="-quora")


def test_the_operators_of_a_query_can_be_read_back() -> None:
    found = extract_dork_operators("site:example.com filetype:pdf tutorial")

    assert found == {"site": "example.com", "filetype": "pdf"}


def test_an_empty_query_builds_an_empty_string() -> None:
    assert build_dork_query("") == ""


# ── the search rendering ─────────────────────────────────────────────────
def test_search_results_are_rendered_as_a_markdown_list() -> None:
    rendered = render_search_markdown(
        "python tutorial",
        [{"title": "Docs", "url": "https://example.com/docs", "snippet": "A guide"}],
        source="searxng",
    )

    assert "### Search results for: python tutorial" in rendered
    assert "1. [Docs](https://example.com/docs) - A guide" in rendered
    assert "via searxng" in rendered


def test_an_empty_search_says_so() -> None:
    assert "_No results._" in render_search_markdown("nothing", [])


# ── the handler ──────────────────────────────────────────────────────────
def test_the_tool_is_registered_and_advertised() -> None:
    assert "web_markdown" in ext.EXTENDED_HANDLERS
    assert "web_markdown" in {entry["id"] for entry in ext.TOOL_DEFS}


async def test_a_url_is_fetched_and_converted(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake_fetch(url: str, *, max_chars: int, timeout: float) -> dict:
        return {
            "url": url,
            "final_url": "https://example.com/guide",
            "status": 200,
            "title": "Guide",
            "content_type": "text/html",
            "markdown": "# Guide\n\nBody",
            "truncated": False,
            "bytes_read": 42,
        }

    monkeypatch.setattr(ext, "_fetch_markdown_page", fake_fetch)

    result = await ext.EXTENDED_HANDLERS["web_markdown"]({"url": "https://example.com/guide"})

    assert result["status"] == 200
    assert result["title"] == "Guide"
    assert result["markdown"].startswith("# Guide")


async def test_a_query_is_dorked_searched_and_the_top_page_is_fetched(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: dict[str, object] = {}

    async def fake_run_search(query: str, max_results: int) -> dict:
        seen["query"] = query
        seen["max_results"] = max_results
        return {
            "query": query,
            "results": [
                {"title": "Docs", "url": "https://example.com/docs", "snippet": "A guide"},
                {"title": "Other", "url": "https://example.com/other", "snippet": "More"},
            ],
            "source": "searxng",
        }

    async def fake_fetch(url: str, *, max_chars: int, timeout: float) -> dict:
        return {
            "url": url,
            "final_url": url,
            "status": 200,
            "title": "Docs",
            "content_type": "text/html",
            "markdown": "# Docs",
            "truncated": False,
            "bytes_read": 10,
        }

    monkeypatch.setattr(ext, "_run_search", fake_run_search)
    monkeypatch.setattr(ext, "_fetch_markdown_page", fake_fetch)

    result = await ext.EXTENDED_HANDLERS["web_markdown"](
        {"query": "python tutorial", "site": "example.com", "fetch_pages": 1, "max_results": 3}
    )

    assert seen["query"] == "python tutorial site:example.com"
    assert seen["max_results"] == 3
    assert len(result["results"]) == 2
    assert len(result["pages"]) == 1, "only the requested number of pages is fetched"
    assert result["pages"][0]["url"] == "https://example.com/docs"
    assert "### Search results for: python tutorial site:example.com" in result["markdown"]


async def test_the_handler_needs_a_url_or_a_query() -> None:
    result = await ext.EXTENDED_HANDLERS["web_markdown"]({})

    assert "url or query is required" in result["error"]
    assert result["markdown"] == ""


async def test_a_fetch_failure_is_reported_not_raised(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake_fetch(url: str, *, max_chars: int, timeout: float) -> dict:
        return {
            "url": url,
            "final_url": url,
            "status": 0,
            "title": "",
            "markdown": "",
            "error": "SSRF blocked",
        }

    monkeypatch.setattr(ext, "_fetch_markdown_page", fake_fetch)

    result = await ext.EXTENDED_HANDLERS["web_markdown"]({"url": "http://127.0.0.1:8000/"})

    assert result["error"] == "SSRF blocked"
