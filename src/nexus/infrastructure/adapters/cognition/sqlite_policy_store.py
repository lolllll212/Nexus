"""Durable action-policy store: a bounded hot Q-table over a SQLite WAL log.

The basal-ganglia learning loop reads and writes Q-values on the hot path and
keeps an append-only outcome trace for improvement metrics. The in-memory
adapter loses both on restart and grows the outcome deque without bound.

This adapter splits the two concerns the way the router upgrade calls for:

* **Hot** - an ``OrderedDict`` LRU of at most ``max_hot_states`` state rows.
  Reads hit it without touching disk; writes update it first.
* **Cold** - one SQLite database in WAL mode. Q-values are upserted
  write-through (so an evicted hot row is already durable) and outcomes are
  appended once, never rewritten. The outcome trace is bounded twice, to
  ``max_outcome_rows`` in the in-process deque and to the same ceiling on disk,
  so neither restart memory nor the database grows without limit.

SQLite calls run in a worker thread (``asyncio.to_thread``) so a commit never
stalls the event loop, and one lock serialises access because the single
connection is shared across those threads.
"""

from __future__ import annotations

import asyncio
import json
import sqlite3
import threading
from collections import OrderedDict, deque
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from nexus.domain.ports.cognition import ActionPolicyStore

_SCHEMA = """
CREATE TABLE IF NOT EXISTS q_values (
    state_key  TEXT NOT NULL,
    action_id  TEXT NOT NULL,
    value      REAL NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (state_key, action_id)
);
CREATE TABLE IF NOT EXISTS outcomes (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    state_key    TEXT NOT NULL,
    action_id    TEXT NOT NULL,
    reward       REAL NOT NULL,
    succeeded    INTEGER NOT NULL,
    occurred_at  TEXT NOT NULL,
    context_json TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_outcomes_occurred_at ON outcomes (occurred_at);
"""


def _as_utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value


class _ColdLog:
    """Thread-safe SQLite handle shared by the worker-thread calls."""

    def __init__(self, path: str | Path) -> None:
        target = str(path)
        if target != ":memory:":
            Path(target).expanduser().parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(target, check_same_thread=False, isolation_level=None)
        self._lock = threading.Lock()
        with self._lock:
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.execute("PRAGMA synchronous=NORMAL")
            self._conn.executescript(_SCHEMA)

    # ---- Q-values ------------------------------------------------------ #

    def upsert_value(self, state_key: str, action_id: str, value: float, updated_at: str) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO q_values (state_key, action_id, value, updated_at) "
                "VALUES (?, ?, ?, ?) "
                "ON CONFLICT(state_key, action_id) DO UPDATE SET "
                "value = excluded.value, updated_at = excluded.updated_at",
                (state_key, action_id, float(value), updated_at),
            )

    def get_value(self, state_key: str, action_id: str) -> float:
        with self._lock:
            row = self._conn.execute(
                "SELECT value FROM q_values WHERE state_key = ? AND action_id = ?",
                (state_key, action_id),
            ).fetchone()
        return 0.0 if row is None else float(row[0])

    def get_state(self, state_key: str) -> dict[str, float]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT action_id, value FROM q_values WHERE state_key = ?",
                (state_key,),
            ).fetchall()
        return {str(action_id): float(value) for action_id, value in rows}

    def delete_state(self, state_key: str) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM q_values WHERE state_key = ?", (state_key,))

    # ---- outcomes ------------------------------------------------------ #

    def append_outcome(
        self,
        *,
        state_key: str,
        action_id: str,
        reward: float,
        succeeded: bool,
        occurred_at: str,
        context: dict[str, Any],
    ) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO outcomes "
                "(state_key, action_id, reward, succeeded, occurred_at, context_json) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (
                    state_key,
                    action_id,
                    float(reward),
                    1 if succeeded else 0,
                    occurred_at,
                    json.dumps(context, default=str, separators=(",", ":")),
                ),
            )

    def prune_outcomes(self, keep: int) -> None:
        if keep <= 0:
            return
        with self._lock:
            self._conn.execute(
                "DELETE FROM outcomes WHERE id NOT IN " "(SELECT id FROM outcomes ORDER BY id DESC LIMIT ?)",
                (keep,),
            )

    def count_outcomes(self) -> int:
        with self._lock:
            return int(self._conn.execute("SELECT COUNT(*) FROM outcomes").fetchone()[0])

    def load_outcomes(self, limit: int) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT state_key, action_id, reward, succeeded, occurred_at, context_json "
                "FROM outcomes ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        outcomes = []
        for state_key, action_id, reward, succeeded, occurred_at, context_json in reversed(rows):
            try:
                context = json.loads(context_json)
            except ValueError:
                context = {}
            outcomes.append(
                {
                    "state_key": state_key,
                    "action_id": action_id,
                    "reward": float(reward),
                    "succeeded": bool(succeeded),
                    "occurred_at": datetime.fromisoformat(occurred_at),
                    "context": context if isinstance(context, dict) else {},
                }
            )
        return outcomes

    def close(self) -> None:
        with self._lock:
            self._conn.close()


class SqliteActionPolicyStore(ActionPolicyStore):
    """Bounded hot Q-table with a durable SQLite WAL cold log."""

    def __init__(
        self,
        db_path: str | Path = ".nexus/routing.db",
        *,
        max_hot_states: int = 4096,
        max_outcome_rows: int = 200_000,
    ) -> None:
        if max_hot_states <= 0:
            raise ValueError("max_hot_states must be positive")
        if max_outcome_rows <= 0:
            raise ValueError("max_outcome_rows must be positive")
        self._cold = _ColdLog(db_path)
        self._max_hot_states = int(max_hot_states)
        self._max_outcome_rows = int(max_outcome_rows)
        # Pruning every few appends keeps the cold log bounded without paying a
        # DELETE per row; tiny limits (tests) prune on every append.
        self._prune_every = max(1, min(256, self._max_outcome_rows // 4))
        self._appends = 0
        self._hot: OrderedDict[str, dict[str, float]] = OrderedDict()
        self._outcomes: deque[dict[str, Any]] = deque(maxlen=self._max_outcome_rows)
        # Insertion order is the tiebreaker for "newest first": the Windows
        # system clock is coarse enough that consecutive appends can share a
        # timestamp, and a stable reverse sort would then return the oldest of
        # the tied rows first.
        self._next_seq = 0
        self._seed_lock = asyncio.Lock()
        self._seeded = False

    # ---- introspection ------------------------------------------------- #

    @property
    def hot_state_count(self) -> int:
        return len(self._hot)

    @property
    def outcome_rows(self) -> int:
        return self._cold.count_outcomes()

    # ---- hot table ----------------------------------------------------- #

    def _touch(self, state_key: str, values: dict[str, float]) -> None:
        row = self._hot.get(state_key)
        if row is None:
            row = {}
            self._hot[state_key] = row
        row.update(values)
        self._hot.move_to_end(state_key)
        while len(self._hot) > self._max_hot_states:
            self._hot.popitem(last=False)

    def _warm(self, state_key: str, values: dict[str, float]) -> None:
        if values:
            self._touch(state_key, values)

    # ---- ActionPolicyStore --------------------------------------------- #

    async def get_value(self, state_key: str, action_id: str) -> float:
        row = self._hot.get(state_key)
        if row is not None and action_id in row:
            self._hot.move_to_end(state_key)
            return row[action_id]
        value = await asyncio.to_thread(self._cold.get_value, state_key, action_id)
        self._warm(state_key, {action_id: value})
        return value

    async def set_value(self, state_key: str, action_id: str, value: float) -> None:
        self._touch(state_key, {action_id: float(value)})
        await asyncio.to_thread(
            self._cold.upsert_value,
            state_key,
            action_id,
            float(value),
            datetime.now(UTC).isoformat(),
        )

    async def get_state(self, state_key: str) -> dict[str, float]:
        merged = await asyncio.to_thread(self._cold.get_state, state_key)
        merged.update(self._hot.get(state_key, {}))
        self._warm(state_key, merged)
        return merged

    async def reset(self, state_key: str) -> None:
        self._hot.pop(state_key, None)
        await asyncio.to_thread(self._cold.delete_state, state_key)

    # ---- outcome tracing ----------------------------------------------- #

    async def _ensure_seeded(self) -> None:
        if self._seeded:
            return
        async with self._seed_lock:
            if self._seeded:
                return
            rows = await asyncio.to_thread(self._cold.load_outcomes, self._max_outcome_rows)
            for seq, row in enumerate(rows):
                row["seq"] = seq
                self._outcomes.append(row)
            self._next_seq = len(self._outcomes)
            self._seeded = True

    async def record_outcome(
        self,
        state_key: str,
        action_id: str,
        reward: float,
        *,
        succeeded: bool,
        occurred_at: datetime | None = None,
        context: dict[str, Any] | None = None,
    ) -> None:
        # Seed the durable history first so live rows are appended after it and
        # the deque cannot interleave old and new out of order.
        await self._ensure_seeded()
        moment = _as_utc(occurred_at or datetime.now(UTC))
        value = float(reward)
        ok = bool(succeeded)
        payload = dict(context or {})
        await asyncio.to_thread(
            self._cold.append_outcome,
            state_key=state_key,
            action_id=action_id,
            reward=value,
            succeeded=ok,
            occurred_at=moment.isoformat(),
            context=payload,
        )
        self._outcomes.append(
            {
                "state_key": state_key,
                "action_id": action_id,
                "reward": value,
                "succeeded": ok,
                "occurred_at": moment,
                "context": payload,
                "seq": self._next_seq,
            }
        )
        self._next_seq += 1
        self._appends += 1
        if self._appends % self._prune_every == 0:
            await asyncio.to_thread(self._cold.prune_outcomes, self._max_outcome_rows)

    def _window(
        self,
        *,
        window_hours: int,
        from_timestamp: datetime | None,
        to_timestamp: datetime | None,
    ) -> list[dict[str, Any]]:
        now = datetime.now(UTC)
        start = _as_utc(from_timestamp) if from_timestamp else now - timedelta(hours=window_hours)
        end = _as_utc(to_timestamp) if to_timestamp else now
        return [row for row in self._outcomes if start <= row["occurred_at"] <= end]

    async def improvement_metrics(
        self,
        *,
        window_hours: int = 48,
        from_timestamp: datetime | None = None,
        to_timestamp: datetime | None = None,
    ) -> dict[str, Any]:
        await self._ensure_seeded()
        outcomes = self._window(
            window_hours=window_hours,
            from_timestamp=from_timestamp,
            to_timestamp=to_timestamp,
        )
        total = len(outcomes)
        if total == 0:
            return {
                "window_hours": window_hours,
                "total_outcomes": 0,
                "success_rate": 0.0,
                "avg_reward": 0.0,
                "improvement_score": 0.0,
                "stage": "cold_start",
                "from_timestamp": None,
                "to_timestamp": None,
            }

        succeeded = sum(1 for row in outcomes if row["succeeded"])
        success_rate = succeeded / total
        avg_reward = sum(row["reward"] for row in outcomes) / total

        now = datetime.now(UTC) if to_timestamp is None else _as_utc(to_timestamp)
        start = _as_utc(from_timestamp) if from_timestamp else now - timedelta(hours=window_hours)
        span_hours = max((now - start).total_seconds() / 3600.0, 1e-6)
        weights = []
        for row in outcomes:
            age_hours = max((now - row["occurred_at"]).total_seconds() / 3600.0, 0.0)
            weights.append(max(0.0, 1.0 - age_hours / span_hours))
        weight_sum = sum(weights) or 1.0
        weighted_success = (
            sum((1.0 if row["succeeded"] else 0.0) * weight for row, weight in zip(outcomes, weights))
            / weight_sum
        )
        weighted_reward = sum(row["reward"] * weight for row, weight in zip(outcomes, weights)) / weight_sum

        if weighted_success < 0.33:
            stage = "cold_start"
        elif weighted_success < 0.66:
            stage = "learning"
        elif weighted_success < 0.85:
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
            "improvement_score": round((weighted_success * 0.6 + min(weighted_reward, 1.0) * 0.4) * 100, 2),
            "stage": stage,
            "from_timestamp": from_timestamp.isoformat() if from_timestamp else None,
            "to_timestamp": to_timestamp.isoformat() if to_timestamp else None,
        }

    async def recent_outcomes(
        self,
        *,
        window_hours: int = 48,
        limit: int = 200,
    ) -> list[dict[str, Any]]:
        await self._ensure_seeded()
        outcomes = self._window(
            window_hours=window_hours,
            from_timestamp=None,
            to_timestamp=None,
        )
        outcomes.sort(key=lambda row: (row["occurred_at"], row["seq"]), reverse=True)
        return [
            {
                "state_key": row["state_key"],
                "action_id": row["action_id"],
                "reward": row["reward"],
                "succeeded": row["succeeded"],
                "occurred_at": row["occurred_at"].isoformat(),
                "context": row["context"],
            }
            for row in outcomes[:limit]
        ]

    async def close(self) -> None:
        """Async to match the container's shutdown contract for adapters."""
        await asyncio.to_thread(self._cold.close)
