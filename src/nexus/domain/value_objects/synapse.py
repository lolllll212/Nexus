"""Immutable synapse value object - types of connections between concepts."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class ConnectionType(Enum):
    """Taxonomy of how two concepts are linked in the graph."""

    SEMANTIC = "semantic"  # Share meaning (e.g., "React" - "component")
    TEMPORAL = "temporal"  # Occurred close in time
    CAUSAL = "causal"  # One causes/influences the other
    EMOTIONAL = "emotional"  # Associated through emotional weight
    CONTEXTUAL = "contextual"  # Co-occur in the same context


@dataclass(frozen=True)
class SynapseConfig:
    """Tunable neuroplasticity parameters (dreaming-phase overrides)."""

    initial_weight: float = 1.0
    hebbian_learning_rate: float = 0.1
    decay_rate: float = 0.001
    min_weight: float = 0.01
    max_weight: float = 10.0
    strengthening_threshold: int = 3


# ── Fast-learning adapter deltas ────────────────────────────────────────────
# The subcortical mini-architecture learns quickly by maintaining small,
# per-subject adapter weight deltas. Dreaming cycles merge and prune them so
# the fast weights do not grow without bound. Keeping the merge/prune algebra
# in the domain makes the background cycle independently testable.


@dataclass(frozen=True)
class AdapterDelta:
    """A bounded low-rank weight update produced by fast learning."""

    subject: str
    weights: dict[str, float]
    cycle: int = 0
    rank: int = 8

    def magnitude(self) -> float:
        return sum(abs(w) for w in self.weights.values())

    def top(self, k: int) -> dict[str, float]:
        """Keep the k largest-magnitude weights (rank truncation)."""
        ranked = sorted(self.weights.items(), key=lambda item: (-abs(item[1]), item[0]))
        return dict(ranked[:k])

    def to_dict(self) -> dict[str, object]:
        return {
            "subject": self.subject,
            "weights": dict(self.weights),
            "cycle": self.cycle,
            "rank": self.rank,
            "magnitude": round(self.magnitude(), 6),
        }


def merge_adapter_deltas(
    deltas: list[AdapterDelta], *, max_rank: int = 8, decay: float = 0.9
) -> AdapterDelta:
    """Deterministically merge per-subject deltas with decay and rank truncation.

    Weights from older cycles are exponentially decayed before merging, then the
    result is truncated to ``max_rank`` entries. Same input -> same output,
    regardless of arrival order (ties broken by key).
    """
    if not deltas:
        return AdapterDelta(subject="empty", weights={}, rank=max_rank)
    subject = deltas[0].subject
    latest_cycle = max(d.cycle for d in deltas)
    merged: dict[str, float] = {}
    for delta in deltas:
        age = max(0, latest_cycle - delta.cycle)
        scale = decay**age
        for key, value in delta.weights.items():
            merged[key] = merged.get(key, 0.0) + value * scale
    return AdapterDelta(
        subject=subject,
        weights=AdapterDelta(subject, merged, latest_cycle, max_rank).top(max_rank),
        cycle=latest_cycle,
        rank=max_rank,
    )


def prune_adapter_delta(delta: AdapterDelta, *, threshold: float = 0.05, max_rank: int = 8) -> AdapterDelta:
    """Drop near-zero weights and cap rank (background dreaming pruning)."""
    kept = {k: v for k, v in delta.weights.items() if abs(v) >= threshold}
    return AdapterDelta(
        subject=delta.subject,
        weights=AdapterDelta(delta.subject, kept, delta.cycle, max_rank).top(max_rank),
        cycle=delta.cycle,
        rank=max_rank,
    )
