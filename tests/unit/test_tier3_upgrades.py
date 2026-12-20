"""Hermetic unit tests for Tier 3 upgrades.

Covers:
- RedisClarificationStore (submit before/after wait, timeout, pub/sub wakeup)
- RedisCycleStore (record, exists, get_last_completed)
- RedisActivityFeed (bounded LIFO log)
- VaultSecretStore (KV v2, KV v1, cache hit, fallback on failure)
- RemoteSandbox (auth header, run/run_code/run_project, HTTP error handling)
- AutoPromotionPipeline (floor validation, regression block, promotion audit)
- NativeTfidfMemoryScorer (fallback parity with TfidfMemoryScorer)
- Container DI wiring for vault, remote sandbox, and native memory scorer
"""

from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass
from typing import Any

import httpx
import pytest

from nexus.application.training.auto_promote import AutoPromotionPipeline
from nexus.domain.entities.goal import CycleRecord
from nexus.domain.value_objects.memory_scoring import MemoryCandidate, MemoryScoringRequest
from nexus.infrastructure.adapters.memory.native_memory_scorer import NativeTfidfMemoryScorer
from nexus.infrastructure.adapters.memory.tfidf_memory_scorer import TfidfMemoryScorer
from nexus.infrastructure.adapters.persistence.redis_activity_feed import RedisActivityFeed
from nexus.infrastructure.adapters.persistence.redis_clarification_store import RedisClarificationStore
from nexus.infrastructure.adapters.persistence.redis_cycle_store import RedisCycleStore
from nexus.infrastructure.adapters.sandbox.remote_sandbox import RemoteSandbox
from nexus.infrastructure.adapters.security.secrets import VaultSecretStore
from nexus.infrastructure.di.container import Config, Container


class _FakePubSub:
    def __init__(self, bus: dict[str, asyncio.Queue[str]]) -> None:
        self._bus = bus
        self._channel: str | None = None

    async def subscribe(self, channel: str) -> None:
        self._channel = channel
        self._bus.setdefault(channel, asyncio.Queue())

    async def get_message(self, ignore_subscribe_messages: bool = True, timeout: float = 0.1) -> dict | None:
        assert self._channel is not None
        queue = self._bus.setdefault(self._channel, asyncio.Queue())
        try:
            data = await asyncio.wait_for(queue.get(), timeout=timeout)
            return {"type": "message", "data": data}
        except TimeoutError:
            return None

    async def unsubscribe(self, channel: str) -> None:
        return None

    async def close(self) -> None:
        return None


class _FakeAsyncRedis:
    def __init__(self) -> None:
        self.kv: dict[str, str] = {}
        self.hashes: dict[str, dict[str, str]] = {}
        self.channels: dict[str, asyncio.Queue[str]] = {}

    async def set(self, key: str, value: str, ex: int | None = None) -> None:
        self.kv[key] = value

    async def get(self, key: str) -> str | None:
        return self.kv.get(key)

    async def delete(self, key: str) -> None:
        self.kv.pop(key, None)

    async def hset(self, name: str, key: str, value: str) -> None:
        self.hashes.setdefault(name, {})[key] = value

    async def hget(self, name: str, key: str) -> str | None:
        return self.hashes.get(name, {}).get(key)

    async def publish(self, channel: str, msg: str) -> None:
        await self.channels.setdefault(channel, asyncio.Queue()).put(msg)

    def pubsub(self) -> _FakePubSub:
        return _FakePubSub(self.channels)


class _FakeSyncRedis:
    def __init__(self) -> None:
        self.lists: dict[str, list[str]] = {}

    def lpush(self, key: str, value: str) -> None:
        self.lists.setdefault(key, []).insert(0, value)

    def ltrim(self, key: str, start: int, end: int) -> None:
        items = self.lists.get(key, [])
        self.lists[key] = items[start : end + 1]

    def lrange(self, key: str, start: int, end: int) -> list[str]:
        items = self.lists.get(key, [])
        return items[start : end + 1]


async def test_redis_clarification_store_submit_before_and_after_wait() -> None:
    redis = _FakeAsyncRedis()
    store = RedisClarificationStore(client=redis, poll_interval_seconds=0.05)

    # Answer submitted before waiter parks.
    await store.submit_answer("t:s:1", "yes")
    assert await store.wait_for_answer("t:s:1", timeout=1.0) == "yes"

    # Waiter parks first, answer arrives from another task/replica.
    waiter = asyncio.create_task(store.wait_for_answer("t:s:2", timeout=2.0))
    await asyncio.sleep(0.05)
    await store.submit_answer("t:s:2", "proceed")
    assert await waiter == "proceed"

    # Timeout returns explicit marker.
    assert await store.wait_for_answer("t:s:3", timeout=0.08) == "[TIMEOUT] User did not respond in time"


async def test_redis_cycle_store_roundtrip() -> None:
    redis = _FakeAsyncRedis()
    store = RedisCycleStore(client=redis)
    assert await store.get_last_completed("dream") is None
    assert await store.exists("k1") is False

    rec = CycleRecord(
        source="dream",
        period_start=100.0,
        period_end=250.5,
        goals_created=3,
        idempotency_key="k1",
    )
    await store.record(rec)
    assert await store.exists("k1") is True
    assert await store.get_last_completed("dream") == 250.5


def test_redis_activity_feed_bounded_lifo() -> None:
    feed = RedisActivityFeed(client=_FakeSyncRedis(), maxlen=3)
    for i in range(5):
        feed.record("dream", {"seq": i})
    items = feed.recent("dream", limit=10)
    assert [x["seq"] for x in items] == [4, 3, 2]
    assert feed.recent("dream", limit=0) == []


def test_vault_secret_store_kv2_cache_and_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = 0

    def opener(req: Any, timeout: float) -> bytes:
        nonlocal calls
        calls += 1
        assert req.headers["X-vault-token"] == "tok-123"
        return json.dumps({"data": {"data": {"OPENAI_API_KEY": "sk-vault"}}}).encode("utf-8")

    monkeypatch.setenv("FALLBACK_SECRET", "from-env")
    store = VaultSecretStore(
        addr="http://vault:8200",
        token="tok-123",
        secret_path="secret/data/nexus",
        cache_ttl_seconds=60.0,
        opener=opener,
    )
    assert store.get("OPENAI_API_KEY") == "sk-vault"
    assert store.get("OPENAI_API_KEY") == "sk-vault"
    assert calls == 1  # served from cache
    assert store.get("FALLBACK_SECRET") == "from-env"

    def failing_opener(req: Any, timeout: float) -> bytes:
        raise OSError("vault down")

    bad_store = VaultSecretStore(
        addr="http://vault:8200",
        token="tok-123",
        opener=failing_opener,
    )
    assert bad_store.get("FALLBACK_SECRET") == "from-env"


async def test_remote_sandbox_rpc_and_error_handling() -> None:
    seen: list[tuple[str, str, dict[str, Any]]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(
            (
                request.url.path,
                request.headers.get("authorization", ""),
                json.loads(request.content.decode("utf-8")),
            )
        )
        if request.url.path == "/v1/sandbox/run_project":
            return httpx.Response(502, text="worker crashed")
        return httpx.Response(200, json={"result": {"ok": True}, "error": None})

    sb = RemoteSandbox(
        base_url="https://sandbox.internal",
        token="sb-tok",
        transport=httpx.MockTransport(handler),
    )
    res_run = await sb.run("def solve(x): return x", inputs={"a": 1}, timeout=10)
    assert res_run["error"] is None
    assert res_run["security"]["docker_socket_mounted"] is False
    assert seen[0][0] == "/v1/sandbox/run"
    assert seen[0][1] == "Bearer sb-tok"

    res_code = await sb.run_code("print(1)", timeout=10)
    assert res_code["error"] is None
    assert seen[1][0] == "/v1/sandbox/run_code"

    res_proj = await sb.run_project({"main.py": "x=1"})
    assert "HTTP 502" in res_proj["error"]


@dataclass
class _Proposal:
    id: str
    title: str
    status: str
    draft: str


def test_auto_promotion_pipeline_gates_and_promotes() -> None:
    with pytest.raises(ValueError):
        AutoPromotionPipeline(
            proposals_source=list,
            train=lambda p, d: True,
            evaluate=lambda d: 1.0,
            swap_model=lambda d: True,
            baseline_pass_rate=0.5,
            min_pass_rate=0.0,
        )

    proposals = [
        _Proposal("p1", "Fix Bug", "approved", "good patch"),
        _Proposal("p2", "Fix Bug", "rejected", "bad patch"),
        _Proposal("p3", "WIP", "draft", "ignored"),
    ]
    records = []

    regressed = AutoPromotionPipeline(
        proposals_source=lambda: proposals,
        train=lambda pairs, out: len(pairs) == 1,
        evaluate=lambda out: 0.45,
        swap_model=lambda out: True,
        baseline_pass_rate=0.60,
        min_pass_rate=0.50,
        on_record=records.append,
    ).run("ckpt-bad")
    assert regressed.promoted is False
    assert regressed.blocked_reason == "eval_regressed"

    promoted = AutoPromotionPipeline(
        proposals_source=lambda: proposals,
        train=lambda pairs, out: len(pairs) == 1,
        evaluate=lambda out: 0.80,
        swap_model=lambda out: True,
        baseline_pass_rate=0.60,
        min_pass_rate=0.50,
        on_record=records.append,
    ).run("ckpt-good")
    assert promoted.promoted is True
    assert promoted.blocked_reason == ""
    assert len(records) == 2


async def test_native_memory_scorer_fallback_parity() -> None:
    req = MemoryScoringRequest(
        query="CheckoutButton trust_gate",
        candidates=(
            MemoryCandidate(memory_id="m1", text="checkout button ui notes"),
            MemoryCandidate(memory_id="m2", text="CheckoutButton enforces trust_gate checks"),
        ),
        limit=5,
    )
    ref = await TfidfMemoryScorer().score(req)
    native = NativeTfidfMemoryScorer(library_path=None)
    got = await native.score(req)
    assert got == ref
    assert got.scored[0].memory_id == "m2"


def test_container_wires_tier3_adapters(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NEXUS_INFRA_BACKEND", "memory")
    monkeypatch.setenv("NEXUS_SECRET_BACKEND", "vault:secret/data/custom")
    monkeypatch.setenv("NEXUS_SANDBOX_BACKEND", "remote")
    monkeypatch.setenv("NEXUS_REMOTE_SANDBOX_URL", "https://sandbox.example")
    monkeypatch.setenv("NEXUS_MEMORY_SCORING_BACKEND", "native")
    container = Container(Config())
    assert isinstance(container.sandbox, RemoteSandbox)
    assert container.memory_scoring.describe()["implementation"] == "tfidf"
    assert container.secrets is not None
