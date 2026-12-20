"""Version vectors (Lamport timestamps) for tracking causality across replicas."""

from __future__ import annotations

from typing import Dict, FrozenSet, List, Optional, Tuple


class VersionVector(dict):
    """A version vector mapping replica identifiers to logical timestamps.

    Supports concurrent detection, merge (max), and causal compatibility checks.
    """

    def __init__(self, initial: Optional[Dict[int, int]] = None) -> None:
        super().__init__()
        if initial:
            for k, v in initial.items():
                self[k] = v

    def bump(self, replica_id: int) -> None:
        """Increment this replica's own timestamp."""
        self[replica_id] = self.get(replica_id, 0) + 1

    def merge(self, other: "VersionVector") -> "VersionVector":
        """Return a new VersionVector that is the pointwise max of self and other."""
        result = VersionVector()
        all_keys = set(self.keys()) | set(other.keys())
        for k in all_keys:
            result[k] = max(self.get(k, 0), other.get(k, 0))
        return result

    def is_concurrent(self, other: "VersionVector") -> bool:
        """Return True if these vectors are concurrent (neither <= the other)."""
        # self <= other iff for all k: self[k] <= other[k]
        for k in set(self.keys()) | set(other.keys()):
            s = self.get(k, 0)
            o = other.get(k, 0)
            if s > o:
                # self has a timestamp greater than other on some component
                # check if other could have been incremented after seeing self
                # This is concurrent if also other > self is false
                pass
        # Formal check: concurrent if not (self <= other) and not (other <= self)
        le_other = all(self.get(k, 0) <= other.get(k, 0) for k in set(self.keys()) | set(other.keys()))
        le_self = all(other.get(k, 0) <= self.get(k, 0) for k in set(self.keys()) | set(other.keys()))
        return not le_other and not le_self

    def <=(self, other: "VersionVector") -> bool:
        """Return True if self <= other (pointwise <=)."""
        all_keys = set(self.keys()) | set(other.keys())
        return all(self.get(k, 0) <= other.get(k, 0) for k in all_keys)

    def __lt__(self, other: object) -> bool:
        if not isinstance(other, VersionVector):
            return NotImplemented
        return self <= other and any(self.get(k, 0) < other.get(k, 0) for k in set(self.keys()) | set(other.keys()))

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, VersionVector):
            return NotImplemented
        return dict(self) == dict(other)

    def __repr__(self) -> str:
        return f"VersionVector({dict(self)})"

    def __hash__(self) -> int:
        return hash(tuple(sorted(self.items())))


def make_vv(replica_ids: List[int]) -> VersionVector:
    """Create a fresh VersionVector with given replica IDs at 0."""
    return VersionVector({r: 0 for r in replica_ids})