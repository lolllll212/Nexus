"""Web search quality: filtering, canonical dedupe/ranking, and fallback."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import pytest

from nexus.infrastructure.adapters.execution import extended_tools as ext
from nexus.infrastructure.adapters.execution import searxng_instances
from nexus.infrastructure.adapters.execution.builtin_tools import core_builtin_tools
from nexus.infrastructure.adapters.execution.searxng_instances import PRIVATE, SearxngInstance


def _http_response(url: str, body: str, *, status: int = 200, content_type: str) -> dict[str, Any]:
    return {
        "status": status,
        "body": body,
        "headers": {"Content-Type": content_type},
        "final_url": url,
        "truncated": False,
        "bytes_read": len(body),
    }


def test_search_results_are_deduped_ranked_and_cleaned(monkeypatch: pytest.MonkeyPatch) -> None:
    body = json.dumps(
        {
            "results": [
                {
                    "title": "  Other   Tutorial ",
                    "url": "https://other.test/x",
                    "content": "unrelated",
                },
                {
                    "title": "FastAPI Tutorial",
                    "url": "https://fastapi.test/docs/?utm_source=feed#top",
                    "content": "Official guide.",
                },
                {
                    "title": "FastAPI Tutorial (mirror)",
                    "url": "https://www.fastapi.test/docs",
                    "content": "Official guide with fastapi tutorial.",
                },
                {
                    "title": "FastAPI Tutorial Advanced",
                    "url": "https://advanced.test/fastapi-tutorial",
                    "content": "FastAPI tutorial deep dive.",
                },
            ]
        }
    )

    async def fake_fetch_search(query: str, max_results: int) -> dict[str, Any]:
        assert query == "fastapi tutorial"
        return {
            "response": {"body": body, "truncated": False},
            "endpoint": "http://localhost:8080/search",
            "source": "searxng",
        }

    monkeypatch.setattr(ext, "_fetch_search", fake_fetch_search)
    result = asyncio.run(ext._run_search("fastapi tutorial", 5))

    assert result["source"] == "searxng"
    assert len(result["results"]) == 3
    urls = [item["url"] for item in result["results"]]
    # Tracking-parameter and www duplicates collapse into one canonical source.
    assert len({ext._canonical_source_url(url) for url in urls}) == 3
    assert result["results"][0]["title"].startswith("FastAPI Tutorial")
    other = next(item for item in result["results"] if item["url"] == "https://other.test/x")
    assert other["title"] == "Other Tutorial"


def test_web_search_forwards_filters_to_the_searxng_query(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("SEARXNG_URL", "http://localhost:8080")
    monkeypatch.delenv("NEXUS_SEARXNG_URL", raising=False)
    monkeypatch.setattr(searxng_instances, "file_env_values", lambda: {})

    seen: list[str] = []
    body = json.dumps(
        {
            "results": [
                {
                    "title": "FastAPI Tutorial",
                    "url": "https://fastapi.tiangolo.com/tutorial/",
                    "content": "Official tutorial.",
                }
            ]
        }
    )

    def fake_fetch(url: str, **_kwargs: object) -> dict[str, Any]:
        seen.append(url)
        return _http_response(url, body, content_type="application/json")

    monkeypatch.setattr(ext, "safe_http_fetch_detailed", fake_fetch)
    result = asyncio.run(
        ext._web_search(
            {
                "query": "fastapi tutorial",
                "max_results": 5,
                "language": "de",
                "time_range": "7d",
                "safe_search": True,
                "categories": "news",
            }
        )
    )

    assert result["source"] == "searxng"
    assert len(result["results"]) == 1
    assert seen == [
        "http://localhost:8080/search?q=fastapi+tutorial&format=json"
        "&language=de&categories=news&time_range=week&safesearch=2"
    ]


@pytest.mark.parametrize(
    ("params", "needle"),
    [
        ({"query": "x", "time_range": "century"}, "time_range"),
        ({"query": "x", "language": "english!"}, "language"),
        ({"query": "x", "safe_search": "maybe"}, "safe_search"),
        ({"query": "x", "categories": "news;drop"}, "categories"),
    ],
)
def test_invalid_search_filters_fail_before_any_network_call(
    monkeypatch: pytest.MonkeyPatch,
    params: dict[str, Any],
    needle: str,
) -> None:
    async def fail_search(*_args: object, **_kwargs: object) -> dict[str, Any]:
        raise AssertionError("search must not run with invalid filters")

    monkeypatch.setattr(ext, "_run_search", fail_search)
    result = asyncio.run(ext._web_search(params))

    assert result["results"] == []
    assert result["source"] == "none"
    assert needle in result["error"]


def test_ddg_challenge_falls_through_to_later_endpoints_and_searxng(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[str] = []
    challenge = "<html>please complete the following challenge</html>"
    body = json.dumps(
        {
            "results": [
                {"title": "Real", "url": "https://example.com/x", "content": "ok"},
            ]
        }
    )

    def fake_fetch(url: str, **_kwargs: object) -> dict[str, Any]:
        seen.append(url)
        if "duckduckgo.com" in url:
            return _http_response(url, challenge, content_type="text/html")
        return _http_response(url, body, content_type="application/json")

    monkeypatch.setattr(ext, "safe_http_fetch_detailed", fake_fetch)
    instance = SearxngInstance(url="http://private.test:8080", kind=PRIVATE)
    result = asyncio.run(
        ext._fetch_duckduckgo(
            "fastapi",
            5,
            try_searxng=True,
            searxng_instances=[instance],
        )
    )

    assert result["source"] == "searxng"
    assert result["response"]["status"] == 200
    assert result["endpoint"].startswith("http://private.test:8080/search")
    ddg_urls = [url for url in seen if "duckduckgo.com" in url]
    assert len(ddg_urls) == 3
    assert any("html.duckduckgo.com" in url for url in ddg_urls)
    assert any("lite.duckduckgo.com" in url for url in ddg_urls)
    assert any("api.duckduckgo.com" in url for url in ddg_urls)


def test_web_search_schema_advertises_optional_filters() -> None:
    tool = next(tool for tool in core_builtin_tools() if tool.id == "web_search")

    assert "DuckDuckGo" in tool.description
    assert "SearXNG" in tool.description
    properties = tool.input_schema.properties
    assert {
        "query",
        "max_results",
        "language",
        "time_range",
        "safe_search",
        "categories",
    } <= set(properties)
    assert (
        tool.input_schema.validate(
            {
                "query": "nexus",
                "language": "en",
                "time_range": "week",
                "safe_search": True,
                "categories": "news",
            }
        )
        == []
    )
