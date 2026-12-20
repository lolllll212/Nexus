"""Unit tests for Phase 3 Proof-Carrying Memory & Cognitive WAL."""

from __future__ import annotations

import json
from dataclasses import replace

import pytest

from nexus.domain.cognitive_wal import (
    GENESIS_HASH,
    CognitiveWal,
    InvariantRejectedError,
    WalEntry,
    WalIntegrityError,
)


def _positive_amount_gate(kind: str, payload: dict) -> tuple[bool, str | None]:
    if kind == "delta" and payload.get("amount", 0) < 0:
        return False, "negative delta rejected"
    return True, None


def test_empty_wal_and_append_immutability() -> None:
    wal = CognitiveWal()
    assert len(wal) == 0
    assert wal.head_hash == GENESIS_HASH
    assert wal.merkle_root() == GENESIS_HASH
    assert wal.verify_chain() == (True, None)

    src_payload = {"note": "initial", "nested": {"k": 1}}
    e0 = wal.append("mem", src_payload, tenant_id="t1", ts=100.0)
    src_payload["note"] = "MUTATED"
    src_payload["nested"]["k"] = 999

    assert e0.seq == 0
    assert e0.prev_hash == GENESIS_HASH
    assert e0.payload == {"note": "initial", "nested": {"k": 1}}
    assert wal.verify_chain() == (True, None)


def test_invariant_gate_and_refuted_rejection() -> None:
    wal = CognitiveWal(invariant_checker=_positive_amount_gate)
    e0 = wal.append("delta", {"amount": 25}, ts=1.0)
    assert e0.proof_status == "verified"
    assert e0.proof_digest is not None

    with pytest.raises(InvariantRejectedError, match="negative delta"):
        wal.append("delta", {"amount": -5}, ts=2.0)
    assert len(wal) == 1

    with pytest.raises(InvariantRejectedError, match="refuted"):
        wal.append("delta", {"amount": 10}, proof_status="refuted", ts=3.0)
    assert len(wal) == 1


@pytest.mark.parametrize("count", [1, 2, 3, 5, 8])
def test_merkle_inclusion_proofs_for_even_and_odd_sizes(count: int) -> None:
    wal = CognitiveWal()
    for i in range(count):
        wal.append("event", {"idx": i}, ts=float(i))
    root = wal.merkle_root()

    for seq in range(count):
        entry = wal.entries[seq]
        proof = wal.proof_for(seq)
        assert CognitiveWal.verify_merkle_proof(entry.entry_hash, proof, root) is True
        assert CognitiveWal.verify_merkle_proof("f" * 64, proof, root) is False
        assert CognitiveWal.verify_merkle_proof(entry.entry_hash, proof, "a" * 64) is False

    with pytest.raises(IndexError):
        wal.proof_for(count)


def test_time_travel_replay_and_tenant_scoping() -> None:
    wal = CognitiveWal()
    wal.append("add", {"n": 10}, tenant_id="t1", ts=1.0)
    wal.append("add", {"n": 99}, tenant_id="t2", ts=2.0)
    wal.append("add", {"n": 5}, tenant_id="t1", ts=3.0)
    wal.append("mul", {"n": 2}, tenant_id="t1", ts=4.0)

    def reducer(state: int, entry: WalEntry) -> int:
        if entry.kind == "add":
            return state + int(entry.payload["n"])
        if entry.kind == "mul":
            return state * int(entry.payload["n"])
        return state

    assert wal.replay_state(reducer, initial=0, upto_seq=0, tenant_id="t1") == 10
    assert wal.replay_state(reducer, initial=0, upto_seq=2, tenant_id="t1") == 15
    assert wal.replay_state(reducer, initial=0, tenant_id="t1") == 30
    assert wal.replay_state(reducer, initial=0, tenant_id="t2") == 99


def test_jsonl_roundtrip_and_tamper_detection() -> None:
    wal = CognitiveWal()
    wal.append("obs", {"msg": "a"}, ts=10.0)
    wal.append("obs", {"msg": "b"}, ts=11.0)
    wal.append("obs", {"msg": "c"}, ts=12.0)

    text = wal.to_jsonl()
    restored = CognitiveWal.from_jsonl(text)
    assert restored.entries == wal.entries
    assert restored.merkle_root() == wal.merkle_root()

    # Tamper with payload inside serialized JSONL.
    lines = text.splitlines()
    tampered = json.loads(lines[1])
    tampered["payload_json"] = json.dumps({"msg": "evil"}, sort_keys=True, separators=(",", ":"))
    lines[1] = json.dumps(tampered)
    with pytest.raises(WalIntegrityError, match="hash mismatch"):
        CognitiveWal.from_jsonl("\n".join(lines))

    # Mutate in-memory entry sequence or back-link.
    wal._entries[1] = replace(wal._entries[1], prev_hash="b" * 64)
    ok, err = wal.verify_chain()
    assert ok is False
    assert err is not None and "broken prev_hash" in err
