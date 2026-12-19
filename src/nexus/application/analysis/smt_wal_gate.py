"""SMT-backed invariant write gate connecting ``smt.py`` to ``CognitiveWal``.

Follows the prover's honesty rule:
- Only records ``proof_status="verified"`` when Z3 actually ran and returned
  ``clean`` (zero unproved obligations).
- When Z3 is unavailable, records ``"unverified"`` (never fakes a proof) unless
  ``fail_closed=True`` is explicitly requested.
- When an unproved division-by-zero obligation is detected (with optional
  counterexample), raises ``InvariantRejectedError`` before the WAL changes.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

from nexus.application.analysis.smt import DEFAULT_TIMEOUT_MS, SmtReport, prove_source
from nexus.domain.cognitive_wal import (
    CognitiveWal,
    InvariantChecker,
    InvariantRejectedError,
    ProofStatus,
    WalEntry,
)

DEFAULT_CODE_KINDS: frozenset[str] = frozenset({"code_patch", "tool_code", "memory_code", "python_module"})


def report_proof_digest(report: SmtReport) -> str:
    """Compute a deterministic SHA-256 digest over an ``SmtReport``."""
    canonical = json.dumps(report.as_dict(), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def make_smt_wal_gate(
    *,
    code_kinds: frozenset[str] = DEFAULT_CODE_KINDS,
    fail_closed: bool = False,
    timeout_ms: int = DEFAULT_TIMEOUT_MS,
) -> InvariantChecker:
    """Create an ``InvariantChecker`` that runs Z3 arithmetic proofs on code entries."""

    def _check(kind: str, payload: dict[str, Any]) -> tuple[bool, str | None]:
        if kind not in code_kinds:
            return True, None
        source = payload.get("code")
        if not isinstance(source, str) or not source.strip():
            return False, f"WAL entry {kind!r} requires non-empty string field 'code'"
        path = str(payload.get("path") or f"<wal:{kind}>")
        report = prove_source(path, source, timeout_ms=timeout_ms)
        if not report.available:
            if fail_closed:
                return False, f"SMT prover unavailable for {path} (fail_closed=True)"
            return True, None
        if not report.clean:
            first = report.unproved[0]
            ce = dict(first.counterexample)
            suffix = f" counterexample={ce}" if ce else ""
            return False, f"SMT rejected {path}: {first.detail}{suffix}"
        return True, None

    return _check


def append_with_smt_proof(
    wal: CognitiveWal,
    kind: str,
    payload: dict[str, Any],
    *,
    tenant_id: str = "default",
    ts: float | None = None,
    code_kinds: frozenset[str] = DEFAULT_CODE_KINDS,
    fail_closed: bool = False,
    timeout_ms: int = DEFAULT_TIMEOUT_MS,
) -> tuple[WalEntry, SmtReport | None]:
    """Run ``prove_source()`` on code entries and append honestly tagged proof metadata."""
    if kind not in code_kinds:
        entry = wal.append(kind, payload, tenant_id=tenant_id, ts=ts)
        return entry, None

    source = payload.get("code")
    if not isinstance(source, str) or not source.strip():
        raise InvariantRejectedError(f"WAL entry {kind!r} requires non-empty string field 'code'")

    path = str(payload.get("path") or f"<wal:{kind}>")
    report = prove_source(path, source, timeout_ms=timeout_ms)
    if not report.available:
        if fail_closed:
            raise InvariantRejectedError(f"SMT prover unavailable for {path} (fail_closed=True)")
        entry = wal.append(
            kind,
            payload,
            tenant_id=tenant_id,
            ts=ts,
            proof_digest=report_proof_digest(report),
            proof_status="unverified",
        )
        return entry, report

    if not report.clean:
        first = report.unproved[0]
        ce = dict(first.counterexample)
        suffix = f" counterexample={ce}" if ce else ""
        raise InvariantRejectedError(f"SMT rejected {path}: {first.detail}{suffix}")

    status: ProofStatus = "verified"
    entry = wal.append(
        kind,
        payload,
        tenant_id=tenant_id,
        ts=ts,
        proof_digest=report_proof_digest(report),
        proof_status=status,
    )
    return entry, report
