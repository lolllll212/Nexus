"""Directed evolutionary skill lineage ledger with invocation scoring & auto-deprecation."""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from typing import Any


@dataclass
class SkillMutationRecord:
    tool_id: str
    version: str
    parent_id: str | None = None
    manifest_hash: str = ""
    created_at: float = field(default_factory=time.time)
    invocations: int = 0
    failures: int = 0
    total_latency_ms: float = 0.0
    feedback_sum: float = 0.0
    feedback_count: int = 0
    deprecated: bool = False
    deprecation_reason: str = ""

    @property
    def error_rate(self) -> float:
        return (self.failures / self.invocations) if self.invocations > 0 else 0.0

    @property
    def avg_latency_ms(self) -> float:
        return (self.total_latency_ms / self.invocations) if self.invocations > 0 else 0.0

    @property
    def avg_feedback(self) -> float | None:
        return (self.feedback_sum / self.feedback_count) if self.feedback_count > 0 else None

    def as_dict(self) -> dict[str, Any]:
        return {
            "tool_id": self.tool_id,
            "version": self.version,
            "parent_id": self.parent_id,
            "manifest_hash": self.manifest_hash,
            "invocations": self.invocations,
            "failures": self.failures,
            "error_rate": round(self.error_rate, 3),
            "avg_latency_ms": round(self.avg_latency_ms, 2),
            "avg_feedback": round(self.avg_feedback, 3) if self.avg_feedback is not None else None,
            "deprecated": self.deprecated,
            "deprecation_reason": self.deprecation_reason,
        }


class SkillLineageLedger:
    """Tracks tool mutations as a directed tree and flags underperforming nodes."""

    def __init__(
        self,
        *,
        min_invocations_for_deprecation: int = 5,
        max_error_rate: float = 0.5,
        min_feedback_score: float = 0.35,
    ) -> None:
        self._min_invocations = max(1, min_invocations_for_deprecation)
        self._max_error_rate = max_error_rate
        self._min_feedback = min_feedback_score
        self._lock = threading.Lock()
        self._records: dict[str, SkillMutationRecord] = {}

    def register(
        self,
        tool_id: str,
        *,
        version: str = "1.0.0",
        parent_id: str | None = None,
        manifest_hash: str = "",
    ) -> SkillMutationRecord:
        with self._lock:
            rec = SkillMutationRecord(
                tool_id=tool_id,
                version=version,
                parent_id=parent_id,
                manifest_hash=manifest_hash,
            )
            self._records[tool_id] = rec
            return rec

    def record_invocation(
        self,
        tool_id: str,
        *,
        ok: bool,
        latency_ms: float,
        feedback_score: float | None = None,
    ) -> SkillMutationRecord | None:
        with self._lock:
            rec = self._records.get(tool_id)
            if rec is None:
                return None
            rec.invocations += 1
            if not ok:
                rec.failures += 1
            rec.total_latency_ms += max(0.0, float(latency_ms))
            if feedback_score is not None:
                rec.feedback_sum += max(0.0, min(1.0, float(feedback_score)))
                rec.feedback_count += 1
            self._evaluate_deprecation(rec)
            return rec

    def _evaluate_deprecation(self, rec: SkillMutationRecord) -> None:
        if rec.invocations < self._min_invocations or rec.deprecated:
            return
        if rec.error_rate >= self._max_error_rate:
            rec.deprecated = True
            rec.deprecation_reason = f"error_rate={rec.error_rate:.2f} >= {self._max_error_rate:.2f}"
        elif rec.avg_feedback is not None and rec.avg_feedback < self._min_feedback:
            rec.deprecated = True
            rec.deprecation_reason = f"avg_feedback={rec.avg_feedback:.2f} < {self._min_feedback:.2f}"

    def lineage_of(self, tool_id: str) -> list[dict[str, Any]]:
        with self._lock:
            chain: list[dict[str, Any]] = []
            seen: set[str] = set()
            cur: str | None = tool_id
            while cur and cur not in seen:
                seen.add(cur)
                rec = self._records.get(cur)
                if rec is None:
                    break
                chain.append(rec.as_dict())
                cur = rec.parent_id
            return chain

    def deprecation_candidates(self) -> list[dict[str, Any]]:
        with self._lock:
            return [r.as_dict() for r in self._records.values() if r.deprecated]
