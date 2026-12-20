"""CRDT types for nested JSON structures: Map, List, Register, and Value."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Optional
from copy import deepcopy

from .version_vector import VersionVector, LamportTimestamp, merge_version_vectors
from .rga import RGA, RGAElement
from .operations import Operation, OpType, apply_operation


@dataclass
class CRDTValue:
    """Base class for all CRDT values with version vector."""
    
    version_vector: VersionVector = field(default_factory=VersionVector)
    node_id: str = ""
    
    def merge_version_vector(self, other: VersionVector) -> None:
        """Merge another version vector into this value's version vector."""
        self.version_vector = self.version_vector.merge(other)
    
    def to_json(self) -> dict[str, Any]:
        raise NotImplementedError
    
    @classmethod
    def from_json(cls, data: dict[str, Any], node_id: str) -> CRDTValue:
        raise NotImplementedError


class CRDTRegister(CRDTValue):
    """Last-Writer-Wins Register for primitive values."""
    
    def __init__(self, value: Any = None, node_id: str = "", timestamp: Optional[LamportTimestamp] = None):
        super().__init__(node_id=node_id)
        self.value = value
        self.timestamp = timestamp or LamportTimestamp(0, node_id)
    
    def set(self, value: Any, node_id: str, timestamp: LamportTimestamp) -> None:
        """Set value if timestamp is newer (LWW semantics)."""
        if timestamp > self.timestamp:
            self.value = value
            self.timestamp = timestamp
            self.version_vector = self.version_vector.increment(node_id)
    
    def merge(self, other: CRDTRegister) -> None:
        """Merge with another register (LWW)."""
        if other.timestamp > self.timestamp:
            self.value = other.value
            self.timestamp = other.timestamp
        self.version_vector = self.version_vector.merge(other.version_vector)
    
    def to_json(self) -> dict[str, Any]:
        return {
            "type": "register",
            "value": self.value,
            "timestamp": self.timestamp.to_json(),
            "version_vector": self.version_vector.to_json(),
        }
    
    @classmethod
    def from_json(cls, data: dict[str, Any], node_id: str) -> CRDTRegister:
        return cls(
            value=data["value"],
            node_id=node_id,
            timestamp=LamportTimestamp.from_json(data["timestamp"]),
        )
    
    def __repr__(self) -> str:
        return f"CRDTRegister(value={self.value!r}, timestamp={self.timestamp})"


class CRDTMap(CRDTValue):
    """Observed-Remove Map (OR-Map) for nested key-value structures."""
    
    def __init__(self, node_id: str = ""):
        super().__init__(node_id=node_id)
        self._entries: dict[str, CRDTValue] = {}  # key -> CRDTValue
        self._tombstones: dict[str, VersionVector] = {}  # key -> version vector at deletion
    
    def _next_timestamp(self) -> LamportTimestamp:
        self.version_vector = self.version_vector.increment(self.node_id)
        return self.version_vector.get_lamport_timestamp(self.node_id)
    
    def set(self, key: str, value: Any) -> None:
        """Set a key to a value (creates appropriate CRDT type)."""
        timestamp = self._next_timestamp()
        
        if isinstance(value, dict):
            crdt_value = CRDTMap(node_id=self.node_id)
            for k, v in value.items():
                crdt_value.set(k, v)
        elif isinstance(value, list):
            crdt_value = CRDTList(node_id=self.node_id)
            for v in value:
                crdt_value.append(v)
        else:
            crdt_value = CRDTRegister(value, node_id=self.node_id, timestamp=timestamp)
        
        # Remove tombstone if key was previously deleted
        if key in self._tombstones:
            del self._tombstones[key]
        
        self._entries[key] = crdt_value
        self.version_vector = self.version_vector.merge(crdt_value.version_vector)
    
    def get(self, key: str, default: Any = None) -> Any:
        """Get value for key, returning default if not found or deleted."""
        if key in self._tombstones:
            return default
        if key not in self._entries:
            return default
        return self._entries[key].to_python()
    
    def delete(self, key: str) -> bool:
        """Delete a key (add tombstone)."""
        if key not in self._entries:
            return False
        
        timestamp = self._next_timestamp()
        self._tombstones[key] = self.version_vector
        del self._entries[key]
        return True
    
    def has(self, key: str) -> bool:
        """Check if key exists and is not deleted."""
        return key in self._entries and key not in self._tombstones
    
    def keys(self) -> list[str]:
        """Get all non-deleted keys."""
        return [k for k in self._entries.keys() if k not in self._tombstones]
    
    def merge(self, other: CRDTMap) -> None:
        """Merge with another OR-Map."""
        # Merge version vectors
        self.version_vector = self.version_vector.merge(other.version_vector)
        
        # Merge entries
        all_keys = set(self._entries.keys()) | set(other._entries.keys())
        for key in all_keys:
            self_entry = self._entries.get(key)
            other_entry = other._entries.get(key)
            self_tombstone = self._tombstones.get(key)
            other_tombstone = other._tombstones.get(key)
            
            # Merge tombstones (take max version vector)
            if self_tombstone or other_tombstone:
                merged_tombstone = merge_version_vectors([
                    v for v in [self_tombstone, other_tombstone] if v is not None
                ])
                self._tombstones[key] = merged_tombstone
            
            # Merge entries if both exist and not tombstoned
            if self_entry and other_entry and key not in self._tombstones and key not in other._tombstones:
                self_entry.merge(other_entry)
                self.version_vector = self.version_vector.merge(other_entry.version_vector)
            elif other_entry and (not self_entry or key in self._tombstones):
                # Other has entry we don't have (or we have tombstone but other has newer entry)
                if key in self._tombstones:
                    # Check if other entry is newer than our tombstone
                    if other_entry.version_vector.concurrent_with(self._tombstones[key]) or \
                       other_entry.version_vector.happens_before(self._tombstones[key]) is False:
                        # Other entry is concurrent or newer - keep it
                        del self._tombstones[key]
                        self._entries[key] = other_entry
                        self.version_vector = self.version_vector.merge(other_entry.version_vector)
                else:
                    self._entries[key] = other_entry
                    self.version_vector = self.version_vector.merge(other_entry.version_vector)
        
        # Clean up entries that are tombstoned in both
        keys_to_remove = []
        for key in self._entries:
            if key in self._tombstones and key in other._tombstones:
                keys_to_remove.append(key)
        for key in keys_to_remove:
            del self._entries[key]
    
    def to_python(self) -> dict[str, Any]:
        """Convert to plain Python dict."""
        result = {}
        for key in self.keys():
            result[key] = self._entries[key].to_python()
        return result
    
    def to_json(self) -> dict[str, Any]:
        entries_json = {}
        for key, value in self._entries.items():
            entries_json[key] = value.to_json()
        
        tombstones_json = {}
        for key, vv in self._tombstones.items():
            tombstones_json[key] = vv.to_json()
        
        return {
            "type": "map",
            "entries": entries_json,
            "tombstones": tombstones_json,
            "version_vector": self.version_vector.to_json(),
        }
    
    @classmethod
    def from_json(cls, data: dict[str, Any], node_id: str) -> CRDTMap:
        result = cls(node_id=node_id)
        result.version_vector = VersionVector.from_json(data["version_vector"])
        
        for key, value_data in data["entries"].items():
            value_type = value_data.get("type", "register")
            if value_type == "map":
                result._entries[key] = CRDTMap.from_json(value_data, node_id)
            elif value_type == "list":
                result._entries[key] = CRDTList.from_json(value_data, node_id)
            else:
                result._entries[key] = CRDTRegister.from_json(value_data, node_id)
        
        for key, vv_data in data.get("tombstones", {}).items():
            result._tombstones[key] = VersionVector.from_json(vv_data)
        
        return result
    
    def __repr__(self) -> str:
        return f"CRDTMap({self.to_python()!r})"
    
    def __getitem__(self, key: str) -> Any:
        return self.get(key)
    
    def __setitem__(self, key: str, value: Any) -> None:
        self.set(key, value)
    
    def __delitem__(self, key: str) -> None:
        self.delete(key)
    
    def __contains__(self, key: str) -> bool:
        return self.has(key)
    
    def __iter__(self):
        return iter(self.keys())
    
    def __len__(self) -> int:
        return len(self.keys())


class CRDTList(CRDTValue):
    """RGA-backed List for ordered sequences."""
    
    def __init__(self, node_id: str = ""):
        super().__init__(node_id=node_id)
        self._rga = RGA(node_id)
    
    def _next_timestamp(self) -> LamportTimestamp:
        self.version_vector = self.version_vector.increment(self.node_id)
        return self.version_vector.get_lamport_timestamp(self.node_id)
    
    def append(self, value: Any) -> None:
        """Append value to end of list."""
        self.insert(len(self._rga), value)
    
    def insert(self, index: int, value: Any) -> None:
        """Insert value at index."""
        # Convert value to appropriate CRDT type if nested
        if isinstance(value, dict):
            crdt_value = CRDTMap(node_id=self.node_id)
            for k, v in value.items():
                crdt_value.set(k, v)
            value = crdt_value
        elif isinstance(value, list):
            crdt_value = CRDTList(node_id=self.node_id)
            for v in value:
                crdt_value.append(v)
            value = crdt_value
        elif not isinstance(value, CRDTValue):
            value = CRDTRegister(value, node_id=self.node_id, timestamp=self._next_timestamp())
        
        element = self._rga.insert(index, value)
        self.version_vector = self.version_vector.merge(element.version_vector)
    
    def delete(self, index: int) -> bool:
        """Delete element at index."""
        if self._rga.delete(index):
            self.version_vector = self._rga._version_vector
            return True
        return False
    
    def get(self, index: int) -> Any:
        """Get value at index."""
        return self._rga.get(index).to_python()
    
    def merge(self, other: CRDTList) -> None:
        """Merge with another RGA list."""
        # Merge all elements from other RGA
        for element in other._rga.all_elements():
            if element.id not in self._rga._elements:
                # New element - insert it
                self._rga.insert_after(element.origin_left, element.value)
            else:
                # Existing element - merge if it's a CRDT value
                local_elem = self._rga._elements[element.id]
                if hasattr(local_elem.value, 'merge') and hasattr(element.value, 'merge'):
                    local_elem.value.merge(element.value)
                # Update deleted status (OR-semantics: deleted wins)
                if element.deleted and not local_elem.deleted:
                    self._rga.delete_by_id(element.id)
        
        self.version_vector = self.version_vector.merge(other.version_vector)
        self._rga._version_vector = self.version_vector
    
    def to_python(self) -> list[Any]:
        """Convert to plain Python list."""
        return [elem.value.to_python() if hasattr(elem.value, 'to_python') else elem.value 
                for elem in self._rga.visible_elements()]
    
    def to_json(self) -> dict[str, Any]:
        elements_json = []
        for element in self._rga.all_elements():
            value_json = element.value.to_json() if hasattr(element.value, 'to_json') else {"type": "register", "value": element.value}
            elements_json.append({
                "id": element.id,
                "value": value_json,
                "origin_left": element.origin_left,
                "timestamp": element.timestamp.to_json(),
                "deleted": element.deleted,
                "version_vector": element.version_vector.to_json(),
            })
        
        return {
            "type": "list",
            "elements": elements_json,
            "version_vector": self.version_vector.to_json(),
        }
    
    @classmethod
    def from_json(cls, data: dict[str, Any], node_id: str) -> CRDTList:
        result = cls(node_id=node_id)
        result.version_vector = VersionVector.from_json(data["version_vector"])
        
        for elem_data in data["elements"]:
            value_data = elem_data["value"]
            value_type = value_data.get("type", "register")
            
            if value_type == "map":
                value = CRDTMap.from_json(value_data, node_id)
            elif value_type == "list":
                value = CRDTList.from_json(value_data, node_id)
            else:
                value = CRDTRegister.from_json(value_data, node_id)
            
            element = RGAElement(
                id=elem_data["id"],
                value=value,
                origin_left=elem_data["origin_left"],
                timestamp=LamportTimestamp.from_json(elem_data["timestamp"]),
                deleted=elem_data.get("deleted", False),
                version_vector=VersionVector.from_json(elem_data["version_vector"]),
            )
            result._rga._elements[element.id] = element
        
        result._rga._rebuild_order()
        result._rga._version_vector = result.version_vector
        
        # Update counter to avoid ID collisions
        max_counter = 0
        for elem_id in result._rga._elements:
            try:
                counter = int(elem_id.split(":")[-1])
                max_counter = max(max_counter, counter)
            except (ValueError, IndexError):
                pass
        result._rga._counter = max_counter
        
        return result
    
    def __len__(self) -> int:
        return len(self._rga)
    
    def __getitem__(self, index: int) -> Any:
        return self.get(index)
    
    def __setitem__(self, index: int, value: Any) -> None:
        # Delete old, insert new
        self.delete(index)
        self.insert(index, value)
    
    def __delitem__(self, index: int) -> None:
        self.delete(index)
    
    def __iter__(self):
        return iter(self.to_python())
    
    def __repr__(self) -> str:
        return f"CRDTList({self.to_python()!r})"


def create_crdt_value(value: Any, node_id: str = "") -> CRDTValue:
    """Factory function to create appropriate CRDT value from Python object."""
    if isinstance(value, dict):
        result = CRDTMap(node_id=node_id)
        for k, v in value.items():
            result.set(k, v)
        return result
    elif isinstance(value, list):
        result = CRDTList(node_id=node_id)
        for v in value:
            result.append(v)
        return result
    else:
        return CRDTRegister(value, node_id=node_id)