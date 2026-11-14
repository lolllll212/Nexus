"""Version Vectors and Lamport Timestamps for CRDT causality tracking."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True, order=True)
class LamportTimestamp:
    """Lamport logical timestamp for total ordering of events."""

    counter: int
    node_id: str

    def __str__(self) -> str:
        return f"{self.counter}:{self.node_id}"

    def __repr__(self) -> str:
        return f"LamportTimestamp({self.counter}, {self.node_id!r})"

    def to_json(self) -> dict[str, Any]:
        return {"counter": self.counter, "node_id": self.node_id}

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> LamportTimestamp:
        return cls(counter=data["counter"], node_id=data["node_id"])


@dataclass
class VersionVector:
    """Version vector for tracking causality across distributed nodes."""

    clocks: dict[str, int] = field(default_factory=dict)

    def increment(self, node_id: str) -> VersionVector:
        """Increment the clock for a specific node."""
        new_clocks = self.clocks.copy()
        new_clocks[node_id] = new_clocks.get(node_id, 0) + 1
        return VersionVector(clocks=new_clocks)

    def merge(self, other: VersionVector) -> VersionVector:
        """Merge two version vectors by taking the maximum of each clock."""
        all_nodes = set(self.clocks.keys()) | set(other.clocks.keys())
        merged = {node: max(self.clocks.get(node, 0), other.clocks.get(node, 0))
                  for node in all_nodes}
        return VersionVector(clocks=merged)

    def happens_before(self, other: VersionVector) -> bool:
        """Check if self happens before other (self < other)."""
        if self == other:
            return False
        return all(self.clocks.get(node, 0) <= other.clocks.get(node, 0)
                   for node in set(self.clocks.keys()) | set(other.clocks.keys()))

    def concurrent_with(self, other: VersionVector) -> bool:
        """Check if two version vectors are concurrent (neither happens before the other)."""
        return not self.happens_before(other) and not other.happens_before(self) and self != other

    def dominates(self, other: VersionVector) -> bool:
        """Check if self dominates other (self >= other for all nodes)."""
        return all(self.clocks.get(node, 0) >= other.clocks.get(node, 0)
                   for node in set(self.clocks.keys()) | set(other.clocks.keys()))

    def get_lamport_timestamp(self, node_id: str) -> LamportTimestamp:
        """Get Lamport timestamp for a specific node."""
        return LamportTimestamp(counter=self.clocks.get(node_id, 0), node_id=node_id)

    def to_json(self) -> dict[str, Any]:
        return {"clocks": self.clocks}

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> VersionVector:
        return cls(clocks=data["clocks"])

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, VersionVector):
            return NotImplemented
        return self.clocks == other.clocks

    def __hash__(self) -> int:
        return hash(tuple(sorted(self.clocks.items())))

    def __str__(self) -> str:
        return json.dumps(self.clocks, sort_keys=True)

    def __repr__(self) -> str:
        return f"VersionVector({self.clocks!r})"


def merge_version_vectors(vectors: list[VersionVector]) -> VersionVector:
    """Merge multiple version vectors."""
    if not vectors:
        return VersionVector()
    result = vectors[0]
    for v in vectors[1:]:
        result = result.merge(v)
    return result


def causal_stability_barrier(vectors: list[VersionVector]) -> VersionVector:
    """Compute the causal stability barrier (minimum across all vectors)."""
    if not vectors:
        return VersionVector()
    all_nodes = set()
    for v in vectors:
        all_nodes.update(v.clocks.keys())
    barrier_clocks = {}
    for node in all_nodes:
        barrier_clocks[node] = min(v.clocks.get(node, 0) for v in vectors)
    return VersionVector(clocks=barrier_clocks)