"""Durable history for autonomous runs (dream cycles and tool self-heal passes).

One atomic JSON document holds the most recent run reports for each subsystem
so the workspace dashboard can show history after a restart. The store is
defensive: a missing or corrupt file starts empty, and persistence failures are
logged instead of failing the dream/self-heal request.
"""

from __future__ import annotations

import json
import logging
import os
import threading
from copy import deepcopy
from pathlib import Path
from typing import Any

logger = logging.getLogger("nexus.autonomy_runs")

MAX_RUNS_PER_KIND = 200


def _json_safe(value: Any) -> Any:
    try:
        json.dumps(value)
        return deepcopy(value)
    except (TypeError, ValueError):
        return json.loads(json.dumps(value, default=str))


class AutonomyRunStore:
    """Thread-safe, optionally file-backed history of dream and self-heal runs."""

    def __init__(self, path: str | Path | None = None) -> None:
        self._path = Path(path) if path else None
        self._lock = threading.Lock()
        self._dreams: list[dict[str, Any]] = []
        self._self_heal: list[dict[str, Any]] = []
        self._loaded = False

    def _ensure_loaded(self) -> None:
        if self._loaded:
            return
        self._loaded = True
        if self._path is None or not self._path.exists():
            return
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
        except Exception as exc:
            logger.warning("autonomy run history unreadable (%s); starting empty", exc)
            return
        if not isinstance(data, dict):
            return
        dreams = data.get("dreams")
        if isinstance(dreams, list):
            self._dreams = [row for row in dreams if isinstance(row, dict)][-MAX_RUNS_PER_KIND:]
        self_heal = data.get("self_heal")
        if isinstance(self_heal, list):
            self._self_heal = [row for row in self_heal if isinstance(row, dict)][-MAX_RUNS_PER_KIND:]

    def _flush_locked(self) -> None:
        if self._path is None:
            return
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self._path.with_suffix(self._path.suffix + ".tmp")
            tmp.write_text(
                json.dumps(
                    {"dreams": self._dreams, "self_heal": self._self_heal},
                    indent=2,
                    ensure_ascii=False,
                    default=str,
                ),
                encoding="utf-8",
            )
            os.replace(tmp, self._path)
        except Exception as exc:
            logger.warning("failed to persist autonomy run history: %s", exc)

    def _prune_locked(self) -> None:
        if len(self._dreams) > MAX_RUNS_PER_KIND:
            self._dreams = self._dreams[-MAX_RUNS_PER_KIND:]
        if len(self._self_heal) > MAX_RUNS_PER_KIND:
            self._self_heal = self._self_heal[-MAX_RUNS_PER_KIND:]

    @staticmethod
    def _dream_key(entry: dict[str, Any]) -> tuple[str, str]:
        return (str(entry.get("session_id") or ""), str(entry.get("started_at") or ""))

    @staticmethod
    def _heal_key(entry: dict[str, Any]) -> str:
        run_id = str(entry.get("run_id") or "")
        if run_id:
            return run_id
        return f"{entry.get('started_at') or ''}:{entry.get('completed_at') or ''}"

    def record_dream(self, entry: dict[str, Any]) -> dict[str, Any]:
        record = _json_safe(dict(entry or {}))
        with self._lock:
            self._ensure_loaded()
            key = self._dream_key(record)
            for index, existing in enumerate(self._dreams):
                if self._dream_key(existing) == key:
                    merged = {**existing, **record}
                    self._dreams[index] = merged
                    self._prune_locked()
                    self._flush_locked()
                    return deepcopy(merged)
            self._dreams.append(record)
            self._prune_locked()
            self._flush_locked()
            return deepcopy(record)

    def record_self_heal(self, entry: dict[str, Any]) -> dict[str, Any]:
        record = _json_safe(dict(entry or {}))
        with self._lock:
            self._ensure_loaded()
            key = self._heal_key(record)
            for index, existing in enumerate(self._self_heal):
                if self._heal_key(existing) == key:
                    merged = {**existing, **record}
                    self._self_heal[index] = merged
                    self._prune_locked()
                    self._flush_locked()
                    return deepcopy(merged)
            self._self_heal.append(record)
            self._prune_locked()
            self._flush_locked()
            return deepcopy(record)

    def list_dreams(self, limit: int = 20) -> list[dict[str, Any]]:
        with self._lock:
            self._ensure_loaded()
            items = self._dreams[-max(1, limit) :]
            return [deepcopy(item) for item in reversed(items)]

    def list_self_heal(self, limit: int = 20) -> list[dict[str, Any]]:
        with self._lock:
            self._ensure_loaded()
            items = self._self_heal[-max(1, limit) :]
            return [deepcopy(item) for item in reversed(items)]

    def latest_dream(self) -> dict[str, Any] | None:
        items = self.list_dreams(limit=1)
        return items[0] if items else None

    def latest_self_heal(self) -> dict[str, Any] | None:
        items = self.list_self_heal(limit=1)
        return items[0] if items else None

    def counts(self) -> dict[str, int]:
        with self._lock:
            self._ensure_loaded()
            return {"dreams": len(self._dreams), "self_heal": len(self._self_heal)}
