"""Unit tests for the SMT-backed Cognitive WAL invariant gate."""

from __future__ import annotations

import pytest

from nexus.application.analysis import smt_wal_gate
from nexus.application.analysis.smt import SMT_AVAILABLE, SmtReport
from nexus.application.analysis.smt_wal_gate import append_with_smt_proof, make_smt_wal_gate
from nexus.domain.cognitive_wal import CognitiveWal, InvariantRejectedError

SAFE_CODE = """
def ratio(a, b):
    if b == 0:
        return 0
    return a / b
"""

UNSAFE_CODE = """
def ratio(a, b):
    return a / b
"""


def test_non_code_entries_pass_without_smt() -> None:
    wal = CognitiveWal(invariant_checker=make_smt_wal_gate())
    entry = wal.append("observation", {"text": "all good"}, ts=1.0)
    assert entry.proof_status == "verified"
    assert wal.verify_chain() == (True, None)

    entry2, report = append_with_smt_proof(CognitiveWal(), "observation", {"text": "plain"}, ts=2.0)
    assert report is None
    assert entry2.proof_status == "unverified"


@pytest.mark.skipif(not SMT_AVAILABLE, reason="z3-solver not installed")
def test_smt_gate_accepts_proved_and_rejects_unguarded_division() -> None:
    wal = CognitiveWal(invariant_checker=make_smt_wal_gate())
    ok_entry = wal.append("code_patch", {"path": "safe.py", "code": SAFE_CODE}, ts=1.0)
    assert ok_entry.proof_status == "verified"

    with pytest.raises(InvariantRejectedError, match="SMT rejected unsafe.py"):
        wal.append("code_patch", {"path": "unsafe.py", "code": UNSAFE_CODE}, ts=2.0)
    assert len(wal) == 1

    e2, report = append_with_smt_proof(wal, "tool_code", {"path": "safe2.py", "code": SAFE_CODE}, ts=3.0)
    assert report is not None and report.clean and report.available
    assert e2.proof_status == "verified"
    assert e2.proof_digest is not None
    assert wal.verify_chain() == (True, None)


def test_missing_code_field_rejected() -> None:
    wal = CognitiveWal(invariant_checker=make_smt_wal_gate())
    with pytest.raises(InvariantRejectedError, match="non-empty string field 'code'"):
        wal.append("code_patch", {"path": "empty.py"}, ts=1.0)


def test_unavailable_prover_never_fakes_verified_status(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_prove(path: str, source: str, *, timeout_ms: int = 1500) -> SmtReport:
        return SmtReport(path=path, available=False, note="z3 missing")

    monkeypatch.setattr(smt_wal_gate, "prove_source", fake_prove)
    wal = CognitiveWal()

    entry, report = append_with_smt_proof(
        wal,
        "code_patch",
        {"path": "a.py", "code": SAFE_CODE},
        ts=1.0,
        fail_closed=False,
    )
    assert report is not None and not report.available
    assert entry.proof_status == "unverified"

    with pytest.raises(InvariantRejectedError, match="unavailable"):
        append_with_smt_proof(
            wal,
            "code_patch",
            {"path": "b.py", "code": SAFE_CODE},
            ts=2.0,
            fail_closed=True,
        )
