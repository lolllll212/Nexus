"""Autonomy application layer - goal lifecycle and the autonomous loop driver."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Literal, Protocol

from nexus.domain.entities.goal import (
    Goal,
    GoalEvaluation,
    GoalOrigin,
    GoalPriority,
    GoalProposal,
    GoalStatus,
    GoalStep,
    StepStatus,
)
from nexus.domain.exceptions import GoalNotFoundError, GoalStatusError, QuotaExceededError
from nexus.domain.ports.autonomy import AutonomyPolicy
from nexus.domain.ports.goal_check import GoalCheckRunnerPort
from nexus.domain.ports.goal_repository import GoalRepository
from nexus.domain.value_objects.clock import utc_now


class StepExecutor(Protocol):
    """Executes a single bounded unit of autonomous work."""

    async def run_step(self, goal: Goal, step: GoalStep, tenant_id: str) -> StepOutcome: ...


@dataclass
class StepOutcome:
    completed: bool
    summary: str
    success: bool = True
    error: str | None = None


class CreateGoalUseCase:
    """Create a goal; PROPOSED when approval is required, else ACTIVE."""

    def __init__(self, repo: GoalRepository, max_active: int = 0) -> None:
        self._repo = repo

        # Per-tenant ceiling on concurrently active goals. 0 = unlimited.
        self._max_active = max_active

    async def execute(
        self,
        statement: str,
        tenant_id: str,
        owner_id: str,
        budget_units: int,
        priority: GoalPriority = GoalPriority.NORMAL,
        requires_approval: bool = True,
        origin: GoalOrigin = GoalOrigin.HUMAN,
        parent_goal_id: str | None = None,
        checks: tuple = (),
        ttl_days: int = 30,
        pivot_budget: int = 2,
        metadata: dict | None = None,
        deadline: datetime | None = None,
    ) -> Goal:
        if budget_units < 1:
            raise ValueError("budget_units must be >= 1")
        if self._max_active > 0:
            existing = await self._repo.list_active(tenant_id=tenant_id, limit=self._max_active)
            if len(existing) >= self._max_active:
                raise QuotaExceededError(f"Tenant '{tenant_id}' hit active goal ceiling ({self._max_active})")
        goal = Goal(
            statement=statement,
            tenant_id=tenant_id,
            owner_id=owner_id,
            budget_units=budget_units,
            priority=priority,
            requires_approval=requires_approval,
            origin=origin,
            parent_goal_id=parent_goal_id,
            checks=checks,
            ttl_days=ttl_days,
            pivot_budget=pivot_budget,
            metadata=metadata or {},
            deadline=deadline,
        )
        if not requires_approval:
            goal.mark_active(approved_by=owner_id)
        await self._repo.save(goal, tenant_id=tenant_id)
        return goal


class CreateGoalFromProposalUseCase:
    """Create a goal from a screened proposal."""

    def __init__(self, repo: GoalRepository, max_active: int = 0) -> None:
        self._repo = repo
        self._max_active = max_active

    async def execute(self, proposal: GoalProposal, tenant_id: str, requires_approval: bool = True) -> Goal:
        if proposal.suggested_budget < 1:
            raise ValueError("suggested_budget must be >= 1")
        if self._max_active > 0 and not requires_approval:
            existing = await self._repo.list_active(tenant_id=tenant_id, limit=self._max_active)
            if len(existing) >= self._max_active:
                raise QuotaExceededError(f"Tenant '{tenant_id}' hit active goal ceiling ({self._max_active})")

        goal = proposal.to_goal(requires_approval=requires_approval)
        await self._repo.save(goal, tenant_id=tenant_id)
        return goal


class ApproveGoalUseCase:
    """Flip a PROPOSED/SCREENED/SHADOWED goal to APPROVED/ACTIVE on human approval."""

    def __init__(self, repo: GoalRepository, max_active: int = 0) -> None:
        self._repo = repo
        self._max_active = max_active

    async def execute(self, goal_id: str, tenant_id: str, approver: str) -> Goal:
        goal = await self._repo.get(goal_id, tenant_id=tenant_id)
        if goal is None:
            raise GoalNotFoundError(goal_id)
        if goal.status not in (
            GoalStatus.PROPOSED,
            GoalStatus.SCREENED,
            GoalStatus.SHADOWED,
            GoalStatus.APPROVED,
        ):
            raise GoalStatusError(f"goal {goal_id} is {goal.status.value}, cannot approve")
        if self._max_active > 0:
            existing = await self._repo.list_active(tenant_id=tenant_id, limit=self._max_active)
            if len(existing) >= self._max_active:
                raise QuotaExceededError(f"Tenant '{tenant_id}' hit active goal ceiling ({self._max_active})")
        goal.mark_active(approved_by=approver)
        await self._repo.save(goal, tenant_id=tenant_id)
        return goal


class CancelGoalUseCase:
    """Cancel an unfinished goal (owner/admin only)."""

    def __init__(self, repo: GoalRepository) -> None:
        self._repo = repo

    async def execute(self, goal_id: str, tenant_id: str, actor: str) -> Goal:
        goal = await self._repo.get(goal_id, tenant_id=tenant_id)
        if goal is None:
            raise GoalNotFoundError(goal_id)
        try:
            goal.cancel(actor)
        except ValueError as exc:
            raise GoalStatusError(str(exc))
        await self._repo.save(goal, tenant_id=tenant_id)
        return goal


class ListGoalsUseCase:
    """Tenant-scoped goal listing."""

    def __init__(self, repo: GoalRepository) -> None:
        self._repo = repo

    async def execute(self, tenant_id: str, status: GoalStatus | None = None, limit: int = 50) -> list[Goal]:
        if status is not None:
            return await self._repo.list_by_status(status, tenant_id=tenant_id, limit=limit)
        return await self._repo.list_active(tenant_id=tenant_id, limit=limit)

    async def list_all(self, tenant_id: str, limit: int = 200) -> list[Goal]:
        return await self._repo.list_all(tenant_id=tenant_id, limit=limit)


class GetGoalUseCase:
    """Tenant-scoped goal detail (includes plan + history)."""

    def __init__(self, repo: GoalRepository) -> None:
        self._repo = repo

    async def execute(self, goal_id: str, tenant_id: str) -> Goal:
        goal = await self._repo.get(goal_id, tenant_id=tenant_id)
        if goal is None:
            raise GoalNotFoundError(goal_id)
        return goal


class GoalEvaluationUseCase:
    """
    Evaluates active goals using executable checks.
    Replaces LLM judgment with check execution + forecast comparison.
    """

    def __init__(
        self,
        repo: GoalRepository,
        check_runner: GoalCheckRunnerPort,
        pivot_use_case=None,  # GoalPivotUseCase - avoid circular import
        continue_progress_threshold: float = 0.45,
        stall_forecast_threshold: float = -0.15,
        consecutive_stalls_for_pivot: int = 2,
    ) -> None:
        self._repo = repo
        self._check_runner = check_runner
        self._pivot_use_case = pivot_use_case
        self._continue_threshold = continue_progress_threshold
        self._stall_forecast_threshold = stall_forecast_threshold
        self._consecutive_stalls_for_pivot = consecutive_stalls_for_pivot

    async def evaluate(self, goal: Goal, tenant_id: str) -> GoalEvaluation:
        """Run all checks and produce a GoalEvaluation."""
        if not goal.checks:
            return GoalEvaluation(
                goal_id=goal.id,
                check_results=(),
                progress=0.0,
                observed_vs_forecast=0.0,
                recommendation="abandon",
                rationale="No checks declared - goal cannot be evaluated",
                evidence_refs=(),
            )

        # Run all checks
        results = []
        for check in goal.checks:
            result = await self._check_runner.run_check(check, goal, tenant_id)
            results.append(result)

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

        # Compute progress and forecast residual
        progress = self._compute_progress(goal, results)
        forecast_residual = self._compute_forecast_residual(goal, results)

        # Determine recommendation
        recommendation = self._recommend(goal, progress, forecast_residual)

        # Build rationale
        passed = sum(1 for r in results if r.passed)
        total = len(results)
        rationale = (
            f"Eval: {passed}/{total} checks passed. "
            f"Progress={progress:.2f}, forecast_residual={forecast_residual:.2f}. "
            f"Recommendation: {recommendation}"
        )

        evaluation = GoalEvaluation(
            goal_id=goal.id,
            check_results=tuple(results),
            progress=progress,
            observed_vs_forecast=forecast_residual,
            recommendation=recommendation,
            rationale=rationale,
            evidence_refs=tuple(r.evidence_ref for r in results),
        )

        # Log evaluation to goal
        goal.log("evaluated", rationale)
        goal.record_evaluation(evaluation)

        return evaluation

    def _compute_progress(self, goal: Goal, results: list) -> float:
        """Compute weighted progress from check results."""
        if not results:
            return 0.0

        total_weight = sum(r.check.weight for r in results)
        if total_weight == 0:
            return 0.0

        weighted_score = sum(r.observed * r.check.weight for r in results)
        return min(max(weighted_score / total_weight, 0.0), 1.0)

    def _compute_forecast_residual(self, goal: Goal, results: list) -> float:
        """Compute how far observed deviates from forecast."""
        if not results or not goal.checks:
            return 0.0

        # Evaluation step = number of previous evaluations + 1
        eval_step = len([e for e in goal.history if e.kind == "evaluated"]) + 1
        forecast_values = []

        for check in goal.checks:
            if check.forecast and eval_step <= len(check.forecast):
                forecast_values.append(check.forecast[eval_step - 1])

        if not forecast_values:
            return 0.0

        expected = sum(f * c.weight for f, c in zip(forecast_values, goal.checks)) / sum(
            c.weight for c in goal.checks
        )
        actual = self._compute_progress(goal, results)

        return actual - expected  # positive = ahead, negative = behind

    def _recommend(
        self, goal: Goal, progress: float, forecast_residual: float
    ) -> Literal["continue", "replan", "pivot", "abandon"]:
        """Determine recommendation based on progress and forecast."""
        if progress >= self._continue_threshold:
            return "continue"

        if forecast_residual <= self._stall_forecast_threshold:
            goal.consecutive_stalls += 1
            if goal.consecutive_stalls >= self._consecutive_stalls_for_pivot and goal.can_pivot:
                return "pivot"
            return "replan"

        goal.consecutive_stalls += 1
        if goal.consecutive_stalls >= self._consecutive_stalls_for_pivot and goal.can_pivot:
            return "pivot"
        return "replan"

    async def evaluate_and_pivot(self, goal: Goal, tenant_id: str) -> Goal:
        """Evaluate a goal; if pivot recommended and possible, execute pivot."""
        evaluation = await self.evaluate(goal, tenant_id)

        # Execute pivot if recommended
        if evaluation.recommendation == "pivot" and self._pivot_use_case is not None and goal.can_pivot:
            pivot_result = await self._pivot_use_case.execute_pivot(goal, evaluation, tenant_id)
            if pivot_result:
                return pivot_result.pivot_goal

        # Handle other recommendations
        if evaluation.recommendation == "abandon":
            goal.status = GoalStatus.ABANDONED
            goal.log("abandoned", evaluation.rationale)
        elif evaluation.recommendation == "replan":
            goal.status = GoalStatus.STALLED
            goal.log("stalled", evaluation.rationale)

        await self._repo.save(goal, tenant_id=tenant_id)
        return goal


class AutonomyLoopUseCase:
    """
    Drives an ACTIVE goal to completion within budget, with check-based evaluation and pivot.

    Flow:
    1. Check policy authorization
    2. Execute step via executor
    3. Spend budget
    4. Periodically run check-based evaluation (on state change, not step count)
    5. Handle pivot/abandon/replan recommendations
    """

    def __init__(
        self,
        repo: GoalRepository,
        policy: AutonomyPolicy,
        executor: StepExecutor,
        evaluator: GoalEvaluationUseCase | None = None,
        evaluation_interval_steps: int = 5,  # evaluate every N steps
    ) -> None:
        self._repo = repo
        self._policy = policy
        self._executor = executor
        self._evaluator = evaluator
        self._evaluation_interval = evaluation_interval_steps

    async def run_goal(self, goal: Goal, tenant_id: str) -> Goal:
        if goal.status != GoalStatus.ACTIVE:
            return goal

        if goal.is_expired:
            reason = (
                f"Deadline expired ({goal.deadline.isoformat()})"
                if (goal.deadline and utc_now() >= goal.deadline)
                else f"TTL expired ({goal.ttl_days} days)"
            )
            goal.status = GoalStatus.ABANDONED
            goal.log("abandoned", reason)
            await self._repo.save(goal, tenant_id=tenant_id)
            return goal

        steps_since_eval = 0

        while goal.has_budget and goal.status == GoalStatus.ACTIVE:
            if goal.is_expired:
                reason = (
                    f"Deadline expired ({goal.deadline.isoformat()})"
                    if (goal.deadline and utc_now() >= goal.deadline)
                    else f"TTL expired ({goal.ttl_days} days)"
                )
                goal.status = GoalStatus.ABANDONED
                goal.log("abandoned", reason)
                break

            decision = await self._policy.authorize_step(goal, tenant_id)
            if decision.denied:
                goal.mark_blocked(decision.reason)
                break

            step = GoalStep(description=f"autonomous work iteration {goal.budget_spent + 1}")
            goal.plan.append(step)
            step.status = StepStatus.IN_PROGRESS
            try:
                outcome = await self._executor.run_step(goal, step, tenant_id)
            except Exception as exc:
                outcome = StepOutcome(completed=False, summary=str(exc), success=False, error=str(exc))
            await self._policy.spend(goal, tenant_id)

            if not outcome.success:
                step.status = StepStatus.FAILED
                step.error = outcome.error or outcome.summary
                step.output = outcome.summary
                goal.mark_stalled(f"Step failed: {step.error}")
            elif outcome.completed:
                step.status = StepStatus.DONE
                step.output = outcome.summary
                goal.mark_completed(outcome.summary)
            else:
                step.status = StepStatus.DONE
                step.output = outcome.summary

            steps_since_eval += 1

            # Evaluate on interval (not every 3 steps - too frequent)
            if self._evaluator is not None and steps_since_eval >= self._evaluation_interval:
                goal = await self._evaluator.evaluate_and_pivot(goal, tenant_id)
                steps_since_eval = 0
                if goal.status != GoalStatus.ACTIVE:
                    break

            # Also check for expiry
            if goal.is_expired:
                reason = (
                    f"Deadline expired ({goal.deadline.isoformat()})"
                    if (goal.deadline and utc_now() >= goal.deadline)
                    else f"TTL expired ({goal.ttl_days} days)"
                )
                goal.status = GoalStatus.ABANDONED
                goal.log("abandoned", reason)
                break

        await self._repo.save(goal, tenant_id=tenant_id)
        return goal

    async def run_all_active(self, tenant_id: str = "default", limit: int = 10) -> list[Goal]:
        active = await self._repo.list_active(tenant_id=tenant_id, limit=limit)
        results: list[Goal] = []
        for goal in active:
            results.append(await self.run_goal(goal, tenant_id))
        return results
