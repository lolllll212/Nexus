"""Autonomous Swarm Mesh Protocol: LWW CRDT blackboard + signed capability tickets.

Pure Python standard library only (zero outer-layer imports).
"""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import time
from dataclasses import dataclass
from typing import Any

from nexus.domain.cognitive_wal.wal import CognitiveWal
from nexus.domain.subcortex_v3.hlc import HlcTimestamp, HybridLogicalClock


class SwarmMeshError(ValueError):
    """Base error for swarm mesh verification and CRDT failures."""


class TicketVerificationError(SwarmMeshError):
    """Raised when a capability delegation ticket is invalid, expired, or revoked."""


class TicketAttenuationError(SwarmMeshError):
    """Raised when a derived ticket attempts to widen parent authority."""


def _canonical_json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _sha256_hex(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _sign(body_json: str, secret: bytes) -> str:
    if not secret:
        raise ValueError("signing secret cannot be empty")
    return hmac.new(secret, body_json.encode("utf-8"), hashlib.sha256).hexdigest()


# ── Signed Attenuated Capability Tickets ────────────────────────────────────


@dataclass(frozen=True, slots=True)
class CapabilityTicket:
    """Immutable HMAC-SHA256 signed capability delegation ticket."""

    ticket_id: str
    issuer: str
    subject: str
    tenant_id: str
    allowed_tools: tuple[str, ...]
    max_fuel: int
    max_budget_units: int
    issued_at: float
    expires_at: float
    depth: int
    max_depth: int
    parent_digest: str | None
    signature: str

    def body_json(self) -> str:
        return _canonical_json(
            {
                "ticket_id": self.ticket_id,
                "issuer": self.issuer,
                "subject": self.subject,
                "tenant_id": self.tenant_id,
                "allowed_tools": list(self.allowed_tools),
                "max_fuel": self.max_fuel,
                "max_budget_units": self.max_budget_units,
                "issued_at": self.issued_at,
                "expires_at": self.expires_at,
                "depth": self.depth,
                "max_depth": self.max_depth,
                "parent_digest": self.parent_digest,
            }
        )

    @property
    def digest(self) -> str:
        return _sha256_hex(f"{self.body_json()}:{self.signature}")

    def to_dict(self) -> dict[str, Any]:
        return {
            "ticket_id": self.ticket_id,
            "issuer": self.issuer,
            "subject": self.subject,
            "tenant_id": self.tenant_id,
            "allowed_tools": list(self.allowed_tools),
            "max_fuel": self.max_fuel,
            "max_budget_units": self.max_budget_units,
            "issued_at": self.issued_at,
            "expires_at": self.expires_at,
            "depth": self.depth,
            "max_depth": self.max_depth,
            "parent_digest": self.parent_digest,
            "signature": self.signature,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> CapabilityTicket:
        return cls(
            ticket_id=str(data["ticket_id"]),
            issuer=str(data["issuer"]),
            subject=str(data["subject"]),
            tenant_id=str(data["tenant_id"]),
            allowed_tools=tuple(sorted(set(str(t) for t in data["allowed_tools"]))),
            max_fuel=int(data["max_fuel"]),
            max_budget_units=int(data["max_budget_units"]),
            issued_at=float(data["issued_at"]),
            expires_at=float(data["expires_at"]),
            depth=int(data["depth"]),
            max_depth=int(data["max_depth"]),
            parent_digest=str(data["parent_digest"]) if data.get("parent_digest") is not None else None,
            signature=str(data["signature"]),
        )


class TicketRevocationList:
    """In-memory revocation set for ticket IDs and digests (CRDT-mergeable)."""

    def __init__(self, revoked_ids: set[str] | None = None) -> None:
        self._revoked: set[str] = set(revoked_ids or ())

    def revoke(self, ticket_id: str) -> None:
        self._revoked.add(ticket_id)

    def is_revoked(self, ticket_id: str) -> bool:
        return ticket_id in self._revoked

    def merge(self, other: TicketRevocationList) -> None:
        self._revoked.update(other._revoked)

    def entries(self) -> frozenset[str]:
        return frozenset(self._revoked)


def issue_ticket(
    *,
    issuer: str,
    subject: str,
    tenant_id: str,
    allowed_tools: frozenset[str] | set[str] | tuple[str, ...] | list[str],
    secret: bytes,
    max_fuel: int = 50_000,
    max_budget_units: int = 100,
    ttl_seconds: float = 3600.0,
    max_depth: int = 3,
    issued_at: float | None = None,
    ticket_id: str | None = None,
) -> CapabilityTicket:
    """Issue a signed root delegation ticket."""
    if max_fuel < 0 or max_budget_units < 0 or ttl_seconds <= 0 or max_depth < 0:
        raise ValueError("ticket budgets, TTL, and max_depth must be non-negative (TTL > 0)")
    now = float(time.time() if issued_at is None else issued_at)
    tid = ticket_id or f"tkt_{secrets.token_hex(12)}"
    unsigned = CapabilityTicket(
        ticket_id=tid,
        issuer=issuer,
        subject=subject,
        tenant_id=tenant_id,
        allowed_tools=tuple(sorted(set(str(t) for t in allowed_tools))),
        max_fuel=int(max_fuel),
        max_budget_units=int(max_budget_units),
        issued_at=now,
        expires_at=now + float(ttl_seconds),
        depth=0,
        max_depth=int(max_depth),
        parent_digest=None,
        signature="",
    )
    sig = _sign(unsigned.body_json(), secret)
    return CapabilityTicket(
        ticket_id=unsigned.ticket_id,
        issuer=unsigned.issuer,
        subject=unsigned.subject,
        tenant_id=unsigned.tenant_id,
        allowed_tools=unsigned.allowed_tools,
        max_fuel=unsigned.max_fuel,
        max_budget_units=unsigned.max_budget_units,
        issued_at=unsigned.issued_at,
        expires_at=unsigned.expires_at,
        depth=unsigned.depth,
        max_depth=unsigned.max_depth,
        parent_digest=unsigned.parent_digest,
        signature=sig,
    )


def verify_ticket(
    ticket: CapabilityTicket,
    *,
    secret: bytes,
    now: float | None = None,
    required_tool: str | None = None,
    required_tenant: str | None = None,
    revocations: TicketRevocationList | None = None,
) -> None:
    """Verify signature, expiry, revocation status, tenant, and tool scope."""
    expected_sig = _sign(ticket.body_json(), secret)
    if not hmac.compare_digest(expected_sig, ticket.signature):
        raise TicketVerificationError(f"invalid signature on ticket {ticket.ticket_id!r}")
    if revocations is not None and revocations.is_revoked(ticket.ticket_id):
        raise TicketVerificationError(f"ticket {ticket.ticket_id!r} has been revoked")
    current_time = float(time.time() if now is None else now)
    if current_time > ticket.expires_at:
        raise TicketVerificationError(f"ticket {ticket.ticket_id!r} expired")
    if required_tenant is not None and ticket.tenant_id != required_tenant:
        raise TicketVerificationError(
            f"ticket tenant mismatch: expected {required_tenant!r}, got {ticket.tenant_id!r}"
        )
    if required_tool is not None and required_tool not in ticket.allowed_tools:
        raise TicketVerificationError(f"ticket {ticket.ticket_id!r} does not grant tool {required_tool!r}")


def attenuate_ticket(
    parent: CapabilityTicket,
    *,
    subject: str,
    secret: bytes,
    allowed_tools: frozenset[str] | set[str] | tuple[str, ...] | list[str] | None = None,
    max_fuel: int | None = None,
    max_budget_units: int | None = None,
    expires_at: float | None = None,
    issued_at: float | None = None,
    ticket_id: str | None = None,
) -> CapabilityTicket:
    """Derive a strictly attenuated child ticket linked to ``parent.digest``."""
    now = float(time.time() if issued_at is None else issued_at)
    verify_ticket(parent, secret=secret, now=now)
    if parent.depth >= parent.max_depth:
        raise TicketAttenuationError(f"delegation depth limit ({parent.max_depth}) reached")

    parent_tools = set(parent.allowed_tools)
    child_tools = (
        tuple(sorted(parent_tools))
        if allowed_tools is None
        else tuple(sorted(set(str(t) for t in allowed_tools)))
    )
    if not set(child_tools).issubset(parent_tools):
        extra = sorted(set(child_tools) - parent_tools)
        raise TicketAttenuationError(f"cannot widen allowed_tools with {extra}")

    child_fuel = parent.max_fuel if max_fuel is None else int(max_fuel)
    if child_fuel < 0 or child_fuel > parent.max_fuel:
        raise TicketAttenuationError(f"cannot widen max_fuel ({child_fuel} > {parent.max_fuel})")

    child_budget = parent.max_budget_units if max_budget_units is None else int(max_budget_units)
    if child_budget < 0 or child_budget > parent.max_budget_units:
        raise TicketAttenuationError(
            f"cannot widen max_budget_units ({child_budget} > {parent.max_budget_units})"
        )

    child_exp = parent.expires_at if expires_at is None else float(expires_at)
    if child_exp > parent.expires_at or child_exp < now:
        raise TicketAttenuationError("cannot extend expires_at past parent or into the past")

    tid = ticket_id or f"tkt_{secrets.token_hex(12)}"
    unsigned = CapabilityTicket(
        ticket_id=tid,
        issuer=parent.subject,
        subject=subject,
        tenant_id=parent.tenant_id,
        allowed_tools=child_tools,
        max_fuel=child_fuel,
        max_budget_units=child_budget,
        issued_at=now,
        expires_at=child_exp,
        depth=parent.depth + 1,
        max_depth=parent.max_depth,
        parent_digest=parent.digest,
        signature="",
    )
    sig = _sign(unsigned.body_json(), secret)
    return CapabilityTicket(
        ticket_id=unsigned.ticket_id,
        issuer=unsigned.issuer,
        subject=unsigned.subject,
        tenant_id=unsigned.tenant_id,
        allowed_tools=unsigned.allowed_tools,
        max_fuel=unsigned.max_fuel,
        max_budget_units=unsigned.max_budget_units,
        issued_at=unsigned.issued_at,
        expires_at=unsigned.expires_at,
        depth=unsigned.depth,
        max_depth=unsigned.max_depth,
        parent_digest=unsigned.parent_digest,
        signature=sig,
    )


# ── Content-Addressed LWW CRDT Blackboard ───────────────────────────────────


@dataclass(frozen=True, slots=True)
class MeshEntry:
    """Single CRDT register entry ordered deterministically by ``sort_key``."""

    key: str
    value_json: str
    value_digest: str
    lamport_clock: int
    author: str
    deleted: bool = False
    ticket_digest: str | None = None
    hlc: dict[str, Any] | None = None

    @property
    def sort_key(self) -> tuple[int, str, str, int]:
        return (self.lamport_clock, self.author, self.value_digest, 1 if self.deleted else 0)

    @property
    def value(self) -> Any:
        return None if self.deleted else json.loads(self.value_json)

    @property
    def entry_hash(self) -> str:
        return _sha256_hex(
            _canonical_json(
                {
                    "key": self.key,
                    "value_digest": self.value_digest,
                    "lamport_clock": self.lamport_clock,
                    "author": self.author,
                    "deleted": self.deleted,
                    "ticket_digest": self.ticket_digest,
                }
            )
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "value_json": self.value_json,
            "value_digest": self.value_digest,
            "lamport_clock": self.lamport_clock,
            "author": self.author,
            "deleted": self.deleted,
            "ticket_digest": self.ticket_digest,
            "hlc": dict(self.hlc) if self.hlc is not None else None,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> MeshEntry:
        raw_hlc = data.get("hlc")
        return cls(
            key=str(data["key"]),
            value_json=str(data["value_json"]),
            value_digest=str(data["value_digest"]),
            lamport_clock=int(data["lamport_clock"]),
            author=str(data["author"]),
            deleted=bool(data.get("deleted", False)),
            ticket_digest=str(data["ticket_digest"]) if data.get("ticket_digest") is not None else None,
            hlc=dict(raw_hlc) if isinstance(raw_hlc, dict) else None,
        )


class CrdtBlackboard:
    """Order-independent LWW-Element-Set blackboard unified with HLC envelopes and CognitiveWal."""

    def __init__(
        self,
        node_id: str,
        *,
        wal: CognitiveWal | None = None,
        tenant_id: str = "default",
    ) -> None:
        if not node_id or not node_id.strip():
            raise ValueError("node_id cannot be empty")
        self.node_id = node_id
        self._tenant_id = tenant_id
        self._wal = wal
        self._hlc = HybridLogicalClock(node_id)
        self._clock = 0
        self._entries: dict[str, MeshEntry] = {}

    @property
    def hlc(self) -> HybridLogicalClock:
        return self._hlc

    @property
    def wal(self) -> CognitiveWal | None:
        return self._wal

    @property
    def clock(self) -> int:
        return self._clock

    def put(
        self,
        key: str,
        value: Any,
        *,
        author: str | None = None,
        ticket: CapabilityTicket | None = None,
        secret: bytes | None = None,
        required_tool: str = "blackboard:write",
        now: float | None = None,
        revocations: TicketRevocationList | None = None,
    ) -> MeshEntry:
        """Write ``value`` to ``key``, optionally gated by a signed ticket."""
        if ticket is not None:
            if secret is None:
                raise TicketVerificationError("secret is required to verify capability ticket")
            verify_ticket(
                ticket, secret=secret, now=now, required_tool=required_tool, revocations=revocations
            )
        self._clock += 1
        hlc_ts = self._hlc.tick()
        value_json = _canonical_json(value)
        entry = MeshEntry(
            key=key,
            value_json=value_json,
            value_digest=_sha256_hex(value_json),
            lamport_clock=self._clock,
            author=author or self.node_id,
            deleted=False,
            ticket_digest=ticket.digest if ticket is not None else None,
            hlc=hlc_ts.as_dict(),
        )
        self._apply(entry)
        self._record_wal("blackboard.put", entry)
        return entry

    def delete(self, key: str, *, author: str | None = None) -> MeshEntry:
        """Write a LWW tombstone for ``key`` so deletions replicate cleanly."""
        self._clock += 1
        hlc_ts = self._hlc.tick()
        tombstone_json = "null"
        entry = MeshEntry(
            key=key,
            value_json=tombstone_json,
            value_digest=_sha256_hex(f"tombstone:{key}:{self._clock}"),
            lamport_clock=self._clock,
            author=author or self.node_id,
            deleted=True,
            hlc=hlc_ts.as_dict(),
        )
        self._apply(entry)
        self._record_wal("blackboard.delete", entry)
        return entry

    def _record_wal(self, kind: str, entry: MeshEntry) -> None:
        if self._wal is None:
            return
        self._wal.append(
            kind,
            entry.to_dict(),
            tenant_id=self._tenant_id,
            proof_digest=entry.entry_hash,
            proof_status="verified",
        )

    def _apply(self, incoming: MeshEntry) -> bool:
        if incoming.lamport_clock > self._clock:
            self._clock = incoming.lamport_clock
        if incoming.hlc is not None:
            try:
                self._hlc.update(HlcTimestamp.from_dict(incoming.hlc))
            except Exception:
                pass
        existing = self._entries.get(incoming.key)
        if existing is None or incoming.sort_key > existing.sort_key:
            self._entries[incoming.key] = incoming
            return True
        return False

    def get(self, key: str, default: Any = None) -> Any:
        entry = self._entries.get(key)
        if entry is None or entry.deleted:
            return default
        return entry.value

    def items(self) -> dict[str, Any]:
        """Return all live (non-deleted) key/value pairs sorted by key."""
        return {k: self._entries[k].value for k in sorted(self._entries) if not self._entries[k].deleted}

    def merge(self, other: CrdtBlackboard) -> None:
        """Merge another peer's blackboard deterministically (ACI) and log updates to WAL."""
        for entry in other._entries.values():
            if self._apply(entry):
                self._record_wal("blackboard.merge", entry)

    @classmethod
    def replay_from_wal(
        cls,
        node_id: str,
        wal: CognitiveWal,
        *,
        tenant_id: str | None = None,
        upto_seq: int | None = None,
    ) -> CrdtBlackboard:
        """Reconstruct a blackboard deterministically from CognitiveWal entries."""
        board = cls(node_id, tenant_id=tenant_id or "default")

        def _reduce(state: CrdtBlackboard, wal_entry: Any) -> CrdtBlackboard:
            if wal_entry.kind in {"blackboard.put", "blackboard.delete", "blackboard.merge"}:
                state._apply(MeshEntry.from_dict(wal_entry.payload))
            return state

        return wal.replay_state(_reduce, initial=board, upto_seq=upto_seq, tenant_id=tenant_id)

    def state_digest(self) -> str:
        """Canonical SHA-256 digest over all live entries and tombstones."""
        summary = [(k, self._entries[k].entry_hash) for k in sorted(self._entries)]
        return _sha256_hex(_canonical_json(summary))

    def to_dict(self) -> dict[str, Any]:
        return {
            "node_id": self.node_id,
            "clock": self._clock,
            "entries": [self._entries[k].to_dict() for k in sorted(self._entries)],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> CrdtBlackboard:
        board = cls(str(data["node_id"]))
        board._clock = int(data.get("clock", 0))
        for raw in data.get("entries", []):
            board._apply(MeshEntry.from_dict(raw))
        return board
