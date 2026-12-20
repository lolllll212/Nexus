"""The deep-research tool returns one citable evidence pack in a single call.

The behaviour that matters is not "it can search" - ``web_search`` already
does that. It is that one call produces a *pack*: the sources are deduped,
each carries the publication date the page states, a page that cannot be read
is reported instead of silently dropped, and the pack says how many sources
carry no date so the model does not present an undated page as current.

The network is never touched: the search and the fetch are replaced, so the
tests assert the pack's shape, not the search engine's availability.
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from nexus.infrastructure.adapters.execution import extended_tools as ext
from nexus.infrastructure.adapters.execution.builtin_tools import default_builtin_tools
from nexus.infrastructure.adapters.execution.registry_tool_executor import _normalize_params

LONG_TEXT = (
    "Retrieval augmented generation grounds a generator in passages retrieved from a "
    "corpus, which improves factuality on open-domain question answering tasks. " * 4
)


def _page(url: str, *, title: str = "Page", body: str = LONG_TEXT, **extra: Any) -> dict[str, Any]:
    payload = {
        "url": url,
        "final_url": url,
        "status": 200,
        "title": title,
        "markdown": f"# {title}\n\n{body}",
    }
    payload.update(extra)
    return payload


def _install(monkeypatch: pytest.MonkeyPatch, results: list[dict], pages: dict[str, dict]) -> None:
    async def fake_search(query: str, max_results: int) -> dict[str, Any]:
        return {"source": "fake", "results": list(results)}

    async def fake_fetch(url: str, *, max_chars: int, timeout: float) -> dict[str, Any]:
        return pages.get(url, _page(url))

    monkeypatch.setattr(ext, "_run_search", fake_search)
    monkeypatch.setattr(ext, "_fetch_markdown_page", fake_fetch)


def test_the_tool_is_registered_and_resolves_in_the_runtime_registry():
    ids = {tool.id for tool in default_builtin_tools()}
    assert "deep_research" in ids
    assert "deep_research" in ext.EXTENDED_HANDLERS


def test_parameter_aliases_are_normalized_to_the_canonical_names():
    assert _normalize_params("deep_research", {"q": "rag", "limit": 3}) == {
        "query": "rag",
        "max_sources": 3,
    }
    assert _normalize_params("deep_research", {"topic": "rag", "sources": 5}) == {
        "query": "rag",
        "max_sources": 5,
    }
    assert _normalize_params("deep_research", {"query": "rag"}) == {"query": "rag"}


def test_one_call_returns_a_deduped_pack_with_dates_and_excerpts(monkeypatch):
    _install(
        monkeypatch,
        results=[
            {"title": "RAG survey", "url": "https://a.test/post?utm_source=x", "snippet": "Nov 12, 2024"},
            {"title": "RAG survey", "url": "https://a.test/post/", "snippet": "duplicate"},
            {"title": "Dense retrieval", "url": "https://b.test/blog/2023/05/09/dpr", "snippet": ""},
        ],
        pages={
            "https://a.test/post?utm_source=x": _page("https://a.test/post", title="RAG survey"),
            "https://a.test/post/": _page("https://a.test/post/", title="RAG survey"),
            "https://b.test/blog/2023/05/09/dpr": _page(
                "https://b.test/blog/2023/05/09/dpr", title="Dense retrieval"
            ),
        },
    )

    payload = asyncio.run(ext._deep_research({"query": "rag", "max_sources": 5}))

    # The tracking-parameter twin is the same source and is listed once.
    urls = [source["url"] for source in payload["sources"]]
    assert len(urls) == len(set(urls))
    assert payload["source_count"] == 2
    assert payload["sources"][0]["published"] == "2024-11-12"
    assert payload["sources"][1]["published"] == "2023-05-09"
    assert payload["undated_count"] == 0
    # The pack is citable: URL, date and a readable excerpt for each source.
    assert "https://a.test/post" in payload["markdown"]
    assert "Published: 2024-11-12" in payload["markdown"]
    assert "Retrieval augmented generation" in payload["markdown"]


def test_an_unreadable_page_is_reported_and_the_rest_of_the_pack_survives(monkeypatch):
    _install(
        monkeypatch,
        results=[
            {"title": "Broken", "url": "https://broken.test/x", "snippet": ""},
            {"title": "Good", "url": "https://good.test/y", "snippet": ""},
        ],
        pages={
            "https://broken.test/x": {
                "url": "https://broken.test/x",
                "final_url": "https://broken.test/x",
                "status": 0,
                "title": "",
                "markdown": "",
                "error": "timed out",
            },
            "https://good.test/y": _page("https://good.test/y", title="Good"),
        },
    )

    payload = asyncio.run(ext._deep_research({"query": "rag", "max_sources": 5}))

    assert payload["source_count"] == 1
    assert payload["sources"][0]["url"] == "https://good.test/y"
    assert any("broken.test" in note for note in payload["notes"])
    assert "error" not in payload


def test_a_search_with_no_results_is_an_error_not_an_empty_success(monkeypatch):
    async def fake_search(query: str, max_results: int) -> dict[str, Any]:
        return {"source": "fake", "results": [], "error": "search provider unavailable"}

    async def fake_fetch(url: str, *, max_chars: int, timeout: float) -> dict[str, Any]:
        raise AssertionError("no page should be fetched")

    monkeypatch.setattr(ext, "_run_search", fake_search)
    monkeypatch.setattr(ext, "_fetch_markdown_page", fake_fetch)

    payload = asyncio.run(ext._deep_research({"query": "rag"}))

    assert payload["source_count"] == 0
    assert payload["error"]
    assert payload["markdown"] == ""


def test_a_missing_query_is_rejected_before_anything_is_fetched():
    payload = asyncio.run(ext._deep_research({"query": ""}))
    assert payload["error"]
    assert payload["sources"] == []


def test_undated_sources_are_counted_so_the_model_can_say_so():
    assert ext._extract_published_date("no date on this page", "https://x.test/a") == ""
    assert ext._extract_published_date("Posted 2024-03-09", "") == "2024-03-09"
    assert ext._extract_published_date("9 March 2024", "") == "2024-03-09"
    assert ext._extract_published_date("March 9, 2024", "") == "2024-03-09"
    assert ext._extract_published_date("Nov 12, 2024 - survey", "") == "2024-11-12"
    assert ext._extract_published_date("", "https://x.test/2022/07/01/post") == "2022-07-01"


def test_the_same_page_cannot_be_cited_twice():
    assert ext._canonical_source_url("https://www.Example.com/a/?utm_source=x&b=2#frag") == (
        "https://example.com/a?b=2"
    )
    assert ext._canonical_source_url("https://example.com/a/") == ext._canonical_source_url(
        "https://example.com/a"
    )
