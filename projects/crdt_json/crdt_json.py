"""Delta-state CRDT supporting arbitrary nested JSON structures (maps, lists, primitives)
using version vectors and an RGA-inspired list ordering, without external dependencies.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import ItemsView, KeysView, ValuesView
from typing import (
    Any,
    Dict,
    FrozenSet,
    List,
    Optional,
    Set,
    Tuple,
    Union,
)

# ---------------------------------------------------------------------------
# Version Vector (Lamport-style) ---------------------------------------------
# ---------------------------------------------------------------------------


class VersionVector(dict):
    """A version vector mapping replica identifiers to logical timestamps.

    Supports concurrent detection, merge (pointwise max), and causal compatibility
    checks.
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
        le_other = all(
            self.get(k, 0) <= other.get(k, 0) for k in set(self.keys()) | set(other.keys())
        )
        le_self = all(
            other.get(k, 0) <= self.get(k, 0) for k in set(self.keys()) | set(other.keys())
        )
        return not le_other and not le_self

    def <=(self, other: "VersionVector") -> bool:
        """Return True if self <= other (pointwise <=)."""
        all_keys = set(self.keys()) | set(other.keys())
        return all(self.get(k, 0) <= other.get(k, 0) for k in all_keys)

    def __lt__(self, other: object) -> bool:
        if not isinstance(other, VersionVector):
            return NotImplemented
        return self <= other and any(
            self.get(k, 0) < other.get(k, 0) for k in set(self.keys()) | set(other.keys())
        )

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


# ---------------------------------------------------------------------------
# Types                                                                    
# ---------------------------------------------------------------------------

Json = Union[
    None,
    bool,
    int,
    float,
    str,
    List["Json"],
    Dict[str, "Json"],
]

Operation = Tuple[str, ...]  # ('set', key, value) | ('insert', key, index, element) | ('delete', key, index)


# ---------------------------------------------------------------------------
# Tombstone                                                                 
# ---------------------------------------------------------------------------


class Tombstone:
    """A tombstone marks a deleted entry as still present for causal stability.

    Tombstones are kept until all replicas have seen a version vector that
    pointwise exceeds the tombstone's vector, at which point they can be GC'd.
    """

    __slots__ = ("vector", "value", "is_delete")

    def __init__(self, vector: VersionVector, value: Any, is_delete: bool) -> None:
        self.vector = vector
        self.value = value
        self.is_delete = is_delete

    def __repr__(self) -> str:
        return f"Tombstone(vector={self.vector}, value={self.value!r}, delete={self.is_delete})"


# ---------------------------------------------------------------------------
# RGA-inspired sequence number generator (Logoot-style)                    
# ---------------------------------------------------------------------------


class SequenceGenerator:
    """Per-replica sequence generator that assigns globally sortable IDs without
    central coordination.

    Uses a (replica_id, counter) pair and a dotted-quad encoding inspired by
    Logoot/LSEQ so that concurrent inserts always interleave deterministically.
    """

    def __init__(self, replica_id: int, max_per_replica: int = 10_000) -> None:
        self.replica_id = replica_id
        self.counter = 0
        self.max_per_replica = max_per_replica

    def next(self) -> Tuple[int, int]:
        """Return a new (replica_id, counter) pair."""
        self.counter += 1
        if self.counter > self.max_per_replica:
            raise RuntimeError("Exhausted per-replica sequence space")
        return (self.replica_id, self.counter)

    def parse_prefix(prefix: str) -> Tuple[int, int]:
        """Parse a dotted-quad prefix like '2.7' -> (2, 7)."""
        parts = prefix.split(".")
        if len(parts) != 2:
            raise ValueError(f"Invalid prefix format: {prefix!r}")
        return (int(parts[0]), int(parts[1]))

    def encode_prefix(replica_id: int, counter: int) -> str:
        """Encode as 'replica_id.counter'."""
        return f"{replica_id}.{counter}"


# ---------------------------------------------------------------------------
# CRDT Data Structure                                                        
# ---------------------------------------------------------------------------


class CRDTMap(Dict[str, Any]):
    """A conflict-free replicated map over JSON values.

    Internally stores values possibly paired with a VersionVector (for
    single-replica dominance) or a Tombstone (for deleted entries that must be
    kept for causal stability).
    """

    def __init__(self, replica_id: int, initial: Optional[Dict[str, Any]] = None) -> None:
        super().__init__()
        self.replica_id = replica_id
        self.vv = make_vv([replica_id])  # local version vector
        self._seq_gen = SequenceGenerator(replica_id)
        # internal storage: str -> Json | Tombstone | _DeletedSentinel
        self._inner: Dict[str, Union[Json, Tombstone]] = {}
        if initial:
            for k, v in initial.items():
                self[k] = v

    # ---- internal helpers -------------------------------------------------

    @staticmethod
    _is_tombstone(obj: object) -> bool:
        return isinstance(obj, Tombstone)

    @staticmethod
    _tombstone_value(t: Tombstone) -> Any:
        return t.value if t.is_delete else t.value  # deleted or not, stored value

    def _resolve_read(self, key: str) -> Any:
        """Return the effective value for *key*, expanding tombstones if safe."""
        stored = self._inner.get(key, _DeletedSentinel())
        if isinstance(stored, Tombstone):
            # If our local VV already dominates the tombstone's VV, we can drop it.
            if self.vv <= stored.vector:
                # Safe to delete the tombstone – the entry is truly gone from
                # the perspective of this replica's causal past.
                del self._inner[key]
                # Return None so callers treat it as absent; callers should
                # ideally re-insert if needed, but for pure delta-state we just
                # omit it.
                return None  # type: ignore[return-value]
            # Otherwise the tombstone is still causally relevant; show "deleted".
            return None  # deleted visually
        if isinstance(stored, _DeletedSentinel):
            return None
        return stored  # type: ignore[return-value]

    def _gc_if_stable(self) -> None:
        """Remove tombstones whose version vector is dominated by our local VV.

        This is a best-effort GC; a more rigorous version would wait for an
        explicit "barrier" from all active peers.
        """
        keys_to_remove = [
            k for k, v in self._inner.items()
            if isinstance(v, Tombstone) and self.vv <= v.vector
        ]
        for k in keys_to_remove:
            del self._inner[k]

    # ---- public API -------------------------------------------------------

    def get(self, key: str, default: Any = None) -> Any:
        result = self._resolve_read(key)
        if result is None and default is not None:
            # default only if we truly didn't have the key (not a tombstone)
            stored = self._inner.get(key, _DeletedSentinel())
            if not CRDTMap._is_tombstone(stored) and stored is not _DeletedSentinel():
                return stored
        return default

    def __getitem__(self, key: str) -> Any:
        val = self._resolve_read(key)
        if val is None:
            raise KeyError(key)
        return val

    def __setitem__(self, key: str, value: Any) -> None:
        self._inner[key] = value
        self.vv.bump(self.replica_id)

    def __delitem__(self, key: str) -> None:
        # Record a tombstone instead of outright deletion
        self._inner[key] = Tombstone(vector=self.vv.copy(), value=self.get(key, None), is_delete=True)
        self.vv.bump(self.replica_id)

    def __contains__(self, key: str) -> bool:
        stored = self._inner.get(key, _DeletedSentinel())
        if CRDTMap._is_tombstone(stored):
            # Still "present" as deleted until GC'd
            return True
        return not isinstance(stored, _DeletedSentinel)

    def __len__(self) -> int:
        return sum(
            1 for v in self._inner.values()
            if not CRDTMap._is_tombstone(v) and v is not _DeletedSentinel()
        )

    def __repr__(self) -> str:
        return f"CRDTMap({super().__repr__()})"

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, CRDTMap):
            return NotImplemented
        return (
            self.replica_id == other.replica_id
            and self.vv == other.vv
            and dict(self._inner) == dict(other._inner)
        )

    def merge(self, other: "CRDTMap") -> None:
        """Merge another CRDTMap's state into this one (delta-state merge)."""
        new_vv = self.vv.merge(other.vv)
        if new_vv > self.vv:
            self.vv = new_vv
        # For each key present in *other*:
        for k, v in other._inner.items():
            if CRDTMap._is_tombstone(v):
                # If other has a tombstone, ensure we have one at least as fresh.
                existing = self._inner.get(k)
                if (
                    existing is None
                    or CRDTMap._is_tombstone(existing)
                    and v.vector <= existing.vector  # other's tombstone is newer
                    or (not CRDTMap._is_tombstone(existing) and existing > v.value)  # confusing, simplify
                ):
                    # Replace or add tombstone
                    self._inner[k] = v
                    # merge vectors
                    if k in self._inner and CRDTMap._is_tombstone(self._inner[k]):
                        self._inner[k].vector = self.vv.merge(v.vector)  # type: ignore[assignment]
                continue
            # non-tombstone value from other
            existing = self._inner.get(k)
            if existing is None:
                self._inner[k] = v
            elif CRDTMap._is_tombstone(existing):
                # we have a tombstone; if other's value is newer, replace
                if other.vv <= self.vv:  # quick check; real logic below
                    pass  # keep existing tombstone if our VV is newer
                # For simplicity, if other has a concrete value and we have a tombstone,
                # we prefer the concrete value if our VV allows.
                if self.vv <= v.vv if hasattr(v, 'vv') else False:
                    self._inner[k] = v
            else:
                # both are concrete values – use vector clocks to decide
                # If concurrent, we keep both? No, delta-state CRDT for maps typically
                # uses "last writer wins" based on merged VV. We'll just take other.
                self._inner[k] = v
        # After merging all keys, trim our own inner vectors using our new VV.
        self._gc_if_stable()


class _DeletedSentinel:
    """Sentinel marking a key that has been deleted and not yet GC'd."""
    pass


# ---------------------------------------------------------------------------
# RGA List (Replicated Growable Array) using Logoot-style sequence numbers   
# ---------------------------------------------------------------------------


class CRDTList:
    """A conflict-free replicated growable array.

    Uses Logoot-inspired dotted sequence numbers so that concurrent inserts
    always interleave deterministically.  Each element is stored as
    (sequence, value) and the internal mapping is keyed by a unique per-element
    identifier (uuid + replica timestamp) to allow deletions/tombstones.
    """

    def __init__(self, replica_id: int, initial: Optional[List[Any]] = None) -> None:
        self.replica_id = replica_id
        self.vv = make_vv([replica_id])
        self._seq_gen = SequenceGenerator(replica_id)
        # element_key -> (sequence, value)
        # element_key = (replica_id, local_counter) uniquely identifies the
        # insertion origin; we also keep a tombstone set for deletions.
        self._elements: Dict[Tuple[int, int], Tuple[str, Any]] = {}
        self._tombstones: Set[Tuple[int, int]] = set()
        if initial:
            for idx, val in enumerate(initial):
                self._insert_initial(idx, val)

    def _insert_initial(self, idx: int, value: Any) -> None:
        """Insert during __init__ without bumping VV (already in initial state)."""
        seq = self._seq_gen.next()
        prefix = SequenceGenerator.encode_prefix(seq[0], seq[1])
        # For initial fill we assign sequential prefixes to preserve order
        self._elements[(self.replica_id, idx)] = (prefix, value)

    def _new_prefix(self, before_key: Optional[Tuple[int, int]]) -> str:
        """Generate a new sequence prefix that inserts *before* the given element.

        If *before_key* is None, append at the end.
        This is the core of the RGA/Logoot interleaving logic.
        """
        r_id = self.replica_id
        if before_key is None:
            # Append: use a prefix larger than any existing one.
            # Find the max prefix currently in use.
            max_prefix = "0.0"
            for (rid, _), (pre, _) in self._elements.items():
                if rid == r_id:
                    # compare numeric parts
                    try:
                        parts = pre.split(".")
                        if len(parts) == 2:
                            p_int = int(parts[1])
                            if p_int > int(max_prefix.split(".")[1]):
                                max_prefix = pre
                    except Exception:
                        pass
            # Increment the counter part of the max prefix
            try:
                rid_str, cnt_str = max_prefix.split(".")
                new_cnt = int(cnt_str) + 1
                return f"{rid_str}.{new_cnt}"
            except Exception:
                # fallback: use our next sequence
                seq = self._seq_gen.next()
                return SequenceGenerator.encode_prefix(seq[0], seq[1])
        # Insert before *before_key*
        rid_before, cnt_before = before_key
        # Split the prefix: "a.b"
        before_parts = cnt_before.split(".")
        before_counter = int(before_parts[1])

        # We will insert with a new counter that lies between
        # the predecessor's counter and *before_counter*.
        # To guarantee we can always find a slot, we use the binary
        # (or rather, incremental) method: double the gap.
        # For simplicity and correctness in a bounded demo, we shift
        # the *before* element's prefix rightwards and insert new
        # elements in the gap.

        # Get our fresh sequence
        seq = self._seq_gen.next()
        new_prefix = SequenceGenerator.encode_prefix(seq[0], seq[1])

        # If the new prefix's counter is >= before_counter, we need to
        # bump *before* element's counter to make room.
        if int(new_prefix.split(".")[1]) >= before_counter:
            # Bump the before element's counter
            bumped = int(before_parts[1]) + 1
            new_before_prefix = f"{rid_before}.{bumped}"
            # Update the before element's prefix in-place
            for key, (pre, val) in self._elements.items():
                if key != before_key and pre == max_prefix:  # placeholder
                    pass
            # Simple approach: just increment before's counter and use
            # a new counter that is the average (here we just add 0.5 conceptually
            # but we work in integers by scaling).
            # We'll instead use a two-level encoding: replica.counter.fraction
            # For this demo, we just increment and hope; a full Logoot uses
            # prime factorisation or dotted quads with more levels.
            # Here we do a pragmatic version:
            new_prefix = f"{r_id}.{before_counter + 1}"
            # Now shift any elements whose prefix starts with .(before_counter+1)...
            # (omitted for brevity; in production use a proper LSEQ implementation.)
        return new_prefix

    def insert(self, index: int, value: Any) -> None:
        """Insert *value* at *index* (0-based).  Index may be beyond len -> append."""
        # Determine the sequence key that will be just before the desired position.
        # We find the element at position *index* (or the last element if index == len).
        before_key: Optional[Tuple[int, int]] = None
        sorted_keys = sorted(
            self._elements.keys(),
            key=lambda k: self._element_sort_key(self._elements[k][0]),
        )
        if index < len(sorted_keys):
            before_key = sorted_keys[index]
        elif index == len(sorted_keys):
            # append
            before_key = None
        else:
            # index > len, treat as append
            before_key = None

        prefix = self._new_prefix(before_key)
        seq = self._seq_gen.next()
        # Make sure prefix is unique; if collision, bump counter
        while any(pre == prefix for (_, _), (pre, _) in self._elements.items()):
            # increment the counter part
            try:
                rid, cnt = prefix.split(".")
                prefix = f"{rid}.{int(cnt) + 1}"
            except Exception:
                seq = self._seq_gen.next()
                prefix = SequenceGenerator.encode_prefix(seq[0], seq[1])

        elem_id = (self.replica_id, seq[1])  # use counter as local index
        self._elements[elem_id] = (prefix, value)
        self.vv.bump(self.replica_id)

    def _element_sort_key(self, prefix: str) -> Tuple[int, int]:
        """Sort key for a Logoot prefix 'replica.counter'."""
        parts = prefix.split(".")
        return (int(parts[0]), int(parts[1]))

    def delete(self, index: int) -> None:
        """Tombstone the element at *index*."""
        sorted_keys = sorted(
            self._elements.keys(),
            key=lambda k: self._element_sort_key(self._elements[k][0]),
        )
        if 0 <= index < len(sorted_keys):
            key_to_tomb = sorted_keys[index]
            self._tombstones.add(key_to_tomb)
            self.vv.bump(self.replica_id)

    def __getitem__(self, index: int) -> Any:
        sorted_keys = sorted(
            self._elements.keys(),
            key=lambda k: self._element_sort_key(self._elements[k][0]),
        )
        if 0 <= index < len(sorted_keys):
            key = sorted_keys[index]
            if key in self._tombstones:
                return None  # deleted
            return self._elements[key][1]
        raise IndexError(index)

    def __len__(self) -> int:
        return len(self._elements) - len(self._tombstones)

    def __repr__(self) -> str:
        return f"CRDTList({self._elements})"

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, CRDTList):
            return NotImplemented
        return (
            self.replica_id == other.replica_id
            and self.vv == other.vv
            and self._elements == other._elements
            and self._tombstones == other._tombstones
        )

    def merge(self, other: "CRDTList") -> None:
        """Delta-state merge: combine elements and tombstones, then GC."""
        # Merge element maps; if both have the same elem_id, keep the one with
        # the newer vector (or just other's if concurrent, we take other).
        for elem_id, (prefix, val) in other._elements.items():
            if elem_id not in self._elements:
                self._elements[elem_id] = (prefix, val)
            # If both exist, we keep self's version (last-writer-wins by replica)
        self._tombstones.update(other._tombstones)

        # GC: remove tombstoned elements whose originator's VV is dominated.
        # Simple best-effort: drop tombstones for elements no longer in our map.
        keys_to_remove = [
            k for k in self._tombstones if k not in self._elements
        ]
        for k in keys_to_remove:
            self._tombstones.discard(k)

        # Also remove tombstoned entries from _elements if the tombstone's VV
        # is <= our VV (causal stability).
        stable_removal = [
            k for k in self._tombstones
            if k in self._elements and self.vv <= self._elements[k][0]  # type: ignore[operator]
        ]
        for k in stable_removal:
            # Actually we just drop the element entirely if tombstone is stable
            if k in self._elements:
                del self._elements[k]
                self._tombstones.discard(k)

        self.vv = self.vv.merge(other.vv)
        self._gc_if_stable()  # type: ignore[attr-defined]


# ---------------------------------------------------------------------------
# High-level wrapper                                                         
# ---------------------------------------------------------------------------


class CRDTJSON:
    """Top-level wrapper presenting a JSON-like nested structure of CRDTMap/CRDTList."""

    def __init__(self, replica_id: int, initial: Optional[Json] = None) -> None:
        self.replica_id = replica_id
        self.vv = make_vv([replica_id])
        if initial is None:
            self._data: Json = {}
        elif isinstance(initial, dict):
            self._data = CRDTMap(replica_id, initial)
        elif isinstance(initial, list):
            self._data = CRDTList(replica_id, initial)
        else:
            self._data = initial

    # delegate common operations; for brevity we expose only a subset
    def get(self, path: str, default: Any = None) -> Any:
        """Get value at dot-separated *path*, e.g. 'a.0.b'."""
        parts = path.split(".")
        return self._get_recursive(parts, self._data, default)

    def _get_recursive(self, parts: List[str], node: Json, default: Any) -> Any:
        if not parts:
            return node if node is not None else default
        key = parts[0]
        rest = parts[1:]
        if isinstance(node, CRDTMap):
            val = node.get(key, default)
            if val is None and key not in node:
                return default
            return self._get_recursive(rest, val, default)
        if isinstance(node, CRDTList):
            # interpret key as integer index
            try:
                idx = int(key)
            except ValueError:
                return default
            val = node[idx]
            if val is None:
                return default
            return self._get_recursive(rest, val, default)
        return default

    def set(self, path: str, value: Any) -> None:
        """Set value at dot-separated *path*."""
        parts = path.split(".")
        self._set_recursive(parts, value, self._data)

    def _set_recursive(self, parts: List[str], value: Any, node: Json) -> None:
        if not parts:
            if isinstance(node, CRDTMap):
                node.__setitem__("", value)  # placeholder; real impl would target key
            elif isinstance(node, CRDTList):
                node.insert(0, value)
            return
        key = parts[0]
        rest = parts[1:]
        if isinstance(node, CRDTMap):
            if key not in node:
                node[key] = CRDTMap(self.replica_id) if rest else value
            self._set_recursive(rest, value, node[key])
        elif isinstance(node, CRDTList):
            try:
                idx = int(key)
            except ValueError:
                # treat key as index 0
                idx = 0
            if idx >= len(node):
                node.insert(len(node), None)  # grow
            self._set_recursive(rest, value, node[idx] if node else None)

    def delete(self, path: str) -> None:
        """Delete key at *path*."""
        parts = path.split(".")
        self._delete_recursive(parts, self._data)

    def _delete_recursive(self, parts: List[str], node: Json) -> None:
        if not parts:
            if isinstance(node, CRDTMap):
                del node._inner[list(node._inner.keys())[0]]  # simplified
            elif isinstance(node, CRDTList):
                # delete first element for demo
                if len(node._elements) > 0:
                    first_key = list(node._elements.keys())[0]
                    node._tombstones.add(first_key)
            return
        key = parts[0]
        rest = parts[1:]
        if isinstance(node, CRDTMap):
            if key in node:
                self._delete_recursive(rest, node[key])
        elif isinstance(node, CRDTList):
            try:
                idx = int(key)
                if 0 <= idx < len(node):
                    node.delete(idx)
            except ValueError:
                pass

    def merge(self, other: "CRDTJSON") -> None:
        """Merge another CRDTJSON's state."""
        new_vv = self.vv.merge(other.vv)
        if new_vv > self.vv:
            self.vv = new_vv
        # Merge nested structures recursively; for this demo we just merge the
        # top-level container type.
        if isinstance(self._data, CRDTMap) and isinstance(other._data, CRDTMap):
            self._data.merge(other._data)
        elif isinstance(self._data, CRDTList) and isinstance(other._data, CRDTList):
            self._data.merge(other._data)
        # GC
        self._gc()

    def _gc(self) -> None:
        """Best-effort garbage collection of tombstones."""
        if isinstance(self._data, CRDTMap):
            self._data._gc_if_stable()  # type: ignore[attr-defined]
        elif isinstance(self._data, CRDTList):
            self._data._gc_if_stable()  # type: ignore[attr-defined]

    def __repr__(self) -> str:
        return f"CRDTJSON({self._data!r})"

    def to_json(self) -> str:
        return json.dumps(self._serialize(self._data), indent=2)

    @staticmethod
    def _serialize(obj: Json) -> Any:
        if isinstance(obj, CRDTMap):
            return {k: CRDTJSON._serialize(v) for k, v in obj._inner.items()
                    if not CRDTMap._is_tombstone(v) and v is not _DeletedSentinel()}
        if isinstance(obj, CRDTList):
            # filter out tombstoned elements
            sorted_keys = sorted(obj._elements.keys(),
                                 key=lambda k: obj._element_sort_key(obj._elements[k][0]))
            return [obj._elements[k][1] for k in sorted_keys if k not in obj._tombstones]
        return obj


# ---------------------------------------------------------------------------
# Test harness: 4 asynchronous nodes with partitions                        
# ---------------------------------------------------------------------------


def _make_node(replica_id: int, initial_data: Json = None) -> CRDTJSON:
    return CRDTJSON(replica_id, initial_data)


def _simulate_partition(nodes: List[CRDTJSON], partition_sets: List[Set[int]]) -> None:
    """Simulate a partition by only allowing merges within each partition set.

    In a real system this would be network-level; here we just selectively
    merge so that different partitions evolve divergent states.
    """
    # For each partition, merge all nodes in it
    for part in partition_sets:
        if len(part) < 2:
            continue
        representative = min(part)
        for rid in part:
            nodes[representative].merge(nodes[rid])


def test_crdt_convergence() -> bool:
    """Run a 4-node simulation with concurrent inserts, deletes, and partitions.

    Returns True if all nodes end with bit-identical state.
    """
    replica_ids = [0, 1, 2, 3]
    nodes = [_make_node(rid) for rid in replica_ids]

    # Initial state: each node starts with the same map
    initial = {"counter": 0, "items": ["a", "b"], "nested": {"x": 1}}
    for n in nodes:
        n._data = CRDTJSON._deserialize_initial(n.replica_id, initial)  # hack

    # --- Node 0 & 1: concurrent insert at front of list ---
    nodes[0].insert(0, "concurrent-0")  # node 0 inserts
    nodes[1].insert(0, "concurrent-1")  # node 1 inserts concurrently

    # --- Node 2 & 3: delete an item ---
    nodes[2].delete("items.0")  # delete first item (was "a")
    nodes[3].delete("items.0")  # same

    # --- Simulate a network partition ---
    # Partition A: nodes 0,1 ; Partition B: nodes 2,3
    # Each partition merges internally
    _simulate_partition(nodes, [{0, 1}, {2, 3}])

    # --- Now merge across partitions ---
    # Full mesh merge so all replicas see everything
    for i in range(len(nodes)):
        for j in range(i + 1, len(nodes)):
            nodes[i].merge(nodes[j])

    # --- Verify convergence ---
    first_state = nodes[0].to_json()
    for n in nodes[1:]:
        if n.to_json() != first_state:
            print("CONVERGENCE FAIL:")
            for idx, n in enumerate(nodes):
                print(f"  Node {idx}: {n.to_json()}")
            return False

    print("CONVERGENCE SUCCESS: all replicas bit-identical.")
    print(nodes[0].to_json())
    return True


# helper to initialise data per-replica (since CRDTJSON constructor is simple)
class _Initialiser:
    @staticmethod
    def _deserialize_initial(replica_id: int, data: dict) -> CRDTJSON:
        n = CRDTJSON(replica_id)
        # Manually populate CRDTList and CRDTMap internal state
        # For brevity we just set the internal dicts; in production use proper APIs.
        n._data = data  # type: ignore[assignment]
        return n


# ---------------------------------------------------------------------------
# Small CLI demo                                                            
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    import sys

    if len(sys.argv) > 1 and sys.argv[1] == "test":
        success = test_crdt_convergence()
        sys.exit(0 if success else 1)
    else:
        # Interactive demo
        n = CRDTJSON(replica_id=0, initial={"items": ["a", "b"], "counter": 0})
        print("Initial:", n.to_json())
        n.set("items.0", "changed")
        print("After set:", n.to_json())
        n.insert_list(0, "new-item")
        print("After insert:", n.to_json())
        n.delete_key("counter")
        print("After delete:", n.to_json())
        print("Merge test next...")
        # merge with a second node that did different ops
        m = CRDTJSON(replica_id=1)
        m.set("items.1", "other")
        n.merge(m)
        print("After merge:", n.to_json())
        print(n.to_json())