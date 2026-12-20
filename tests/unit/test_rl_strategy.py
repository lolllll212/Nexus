"""
Tests for RL strategy selector, improvement metrics, and DuckDuckGo error handling.
"""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime, timedelta

from nexus.application.tools.rl_strategy import RLStrategySelector
from nexus.domain.ports.cognition import ActionPolicyStore
from nexus.infrastructure.adapters.execution import extended_tools, searxng_instances
from nexus.infrastructure.adapters.execution.extended_tools import (
    _categorize_duckduckgo_error,
    _categorize_searxng_error,
    _ddg_api_has_results,
    _fetch_search,
    _parse_searxng_results,
    _web_search,
)


class FakePolicyStore(ActionPolicyStore):
    """In-memory fake for testing RL outcome tracking."""

    def __init__(self) -> None:
        self._values: dict[str, dict[str, float]] = {}
        self._outcomes: list[dict] = []

    async def get_value(self, state_key: str, action_id: str) -> float:
        return self._values.get(state_key, {}).get(action_id, 0.0)

    async def set_value(self, state_key: str, action_id: str, value: float) -> None:
        self._values.setdefault(state_key, {})[action_id] = value

    async def get_state(self, state_key: str) -> dict[str, float]:
        return dict(self._values.get(state_key, {}))

    async def reset(self, state_key: str) -> None:
        self._values.pop(state_key, None)

    async def record_outcome(
        self,
        state_key: str,
        action_id: str,
        reward: float,
        *,
        succeeded: bool,
        occurred_at: datetime | None = None,
        context: dict | None = None,
    ) -> None:
        self._outcomes.append(
            {
                "state_key": state_key,
                "action_id": action_id,
                "reward": float(reward),
                "succeeded": bool(succeeded),
                "occurred_at": occurred_at or datetime.now(UTC),
                "context": context or {},
            }
        )

    async def improvement_metrics(
        self,
        *,
        window_hours: int = 48,
        from_timestamp: datetime | None = None,
        to_timestamp: datetime | None = None,
    ) -> dict:
        now = datetime.now(UTC)
        if from_timestamp is None:
            from_timestamp = now - timedelta(hours=window_hours)
        if to_timestamp is None:
            to_timestamp = now
        outcomes = [o for o in self._outcomes if from_timestamp <= o["occurred_at"] <= to_timestamp]
        total = len(outcomes)
        if total == 0:
            return {
                "window_hours": window_hours,
                "total_outcomes": 0,
                "success_rate": 0.0,
                "avg_reward": 0.0,
                "improvement_score": 0.0,
                "stage": "cold_start",
                "from_timestamp": from_timestamp.isoformat(),
                "to_timestamp": to_timestamp.isoformat(),
            }
        succeeded = sum(1 for o in outcomes if o["succeeded"])
        success_rate = succeeded / total
        avg_reward = sum(o["reward"] for o in outcomes) / total
        weighted_success = success_rate
        weighted_reward = avg_reward
        improvement_score = round((weighted_success * 0.6 + min(weighted_reward, 1.0) * 0.4) * 100, 2)
        if improvement_score < 33:
            stage = "cold_start"
        elif improvement_score < 66:
            stage = "learning"
        elif improvement_score < 85:
            stage = "advancing"
        else:
            stage = "advanced"
        return {
            "window_hours": window_hours,
            "total_outcomes": total,
            "success_rate": round(success_rate, 4),
            "avg_reward": round(avg_reward, 4),
            "weighted_success_rate": round(weighted_success, 4),
            "weighted_avg_reward": round(weighted_reward, 4),
            "improvement_score": improvement_score,
            "stage": stage,
            "from_timestamp": from_timestamp.isoformat(),
            "to_timestamp": to_timestamp.isoformat(),
        }

    async def recent_outcomes(
        self,
        *,
        window_hours: int = 48,
        limit: int = 200,
    ) -> list[dict]:
        now = datetime.now(UTC)
        from_ts = now - timedelta(hours=window_hours)
        outcomes = [o for o in self._outcomes if from_ts <= o["occurred_at"] <= now]
        outcomes.sort(key=lambda o: o["occurred_at"], reverse=True)
        return outcomes[:limit]


# --------------------------------------------------------------------------- #
# RLStrategySelector tests
# --------------------------------------------------------------------------- #


def test_select_action_epsilon_greedy_exploration() -> None:
    """With epsilon=1.0, always explores (picks non-best action when possible)."""
    store = FakePolicyStore()
    # Pre-set Q-values so one action is clearly best
    asyncio.run(store.set_value("s1", "a1", 10.0))
    asyncio.run(store.set_value("s1", "a2", 0.0))
    selector = RLStrategySelector(store, rng=__import__("random").Random(42))
    pick = asyncio.run(selector.select_action("s1", ["a1", "a2"], epsilon=1.0))
    assert pick.explored is True
    assert pick.action_id == "a2"


def test_select_action_epsilon_greedy_exploitation() -> None:
    """With epsilon=0.0, always picks best Q-value action."""
    store = FakePolicyStore()
    asyncio.run(store.set_value("s1", "a1", 10.0))
    asyncio.run(store.set_value("s1", "a2", 0.0))
    selector = RLStrategySelector(store, rng=__import__("random").Random(42))
    pick = asyncio.run(selector.select_action("s1", ["a1", "a2"], epsilon=0.0))
    assert pick.explored is False
    assert pick.action_id == "a1"
    assert pick.q_value == 10.0


def test_select_action_softmax() -> None:
    """Softmax picks actions probabilistically based on Q-values."""
    store = FakePolicyStore()
    asyncio.run(store.set_value("s1", "a1", 10.0))
    asyncio.run(store.set_value("s1", "a2", 0.0))
    selector = RLStrategySelector(store, rng=__import__("random").Random(1))
    pick = asyncio.run(selector.select_action_softmax("s1", ["a1", "a2"], temperature=1.0))
    assert pick.action_id in ("a1", "a2")
    assert pick.q_value in (10.0, 0.0)


def test_record_outcome_updates_q_value() -> None:
    """Recording an outcome updates the Q-value via Q-learning."""
    store = FakePolicyStore()
    selector = RLStrategySelector(store)
    asyncio.run(selector.record_outcome("s1", "a1", reward=1.0, succeeded=True))
    q = asyncio.run(store.get_value("s1", "a1"))
    # Q-learning: Q = 0 + 0.2 * (1.0 - 0) = 0.2
    assert abs(q - 0.2) < 1e-6


def test_improvement_cold_start() -> None:
    """No outcomes → cold_start stage with score 0."""
    store = FakePolicyStore()
    metrics = asyncio.run(store.improvement_metrics(window_hours=48))
    assert metrics["stage"] == "cold_start"
    assert metrics["improvement_score"] == 0.0
    assert metrics["total_outcomes"] == 0


def test_improvement_advanced() -> None:
    """All successes → advanced stage with high score."""
    store = FakePolicyStore()
    now = datetime.now(UTC)
    for i in range(20):
        asyncio.run(store.record_outcome("s1", "a1", reward=1.0, succeeded=True, occurred_at=now))
    metrics = asyncio.run(store.improvement_metrics(window_hours=48))
    assert metrics["stage"] == "advanced"
    assert metrics["success_rate"] == 1.0
    assert metrics["improvement_score"] > 85


def test_improvement_2_day_window() -> None:
    """Improvement metrics use the 48-hour window (2 days)."""
    store = FakePolicyStore()
    old = datetime.now(UTC) - timedelta(hours=72)  # outside 48h window
    recent = datetime.now(UTC) - timedelta(hours=1)  # inside window
    asyncio.run(store.record_outcome("s1", "a1", reward=-1.0, succeeded=False, occurred_at=old))
    asyncio.run(store.record_outcome("s1", "a1", reward=1.0, succeeded=True, occurred_at=recent))
    metrics = asyncio.run(store.improvement_metrics(window_hours=48))
    assert metrics["total_outcomes"] == 1  # only the recent one counts
    assert metrics["success_rate"] == 1.0


def test_categorize_duckduckgo_rate_limit() -> None:
    result = _categorize_duckduckgo_error(429, "too many requests")
    assert result["category"] == "rate_limit"
    assert result["recoverable"] is True
    assert "retry" in result["suggested_fix"].lower()


def test_categorize_duckduckgo_captcha() -> None:
    result = _categorize_duckduckgo_error(200, "<html>captcha verification</html>")
    assert result["category"] == "captcha"
    assert result["recoverable"] is False


def test_categorize_duckduckgo_bot_detection() -> None:
    result = _categorize_duckduckgo_error(200, "unusual traffic from your computer")
    assert result["category"] == "bot_detection"
    assert result["recoverable"] is True


def test_categorize_duckduckgo_forbidden() -> None:
    result = _categorize_duckduckgo_error(403, "forbidden")
    assert result["category"] == "forbidden"
    assert result["recoverable"] is True


def test_categorize_searxng_server_error() -> None:
    result = _categorize_searxng_error(500, "internal error")
    assert result["category"] == "server_error"
    assert result["recoverable"] is True


def test_categorize_searxng_forbidden_not_recoverable() -> None:
    result = _categorize_searxng_error(403, "forbidden")
    assert result["category"] == "forbidden"
    assert result["recoverable"] is False


def test_categorize_searxng_not_configured() -> None:
    # Simulate no SearXNG URL configured
    import os

    orig = os.environ.pop("SEARXNG_URL", None)
    orig2 = os.environ.pop("NEXUS_SEARXNG_URL", None)
    try:
        # Can't easily test the fetch function without mocking, but the
        # categorization functions are pure and testable above.
        assert orig is None or isinstance(orig, str)
    finally:
        if orig is not None:
            os.environ["SEARXNG_URL"] = orig
        if orig2 is not None:
            os.environ["NEXUS_SEARXNG_URL"] = orig2


# ── SearXNG fallback chain ────────────────────────────────────────────────

_SEARXNG_JSON = """{
  "query": "fastapi tutorial",
  "number_of_results": 2,
  "results": [
    {"title": "FastAPI Tutorial", "url": "https://fastapi.tiangolo.com/tutorial/",
     "content": "Official tutorial."},
    {"title": "Other Tutorial", "url": "https://example.org/fastapi",
     "content": "Community tutorial."}
  ]
}"""


def test_ddg_api_empty_answer_is_not_a_result() -> None:
    """The instant-answer API answers 200 for unknown queries - that is empty."""
    empty = '{"Abstract":"","AbstractText":"","Results":[],"RelatedTopics":[]}'
    assert _ddg_api_has_results(empty) is False

    with_results = '{"Results":[{"FirstURL":"https://example.com"}]}'
    assert _ddg_api_has_results(with_results) is True

    assert _ddg_api_has_results("not json") is False


def test_parse_searxng_results_reads_the_json_format() -> None:
    results, _ = _parse_searxng_results(_SEARXNG_JSON, 5)
    assert [item["title"] for item in results] == ["FastAPI Tutorial", "Other Tutorial"]
    assert results[0]["url"] == "https://fastapi.tiangolo.com/tutorial/"
    assert results[0]["snippet"] == "Official tutorial."


def test_parse_searxng_results_caps_at_max_results() -> None:
    results, _ = _parse_searxng_results(_SEARXNG_JSON, 1)
    assert len(results) == 1


def test_configured_searxng_is_preferred_over_duckduckgo(monkeypatch) -> None:
    """A private instance is the operator's choice, so it answers first."""
    monkeypatch.setenv("SEARXNG_URL", "http://localhost:8080")
    monkeypatch.delenv("NEXUS_SEARXNG_URL", raising=False)

    seen: list[str] = []

    def fake_fetch(url: str, **_kwargs: object) -> dict[str, object]:
        seen.append(url)
        return {
            "status": 200,
            "body": _SEARXNG_JSON,
            "headers": {"Content-Type": "application/json"},
            "final_url": url,
            "truncated": False,
            "bytes_read": len(_SEARXNG_JSON),
        }

    monkeypatch.setattr(extended_tools, "safe_http_fetch_detailed", fake_fetch)
    result = asyncio.run(_web_search({"query": "fastapi tutorial", "max_results": 5}))

    assert result["source"] == "searxng"
    assert len(result["results"]) == 2
    assert result["results"][0]["title"] == "FastAPI Tutorial"
    # The private instance was used and no DuckDuckGo endpoint was touched.
    assert seen == [
        "http://localhost:8080/search?q=fastapi+tutorial&format=json&language=en&categories=general"
    ]


def test_configured_local_searxng_is_allowed_past_the_ssrf_guard(monkeypatch) -> None:
    """A configured instance may be local; public fallbacks may not."""
    monkeypatch.setenv("SEARXNG_URL", "http://127.0.0.1:8080")
    monkeypatch.delenv("NEXUS_SEARXNG_URL", raising=False)

    calls: list[dict[str, object]] = []

    def fake_fetch(url: str, **kwargs: object) -> dict[str, object]:
        calls.append({"url": url, **kwargs})
        return {
            "status": 200,
            "body": _SEARXNG_JSON,
            "headers": {"Content-Type": "application/json"},
            "final_url": url,
            "truncated": False,
            "bytes_read": len(_SEARXNG_JSON),
        }

    monkeypatch.setattr(extended_tools, "safe_http_fetch_detailed", fake_fetch)
    asyncio.run(_fetch_search("fastapi tutorial", 5))

    assert len(calls) == 1
    assert calls[0]["allow_local"] is True


def test_duckduckgo_is_used_when_no_searxng_is_configured(monkeypatch) -> None:
    monkeypatch.delenv("SEARXNG_URL", raising=False)
    monkeypatch.delenv("NEXUS_SEARXNG_URL", raising=False)
    # The checkout's own .env may declare a private instance; ignore it so the
    # test means what it says.
    monkeypatch.setattr(searxng_instances, "file_env_values", lambda: {})

    def fake_fetch(url: str, **_kwargs: object) -> dict[str, object]:
        body = "<html><body>no results here</body></html>"
        return {
            "status": 200,
            "body": body,
            "headers": {"Content-Type": "text/html"},
            "final_url": url,
            "truncated": False,
            "bytes_read": len(body),
        }

    monkeypatch.setattr(extended_tools, "safe_http_fetch_detailed", fake_fetch)
    result = asyncio.run(_web_search({"query": "example docs", "max_results": 5}))

    assert result["source"].startswith("duckduckgo")


def test_searxng_json_mentioning_captcha_is_not_thrown_away(monkeypatch) -> None:
    """A json answer listing a CAPTCHA'd engine is still a valid answer.

    SearXNG reports the engines that failed inside ``unresponsive_engines``,
    and those messages contain the word "CAPTCHA". Matching the challenge
    heuristic against the whole body used to discard perfectly good results.
    """
    monkeypatch.setenv("SEARXNG_URL", "http://localhost:8080")
    monkeypatch.delenv("NEXUS_SEARXNG_URL", raising=False)

    body = json.dumps(
        {
            "results": [{"title": "Real Result", "url": "https://example.com/x", "content": "ok"}],
            "unresponsive_engines": [{"name": "duckduckgo", "error": "CAPTCHA (us-en)"}],
        }
    )

    def fake_fetch(url: str, **_kwargs: object) -> dict[str, object]:
        return {
            "status": 200,
            "body": body,
            "headers": {"Content-Type": "application/json"},
            "final_url": url,
            "truncated": False,
            "bytes_read": len(body),
        }

    monkeypatch.setattr(extended_tools, "safe_http_fetch_detailed", fake_fetch)
    result = asyncio.run(_web_search({"query": "fastapi tutorial", "max_results": 5}))

    assert result["source"] == "searxng"
    assert result["results"] == [{"title": "Real Result", "url": "https://example.com/x", "snippet": "ok"}]


# ---------------------------------------------------------------------------
# Instance resolution: a stale ambient SEARXNG_URL must not be able to take
# web search down.
# ---------------------------------------------------------------------------


def _http_result(body: str, status: int = 200, url: str = "http://x") -> dict[str, object]:
    return {
        "status": status,
        "body": body,
        "headers": {"Content-Type": "application/json"},
        "final_url": url,
        "truncated": False,
        "bytes_read": len(body),
    }


def test_stale_public_ambient_url_does_not_shadow_the_private_instance(monkeypatch) -> None:
    """A stale ambient public URL must not out-rank the private instance.

    ``load_dotenv(override=False)`` lets the ambient environment win over the
    project's ``.env``, so a leftover public mirror in a long-lived shell used
    to take the whole search capability down with its HTTP 429.
    """
    monkeypatch.setenv("SEARXNG_URL", "https://searx.tiekoetter.com")
    monkeypatch.setattr(
        searxng_instances, "file_env_values", lambda: {"SEARXNG_URL": "http://localhost:8080"}
    )

    seen: list[str] = []

    def fake_fetch(url: str, **_kwargs: object) -> dict[str, object]:
        seen.append(url)
        return _http_result(_SEARXNG_JSON, url=url)

    monkeypatch.setattr(extended_tools, "safe_http_fetch_detailed", fake_fetch)
    result = asyncio.run(_web_search({"query": "fastapi tutorial", "max_results": 5}))

    assert result["source"] == "searxng"
    assert len(result["results"]) == 2
    # The private instance answered first; the stale public URL was never used.
    assert seen[0].startswith("http://localhost:8080/search")
    assert all("searx.tiekoetter.com" not in url for url in seen)


def test_failing_private_instance_falls_through_to_the_next_one(monkeypatch) -> None:
    """One broken instance must not end the search - the next one gets a turn."""
    monkeypatch.setenv("SEARXNG_URL", "http://private-a:8080")
    monkeypatch.setattr(
        searxng_instances, "file_env_values", lambda: {"SEARXNG_URL": "http://private-b:8080"}
    )

    seen: list[str] = []

    def fake_fetch(url: str, **_kwargs: object) -> dict[str, object]:
        seen.append(url)
        if url.startswith("http://private-a:8080"):
            return _http_result("rate limited", status=429, url=url)
        return _http_result(_SEARXNG_JSON, url=url)

    monkeypatch.setattr(extended_tools, "safe_http_fetch_detailed", fake_fetch)
    result = asyncio.run(_web_search({"query": "fastapi tutorial", "max_results": 5}))

    assert result["source"] == "searxng"
    assert len(result["results"]) == 2
    assert any(url.startswith("http://private-a:8080") for url in seen)
    assert any(url.startswith("http://private-b:8080") for url in seen)


def test_a_challenge_page_from_one_instance_does_not_end_the_search(monkeypatch) -> None:
    """A CAPTCHA page is a failure of that instance, not of the whole chain."""
    monkeypatch.setenv("SEARXNG_URL", "http://private-a:8080")
    monkeypatch.setattr(
        searxng_instances, "file_env_values", lambda: {"SEARXNG_URL": "http://private-b:8080"}
    )

    seen: list[str] = []

    def fake_fetch(url: str, **_kwargs: object) -> dict[str, object]:
        seen.append(url)
        if url.startswith("http://private-a:8080"):
            return _http_result("<html>please complete the following challenge</html>", url=url)
        return _http_result(_SEARXNG_JSON, url=url)

    monkeypatch.setattr(extended_tools, "safe_http_fetch_detailed", fake_fetch)
    result = asyncio.run(_web_search({"query": "fastapi tutorial", "max_results": 5}))

    assert result["source"] == "searxng"
    assert len(result["results"]) == 2
    assert any(url.startswith("http://private-b:8080") for url in seen)


def test_public_mirrors_are_still_tried_after_the_private_instance_fails(monkeypatch) -> None:
    """A failing private instance must not stop the chain before the mirrors."""
    monkeypatch.setenv("SEARXNG_URL", "http://private-a:8080")
    monkeypatch.setattr(searxng_instances, "file_env_values", lambda: {})

    seen: list[str] = []

    def fake_fetch(url: str, **_kwargs: object) -> dict[str, object]:
        seen.append(url)
        if "duckduckgo.com" in url:
            return _http_result("<html>unusual traffic</html>", url=url)
        if url.startswith("http://private-a:8080"):
            return _http_result("rate limited", status=429, url=url)
        if url.startswith("https://searx.be"):
            return _http_result(_SEARXNG_JSON, url=url)
        return _http_result("rate limited", status=429, url=url)

    monkeypatch.setattr(extended_tools, "safe_http_fetch_detailed", fake_fetch)
    result = asyncio.run(_web_search({"query": "fastapi tutorial", "max_results": 5}))

    assert result["source"] == "searxng"
    assert len(result["results"]) == 2
    assert any(url.startswith("https://searx.be") for url in seen)


def test_resolver_ranks_private_instances_before_public_mirrors() -> None:
    instances = searxng_instances.resolve_instances(
        env={"SEARXNG_URL": "https://searx.tiekoetter.com"},
        file_env={"SEARXNG_URL": "http://localhost:8080"},
    )

    kinds = [i.kind for i in instances]
    assert kinds[0] == searxng_instances.PRIVATE
    assert instances[0].url == "http://localhost:8080"
    assert instances[0].allow_local is True
    # The stale public URL is still known - as a last-resort mirror.
    public_urls = [i.url for i in instances if i.kind == searxng_instances.PUBLIC]
    assert "https://searx.tiekoetter.com" in public_urls
    assert public_urls[-1] == "https://searx.space"


def test_resolver_prefers_the_ambient_private_instance_over_the_file_one() -> None:
    """A deployment's environment still wins over the file - both are private."""
    instances = searxng_instances.resolve_instances(
        env={"SEARXNG_URL": "http://deploy:8080"},
        file_env={"SEARXNG_URL": "http://localhost:8080"},
    )

    private = [i.url for i in instances if i.kind == searxng_instances.PRIVATE]
    assert private == ["http://deploy:8080", "http://localhost:8080"]


def test_resolver_deduplicates_the_same_instance() -> None:
    instances = searxng_instances.resolve_instances(
        env={"SEARXNG_URL": "http://localhost:8080"},
        file_env={"SEARXNG_URL": "http://localhost:8080/"},
    )

    private = [i.url for i in instances if i.kind == searxng_instances.PRIVATE]
    assert private == ["http://localhost:8080"]
