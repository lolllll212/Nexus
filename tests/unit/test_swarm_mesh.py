"""Unit tests for Phase 3 Autonomous Swarm Mesh CRDT and signed delegation tickets."""

from __future__ import annotations

from dataclasses import replace

import pytest

from nexus.domain.swarm_mesh import (
    CapabilityTicket,
    CrdtBlackboard,
    TicketAttenuationError,
    TicketRevocationList,
    TicketVerificationError,
    attenuate_ticket,
    issue_ticket,
    verify_ticket,
)

SECRET = b"swarm-mesh-test-signing-secret-32b"


def test_ticket_issue_attenuate_verify_and_roundtrip() -> None:
    root = issue_ticket(
        issuer="ceo",
        subject="leader",
        tenant_id="acme",
        allowed_tools=["read_file", "grep", "edit_file", "blackboard:write"],
        secret=SECRET,
        max_fuel=100_000,
        max_budget_units=50,
        ttl_seconds=600.0,
        max_depth=2,
        issued_at=1_000.0,
    )
    verify_ticket(root, secret=SECRET, now=1_100.0, required_tool="edit_file", required_tenant="acme")

    child = attenuate_ticket(
        root,
        subject="worker-1",
        secret=SECRET,
        allowed_tools=["read_file", "blackboard:write"],
        max_fuel=25_000,
        max_budget_units=10,
        expires_at=1_300.0,
        issued_at=1_100.0,
    )
    assert child.depth == 1
    assert child.parent_digest == root.digest
    verify_ticket(child, secret=SECRET, now=1_200.0, required_tool="read_file", required_tenant="acme")

    rebuilt = CapabilityTicket.from_dict(child.to_dict())
    assert rebuilt == child
    assert rebuilt.digest == child.digest

    grandchild = attenuate_ticket(
        child,
        subject="subworker-a",
        secret=SECRET,
        allowed_tools=["read_file"],
        issued_at=1_150.0,
    )
    assert grandchild.depth == 2
    with pytest.raises(TicketAttenuationError, match="depth limit"):
        attenuate_ticket(grandchild, subject="too-deep", secret=SECRET, issued_at=1_160.0)


def test_ticket_widening_tampering_expiry_and_revocation() -> None:
    root = issue_ticket(
        issuer="ceo",
        subject="leader",
        tenant_id="acme",
        allowed_tools=["read_file"],
        secret=SECRET,
        max_fuel=10_000,
        max_budget_units=20,
        ttl_seconds=100.0,
        max_depth=2,
        issued_at=100.0,
    )
    with pytest.raises(TicketAttenuationError, match="allowed_tools"):
        attenuate_ticket(
            root, subject="w", secret=SECRET, allowed_tools=["read_file", "run_shell"], issued_at=110.0
        )
    with pytest.raises(TicketAttenuationError, match="max_fuel"):
        attenuate_ticket(root, subject="w", secret=SECRET, max_fuel=10_001, issued_at=110.0)
    with pytest.raises(TicketAttenuationError, match="max_budget_units"):
        attenuate_ticket(root, subject="w", secret=SECRET, max_budget_units=25, issued_at=110.0)
    with pytest.raises(TicketAttenuationError, match="expires_at"):
        attenuate_ticket(root, subject="w", secret=SECRET, expires_at=250.0, issued_at=110.0)

    forged = replace(root, allowed_tools=("read_file", "run_shell"))
    with pytest.raises(TicketVerificationError, match="invalid signature"):
        verify_ticket(forged, secret=SECRET, now=110.0)

    with pytest.raises(TicketVerificationError, match="expired"):
        verify_ticket(root, secret=SECRET, now=201.0)

    with pytest.raises(TicketVerificationError, match="tenant mismatch"):
        verify_ticket(root, secret=SECRET, now=110.0, required_tenant="other")

    with pytest.raises(TicketVerificationError, match="does not grant"):
        verify_ticket(root, secret=SECRET, now=110.0, required_tool="edit_file")

    rev_a = TicketRevocationList()
    rev_b = TicketRevocationList()
    rev_a.revoke(root.ticket_id)
    rev_b.merge(rev_a)
    with pytest.raises(TicketVerificationError, match="revoked"):
        verify_ticket(root, secret=SECRET, now=110.0, revocations=rev_b)


def test_crdt_blackboard_convergence_tombstones_and_ticket_gate() -> None:
    a = CrdtBlackboard("alpha")
    b = CrdtBlackboard("beta")
    c = CrdtBlackboard("gamma")

    tkt = issue_ticket(
        issuer="leader",
        subject="alpha",
        tenant_id="acme",
        allowed_tools=["blackboard:write"],
        secret=SECRET,
        issued_at=10.0,
    )
    a.put("plan", {"step": 1}, ticket=tkt, secret=SECRET, now=20.0)
    b.put("plan", {"step": 2})  # same Lamport clock=1; tie breaks deterministically by author/digest
    b.put("note", "from-beta")  # clock=2
    c.put("temp", 123)
    c.delete("temp")  # clock=2 tombstone

    # Merge in opposite orders: (a + b) + c vs (c + b) + a must match identically.
    order_1 = CrdtBlackboard.from_dict(a.to_dict())
    order_1.merge(b)
    order_1.merge(c)
    # Idempotence: merging again does not change state digest.
    digest_once = order_1.state_digest()
    order_1.merge(b)
    order_1.merge(c)
    assert order_1.state_digest() == digest_once

    order_2 = CrdtBlackboard.from_dict(c.to_dict())
    order_2.merge(b)
    order_2.merge(a)
    assert order_2.state_digest() == order_1.state_digest()
    assert order_2.items() == order_1.items()
    assert order_2.get("temp") is None
    assert order_2.get("note") == "from-beta"

    bad_tkt = issue_ticket(
        issuer="leader",
        subject="alpha",
        tenant_id="acme",
        allowed_tools=["read_file"],
        secret=SECRET,
        issued_at=10.0,
    )
    with pytest.raises(TicketVerificationError, match="blackboard:write"):
        a.put("forbidden", True, ticket=bad_tkt, secret=SECRET, now=20.0)
