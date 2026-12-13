"""Durable routing policy tests - hot LRU over a SQLite WAL cold log.

Covers:
  - Q-values survive a close/reopen (the whole point of the adapter).
  - reset clears both the hot row and the durable row.
  - The hot table is bounded and evicts least-recently-used states; a cold
    fallback rehydrates an evicted row.
  - Outcomes append once, survive a restart, seed the metrics view, and are
    pruned to the configured row ceiling.
  - The database really is in WAL mode.
"""

import sqlite3
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from nexus.infrastructure.adapters.cognition.sqlite_policy_store import SqliteActionPolicyStore


@pytest.fixture
def db_path(tmp_path: Path) -> Path:
    return tmp_path / "routing.db"


async def test_q_values_survive_restart(db_path):
    first = SqliteActionPolicyStore(db_path)
    await first.set_value("state-a", "advance", 0.75)
    await first.set_value("state-a", "retreat", -0.25)
    await first.close()

    second = SqliteActionPolicyStore(db_path)
    assert await second.get_value("state-a", "advance") == pytest.approx(0.75)
    assert await second.get_state("state-a") == {
        "advance": pytest.approx(0.75),
        "retreat": pytest.approx(-0.25),
    }
    assert await second.get_value("state-a", "missing") == 0.0
    await second.close()


async def test_reset_removes_hot_and_cold_rows(db_path):
    store = SqliteActionPolicyStore(db_path)
    await store.set_value("state-a", "advance", 1.0)
    await store.reset("state-a")
    assert await store.get_state("state-a") == {}
    await store.close()

    reopened = SqliteActionPolicyStore(db_path)
    assert await reopened.get_state("state-a") == {}
    await reopened.close()


async def test_hot_table_is_bounded_and_evicts_least_recent(db_path):
    store = SqliteActionPolicyStore(db_path, max_hot_states=2)
    await store.set_value("s1", "a", 1.0)
    await store.set_value("s2", "a", 2.0)
    assert store.hot_state_count == 2

    # Touch s1 so s2 becomes the least recently used entry.
    assert await store.get_value("s1", "a") == pytest.approx(1.0)
    await store.set_value("s3", "a", 3.0)

    assert store.hot_state_count == 2
    assert "s2" not in store._hot
    # The evicted row is durable and rehydrates from the cold log.
    assert await store.get_value("s2", "a") == pytest.approx(2.0)
    await store.close()


async def test_outcomes_are_append_only_and_survive_restart(db_path):
    first = SqliteActionPolicyStore(db_path)
    now = datetime.now(UTC)
    for index in range(4):
        await first.record_outcome(
            "state-a",
            "advance",
            1.0 if index % 2 == 0 else 0.0,
            succeeded=index % 2 == 0,
            occurred_at=now - timedelta(minutes=index),
            context={"index": index},
        )
    await first.close()

    second = SqliteActionPolicyStore(db_path)
    assert second.outcome_rows == 4

    recent = await second.recent_outcomes(window_hours=48, limit=3)
    assert [row["context"]["index"] for row in recent] == [0, 1, 2]

    metrics = await second.improvement_metrics(window_hours=48)
    assert metrics["total_outcomes"] == 4
    assert metrics["success_rate"] == pytest.approx(0.5)
    await second.close()


async def test_metrics_seed_is_loaded_once(db_path):
    first = SqliteActionPolicyStore(db_path)
    await first.record_outcome("s", "a", 1.0, succeeded=True)
    await first.close()

    second = SqliteActionPolicyStore(db_path)
    assert (await second.improvement_metrics())["total_outcomes"] == 1
    # A second read must not duplicate the seeded row.
    assert (await second.improvement_metrics())["total_outcomes"] == 1
    await second.close()


async def test_outcome_log_is_pruned_to_the_ceiling(db_path):
    store = SqliteActionPolicyStore(db_path, max_outcome_rows=5)
    for index in range(12):
        await store.record_outcome("s", "a", 0.5, succeeded=True, context={"index": index})
    assert store.outcome_rows == 5
    recent = await store.recent_outcomes(window_hours=48, limit=10)
    assert len(recent) == 5
    assert recent[0]["context"]["index"] == 11
    await store.close()


async def test_in_memory_database_works_across_worker_threads():
    store = SqliteActionPolicyStore(":memory:")
    await store.set_value("s", "a", 0.5)
    await store.record_outcome("s", "a", 0.5, succeeded=True)
    assert await store.get_value("s", "a") == pytest.approx(0.5)
    assert store.outcome_rows == 1
    await store.close()


async def test_database_uses_wal_mode(db_path):
    store = SqliteActionPolicyStore(db_path)
    await store.set_value("s", "a", 1.0)
    await store.close()

    connection = sqlite3.connect(db_path)
    try:
        mode = connection.execute("PRAGMA journal_mode").fetchone()[0]
    finally:
        connection.close()
    assert str(mode).lower() == "wal"


def test_rejects_non_positive_bounds(db_path):
    with pytest.raises(ValueError):
        SqliteActionPolicyStore(db_path, max_hot_states=0)
    with pytest.raises(ValueError):
        SqliteActionPolicyStore(db_path, max_outcome_rows=0)
