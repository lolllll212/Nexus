# Autonomous Swarm Mesh Protocol

The Swarm Mesh core (`src/nexus/domain/swarm_mesh/`) is a pure-stdlib protocol
layer combining a conflict-free replicated blackboard with cryptographically
signed, monotonically attenuated delegation tickets.

## 1. Signed Capability Delegation Tickets

- `issue_ticket(..., secret=...)` mints a root HMAC-SHA256 signed `CapabilityTicket`
  binding `issuer`, `subject`, `tenant_id`, `allowed_tools`, `max_fuel`,
  `max_budget_units`, `expires_at`, and `max_depth`.
- `attenuate_ticket(parent, ...)` derives a child ticket chained via
  `parent_digest`. Every field is monotonically restricted: `allowed_tools` must
  be a subset of the parent's, `max_fuel`/`max_budget_units` cannot exceed the
  parent's, `expires_at` cannot outlive the parent, and `depth` cannot exceed
  `max_depth`. Any attempt to widen raises `TicketAttenuationError`.
- `verify_ticket(...)` validates signature (constant-time `hmac.compare_digest`),
  revocation list membership (`TicketRevocationList`), expiry, tenant, and tool
  scope.

## 2. LWW-Element-Set CRDT Blackboard

`CrdtBlackboard(node_id)` stores immutable canonical `MeshEntry` records ordered
by `(lamport_clock, author, value_digest, deleted)`:

- `merge(other)` is strictly **associative, commutative, and idempotent** —
  concurrent peer edits converge to the identical `state_digest()` regardless of
  delivery order or duplicates.
- Deletions replicate cleanly via LWW tombstones (`delete(key)`).
- Writes can require a valid signed `CapabilityTicket` (`put(..., ticket=..., secret=...)`).
