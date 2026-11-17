"""
GoalShadow - shadow mode execution for autonomous goals.

Shadow mode logs proposals and runs evaluations WITHOUT executing steps or spending budget.
Provides a safe observation period before real autonomy is enabled.

Two modes:
- SHADOW: full evaluation cycle, no step execution, no budget spend
- DRY_RUN: same as shadow but returns the plan that WOULD execute
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Protocol

from nexus.domain.entities.goal import Goal, GoalEvaluation, GoalProposal, GoalStatus
from nexus.domain.ports.event_bus import Event, EventBus, EventTopic
from nexus.domain.ports.goal_check import CheckSuiteResult, GoalCheckRunnerPort
from nexus.domain.ports.goal_repository import GoalRepository


class ShadowGoalExecutor(Protocol):
    """Executes shadow evaluation cycle."""

    async def run_shadow_cycle(self, goal: Goal, tenant_id: str) -> GoalEvaluation: ...


class GoalShadowUseCase:
    """
    Runs goals in shadow mode - evaluates progress without executing steps.

    In shadow mode:
    - Checks run normally (they're read-only)
    - Evaluations produce real GoalEvaluation objects
    - Steps are NOT executed
    - Budget is NOT spent
    - Status transitions to SHADOWED instead of ACTIVE
    """

    def __init__(
        self,
        check_runner: GoalCheckRunnerPort,
        goal_repo: GoalRepository,
        event_bus: EventBus,
        enabled: bool = True,
    ) -> None:
        self._check_runner = check_runner
        self._goal_repo = goal_repo
        self._event_bus = event_bus
        self._enabled = enabled

    async def enter_shadow(self, goal: Goal, tenant_id: str) -> Goal:
        """Transition a SCREENED goal to SHADOWED status."""
        if not self._enabled:
            # Shadow mode disabled - go straight to APPROVED
            goal.status = GoalStatus.APPROVED
            goal.log("shadow_skipped", "shadow mode disabled, proceeding to approved")
        else:
            goal.status = GoalStatus.SHADOWED
            goal.log("shadowed", "entered shadow mode - evaluation only")

        await self._goal_repo.save(goal, tenant_id=tenant_id)

        await self._event_bus.publish(
            Event(
                topic=EventTopic.GOAL_SHADOWED,
                payload={
                    "goal_id": goal.id,
                    "tenant_id": tenant_id,
                    "shadow_mode": self._enabled,
                },
            )
        )

        return goal

    async def run_shadow_evaluation(self, goal: Goal, tenant_id: str) -> GoalEvaluation:
        """Run evaluation cycle in shadow mode (no step execution, no budget spend)."""
        if not goal.checks:
            return GoalEvaluation(
                goal_id=goal.id,
                check_results=(),
                progress=0.0,
                observed_vs_forecast=0.0,
                recommendation="abandon",
                rationale="No checks declared",
                evidence_refs=(),
            )

        # Run all checks
        results = await self._run_all_checks(goal, tenant_id)

        if not results:
            return GoalEvaluation(
                goal_id=goal.id,
                check_results=(),
                progress=0.0,
                observed_vs_forecast=0.0,
                recommendation="abandon",
                rationale="No check results",
                evidence_refs=(),
            )

        # Compute progress from check results
        progress = self._compute_progress(goal, results)
        forecast_residual = self._compute_forecast_residual(goal, results)

        # Determine recommendation
        recommendation = self._recommend(goal, progress, forecast_residual, results)

        # Build rationale
        passed = sum(1 for r in results if r.passed)
        total = len(results)
        rationale = (
            f"Shadow eval: {passed}/{total} checks passed. "
            f"Progress={progress:.2f}, forecast_residual={forecast_residual:.2f}. "
            f"Recommendation: {recommendation}"
        )

        evaluation = GoalEvaluation(
            goal_id=goal.id,
            check_results=results,
            progress=progress,
            observed_vs_forecast=forecast_residual,
            recommendation=recommendation,
            rationale=rationale,
            evidence_refs=tuple(r.evidence_ref for r in results),
        )

        # Log evaluation to goal
        goal.log("shadow_evaluated", rationale)
        goal.record_evaluation(evaluation)

        await self._goal_repo.save(goal, tenant_id=tenant_id)

        await self._event_bus.publish(
            Event(
                topic=EventTopic.GOAL_SHADOW_EVALUATED,
                payload={
                    "goal_id": goal.id,
                    "progress": progress,
                    "recommendation": recommendation,
                    "tenant_id": tenant_id,
                },
            )
        )

        return evaluation

    async def _run_all_checks(self, goal: Goal, tenant_id: str) -> tuple:
        """Run all checks for a goal."""
        # Import here to avoid circular
        from nexus.application.autonomy.goal_check_runner import GoalCheckSuiteRunnerUseCase

        runner = GoalCheckSuiteRunnerUseCase(self._check_runner)
        return await runner.run_all_checks(goal, tenant_id)

    def _compute_progress(self, goal: Goal, results) -> float:
        """Compute weighted progress from check results."""
        from nexus.application.autonomy.goal_check_runner import GoalCheckSuiteRunnerUseCase

        runner = GoalCheckSuiteRunnerUseCase(self._check_runner)
        return runner.compute_progress(goal, results)

    def _compute_forecast_residual(self, goal: Goal, results) -> float:
        """Compute forecast residual."""
        from nexus.application.autonomy.goal_check_runner import GoalCheckSuiteRunnerUseCase

        runner = GoalCheckSuiteRunnerUseCase(self._check_runner)
        return runner.compute_forecast_residual(goal, results)

    def _recommend(
        self,
        goal: Goal,
        progress: float,
        forecast_residual: float,
        results: tuple,
    ) -> str:
        """Determine recommendation based on progress and forecast."""
        # Thresholds
        CONTINUE_PROGRESS = 0.45
        STALL_FORECAST = -0.15  # behind forecast by this margin
        CONSECUTIVE_STALLS_FOR_PIVOT = 2

        # Check if making progress
        if progress >= CONTINUE_PROGRESS:
            return "continue"

        # Check if behind forecast
        if forecast_residual <= STALL_FORECAST:
            goal.consecutive_stalls += 1
            if goal.consecutive_stalls >= CONSECUTIVE_STALLS_FOR_PIVOT and goal.can_pivot:
                return "pivot"
            return "replan"

        # Stalled but not behind forecast
        goal.consecutive_stalls += 1
        if goal.consecutive_stalls >= CONSECUTIVE_STALLS_FOR_PIVOT and goal.can_pivot:
            return "pivot"
        return "replan"

    async def exit_shadow(self, goal: Goal, tenant_id: str, approve: bool = True) -> Goal:
        """Exit shadow mode: either approve for execution or abandon."""
        if approve:
            goal.status = GoalStatus.APPROVED
            goal.log("shadow_approved", "shadow period complete, approved for execution")
        else:
            goal.status = GoalStatus.ABANDONED
            goal.log("shadow_rejected", "shadow period complete, rejected")

        await self._goal_repo.save(goal, tenant_id=tenant_id)
        return goal


@dataclass
class DryRunResult:
    """Result of a dry-run evaluation."""

    goal_id: str
    would_execute_steps: list[str]
    estimated_budget_spend: int
    shadow_evaluation: GoalEvaluation
    recommendation: str