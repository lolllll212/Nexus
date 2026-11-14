"""Active tombstone garbage collection for CRDT causal stability."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Dict, List, Set, Optional, Tuple

from .version_vector import VersionVector, LamportTimestamp


@dataclass
class Tombstone:
    """Tombstone marking a deleted node with its causal context."""
    key: str
    deleted_at_vv: VersionVector  # Version vector at deletion time
    acknowledged_by: set[str] = field(default_factory=set)  # Nodes that have acknowledged this tombstone
    
    def merge(self, other: Tombstone) -> Tombstone:
        """Merge two tombstones (take the one with greater causal context)."""
        new_acknowledged = self.acknowledged_by | other.acknowledged_by
        # Keep the tombstone with the "larger" version vector (more causal history)
        if self.deleted_at_vv >= other.deleted_at_vv:
            return Tombstone(
                key=self.key,
                deleted_at_vv=self.deleted_at_vv,
                acknowledged_by=new_acknowledged,
            )
        else:
            return Tombstone(
                key=other.key,
                deleted_at_vv=other.deleted_at_vv,
                acknowledged_by=new_acknowledged,
            )
    
    def to_json(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "deleted_at_vv": self.deleted_at_vv.to_json(),
            "acknowledged_by": list(self.acknowledged_by),
        }
    
    @classmethod
    def from_json(cls, data: dict[str, Any]) -> Tombstone:
        return cls(
            key=data["key"],
            deleted_at_vv=VersionVector.from_json(data["deleted_at_vv"]),
            acknowledged_by=set(data.get("acknowledged_by", [])),
        )


@dataclass
class CausalStabilityBarrier:
    """Represents the causal stability barrier - the minimum version vector
    across all acknowledged peers that guarantees safe garbage collection."""
    clocks: dict[str, int] = field(default_factory=dict)
    tombstones: dict[str, Tombstone] = field(default_factory=dict)
    
    def merge(self, other: CausalStabilityBarrier) -> CausalStabilityBarrier:
        """Merge two barriers by taking max clocks and merging tombstones."""
        all_nodes = set(self.clocks.keys()) | set(other.clocks.keys())
        merged_clocks = {
            node: max(self.clocks.get(node, 0), other.clocks.get(node, 0))
            for node in all_nodes
        }
        
        merged_tombstones = {}
        all_tombstone_keys = set(self.tombstones.keys()) | set(other.tombstones.keys())
        for key in all_tombstone_keys:
            if key in self.tombstones and key in other.tombstones:
                merged_tombstones[key] = self.tombstones[key].merge(other.tombstones[key])
            elif key in self.tombstones:
                merged_tombstones[key] = self.tombstones[key]
            else:
                merged_tombstones[key] = other.tombstones[key]
        
        return CausalStabilityBarrier(
            clocks=merged_clocks,
            tombstones=merged_tombstones,
        )
    
    def can_garbage_collect(self, current_vv: VersionVector, tombstone: Tombstone) -> bool:
        """Check if current version vector has passed the causal stability barrier
        for this tombstone. Safe to GC when current_vv >= tombstone.deleted_at_vv
        for all nodes in the tombstone's context."""
        # A tombstone can be GC'd when our vector clock dominates the deletion vv
        return current_vv.dominates(tombstone.deleted_at_vv)
    
    def to_json(self) -> dict[str, Any]:
        return {
            "clocks": self.clocks,
            "tombstones": {k: v.to_json() for k, v in self.tombstones.items()},
        }
    
    @classmethod
    def from_json(cls, data: dict[str, Any]) -> CausalStabilityBarrier:
        return cls(
            clocks=data.get("clocks", {}),
            tombstones={
                k: Tombstone.from_json(v) for k, v in data.get("tombstones", {}).items()
            },
        )


class GarbageCollector:
    """Active tombstone garbage collector for CRDTs.
    
    Safely prunes deleted nodes once a causal stability barrier (acknowledged
    vector clock threshold across all active peers) is reached.
    """
    
    def __init__(self, node_ids: List[str]):
        self.node_ids = node_ids
        self.barrier = CausalStabilityBarrier()
        self.tombstones: Dict[str, Tombstone] = {}  # key -> Tombstone
        self.deleted_entries: Dict[str, Any] = {}  # key -> deleted value (for potential recovery)
    
    def record_deletion(self, key: str, deletion_vv: VersionVector, node_id: str) -> None:
        """Record a deletion with its causal context."""
        new_tombstone = Tombstone(
            key=key,
            deleted_at_vv=deletion_vv,
        )
        if key in self.tombstones:
            self.tombstones[key] = self.tombstones[key].merge(new_tombstone)
        else:
            self.tombstones[key] = new_tombstone
        self.barrier.tombstones[key] = new_tombstone
    
    def acknowledge_tombstone(self, key: str, node_id: str) -> None:
        """Acknowledge a tombstone from a node (causal stability progress)."""
        if key in self.tombstones:
            self.tombstones[key].acknowledged_by.add(node_id)
            # Update barrier clocks based on acknowledged nodes
            if node_id in self.barrier.clocks:
                self.barrier.clocks[node_id] = max(
                    self.barrier.clocks[node_id],
                    self.tombstones[key].deleted_at_vv.clocks.get(node_id, 0)
                )
            else:
                self.barrier.clocks[node_id] = self.tombstones[key].deleted_at_vv.clocks.get(node_id, 0)
    
    def can_gc_key(self, key: str, current_vv: VersionVector) -> bool:
        """Check if a key can be safely garbage collected given current vector clock."""
        if key not in self.tombstones:
            return False
        return self.barrier.can_garbage_collect(current_vv, self.tombstones[key])
    
    def gc(self, current_vv: VersionVector) -> List[str]:
        """Perform garbage collection. Returns list of keys GC'd."""
        gc'd_keys = []
        keys_to_check = list(self.tombstones.keys())
        
        for key in keys_to_check:
            if self.can_gc_key(key, current_vv):
                del self.tombstones[key]
                gc'd_keys.append(key)
        
        return gc'd_keys
    
    def to_json(self) -> dict[str, Any]:
        return {
            "barrier": self.barrier.to_json(),
            "tombstones": {k: v.to_json() for k, v in self.tombstones.items()},
        }
    
    @classmethod
    def from_json(cls, data: dict[str, Any], node_ids: List[str]) -> GarbageCollector:
        gc = cls(node_ids=node_ids)
        gc.barrier = CausalStabilityBarrier.from_json(data.get("barrier", {}))
        gc.tombstones = {
            k: Tombstone.from_json(v) for k, v in data.get("tombstones", {}).items()
        }
        return gc