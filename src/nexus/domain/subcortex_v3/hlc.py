"""Hybrid Logical Clock (HLC) & causal operation-based CRDT log for offline mesh sync."""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True, order=True)
class HlcTimestamp:
    wall_ms: int
    logical: int
    node_id: str

    def as_dict(self) -> dict[str, Any]:
        return {"wall_ms": self.wall_ms, "logical": self.logical, "node_id": self.node_id}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> HlcTimestamp:
        return cls(
            wall_ms=int(data["wall_ms"]),
            logical=int(data["logical"]),
            node_id=str(data["node_id"]),
        )


class HybridLogicalClock:
    """Monotonic HLC preserving causal order across skewed clocks & air-gapped nodes."""

    def __init__(self, node_id: str) -> None:
        self._node_id = node_id
        self._wall_ms = 0
        self._logical = 0
        self._lock = threading.Lock()

    def _now_ms(self) -> int:
        return int(time.time() * 1000)

    def tick(self) -> HlcTimestamp:
        with self._lock:
            phys = self._now_ms()
            if phys > self._wall_ms:
                self._wall_ms = phys
                self._logical = 0
            else:
                self._logical += 1
            return HlcTimestamp(wall_ms=self._wall_ms, logical=self._logical, node_id=self._node_id)

    def update(self, remote: HlcTimestamp) -> HlcTimestamp:
        with self._lock:
            phys = self._now_ms()
            max_wall = max(phys, self._wall_ms, remote.wall_ms)
            if max_wall == self._wall_ms == remote.wall_ms:
                self._logical = max(self._logical, remote.logical) + 1
            elif max_wall == self._wall_ms:
                self._logical += 1
            elif max_wall == remote.wall_ms:
                self._logical = remote.logical + 1
            else:
                self._logical = 0
            self._wall_ms = max_wall
            return HlcTimestamp(wall_ms=self._wall_ms, logical=self._logical, node_id=self._node_id)


@dataclass(frozen=True)
class CrdtOp:
    op_id: str
    ts: HlcTimestamp
    collection: str
    key: str
    value: Any
    deleted: bool = False
    meta: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {
            "op_id": self.op_id,
            "ts": self.ts.as_dict(),
            "collection": self.collection,
            "key": self.key,
            "value": self.value,
            "deleted": self.deleted,
            "meta": dict(self.meta),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> CrdtOp:
        return cls(
            op_id=str(data["op_id"]),
            ts=HlcTimestamp.from_dict(data["ts"]),
            collection=str(data["collection"]),
            key=str(data["key"]),
            value=data.get("value"),
            deleted=bool(data.get("deleted", False)),
            meta=dict(data.get("meta") or {}),
        )


class CausalCrdtLog:
    """Idempotent, commutative causal operation log converging across disconnected nodes."""

    def __init__(self, node_id: str) -> None:
        self.node_id = node_id
        self._clock = HybridLogicalClock(node_id)
        self._lock = threading.Lock()
        self._ops: dict[str, CrdtOp] = {}
        self._seq = 0

    def append(
        self,
        collection: str,
        key: str,
        value: Any,
        *,
        deleted: bool = False,
        meta: dict[str, Any] | None = None,
    ) -> CrdtOp:
        ts = self._clock.tick()
        with self._lock:
            self._seq += 1
            op = CrdtOp(
                op_id=f"{self.node_id}:{ts.wall_ms}:{ts.logical}:{self._seq}",
                ts=ts,
                collection=collection,
                key=key,
                value=value,
                deleted=deleted,
                meta=dict(meta or {}),
            )
            self._ops[op.op_id] = op
            return op

    def merge(self, remote_ops: list[CrdtOp]) -> int:
        applied = 0
        with self._lock:
            for op in remote_ops:
                if op.op_id in self._ops:
                    continue
                self._ops[op.op_id] = op
                applied += 1
        for op in remote_ops:
            self._clock.update(op.ts)
        return applied

    def delta_since(self, since: HlcTimestamp | None) -> list[CrdtOp]:
        with self._lock:
            ops = [op for op in self._ops.values() if since is None or op.ts > since]
        ops.sort(key=lambda op: (op.ts, op.op_id))
        return ops

    def materialize(self, collection: str) -> dict[str, Any]:
        with self._lock:
            ops = [op for op in self._ops.values() if op.collection == collection]
        ops.sort(key=lambda op: (op.ts, op.op_id))
        state: dict[str, Any] = {}
        for op in ops:
            if op.deleted:
                state.pop(op.key, None)
            else:
                state[op.key] = op.value
        return state

    def stats(self) -> dict[str, Any]:
        with self._lock:
            collections = sorted({op.collection for op in self._ops.values()})
            return {
                "node_id": self.node_id,
                "op_count": len(self._ops),
                "collections": collections,
            }
