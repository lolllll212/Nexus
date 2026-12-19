"""Hermetic unit tests for Tier 3C multi-replica Redis adapters and native repo search.

Covers:
- RedisCostTracker (register_price, negative price rejection, priced/unpriced record, summary totals & by_model)
- RedisPromptStore (lazy seed, monotonic create, get_active, get, list_active, list_versions, activate)
- RedisPromptCache (get_prefix miss/hit, put_prefix, stats, clear)
- RedisWorkspaceRepository (get, set, clear, list_candidates on tmp_path)
- RedisProjectRepository (create, tenant-isolated get, list sorted desc, update, delete, add_file, remove_file)
- NativeTfidfRepoSearch (fallback parity with TfidfRepoSearch, extra exact_terms, empty docs/query, describe)
- Container wiring under NEXUS_INFRA_BACKEND=external and NEXUS_REPO_SEARCH_BACKEND=native
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from nexus.domain.entities.project import Project
from nexus.domain.entities.workspace import CurrentWorkspace
from nexus.domain.value_objects.repo_search import RepoDocument, RepoSearchRequest
from nexus.domain.value_objects.token_usage import TokenUsage
from nexus.infrastructure.adapters.persistence.redis_activity_feed import RedisActivityFeed
from nexus.infrastructure.adapters.persistence.redis_clarification_store import RedisClarificationStore
from nexus.infrastructure.adapters.persistence.redis_cost_tracker import RedisCostTracker
from nexus.infrastructure.adapters.persistence.redis_cycle_store import RedisCycleStore
from nexus.infrastructure.adapters.persistence.redis_project_repository import RedisProjectRepository
from nexus.infrastructure.adapters.persistence.redis_prompt_cache import RedisPromptCache
from nexus.infrastructure.adapters.persistence.redis_prompt_store import RedisPromptStore
from nexus.infrastructure.adapters.persistence.redis_workspace_repository import RedisWorkspaceRepository
from nexus.infrastructure.adapters.search.native_repo_search import NativeTfidfRepoSearch
from nexus.infrastructure.adapters.search.tfidf_repo_search import TfidfRepoSearch
from nexus.infrastructure.di.container import Config, Container


class _FakeSyncRedis:
    """Minimal in-memory sync Redis supporting hashes used by RedisCostTracker."""

    def __init__(self) -> None:
        self.hashes: dict[str, dict[str, str]] = {}

    def hset(self, name: str, key: str, value: str) -> None:
        self.hashes.setdefault(name, {})[key] = value

    def hget(self, name: str, key: str) -> str | None:
        return self.hashes.get(name, {}).get(key)

    def hgetall(self, name: str) -> dict[str, str]:
        return dict(self.hashes.get(name, {}))

    def hincrby(self, name: str, key: str, amount: int = 1) -> int:
        bucket = self.hashes.setdefault(name, {})
        updated = int(bucket.get(key, 0)) + amount
        bucket[key] = str(updated)
        return updated

    def hincrbyfloat(self, name: str, key: str, amount: float = 0.0) -> float:
        bucket = self.hashes.setdefault(name, {})
        updated = float(bucket.get(key, 0.0)) + amount
        bucket[key] = str(updated)
        return updated


class _FakeAsyncRedis:
    """Minimal in-memory async Redis supporting strings, sets, and hashes."""

    def __init__(self) -> None:
        self.kv: dict[str, str] = {}
        self.ttls: dict[str, int | None] = {}
        self.sets: dict[str, set[str]] = {}
        self.hashes: dict[str, dict[str, str]] = {}

    async def get(self, key: str) -> str | None:
        return self.kv.get(key)

    async def set(self, key: str, value: str, ex: int | None = None) -> None:
        self.kv[key] = value
        self.ttls[key] = ex

    async def delete(self, key: str) -> int:
        removed = 0
        if key in self.kv:
            del self.kv[key]
            removed = 1
        if key in self.sets:
            del self.sets[key]
            removed = 1
        return removed

    async def sadd(self, name: str, value: str) -> int:
        target = self.sets.setdefault(name, set())
        if value in target:
            return 0
        target.add(value)
        return 1

    async def smembers(self, name: str) -> set[str]:
        return set(self.sets.get(name, set()))

    async def hset(self, name: str, key: str, value: str) -> None:
        self.hashes.setdefault(name, {})[key] = value

    async def hget(self, name: str, key: str) -> str | None:
        return self.hashes.get(name, {}).get(key)

    async def hdel(self, name: str, key: str) -> int:
        bucket = self.hashes.get(name, {})
        if key in bucket:
            del bucket[key]
            return 1
        return 0

    async def hgetall(self, name: str) -> dict[str, str]:
        return dict(self.hashes.get(name, {}))

    async def hincrby(self, name: str, key: str, amount: int = 1) -> int:
        bucket = self.hashes.setdefault(name, {})
        updated = int(bucket.get(key, 0)) + amount
        bucket[key] = str(updated)
        return updated


def test_redis_cost_tracker_pricing_recording_and_summary() -> None:
    redis = _FakeSyncRedis()
    tracker = RedisCostTracker(client=redis)

    assert tracker.summary("t1").requests == 0
    with pytest.raises(ValueError, match="negative"):
        tracker.register_price("gpt-test", -1.0, 2.0)
    with pytest.raises(ValueError, match="negative"):
        tracker.register_price("gpt-test", 1.0, -0.5)

    tracker.register_price("gpt-test", input_per_1m=2.0, output_per_1m=10.0)
    tracker.record(
        "t1",
        TokenUsage(
            prompt_tokens=1_000_000,
            completion_tokens=500_000,
            cached_tokens=200,
            model="gpt-test",
            provider="p",
        ),
    )
    tracker.record(
        "t1",
        TokenUsage(prompt_tokens=100, completion_tokens=50, model="unpriced-model", provider="p"),
    )
    # Second replica shares the same Redis backend.
    replica = RedisCostTracker(client=redis)
    summary = replica.summary("t1")

    assert summary.tenant_id == "t1"
    assert summary.requests == 2
    assert summary.priced_requests == 1
    assert summary.unpriced_requests == 1
    assert summary.prompt_tokens == 1_000_100
    assert summary.completion_tokens == 500_050
    assert summary.cached_tokens == 200
    assert summary.cost_usd == pytest.approx(7.0)
    assert summary.by_model["gpt-test"]["cost_usd"] == pytest.approx(7.0)
    assert summary.by_model["unpriced-model"]["unpriced_requests"] == 1
    assert replica.summary("t2").requests == 0


async def test_redis_prompt_store_seed_versioning_and_activation() -> None:
    redis = _FakeAsyncRedis()
    store = RedisPromptStore(client=redis)
    store.seed("react", "seed content", metadata={"origin": "default"})

    seeded = await store.get_active("react")
    assert seeded is not None
    assert seeded.version == 1
    assert seeded.content == "seed content"
    assert seeded.active is True
    assert seeded.metadata == {"origin": "default"}

    # Re-seeding on a second instance must not clobber existing versions.
    replica = RedisPromptStore(client=redis)
    replica.seed("react", "should not overwrite")
    v2 = await replica.create("react", "draft v2", metadata={"author": "astra"}, activate=False)
    assert v2.version == 2
    assert v2.active is False
    active_after_v2 = await replica.get_active("react")
    assert active_after_v2 is not None and active_after_v2.version == 1

    v3 = await replica.create("react", "active v3", activate=True)
    assert v3.version == 3
    assert v3.active is True
    fetched_v2 = await replica.get("react", 2)
    assert fetched_v2 is not None and fetched_v2.content == "draft v2"
    assert await replica.get("react", 99) is None

    versions = await replica.list_versions("react")
    assert [p.version for p in versions] == [1, 2, 3]
    assert [p.active for p in versions] == [False, False, True]

    await replica.create("system", "sys v1", activate=True)
    active_all = await replica.list_active()
    assert [(p.name, p.version) for p in active_all] == [("react", 3), ("system", 1)]

    assert await replica.activate("react", 99) is None
    rolled = await replica.activate("react", 1)
    assert rolled is not None and rolled.version == 1 and rolled.active is True
    now_active = await store.get_active("react")
    assert now_active is not None and now_active.version == 1


async def test_redis_prompt_cache_hit_miss_stats_and_clear() -> None:
    redis = _FakeAsyncRedis()
    cache = RedisPromptCache(client=redis, ttl_seconds=120)

    assert await cache.get_prefix("missing") is None
    await cache.put_prefix("k1", ["sys", "tools"])
    assert redis.ttls[f"{RedisPromptCache.KEY_PREFIX}k1"] == 120

    assert await cache.get_prefix("k1") == ["sys", "tools"]
    stats = await cache.stats()
    assert stats.hits == 1
    assert stats.misses == 1
    assert stats.entries == 1
    assert stats.evictions == 0

    await cache.clear()
    after_clear = await cache.stats()
    assert after_clear.entries == 0
    assert await cache.get_prefix("k1") is None


async def test_redis_workspace_repository_crud_and_candidates(tmp_path: Path) -> None:
    redis = _FakeAsyncRedis()
    repo = RedisWorkspaceRepository(client=redis)

    assert await repo.get("t1") is None
    ws = CurrentWorkspace(
        tenant_id="t1", path=str(tmp_path), name="demo", updated_at=1.0, metadata={"lang": "py"}
    )
    await repo.set(ws)
    assert ws.updated_at > 1.0

    loaded = await RedisWorkspaceRepository(client=redis).get("t1")
    assert loaded is not None
    assert loaded.tenant_id == "t1"
    assert loaded.path == str(tmp_path)
    assert loaded.name == "demo"
    assert loaded.metadata == {"lang": "py"}

    (tmp_path / "alpha" / ".git").mkdir(parents=True)
    (tmp_path / "beta").mkdir()
    (tmp_path / "beta" / "pyproject.toml").write_text("[project]\nname='beta'\n", encoding="utf-8")
    candidates = await repo.list_candidates("t1", str(tmp_path))
    by_name = {c.name: c for c in candidates}
    assert "alpha" in by_name and by_name["alpha"].is_git_repo is True
    assert "beta" in by_name and by_name["beta"].has_pyproject is True

    await repo.clear("t1")
    assert await repo.get("t1") is None


async def test_redis_project_repository_tenant_isolation_and_files() -> None:
    redis = _FakeAsyncRedis()
    repo = RedisProjectRepository(client=redis)
    t0 = datetime(2026, 1, 1, tzinfo=UTC)

    older = Project(project_id="p1", name="Older", tenant_id="t1", created_at=t0, updated_at=t0)
    newer = Project(
        project_id="p2",
        name="Newer",
        tenant_id="t1",
        created_at=t0,
        updated_at=t0 + timedelta(minutes=5),
    )
    other = Project(project_id="p1", name="OtherTenant", tenant_id="t2", created_at=t0, updated_at=t0)

    await repo.create(older)
    await repo.create(newer)
    await repo.create(other)

    got_t1 = await repo.get("p1", "t1")
    got_t2 = await repo.get("p1", "t2")
    assert got_t1 is not None and got_t1.name == "Older"
    assert got_t2 is not None and got_t2.name == "OtherTenant"
    assert await repo.get("p2", "t2") is None

    listed = await repo.list("t1")
    assert [p.project_id for p in listed] == ["p2", "p1"]

    missing = Project(project_id="missing", name="Ghost", tenant_id="t1")
    assert await repo.update(missing) is None

    older.name = "Updated"
    updated = await repo.update(older)
    assert updated is not None and updated.name == "Updated"

    assert await repo.add_file("missing", "t1", "a.py", "x = 1") is None
    with_file = await repo.add_file("p1", "t1", "a.py", "x = 1")
    assert with_file is not None and with_file.get_file("a.py") == "x = 1"

    assert await repo.remove_file("missing", "t1", "a.py") is None
    without_file = await repo.remove_file("p1", "t1", "a.py")
    assert without_file is not None and without_file.get_file("a.py") is None

    assert await repo.delete("p1", "t1") is True
    assert await repo.delete("p1", "t1") is False
    assert await repo.get("p1", "t2") is not None


async def test_native_repo_search_fallback_parity() -> None:
    docs = (
        RepoDocument(document_id="d1", path="a.py", line=1, text="checkout button layout widget"),
        RepoDocument(document_id="d2", path="b.py", line=10, text="def CheckoutButton(): return widget"),
        RepoDocument(document_id="d3", path="c.py", line=3, text="database migration helper"),
    )
    req = RepoSearchRequest(query="CheckoutButton", documents=docs, limit=5, exact_terms=("widget",))
    ref = await TfidfRepoSearch().search(req)
    native = NativeTfidfRepoSearch(library_path=None)
    got = await native.search(req)
    assert got == ref
    assert got.hits[0].document_id == "d2"

    empty_req = RepoSearchRequest(query="CheckoutButton", documents=(), limit=5)
    assert await native.search(empty_req) == await TfidfRepoSearch().search(empty_req)

    stop_only = RepoSearchRequest(query="the and of", documents=docs, limit=5)
    assert await native.search(stop_only) == await TfidfRepoSearch().search(stop_only)

    desc = native.describe()
    assert desc["implementation"] == "tfidf"
    assert desc["language"] in {"python", "rust"}
    if not native.native_loaded:
        assert desc["fallback_from"] == "native"


def test_container_wires_multi_replica_redis_and_native_repo_search(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NEXUS_INFRA_BACKEND", "external")
    monkeypatch.setenv("NEXUS_REPO_SEARCH_BACKEND", "native")
    monkeypatch.setenv("NEXUS_API_KEYS", '{"test-key":"tenant-a"}')
    container = Container(Config())

    assert isinstance(container.cost_tracker, RedisCostTracker)
    assert isinstance(container.prompt_store, RedisPromptStore)
    assert isinstance(container.prompt_cache, RedisPromptCache)
    assert isinstance(container.workspace_repo, RedisWorkspaceRepository)
    assert isinstance(container.project_repository, RedisProjectRepository)
    assert isinstance(container.clarification_store, RedisClarificationStore)
    assert isinstance(container.cycle_store, RedisCycleStore)
    assert isinstance(container.activity_feed, RedisActivityFeed)
    assert container.repo_search.describe()["implementation"] == "tfidf"
