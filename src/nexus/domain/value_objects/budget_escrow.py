"""Delegation budget - escrowed token and tool-call grants for sub-agents.

When the cortex delegates work it should hand out a *bounded* share of its
budget, not an open tab. A :class:`BudgetEscrow` is the immutable policy for one
actor in that tree: how many tokens/calls it holds, how deep it may delegate,
what fraction of its remaining budget a child may receive, and the floor below
which delegation is refused.

The matching mutable ledger lives in the application layer
(:mod:`nexus.application.swarm.escrow`). Keeping the policy here - pure
arithmetic, no I/O - means the same rules can be unit-tested without a swarm.
"""

from __future__ import annotations

from dataclasses import dataclass, replace


class BudgetExhausted(Exception):
    """A delegation was refused because no budget could be escrowed."""


@dataclass(frozen=True)
class BudgetReclaim:
    """Unspent budget returned by a settled escrow."""

    tokens: int = 0
    tool_calls: int = 0

    @property
    def is_empty(self) -> bool:
        return self.tokens == 0 and self.tool_calls == 0


@dataclass(frozen=True)
class BudgetEscrow:
    """Immutable budget envelope for one delegation hop."""

    tokens: int = 120_000
    tool_calls: int = 60
    depth: int = 0
    max_depth: int = 2
    budget_share: float = 0.5
    min_tokens: int = 256

    def __post_init__(self) -> None:
        if self.tokens < 0:
            raise ValueError("tokens cannot be negative")
        if self.tool_calls < 0:
            raise ValueError("tool_calls cannot be negative")
        if self.depth < 0:
            raise ValueError("depth cannot be negative")
        if self.max_depth < 0:
            raise ValueError("max_depth cannot be negative")
        if not 0.0 < self.budget_share <= 1.0:
            raise ValueError("budget_share must be in (0, 1]")
        if self.min_tokens < 0:
            raise ValueError("min_tokens cannot be negative")

    # ---- delegation ---------------------------------------------------- #

    def can_spawn(self) -> bool:
        """True when this escrow is shallow enough to delegate one more hop."""
        return self.depth < self.max_depth

    def child_allocation(self) -> tuple[int, int]:
        """Tokens and tool calls a child may receive.

        Raises :class:`BudgetExhausted` when the hop limit is reached or the
        parent cannot fund a child above ``min_tokens``. A child never receives
        more than the parent currently holds.
        """
        if not self.can_spawn():
            raise BudgetExhausted(f"delegation depth {self.depth} reached max_depth {self.max_depth}")
        tokens = min(int(self.tokens * self.budget_share), self.tokens)
        if tokens < self.min_tokens:
            raise BudgetExhausted(f"child allocation {tokens} tokens is below min_tokens {self.min_tokens}")
        if self.tool_calls <= 0:
            raise BudgetExhausted("parent has no tool calls left to escrow")
        calls = min(max(1, int(self.tool_calls * self.budget_share)), self.tool_calls)
        return tokens, calls

    def spawn(self) -> tuple[BudgetEscrow, int, int]:
        """Return ``(child, tokens, tool_calls)`` for one delegation hop."""
        tokens, calls = self.child_allocation()
        child = replace(self, tokens=tokens, tool_calls=calls, depth=self.depth + 1)
        return child, tokens, calls

    # ---- settlement ---------------------------------------------------- #

    @staticmethod
    def reclaim(
        allocated_tokens: int, allocated_calls: int, *, used_tokens: int, used_calls: int
    ) -> BudgetReclaim:
        """Unspent budget after a run; usage is clamped to the allocation.

        Clamping matters: a provider that reports more tokens than the escrow
        held must not be allowed to push the parent balance negative.
        """
        tokens = max(0, allocated_tokens - max(0, used_tokens))
        calls = max(0, allocated_calls - max(0, used_calls))
        return BudgetReclaim(tokens=tokens, tool_calls=calls)
