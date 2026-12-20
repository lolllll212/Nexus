"""RGA (Replicated Growable Array) for ordered list CRDT."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from typing import Any, Optional
from collections.abc import Sequence

from .version_vector import VersionVector, LamportTimestamp


@dataclass(frozen=True, order=True)
class RGAElement:
    """An element in the RGA sequence with unique ID and causality info."""
    
    id: str  # Unique identifier: "node_id:counter"
    value: Any
    origin_left: str  # ID of element to the left at insertion time (or "HEAD")
    timestamp: LamportTimestamp
    deleted: bool = False
    version_vector: VersionVector = field(default_factory=VersionVector)
    
    def __str__(self) -> str:
        return f"RGAElement(id={self.id}, value={self.value!r}, deleted={self.deleted})"
    
    def to_json(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "value": self.value,
            "origin_left": self.origin_left,
            "timestamp": self.timestamp.to_json(),
            "deleted": self.deleted,
            "version_vector": self.version_vector.to_json(),
        }
    
    @classmethod
    def from_json(cls, data: dict[str, Any]) -> RGAElement:
        return cls(
            id=data["id"],
            value=data["value"],
            origin_left=data["origin_left"],
            timestamp=LamportTimestamp.from_json(data["timestamp"]),
            deleted=data.get("deleted", False),
            version_vector=VersionVector.from_json(data["version_vector"]),
        )


class RGA:
    """
    Replicated Growable Array (RGA) for conflict-free ordered list replication.
    
    RGA ensures that concurrent inserts at the same position are ordered
    deterministically by comparing unique element IDs (node_id:counter).
    """
    
    def __init__(self, node_id: str):
        self.node_id = node_id
        self._elements: dict[str, RGAElement] = {}  # id -> element
        self._order: list[str] = []  # List of element IDs in display order
        self._counter = 0
        self._version_vector = VersionVector()
        self._head_id = "HEAD"
    
    def _next_id(self) -> str:
        """Generate next unique element ID."""
        self._counter += 1
        return f"{self.node_id}:{self._counter}"
    
    def _next_timestamp(self) -> LamportTimestamp:
        """Generate next Lamport timestamp."""
        self._version_vector = self._version_vector.increment(self.node_id)
        return self._version_vector.get_lamport_timestamp(self.node_id)
    
    def insert(self, index: int, value: Any) -> RGAElement:
        """
        Insert a value at the given index.
        
        Returns the created element.
        """
        # Find the origin_left element ID
        if index == 0:
            origin_left = self._head_id
        elif index >= len(self._order):
            origin_left = self._order[-1] if self._order else self._head_id
        else:
            origin_left = self._order[index - 1]
        
        element_id = self._next_id()
        timestamp = self._next_timestamp()
        
        element = RGAElement(
            id=element_id,
            value=value,
            origin_left=origin_left,
            timestamp=timestamp,
            version_vector=self._version_vector,
        )
        
        self._elements[element_id] = element
        self._rebuild_order()
        return element
    
    def insert_after(self, origin_left_id: str, value: Any) -> RGAElement:
        """
        Insert a value after a specific element (used for remote operations).
        """
        element_id = self._next_id()
        timestamp = self._next_timestamp()
        
        element = RGAElement(
            id=element_id,
            value=value,
            origin_left=origin_left_id,
            timestamp=timestamp,
            version_vector=self._version_vector,
        )
        
        self._elements[element_id] = element
        self._rebuild_order()
        return element
    
    def delete(self, index: int) -> bool:
        """
        Mark element at index as deleted (tombstone).
        
        Returns True if element was found and marked deleted.
        """
        if index < 0 or index >= len(self._order):
            return False
        
        element_id = self._order[index]
        element = self._elements[element_id]
        
        if element.deleted:
            return False
        
        # Create a new version with deleted=True
        new_element = RGAElement(
            id=element.id,
            value=element.value,
            origin_left=element.origin_left,
            timestamp=element.timestamp,
            deleted=True,
            version_vector=self._version_vector.increment(self.node_id),
        )
        
        self._elements[element_id] = new_element
        self._version_vector = new_element.version_vector
        return True
    
    def delete_by_id(self, element_id: str) -> bool:
        """Mark element by ID as deleted."""
        if element_id not in self._elements:
            return False
        
        element = self._elements[element_id]
        if element.deleted:
            return False
        
        new_element = RGAElement(
            id=element.id,
            value=element.value,
            origin_left=element.origin_left,
            timestamp=element.timestamp,
            deleted=True,
            version_vector=self._version_vector.increment(self.node_id),
        )
        
        self._elements[element_id] = new_element
        self._version_vector = new_element.version_vector
        return True
    
    def get(self, index: int) -> Any:
        """Get value at index (skipping deleted elements)."""
        visible = self.visible_elements()
        if index < 0 or index >= len(visible):
            raise IndexError("Index out of range")
        return visible[index].value
    
    def visible_elements(self) -> list[RGAElement]:
        """Get all non-deleted elements in display order."""
        return [self._elements[eid] for eid in self._order if not self._elements[eid].deleted]
    
    def all_elements(self) -> list[RGAElement]:
        """Get all elements (including deleted) in display order."""
        return [self._elements[eid] for eid in self._order]
    
    def __len__(self) -> int:
        return len(self.visible_elements())
    
    def __getitem__(self, index: int) -> Any:
        return self.get(index)
    
    def __iter__(self):
        return iter(self.visible_elements())
    
    def _rebuild_order(self) -> None:
        """Rebuild the display order using RGA ordering algorithm."""
        # Sort elements by RGA total order
        # Elements are ordered by: origin_left position, then by element ID
        elements = list(self._elements.values())
        
        # Build a mapping from origin_left to list of elements
        from collections import defaultdict
        children = defaultdict(list)
        for elem in elements:
            children[elem.origin_left].append(elem)
        
        # Sort children of each parent by (timestamp.counter, node_id) for deterministic ordering
        for parent_id in children:
            children[parent_id].sort(key=lambda e: (e.timestamp.counter, e.timestamp.node_id))
        
        # Reconstruct order via DFS from HEAD
        self._order = []
        self._dfs_order(self._head_id, children)
    
    def _dfs_order(self, parent_id: str, children: dict[str, list[RGAElement]]) -> None:
        """DFS to build display order."""
        for elem in children.get(parent_id, []):
            self._order.append(elem.id)
            self._dfs_order(elem.id, children)
    
    def merge(self, other: RGA) -> None:
        """Merge another RGA into this one (for operation-based sync)."""
        # Merge version vectors
        self._version_vector = self._version_vector.merge(other._version_vector)
        
        # Add all elements from other that we don't have
        for elem in other._elements.values():
            if elem.id not in self._elements:
                self._elements[elem.id] = elem
            else:
                # Keep the one with higher version vector (or deterministic tie-break)
                existing = self._elements[elem.id]
                if elem.version_vector.dominates(existing.version_vector):
                    self._elements[elem.id] = elem
                elif existing.version_vector.dominates(elem.version_vector):
                    pass  # keep existing
                else:
                    # Concurrent - use deterministic tie-break by ID
                    if elem.id > existing.id:
                        self._elements[elem.id] = elem
        
        # Update counter to avoid conflicts
        self._counter = max(self._counter, other._counter)
        
        self._rebuild_order()
    
    def get_version_vector(self) -> VersionVector:
        return self._version_vector
    
    def set_version_vector(self, vv: VersionVector) -> None:
        self._version_vector = vv
    
    def to_json(self) -> dict[str, Any]:
        return {
            "node_id": self.node_id,
            "counter": self._counter,
            "version_vector": self._version_vector.to_json(),
            "elements": [elem.to_json() for elem in self._elements.values()],
        }
    
    @classmethod
    def from_json(cls, data: dict[str, Any]) -> RGA:
        rga = cls(node_id=data["node_id"])
        rga._counter = data["counter"]
        rga._version_vector = VersionVector.from_json(data["version_vector"])
        for elem_data in data["elements"]:
            elem = RGAElement.from_json(elem_data)
            rga._elements[elem.id] = elem
        rga._rebuild_order()
        return rga
    
    def get_elements_for_sync(self, since: VersionVector) -> list[RGAElement]:
        """Get elements that have been added/updated since the given version vector."""
        result = []
        for elem in self._elements.values():
            # Check if element's version vector has any clock > since's clock
            elem_vv = elem.version_vector
            for node, clock in elem_vv.clocks.items():
                if clock > since.clocks.get(node, 0):
                    result.append(elem)
                    break
        return result


def rga_total_order(elem1: RGAElement, elem2: RGAElement) -> int:
    """
    Compare two RGA elements for total ordering.
    
    Returns -1 if elem1 < elem2, 1 if elem1 > elem2, 0 if equal.
    """
    # First compare by origin_left position in the total order
    # This is complex - we use the simpler approach: compare timestamps
    # then IDs for deterministic ordering
    if elem1.timestamp.counter != elem2.timestamp.counter:
        return -1 if elem1.timestamp.counter < elem2.timestamp.counter else 1
    if elem1.timestamp.node_id != elem2.timestamp.node_id:
        return -1 if elem1.timestamp.node_id < elem2.timestamp.node_id else 1
    return 0