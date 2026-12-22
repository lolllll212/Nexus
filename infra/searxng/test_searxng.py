#!/usr/bin/env python3
"""
Integration test for the private SearXNG instance used by NEXUS.

Run after starting the instance:

    .\\start.ps1 -Detach
    python test_searxng.py

The output is deliberately ASCII-only: Windows consoles default to cp1252 and
crash on the check/cross marks used by the usual pytest-style scripts.
"""

import asyncio
import json
import os
import sys

# Add the NEXUS src directory to path (same layout as pytest's pythonpath)
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
os.environ.setdefault("SEARXNG_URL", "http://localhost:8080")


async def test_searxng() -> bool:
    """Check the raw SearXNG endpoint and the NEXUS web_search tool."""
    from nexus.infrastructure.adapters.execution.extended_tools import (
        _fetch_searxng,
        _web_search,
    )

    print("Testing SearXNG connection...")
    print("=" * 50)
    print(f"SEARXNG_URL={os.environ.get('SEARXNG_URL')}")

    print("\n1. Raw endpoint check...")
    result = await _fetch_searxng("python programming", 5)

    if result.get("error"):
        error = result["error"]
        print(f"   FAIL: {error.get('message', error)}")
        print(f"   Category: {error.get('category')}")
        print(f"   Suggested fix: {error.get('suggested_fix')}")
        return False

    response = result.get("response")
    if not response:
        print("   FAIL: no response returned")
        return False

    print(f"   OK: status={response['status']} endpoint={result.get('endpoint')}")
    try:
        data = json.loads(response["body"])
    except json.JSONDecodeError:
        print(f"   FAIL: response is not JSON: {response['body'][:200]}")
        return False

    print(f"   Number of results: {data.get('number_of_results', 0)}")
    for index, item in enumerate(data.get("results", [])[:3]):
        print(f"   {index + 1}. {item.get('title', '')[:60]}")
        print(f"      {item.get('url', '')[:80]}")

    print("\n2. web_search tool check...")
    queries = [
        "machine learning",
        "docker container",
        "kubernetes",
        "fastapi tutorial",
    ]

    failures = 0
    for query in queries:
        search = await _web_search({"query": query, "max_results": 3})
        count = len(search.get("results") or [])
        if count:
            print(f"   OK   '{query}': {count} results (source={search.get('source')})")
        else:
            failures += 1
            print(f"   FAIL '{query}': no results - {search.get('error')}")

    print("\n" + "=" * 50)
    if failures:
        print(f"FAILED: {failures} of {len(queries)} queries returned nothing")
        return False

    print("PASSED: SearXNG is working correctly.")
    print("\nConfigure NEXUS to use it:")
    print("  export SEARXNG_URL=http://localhost:8080")
    print("  # Optional: export SEARXNG_API_KEY=your-key")
    return True


if __name__ == "__main__":
    try:
        success = asyncio.run(test_searxng())
        sys.exit(0 if success else 1)
    except Exception as exc:  # pragma: no cover - operator script
        print(f"\nFAILED with exception: {exc}")
        import traceback

        traceback.print_exc()
        sys.exit(1)
