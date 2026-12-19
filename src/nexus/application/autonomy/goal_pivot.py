"""
GoalPivot - supersedes a stalled goal with a new direction.

A pivot REPLACES the parent goal:
- Parent goal status -> PIVOTED (terminal)
- Pivot goal inherits remaining budget from parent
- Pivot goal inherits parent's checks (can add/modify)
- Pivot goal gets new TTL from creation
- Pivot budget decremented on parent
- Evidence trail linked: pivot_goal.metadata.pivoted_from = parent_id
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from nexus.domain.entities.goal import (
    Goal,
    GoalCheck,
    GoalEvaluation,
    GoalOrigin,
    GoalPriority,
    GoalProposal,
    GoalStatus,
)
from nexus.domain.ports.event_bus import Event, EventBus, EventTopic
from nexus.domain.ports.goal_repository import GoalRepository
from nexus.domain.ports.llm_provider import LLMProvider


class PivotProposer(Protocol):
    """Generates a pivot proposal from a stalled goal and its evaluation."""

    async def propose_pivot(
        self,
        parent_goal: Goal,
        evaluation: GoalEvaluation,
        tenant_id: str,
    ) -> GoalProposal | None: ...


class LLMPivotProposer:
    """Uses LLM to propose a pivot based on evaluation evidence."""

    def __init__(self, llm: LLMProvider) -> None:
        self._llm = llm

    async def propose_pivot(
        self,
        parent_goal: Goal,
        evaluation: GoalEvaluation,
        tenant_id: str,
    ) -> GoalProposal | None:
        """Generate a pivot proposal using LLM analysis of failed checks."""
        if not evaluation.check_results:
            return None

        # Build context from failed checks
        failed_checks = [r for r in evaluation.check_results if not r.passed]
        passed_checks = [r for r in evaluation.check_results if r.passed]

        failed_context = "\n".join(
            f"- {r.check.kind}: {r.check.spec} (expected {r.check.target}, got {r.observed})"
            for r in failed_checks
        )
        passed_context = "\n".join(
            f"- {r.check.kind}: {r.check.spec} (target {r.check.target}, got {r.observed})"
            for r in passed_checks
        )

        prompt = (
            f"Parent goal: {parent_goal.statement}\n"
            f"Parent budget: {parent_goal.budget_spent}/{parent_goal.budget_units} spent\n"
            f"Pivots used: {parent_goal.pivots_used}/{parent_goal.pivot_budget}\n"
            f"Evaluation: progress={evaluation.progress:.2f}, forecast_residual={evaluation.observed_vs_forecast:.2f}\n"
            f"Failed checks:\n{failed_context or '  (none)'}\n"
            f"Passed checks:\n{passed_context or '  (none)'}\n\n"
            "Propose a NEW goal that addresses the failures while building on what worked. "
            "The pivot should:\n"
            "1. Change approach (different tool, different strategy, narrower scope)\n"
            "2. Keep checks that passed, replace/modify checks that failed\n"
            "3. Have a concrete, verifiable statement\n"
            "4. Request budget <= parent's remaining budget\n"
            "Return: statement, rationale, suggested_budget, priority, new_checks (list of {kind, spec, baseline, target, forecast})"
        )

        # Schema for structured output
        from nexus.domain.value_objects.schema import JSONSchema

        pivot_schema = JSONSchema(
            type="object",
            properties={
                "statement": {"type": "string"},
                "rationale": {"type": "string"},
                "suggested_budget": {"type": "integer", "minimum": 1},
                "priority": {"type": "string", "enum": ["low", "normal", "high", "critical"]},
                "new_checks": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "kind": {"type": "string", "enum": ["verifier", "metric", "gate"]},
                            "spec": {"type": "string"},
                            "baseline": {"type": "number"},
                            "target": {"type": "number"},
                            "forecast": {"type": "array", "items": {"type": "number"}},
                            "weight": {"type": "number"},
                        },
                        "required": ["kind", "spec", "baseline", "target"],
                    },
                },
            },
            required=["statement", "rationale", "suggested_budget", "priority", "new_checks"],
        )

        try:
            structured = await self._llm.extract_structured(
                prompt, pivot_schema, instructions="Propose a pivot goal that supersedes the parent."
            )
        except Exception:
            return None

        # Build new checks from LLM proposal
        new_checks = []
        for c in structured.get("new_checks", []):
            new_checks.append(
                GoalCheck(
                    kind=c["kind"],
                    spec=c["spec"],
                    baseline=c["baseline"],
                    target=c["target"],
                    forecast=tuple(c.get("forecast", [])),
                    weight=c.get("weight", 1.0),
                )
            )

        if not new_checks:
            return None

        # Budget: inherit remaining from parent, capped at suggestion
        remaining = parent_goal.budget_remaining
        suggested = structured["suggested_budget"]
        budget = min(remaining, suggested)

        return GoalProposal(
            statement=structured["statement"],
            origin=GoalOrigin.SELF_GENERATED,  # pivot is self-generated
            tenant_id=tenant_id,
            owner_id=parent_goal.owner_id,
            suggested_budget=budget,
            priority=GoalPriority(structured["priority"]),
            rationale=f"Pivot from '{parent_goal.statement}': {structured['rationale']}",
            parent_goal_id=parent_goal.id,
            checks=tuple(new_checks),
            ttl_days=30,  # fresh TTL
            pivot_budget=parent_goal.pivot_budget - 1,  # decrement pivot budget
            metadata={
                "pivoted_from": parent_goal.id,
                "pivot_reason": evaluation.rationale,
                "parent_progress": evaluation.progress,
            },
        )


@dataclass
class PivotResult:
    """Result of executing a pivot."""

    parent_goal: Goal
    pivot_goal: Goal
    superseded: bool


class GoalPivotUseCase:
    """
    Executes a pivot: supersedes parent goal, creates pivot goal with inherited budget.

    Rules:
    - Parent must be STALLED and have pivot_budget > 0
    - Pivot goal inherits remaining budget from parent
    - Pivot goal gets fresh TTL
    - Parent status -> PIVOTED (terminal, cannot be reactivated)
    - Pivot budget decremented on parent
    - Full evidence trail maintained
    """

    def __init__(
        self,
        goal_repo: GoalRepository,
        pivot_proposer: PivotProposer,
        event_bus: EventBus,
    ) -> None:
        self._goal_repo = goal_repo
        self._pivot_proposer = pivot_proposer
        self._event_bus = event_bus

    async def execute_pivot(
        self, goal: Goal, evaluation: GoalEvaluation, tenant_id: str
    ) -> PivotResult | None:
        """Execute pivot if conditions are met."""
        # Preconditions
        if goal.status != GoalStatus.STALLED:
            return None
        if not goal.can_pivot:
            return None
        if evaluation.recommendation != "pivot":
            return None

        # Generate pivot proposal
        proposal = await self._pivot_proposer.propose_pivot(goal, evaluation, tenant_id)
        if not proposal:
            return None

        # Create pivot goal (auto-approved, inherits budget)
        pivot_goal = proposal.to_goal(requires_approval=False)
        pivot_goal.budget_units = proposal.suggested_budget  # already capped at remaining
        pivot_goal.status = GoalStatus.ACTIVE  # goes straight to active
        pivot_goal.mark_active(approved_by="pivot_system")

        # Supersede parent
        goal.mark_pivoted(pivot_goal.id)
        goal.pivots_used += 1

        # Save both
        await self._goal_repo.save(pivot_goal, tenant_id=tenant_id)
        await self._goal_repo.save(goal, tenant_id=tenant_id)

        # Emit event
        await self._event_bus.publish(
            Event(
                topic=EventTopic.GOAL_PIVOTED,
                payload={
                    "parent_goal_id": goal.id,
                    "pivot_goal_id": pivot_goal.id,
                    "tenant_id": tenant_id,
                    "budget_inherited": pivot_goal.budget_units,
                    "pivots_remaining": goal.pivot_budget - goal.pivots_used,
                },
            )
        )

        return PivotResult(
            parent_goal=goal,
            pivot_goal=pivot_goal,
            superseded=True,
        )

    async def can_pivot(self, goal: Goal) -> bool:
        """Check if a goal is eligible for pivot."""
        return goal.status == GoalStatus.STALLED and goal.can_pivot
