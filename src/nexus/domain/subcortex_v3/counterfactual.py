"""Counterfactual trajectory replay & procedural habit distillation (pure domain)."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class ExecutionTrace:
    trace_id: str
    intent_signature: str
    tools_used: tuple[str, ...]
    repair_count: int
    tokens_used: int
    succeeded: bool
    latency_ms: float
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ProceduralHabit:
    habit_id: str
    intent_signature: str
    tool_chain: tuple[str, ...]
    estimated_token_savings: int
    confidence: float
    source_trace_id: str

    def as_dict(self) -> dict[str, Any]:
        return {
            "habit_id": self.habit_id,
            "intent_signature": self.intent_signature,
            "tool_chain": list(self.tool_chain),
            "estimated_token_savings": self.estimated_token_savings,
            "confidence": round(self.confidence, 3),
            "source_trace_id": self.source_trace_id,
        }


class CounterfactualReplayEngine:
    """Identifies high-repair traces and distills cleaner parallel tool chains into habits."""

    def __init__(self) -> None:
        self._habits: dict[str, ProceduralHabit] = {}

    def select_replay_candidates(self, traces: list[ExecutionTrace]) -> list[ExecutionTrace]:
        """Return failed or multi-repair traces worth simulating counterfactually."""
        return [t for t in traces if (not t.succeeded) or t.repair_count > 0]

    def distill_from_traces(self, traces: list[ExecutionTrace]) -> list[ProceduralHabit]:
        """Group traces by intent signature and promote winning low-repair chains over costly ones."""
        grouped: dict[str, list[ExecutionTrace]] = {}
        for trace in traces:
            grouped.setdefault(trace.intent_signature, []).append(trace)

        promoted: list[ProceduralHabit] = []
        for sig, group in grouped.items():
            winners = [t for t in group if t.succeeded and t.repair_count == 0]
            troubled = [t for t in group if (not t.succeeded) or t.repair_count > 0]
            if not winners:
                continue
            best = min(winners, key=lambda t: (t.tokens_used, t.latency_ms))
            baseline_tokens = (
                max(t.tokens_used for t in troubled) if troubled else max(t.tokens_used for t in group)
            )
            savings = max(0, baseline_tokens - best.tokens_used)
            confidence = min(0.98, 0.6 + 0.1 * len(winners))
            hid = f"hab_{hashlib.sha256(f'{sig}:{best.tools_used}'.encode()).hexdigest()[:12]}"
            habit = ProceduralHabit(
                habit_id=hid,
                intent_signature=sig,
                tool_chain=best.tools_used,
                estimated_token_savings=savings,
                confidence=confidence,
                source_trace_id=best.trace_id,
            )
            self._habits[sig] = habit
            promoted.append(habit)
        return promoted

    def lookup_habit(self, intent_signature: str) -> ProceduralHabit | None:
        return self._habits.get(intent_signature)

    def all_habits(self) -> list[ProceduralHabit]:
        return list(self._habits.values())
