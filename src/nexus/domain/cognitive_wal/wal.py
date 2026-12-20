"""Proof-Carrying Memory & Cognitive Write-Ahead Log (WAL).

Pure Python stdlib domain engine providing:
- append-only SHA-256 hash-chained entries with immutable canonical JSON payloads;
- pre-write invariant verification hook (rejects ``REFUTED`` / failing predicates);
- O(log N) binary Merkle root and inclusion proofs for compact cross-node audit;
- deterministic time-travel state reconstruction via ``replay_state()``;
- tamper-evident JSONL serialization and verification on load.
"""

from __future__ import annotations

import hashlib
import json
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal

GENESIS_HASH = "0" * 64
ProofStatus = Literal["unverified", "verified", "refuted"]
InvariantChecker = Callable[[str, dict[str, Any]], tuple[bool, str | None]]
StateReducer = Callable[[Any, "WalEntry"], Any]


class WalIntegrityError(ValueError):
    """Raised when hash chain, sequence number, or JSONL payload fails verification."""


class InvariantRejectedError(ValueError):
    """Raised when an invariant or proof gate rejects a proposed WAL append."""


def _canonical_json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _sha256_hex(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _hash_pair(left: str, right: str) -> str:
    return _sha256_hex(f"{left}:{right}")


def _compute_entry_hash(
    *,
    seq: int,
    ts: float,
    kind: str,
    tenant_id: str,
    payload_json: str,
    prev_hash: str,
    proof_digest: str | None,
    proof_status: str,
) -> str:
    body = _canonical_json(
        {
            "seq": seq,
            "ts": ts,
            "kind": kind,
            "tenant_id": tenant_id,
            "payload_json": payload_json,
            "prev_hash": prev_hash,
            "proof_digest": proof_digest,
            "proof_status": proof_status,
        }
    )
    return _sha256_hex(body)


@dataclass(frozen=True, slots=True)
class WalEntry:
    """Immutable hash-chained cognitive WAL record."""

    seq: int
    ts: float
    kind: str
    tenant_id: str
    payload_json: str
    prev_hash: str
    entry_hash: str
    proof_digest: str | None = None
    proof_status: ProofStatus = "unverified"

    @property
    def payload(self) -> dict[str, Any]:
        """Return a fresh decoded copy of the immutable entry payload."""
        decoded = json.loads(self.payload_json)
        return dict(decoded) if isinstance(decoded, dict) else {"value": decoded}

    def to_dict(self) -> dict[str, Any]:
        return {
            "seq": self.seq,
            "ts": self.ts,
            "kind": self.kind,
            "tenant_id": self.tenant_id,
            "payload_json": self.payload_json,
            "prev_hash": self.prev_hash,
            "entry_hash": self.entry_hash,
            "proof_digest": self.proof_digest,
            "proof_status": self.proof_status,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> WalEntry:
        status = str(data.get("proof_status", "unverified"))
        if status not in ("unverified", "verified", "refuted"):
            raise WalIntegrityError(f"invalid proof_status {status!r}")
        return cls(
            seq=int(data["seq"]),
            ts=float(data["ts"]),
            kind=str(data["kind"]),
            tenant_id=str(data.get("tenant_id", "default")),
            payload_json=str(data["payload_json"]),
            prev_hash=str(data["prev_hash"]),
            entry_hash=str(data["entry_hash"]),
            proof_digest=str(data["proof_digest"]) if data.get("proof_digest") is not None else None,
            proof_status=status,  # type: ignore[arg-type]
        )


def _merkle_levels(leaves: list[str]) -> list[list[str]]:
    if not leaves:
        return [[GENESIS_HASH]]
    levels: list[list[str]] = [list(leaves)]
    current = list(leaves)
    while len(current) > 1:
        next_level: list[str] = []
        for idx in range(0, len(current), 2):
            left = current[idx]
            right = current[idx + 1] if idx + 1 < len(current) else left
            next_level.append(_hash_pair(left, right))
        levels.append(next_level)
        current = next_level
    return levels


class CognitiveWal:
    """Append-only proof-carrying memory WAL with Merkle proofs and time-travel replay."""

    def __init__(self, *, invariant_checker: InvariantChecker | None = None) -> None:
        self._entries: list[WalEntry] = []
        self._invariant_checker = invariant_checker

    def __len__(self) -> int:
        return len(self._entries)

    @property
    def entries(self) -> tuple[WalEntry, ...]:
        return tuple(self._entries)

    @property
    def head_hash(self) -> str:
        return self._entries[-1].entry_hash if self._entries else GENESIS_HASH

    def append(
        self,
        kind: str,
        payload: dict[str, Any],
        *,
        tenant_id: str = "default",
        ts: float | None = None,
        proof_digest: str | None = None,
        proof_status: ProofStatus = "unverified",
        invariant: InvariantChecker | None = None,
    ) -> WalEntry:
        """Validate invariants and append an immutable, hash-chained entry."""
        if not kind or not kind.strip():
            raise ValueError("WAL entry kind cannot be empty")
        if proof_status == "refuted":
            raise InvariantRejectedError(f"cannot append refuted entry for kind {kind!r}")

        payload_copy = dict(payload)
        checker = invariant if invariant is not None else self._invariant_checker
        if checker is not None:
            ok, reason = checker(kind, payload_copy)
            if not ok:
                raise InvariantRejectedError(reason or f"invariant rejected WAL entry {kind!r}")
            if proof_status == "unverified":
                proof_status = "verified"

        payload_json = _canonical_json(payload_copy)
        computed_proof_digest = (
            proof_digest
            if proof_digest is not None
            else (_sha256_hex(f"proof:{kind}:{payload_json}") if proof_status == "verified" else None)
        )
        seq = len(self._entries)
        timestamp = float(time.time() if ts is None else ts)
        prev_hash = self.head_hash
        entry_hash = _compute_entry_hash(
            seq=seq,
            ts=timestamp,
            kind=kind,
            tenant_id=tenant_id,
            payload_json=payload_json,
            prev_hash=prev_hash,
            proof_digest=computed_proof_digest,
            proof_status=proof_status,
        )
        entry = WalEntry(
            seq=seq,
            ts=timestamp,
            kind=kind,
            tenant_id=tenant_id,
            payload_json=payload_json,
            prev_hash=prev_hash,
            entry_hash=entry_hash,
            proof_digest=computed_proof_digest,
            proof_status=proof_status,
        )
        self._entries.append(entry)
        return entry

    def verify_chain(self) -> tuple[bool, str | None]:
        """Recompute and verify every sequence number, back-link, and entry digest."""
        expected_prev = GENESIS_HASH
        for expected_seq, entry in enumerate(self._entries):
            if entry.seq != expected_seq:
                return False, f"sequence mismatch at index {expected_seq}: got {entry.seq}"
            if entry.prev_hash != expected_prev:
                return False, f"broken prev_hash link at seq {entry.seq}"
            recomputed = _compute_entry_hash(
                seq=entry.seq,
                ts=entry.ts,
                kind=entry.kind,
                tenant_id=entry.tenant_id,
                payload_json=entry.payload_json,
                prev_hash=entry.prev_hash,
                proof_digest=entry.proof_digest,
                proof_status=entry.proof_status,
            )
            if entry.entry_hash != recomputed:
                return False, f"entry hash mismatch at seq {entry.seq}"
            expected_prev = entry.entry_hash
        return True, None

    def merkle_root(self) -> str:
        """Compute the deterministic binary SHA-256 Merkle root of the WAL."""
        leaves = [entry.entry_hash for entry in self._entries]
        return _merkle_levels(leaves)[-1][0]

    def proof_for(self, seq: int) -> list[tuple[Literal["left", "right"], str]]:
        """Generate an O(log N) Merkle inclusion proof for entry ``seq``."""
        if seq < 0 or seq >= len(self._entries):
            raise IndexError(f"WAL sequence {seq} out of range (len={len(self._entries)})")
        levels = _merkle_levels([entry.entry_hash for entry in self._entries])
        proof: list[tuple[Literal["left", "right"], str]] = []
        idx = seq
        for level in levels[:-1]:
            if idx % 2 == 0:
                sibling = level[idx + 1] if idx + 1 < len(level) else level[idx]
                proof.append(("right", sibling))
            else:
                proof.append(("left", level[idx - 1]))
            idx //= 2
        return proof

    @staticmethod
    def verify_merkle_proof(
        entry_hash: str,
        proof: list[tuple[Literal["left", "right"], str]],
        expected_root: str,
    ) -> bool:
        """Verify that ``entry_hash`` belongs to ``expected_root`` via ``proof``."""
        current = entry_hash
        for side, sibling in proof:
            if side == "right":
                current = _hash_pair(current, sibling)
            elif side == "left":
                current = _hash_pair(sibling, current)
            else:
                return False
        return current == expected_root

    def slice_upto(self, seq: int, *, tenant_id: str | None = None) -> tuple[WalEntry, ...]:
        """Return entries with ``entry.seq <= seq``, optionally filtered by tenant."""
        if seq < 0:
            return ()
        upper = min(seq + 1, len(self._entries))
        items = self._entries[:upper]
        if tenant_id is not None:
            items = [entry for entry in items if entry.tenant_id == tenant_id]
        return tuple(items)

    def replay_state(
        self,
        reducer: StateReducer,
        *,
        initial: Any = None,
        upto_seq: int | None = None,
        tenant_id: str | None = None,
    ) -> Any:
        """Reconstruct state deterministically up to ``upto_seq`` (time-travel)."""
        state = initial
        target = (len(self._entries) - 1) if upto_seq is None else upto_seq
        for entry in self.slice_upto(target, tenant_id=tenant_id):
            state = reducer(state, entry)
        return state

    def to_jsonl(self) -> str:
        """Export the full WAL as deterministic newline-delimited JSON."""
        return "\n".join(_canonical_json(entry.to_dict()) for entry in self._entries)

    @classmethod
    def from_jsonl(
        cls,
        text: str,
        *,
        invariant_checker: InvariantChecker | None = None,
    ) -> CognitiveWal:
        """Load a WAL from JSONL and verify full hash-chain integrity."""
        wal = cls(invariant_checker=invariant_checker)
        for line_no, raw in enumerate(text.splitlines(), start=1):
            stripped = raw.strip()
            if not stripped:
                continue
            try:
                data = json.loads(stripped)
            except json.JSONDecodeError as exc:
                raise WalIntegrityError(f"invalid JSON at line {line_no}: {exc}") from exc
            if not isinstance(data, dict):
                raise WalIntegrityError(f"expected object at line {line_no}")
            wal._entries.append(WalEntry.from_dict(data))
        ok, error = wal.verify_chain()
        if not ok:
            raise WalIntegrityError(error or "WAL integrity check failed")
        return wal
