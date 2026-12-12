"""Escrow ledger - mutable accounting over the immutable budget policy.

The domain :class:`BudgetEscrow` says *how* budget may be split; this ledger
tracks *what is actually left* while a delegation tree runs. It is deliberately
small and synchronous: one swarm run owns one ledger, opens a grant per agent
call, settles with the usage the provider reported, and reclaims the remainder.

Failure paths matter more than success paths. ``run_agent`` wraps the cortex
call in ``try/finally`` and calls :meth:`EscrowLedger.release`, so a timeout,
cancellation, or provider error returns the unspent budget to the parent
instead of leaking it.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any
from uuid import uuid4

from nexus.domain.value_objects.budget_escrow import BudgetEscrow, BudgetExhausted, BudgetReclaim

ROOT_GRANT_ID = "root"


@dataclass
class EscrowGrant:
    """One open budget reservation in the delegation tree."""

    grant_id: str
    parent_id: str | None
    escrow: BudgetEscrow
    tokens_remaining: int
    calls_remaining: int
    settled: bool = False

    @property
    def depth(self) -> int:
        return self.escrow.depth


class EscrowLedger:
    """Tracks grants for one top-level delegation run."""

    def __init__(self, root: BudgetEscrow | None = None) -> None:
        policy = root or BudgetEscrow()
        self._grants: dict[str, EscrowGrant] = {
            ROOT_GRANT_ID: EscrowGrant(
                grant_id=ROOT_GRANT_ID,
                parent_id=None,
                escrow=policy,
                tokens_remaining=policy.tokens,
                calls_remaining=policy.tool_calls,
            )
        }

    # ---- reads --------------------------------------------------------- #

    @property
    def root(self) -> EscrowGrant:
        return self._grants[ROOT_GRANT_ID]

    @property
    def available_tokens(self) -> int:
        return self.root.tokens_remaining

    @property
    def available_calls(self) -> int:
        return self.root.calls_remaining

    def get(self, grant_id: str) -> EscrowGrant:
        try:
            return self._grants[grant_id]
        except KeyError:
            raise KeyError(f"unknown escrow grant: {grant_id}") from None

    def outstanding(self) -> list[EscrowGrant]:
        """Grants that were opened and never settled."""
        return [grant for grant in self._grants.values() if grant.parent_id and not grant.settled]

    def summary(self) -> dict[str, Any]:
        open_grants = self.outstanding()
        return {
            "available_tokens": self.available_tokens,
            "available_calls": self.available_calls,
            "open_grants": len(open_grants),
            "total_grants": len(self._grants),
            "max_depth_seen": max((grant.depth for grant in open_grants), default=0),
        }

    # ---- lifecycle ----------------------------------------------------- #

    def open(self, parent_id: str = ROOT_GRANT_ID, *, grant_id: str | None = None) -> EscrowGrant:
        """Reserve a child grant under ``parent_id``.

        Refuses when the parent is settled, the hop limit is reached, or the
        share would fall below ``min_tokens`` - the three rules the domain
        policy exists to enforce.
        """
        parent = self.get(parent_id)
        if parent.settled:
            raise BudgetExhausted(f"parent grant {parent_id} is already settled")
        available = replace(
            parent.escrow,
            tokens=parent.tokens_remaining,
            tool_calls=parent.calls_remaining,
        )
        child_policy, tokens, calls = available.spawn()
        if tokens < child_policy.min_tokens:
            raise BudgetExhausted(
                f"child allocation {tokens} tokens is below min_tokens " f"{child_policy.min_tokens}"
            )

        parent.tokens_remaining -= tokens
        parent.calls_remaining -= calls
        grant = EscrowGrant(
            grant_id=grant_id or f"escrow-{uuid4().hex[:12]}",
            parent_id=parent_id,
            escrow=child_policy,
            tokens_remaining=tokens,
            calls_remaining=calls,
        )
        self._grants[grant.grant_id] = grant
        return grant

    def settle(
        self,
        grant_id: str,
        *,
        tokens_used: int = 0,
        calls_used: int = 0,
    ) -> BudgetReclaim:
        """Close a grant and credit the unused share back to its parent."""
        grant = self.get(grant_id)
        if grant.settled:
            return BudgetReclaim()
        reclaim = BudgetEscrow.reclaim(
            grant.escrow.tokens,
            grant.escrow.tool_calls,
            used_tokens=tokens_used,
            used_calls=calls_used,
        )
        grant.tokens_remaining = 0
        grant.calls_remaining = 0
        grant.settled = True
        if grant.parent_id is not None:
            parent = self._grants.get(grant.parent_id)
            if parent is not None and not parent.settled:
                parent.tokens_remaining += reclaim.tokens
                parent.calls_remaining += reclaim.tool_calls
        return reclaim

    def release(self, grant_id: str) -> BudgetReclaim:
        """Failure/timeout path: reclaim the entire grant."""
        return self.settle(grant_id)


def usage_tokens(usage: Sequence[Mapping[str, Any]] | None) -> int:
    """Sum provider-reported tokens; missing usage contributes zero."""
    total = 0
    for entry in usage or ():
        value = entry.get("total_tokens")
        if value is None:
            value = int(entry.get("prompt_tokens", 0) or 0) + int(entry.get("completion_tokens", 0) or 0)
        total += max(0, int(value or 0))
    return total
