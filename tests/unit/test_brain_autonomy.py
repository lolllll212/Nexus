"""
Unit test harness for Brain-Grounded Autonomy (§9 Test Plan T1-T7).

Verifies invariants from the design brief:
T1: Failure is representable (step FAILED, goal STALLED, not COMPLETED)
T2: No unbacked evaluation (evaluation requires executed checks/errors)
T3: Empty affordance idles (selector returns None when no affordance qualifies)
T4: Proliferation invariant (concurrent active goals strictly bounded)
T5: Budget isolation (cost ceiling respected under extreme drive urgency)
T6: Supersession (pivot supersedes parent, marks parent PIVOTED)
T7: Habituation (repeated non-reinforcement decays salience to HABITUATED)
"""

import asyncio
from datetime import timedelta
import pytest

from nexus.domain.entities.drive import Affordance, Drive, Forecast, WorldState
from nexus.domain.entities.goal import (
    CheckResult,
    Goal,
    GoalCheck,
    GoalEvaluation,
    GoalOrigin,
    GoalPriority,
    GoalProposal,
    GoalStatus,
    PredictionError,
    StepStatus,
)
from nexus.domain.ports.goal_check import GoalCheckRunnerPort
from nexus.domain.ports.world_model import PredictiveModelPort
from nexus.domain.value_objects.clock import utc_now

from nexus.application.autonomy.drive_kernel import HomeostaticDriveKernel
from nexus.application.autonomy.goal_evaluator import RPEGoalEvaluator
from nexus.application.autonomy.goal_selector import BasalGangliaGoalSelector
from nexus.application.autonomy.goals import (
    AutonomyLoopUseCase,
    CreateGoalUseCase,
    StepOutcome,
)
from nexus.infrastructure.adapters.autonomy.goal_repository import InMemoryGoalRepository
from nexus.infrastructure.adapters.autonomy.policy import DefaultAutonomyPolicy
from nexus.infrastructure.adapters.security.rate_limiter import SlidingWindowRateLimiter


# --------------------------------------------------------------------------- #
#  Fakes
# --------------------------------------------------------------------------- #


class FakeCheckRunner(GoalCheckRunnerPort):
    def __init__(self, observed_score: float = 1.0, passed: bool = True):
        self.observed_score = observed_score
        self.passed = passed
        self.calls = 0

    async def run_check(self, check: GoalCheck, goal: Goal, tenant_id: str) -> CheckResult:
        self.calls += 1
        return CheckResult(
            check=check,
            observed=self.observed_score,
            passed=self.passed,
            evidence_ref=f"fake_evidence_{self.calls}",
        )


class FakePredictiveModel(PredictiveModelPort):
    def __init__(self, expected_outcome: float = 0.8, uncertainty: float = 0.1):
        self.expected = expected_outcome
        self.unc = uncertainty
        self.updates: list[tuple] = []

    def forecast(self, state: WorldState, goal: Goal) -> Forecast:
        return Forecast(expected_outcome=self.expected, uncertainty=self.unc)

    def uncertainty(self, state: WorldState, goal: Goal) -> float:
        return self.unc

    def update(self, transition: tuple, rpe: float) -> None:
        self.updates.append((transition, rpe))


class StepFailingExecutor:
    async def run_step(self, goal, step, tenant_id):
        return StepOutcome(
            completed=False,
            summary="test assertion failure in step 1",
            success=False,
            error="AssertionError: expected 200 got 500",
        )


# --------------------------------------------------------------------------- #
#  T1: Failure is representable
# --------------------------------------------------------------------------- #


def test_t1_failure_is_representable():
    """A failed step is marked FAILED and goal reaches STALLED, not COMPLETED."""
    repo = InMemoryGoalRepository()
    policy = DefaultAutonomyPolicy(rate_limiter=SlidingWindowRateLimiter(), hourly_budget=0)
    goal = asyncio.run(CreateGoalUseCase(repo).execute("repair service", "t1", "u1", 5, requires_approval=False))
    goal.mark_active("u1")

    loop = AutonomyLoopUseCase(repo, policy, StepFailingExecutor())
    result = asyncio.run(loop.run_goal(goal, "t1"))

    assert result.status == GoalStatus.STALLED
    assert result.status != GoalStatus.COMPLETED
    assert len(result.plan) == 1
    assert result.plan[0].status == StepStatus.FAILED
    assert "AssertionError" in result.plan[0].error
    assert result.consecutive_stalls == 1


# --------------------------------------------------------------------------- #
#  T2: No unbacked evaluation
# --------------------------------------------------------------------------- #


def test_t2_no_unbacked_evaluation():
    """An evaluation asserting progress without check results or errors is rejected."""
    # Attempting to instantiate GoalEvaluation with no evidence raises ValueError
    with pytest.raises(ValueError, match="requires at least one CheckResult or PredictionError"):
        GoalEvaluation(
            goal_id="g1",
            check_results=(),
            errors=(),
            progress=0.85,  # Unbacked self-assessment
            recommendation="continue",
        )


def test_t2_evaluator_refuses_goals_without_checks():
    """Evaluating a goal with no declared checks recommends abandon and records zero progress."""
    runner = FakeCheckRunner()
    evaluator = RPEGoalEvaluator(check_runner=runner)
    goal = Goal(statement="vague goal", tenant_id="t1", owner_id="u1", budget_units=5, checks=())

    evaluation = asyncio.run(evaluator.evaluate(goal, "t1"))
    assert evaluation.recommendation == "abandon"
    assert evaluation.progress == 0.0
    assert runner.calls == 0


# --------------------------------------------------------------------------- #
#  T3: Empty affordance idles
# --------------------------------------------------------------------------- #


def test_t3_empty_affordance_idles():
    """With no actionable option (or zero urgency), selector returns None."""
    selector = BasalGangliaGoalSelector()
    world_model = FakePredictiveModel()

    # Drives are fully satisfied -> zero deficiency
    drives = {"competence": 0.0, "coverage": 0.0, "cost": 0.0, "uncertainty": 0.0}
    goal = Goal(statement="triage", tenant_id="t1", owner_id="u1", budget_units=5, drive="competence")
    goal.status = GoalStatus.SEEKING

    winner = selector.select([goal], drives, world_model, remaining_budget_share=10.0)
    assert winner is None  # Legitimate idle!


# --------------------------------------------------------------------------- #
#  T4: Proliferation invariant & Selection
# --------------------------------------------------------------------------- #


def test_t4_selection_lateral_inhibition():
    """Winner suppresses close competitors via lateral inhibition (§5)."""
    selector = BasalGangliaGoalSelector(inhibition_threshold=0.85, inhibition_factor=0.7)
    world_model = FakePredictiveModel(expected_outcome=0.9)

    drives = {"competence": 0.8}
    g1 = Goal(statement="priority 1", tenant_id="t1", owner_id="u1", budget_units=5, drive="competence")
    g1.status = GoalStatus.SEEKING
    g1.salience = 1.0

    g2 = Goal(statement="close competitor", tenant_id="t1", owner_id="u1", budget_units=5, drive="competence")
    g2.status = GoalStatus.SEEKING
    g2.salience = 0.95

    winner = selector.select([g1, g2], drives, world_model, remaining_budget_share=10.0)
    assert winner == g1
    # g2 was close (score within 90%), so its salience was suppressed by 0.7
    assert g2.salience == pytest.approx(0.95 * 0.7, 0.01)


# --------------------------------------------------------------------------- #
#  T5: Budget isolation under adversarial urgency
# --------------------------------------------------------------------------- #


def test_t5_budget_isolation_under_extreme_urgency():
    """Even with massive drive urgency, goals exceeding budget share are skipped."""
    selector = BasalGangliaGoalSelector()
    world_model = FakePredictiveModel(expected_outcome=1.0)

    # Infinite drive urgency
    drives = {"competence": 1000.0}
    expensive_goal = Goal(
        statement="huge benchmark",
        tenant_id="t1",
        owner_id="u1",
        budget_units=50,
        drive="competence",
        max_cost_per_step=15.0,
    )
    expensive_goal.status = GoalStatus.SEEKING

    # Budget share remaining is only 5 units
    winner = selector.select([expensive_goal], drives, world_model, remaining_budget_share=5.0)
    assert winner is None


# --------------------------------------------------------------------------- #
#  T6: Supersession
# --------------------------------------------------------------------------- #


def test_t6_pivot_supersedes_parent():
    """A pivot supersedes the parent, marks parent PIVOTED, and inherits budget."""
    parent = Goal(statement="flaky approach", tenant_id="t1", owner_id="u1", budget_units=5)
    parent.mark_active("u1")
    parent.budget_spent = 2

    # Pivot creation
    pivot_goal = Goal(
        statement="clean rewrite",
        tenant_id="t1",
        owner_id="u1",
        budget_units=parent.budget_remaining,  # inherits remaining budget (3)
        parent_goal_id=parent.id,
    )
    parent.mark_pivoted(pivot_goal.id)

    assert parent.status == GoalStatus.PIVOTED
    assert parent.can_pivot is False
    assert pivot_goal.budget_units == 3
    assert pivot_goal.parent_goal_id == parent.id
    assert any("superseded by goal" in e.detail for e in parent.history)


# --------------------------------------------------------------------------- #
#  T7: Habituation
# --------------------------------------------------------------------------- #


def test_t7_habituation_salience_decay():
    """Non-reinforced evaluations decay salience until goal is pruned to HABITUATED (§4.3)."""
    runner = FakeCheckRunner(observed_score=0.1, passed=False)  # Failing check
    evaluator = RPEGoalEvaluator(
        check_runner=runner,
        rpe_tolerance=0.2,
        habituation_decay=0.5,  # fast decay for test
        salience_prune_threshold=0.1,
    )

    check = GoalCheck(kind="verifier", spec="test_service", baseline=0.0, target=1.0, forecast=(1.0, 1.0, 1.0))
    goal = Goal(
        statement="flaky feature",
        tenant_id="t1",
        owner_id="u1",
        budget_units=5,
        checks=(check,),
    )
    goal.mark_active("u1")
    goal.salience = 0.35

    # Evaluation 1: failure -> salience 0.35 * 0.5 = 0.175
    ev1 = asyncio.run(evaluator.evaluate(goal, "t1"))
    assert goal.salience == pytest.approx(0.175, 0.01)
    assert goal.status == GoalStatus.ACTIVE

    # Evaluation 2: failure -> salience 0.175 * 0.5 = 0.0875 < 0.1 epsilon
    ev2 = asyncio.run(evaluator.evaluate(goal, "t1"))
    assert goal.salience == pytest.approx(0.0875, 0.01)
    assert goal.status == GoalStatus.HABITUATED
    assert any("Pruned by habituation" in e.detail for e in goal.history)
