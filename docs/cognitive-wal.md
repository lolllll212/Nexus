# Proof-Carrying Memory & Cognitive WAL

The Cognitive Write-Ahead Log (`src/nexus/domain/cognitive_wal/`) is a pure-stdlib,
append-only memory/event log built for tamper-evident auditing, SMT/invariant
write gating, and deterministic time-travel replay.

## Guarantees

1. **Immutable Hash-Chained Entries (`WalEntry`)**: Payloads are stored as canonical
   sorted-key JSON strings (`payload_json`), so mutating a caller's dictionary
   after `append()` cannot alter historical records. Each record links to
   `prev_hash` starting at `GENESIS_HASH` (`"0" * 64`).
2. **Pre-Write Invariant Gate**: Supplying an `invariant_checker` callable (such
   as an SMT arithmetic check or policy predicate) rejects invalid writes with
   `InvariantRejectedError` before the WAL changes, and refuses any entry marked
   `proof_status="refuted"`.
3. **O(log N) Merkle Inclusion Proofs**: `wal.merkle_root()` and
   `wal.proof_for(seq)` let peers or auditors verify membership of a single entry
   via `CognitiveWal.verify_merkle_proof(entry_hash, proof, expected_root)`
   without transferring the full log.
4. **Time-Travel Replay**: `wal.replay_state(reducer, initial=..., upto_seq=..., tenant_id=...)`
   reconstructs deterministic tenant-scoped state at any historical sequence number.
5. **Tamper-Evident JSONL Persistence**: `wal.to_jsonl()` / `CognitiveWal.from_jsonl()`
   recomputes and verifies every sequence number, back-link, and digest on load,
   raising `WalIntegrityError` on any corrupted byte.

## Example

```python
from nexus.domain.cognitive_wal import CognitiveWal

def non_negative_balance(kind: str, payload: dict) -> tuple[bool, str | None]:
    if kind == "credit" and payload.get("amount", 0) < 0:
        return False, "amount must be non-negative"
    return True, None

wal = CognitiveWal(invariant_checker=non_negative_balance)
e0 = wal.append("credit", {"amount": 50}, tenant_id="acme")
root = wal.merkle_root()
assert CognitiveWal.verify_merkle_proof(e0.entry_hash, wal.proof_for(0), root)
```

## SMT Invariant Gate (`smt_wal_gate.py`)

`src/nexus/application/analysis/smt_wal_gate.py` connects
`nexus.application.analysis.smt.prove_source()` to `CognitiveWal`:

- `make_smt_wal_gate(code_kinds=..., fail_closed=False)` returns an
  `InvariantChecker` that runs Z3 division-by-zero checks on code-bearing WAL
  entries (`code_patch`, `tool_code`, `memory_code`, `python_module`), rejecting
  unproved obligations with counterexamples attached.
- `append_with_smt_proof(wal, kind, payload, ...)` stores a deterministic
  `proof_digest` over the `SmtReport` and tags `proof_status="verified"` only
  when Z3 actually ran and returned clean — otherwise `"unverified"` (never
  fakes a proof when Z3 is unavailable).
