"""GoalEvaluator implementation - check-grounded RPE evaluation with habituation (§4)."""

from __future__ import annotations

from typing import Literal

from nexus.domain.entities.goal import (
    CheckResult,
    Goal,
    GoalEvaluation,
    GoalStatus,
    PredictionError,
)
from nexus.domain.ports.goal_check import GoalCheckRunnerPort
from nexus.domain.ports.goal_evaluator import GoalEvaluatorPort


class RPEGoalEvaluator(GoalEvaluatorPort):
    """
    Evaluates goal progress strictly through executable checks and reward prediction error.
    Progress is derived from check evidence; assertion without check results is discarded.
    """

    def __init__(
        self,
        check_runner: GoalCheckRunnerPort,
        rpe_tolerance: float = 0.25,
        consecutive_stalls_for_pivot: int = 2,
        habituation_decay: float = 0.85,
        salience_prune_threshold: float = 0.05,
    ) -> None:
        self._check_runner = check_runner
        self._rpe_tolerance = rpe_tolerance
        self._consecutive_stalls_for_pivot = consecutive_stalls_for_pivot
        self._decay = habituation_decay
        self._prune_thresh = salience_prune_threshold

    async def evaluate(self, goal: Goal, tenant_id: str) -> GoalEvaluation:
        """
        Execute all declared checks for the goal, compute RPE, update salience,
        and make a deterministic recommendation.
        """
        if not goal.checks:
            # Goals without executable checks cannot be evaluated for progress
            return GoalEvaluation(
                goal_id=goal.id,
                check_results=(),
                errors=(),
                progress=0.0,
                observed_vs_forecast=0.0,
                recommendation="abandon",
                rationale="No executable checks declared on goal (verifiability gate failed)",
                state_change=False,
            )

        # Run all checks via the sandboxed runner
        check_results: list[CheckResult] = []
        prediction_errors: list[PredictionError] = []

        eval_step = len([e for e in goal.history if e.kind == "evaluated"]) + 1

        for check in goal.checks:
            res = await self._check_runner.run_check(check, goal, tenant_id)
            check_results.append(res)

            # Determine forecast benchmark at this step
            predicted = 1.0
            if check.forecast and eval_step <= len(check.forecast):
                predicted = check.forecast[eval_step - 1]
            elif check.forecast_curve and eval_step <= len(check.forecast_curve):
                predicted = check.forecast_curve[eval_step - 1]

            rpe = res.observed - predicted
            pe = PredictionError(
                goal_id=goal.id,
                predicted=predicted,
                observed=res.observed,
                horizon=eval_step,
                rpe=rpe,
                uncertainty=0.1,
                evidence_refs=(res.evidence_ref,) if res.evidence_ref else (),
            )
            prediction_errors.append(pe)

        # Invariant T2: An evaluation without executed checks is invalid
        if not check_results and not prediction_errors:
            raise ValueError(f"Goal evaluation for {goal.id} yielded zero check results (T2)")

        # Compute aggregate progress and average RPE
        total_weight = sum(r.check.weight for r in check_results) or 1.0
        progress = sum(r.observed * r.check.weight for r in check_results) / total_weight
        avg_rpe = sum(pe.rpe for pe in prediction_errors) / len(prediction_errors)

        # Residual trend: comparison vs last evaluation
        residual_trend = 0.0
        state_change = any(r.passed for r in check_results)
        if goal.last_evaluation is not None and goal.last_evaluation.errors:
            prev_avg_rpe = sum(e.rpe for e in goal.last_evaluation.errors) / len(goal.last_evaluation.errors)
            residual_trend = abs(avg_rpe) - abs(prev_avg_rpe)

        # Recommendation logic with hysteresis (§4.2)
        recommendation: Literal["continue", "replan", "pivot", "abandon"]
        if abs(avg_rpe) <= self._rpe_tolerance and (state_change or progress >= 0.7):
            recommendation = "continue"
            goal.consecutive_stalls = 0
            # Positive reinforcement boosts salience
            goal.habituate(decay=1.0, rpe_positive=max(0.0, avg_rpe), eta=0.15)
        elif residual_trend < 0 or avg_rpe < -self._rpe_tolerance:
            goal.consecutive_stalls += 1
            # Apply habituation decay on repeated non-reinforcement (§4.3)
            goal.habituate(decay=self._decay, rpe_positive=0.0)

            if goal.salience < self._prune_thresh:
                recommendation = "abandon"
            elif goal.consecutive_stalls >= self._consecutive_stalls_for_pivot and goal.can_pivot:
                recommendation = "pivot"
            else:
                recommendation = "replan"
        else:
            recommendation = "continue"

        rationale = (
            f"Checks passed: {sum(1 for r in check_results if r.passed)}/{len(check_results)}. "
            f"Progress: {progress:.2f}, avg_RPE: {avg_rpe:+.2f}, salience: {goal.salience:.3f}. "
            f"Decision: {recommendation}"
        )

        evaluation = GoalEvaluation(
            goal_id=goal.id,
            check_results=tuple(check_results),
            errors=tuple(prediction_errors),
            progress=progress,
            observed_vs_forecast=avg_rpe,
            residual_trend=residual_trend,
            state_change=state_change,
            recommendation=recommendation,
            rationale=rationale,
            evidence_refs=tuple(r.evidence_ref for r in check_results if r.evidence_ref),
        )

        goal.log("evaluated", rationale)
        goal.record_evaluation(evaluation)

        # If salience fell below threshold, transition to HABITUATED/ABANDONED
        if goal.salience < self._prune_thresh and goal.status not in (
            GoalStatus.COMPLETED,
            GoalStatus.PIVOTED,
        ):
            goal.status = GoalStatus.HABITUATED
            goal.log("habituated", f"Pruned by habituation: salience < {self._prune_thresh}")

        return evaluation
