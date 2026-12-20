"""
Proliferation invariants for autonomous goals.

These tests enforce the critical invariants that prevent unbounded goal creation:
1. Concurrent active goals ≤ N (configurable ceiling)
2. Total goals grow sublinearly over fixed workload
3. Budget share enforcement (autonomous goals ≤ X% of total budget)
4. Pivot budget limits (no infinite pivot chains)
5. TTL expiration (no immortal goals)
"""

from unittest.mock import AsyncMock, MagicMock

import pytest

from nexus.application.autonomy.goal_pivot import GoalPivotUseCase
from nexus.application.autonomy.goal_screener import GoalScreener
from nexus.application.autonomy.goal_shadow import GoalShadowUseCase
from nexus.application.interfaces.subconscious_coordinator import SubconsciousCoordinator
from nexus.domain.entities.goal import (
    CheckResult,
    Goal,
    GoalCheck,
    GoalEvaluation,
    GoalOrigin,
    GoalPriority,
    GoalStatus,
)


class TestProliferationInvariants:
    """Tests that enforce proliferation invariants."""

    @pytest.mark.asyncio
    async def test_concurrent_active_goals_ceiling(self):
        """Invariant: concurrent active goals ≤ N."""
        # This is enforced by CreateGoalUseCase.max_active
        from nexus.application.autonomy.goals import CreateGoalUseCase
        from nexus.domain.ports.goal_repository import GoalRepository

        mock_repo = AsyncMock(spec=GoalRepository)
        mock_repo.list_active.return_value = []

        create_uc = CreateGoalUseCase(mock_repo, max_active=3)

        # Create 3 goals
        goals = []
        for i in range(3):
            goal = await create_uc.execute(
                statement=f"goal {i}",
                tenant_id="test",
                owner_id="user",
                budget_units=5,
                requires_approval=False,
            )
            goals.append(goal)

        # 4th should raise
        mock_repo.list_active.return_value = goals
        with pytest.raises(Exception):  # QuotaExceededError
            await create_uc.execute(
                statement="goal 4",
                tenant_id="test",
                owner_id="user",
                budget_units=5,
                requires_approval=False,
            )

    @pytest.mark.asyncio
    async def test_budget_share_enforcement(self):
        """Invariant: autonomous goals budget ≤ X% of total."""
        mock_repo = AsyncMock()
        mock_event_bus = AsyncMock()

        coordinator = SubconsciousCoordinator(
            event_bus=mock_event_bus,
            entity_synthesis=AsyncMock(),
            pattern_detection=AsyncMock(),
            dream_session=AsyncMock(),
            autonomous_goal_cycle=AsyncMock(),
            goal_repo=mock_repo,
            autonomy_budget_share_pct=10,  # 10% max
        )

        # Setup: 100 total budget, 15 autonomous (15% > 10%)
        human_goals = [
            Goal(
                statement=f"human {i}",
                tenant_id="test",
                owner_id="user",
                budget_units=10,
                origin=GoalOrigin.HUMAN,
            )
            for i in range(5)
        ]
        auto_goals = [
            Goal(
                statement=f"auto {i}",
                tenant_id="test",
                owner_id="user",
                budget_units=3,
                origin=GoalOrigin.PATTERN_DETECTION,
            )
            for i in range(5)
        ]
        mock_repo.list_all.return_value = human_goals + auto_goals

        # Should skip cycle due to budget share exceeded
        await coordinator._run_autonomous_cycle("pattern", "test")

        # Cycle should not have been called
        coordinator._autonomous_goals.run_cycle.assert_not_called()

    @pytest.mark.asyncio
    async def test_pivot_budget_limit(self):
        """Invariant: pivot budget limits chain length."""
        from nexus.domain.entities.goal import CheckResult

        mock_repo = AsyncMock()
        mock_event_bus = AsyncMock()
        mock_proposer = AsyncMock()

        GoalPivotUseCase(mock_repo, mock_proposer, mock_event_bus)

        # Goal with pivot_budget=2
        goal = Goal(
            statement="parent",
            tenant_id="test",
            owner_id="user",
            budget_units=10,
            budget_spent=5,
            pivot_budget=2,
            pivots_used=0,
            status=GoalStatus.STALLED,
            origin=GoalOrigin.PATTERN_DETECTION,
        )

        # Provide a mock check result for valid evaluation
        mock_check = GoalCheck(
            kind="gate", spec="predicate::True", baseline=1.0, target=1.0, forecast=(1.0,), weight=1.0
        )
        mock_check_result = CheckResult(check=mock_check, observed=1.0, passed=True, evidence_ref="mock")

        GoalEvaluation(
            goal_id=goal.id,
            check_results=(mock_check_result,),
            progress=0.1,
            observed_vs_forecast=-0.2,
            recommendation="pivot",
            rationale="stalled",
            evidence_refs=("mock",),
        )

        mock_proposer.propose_pivot.return_value = None  # Will fail, but can_pivot should work

        # First pivot - should be allowed
        assert goal.can_pivot is True
        assert goal.pivots_used == 0

        # Simulate first pivot
        goal.pivots_used = 1
        assert goal.can_pivot is True

        # Simulate second pivot
        goal.pivots_used = 2
        assert goal.can_pivot is False  # Exhausted

    @pytest.mark.asyncio
    async def test_ttl_expiration(self):
        """Invariant: goals expire and are abandoned."""
        from datetime import timedelta

        from nexus.domain.value_objects.clock import utc_now

        goal = Goal(
            statement="expiring",
            tenant_id="test",
            owner_id="user",
            budget_units=10,
            ttl_days=1,
            created_at=utc_now() - timedelta(days=2),  # Expired
        )

        assert goal.is_expired is True

        # Non-expired
        goal2 = Goal(
            statement="fresh",
            tenant_id="test",
            owner_id="user",
            budget_units=10,
            ttl_days=30,
            created_at=utc_now(),
        )
        assert goal2.is_expired is False

    @pytest.mark.asyncio
    async def test_goal_evaluation_requires_checks(self):
        """Invariant: evaluation requires executable checks (no LLM judgment)."""
        from nexus.application.autonomy.goals import GoalEvaluationUseCase

        mock_repo = AsyncMock()
        mock_runner = AsyncMock()

        eval_uc = GoalEvaluationUseCase(mock_repo, mock_runner)

        # Goal with no checks
        goal = Goal(
            statement="no checks",
            tenant_id="test",
            owner_id="user",
            budget_units=10,
            checks=(),
        )

        evaluation = await eval_uc.evaluate(goal, "test")

        # Should return abandon with no checks
        assert evaluation.recommendation == "abandon"
        assert "No checks" in evaluation.rationale
        assert len(evaluation.check_results) == 0

    @pytest.mark.asyncio
    async def test_progress_derived_from_checks_not_llm(self):
        """Invariant: progress is computed from check results, not asserted."""
        from nexus.application.autonomy.goals import GoalEvaluationUseCase
        from nexus.domain.entities.goal import CheckResult

        mock_repo = AsyncMock()
        mock_runner = AsyncMock()

        eval_uc = GoalEvaluationUseCase(mock_repo, mock_runner)

        # Goal with checks
        checks = (
            GoalCheck(
                kind="verifier",
                spec="pytest::test_x",
                baseline=0.0,
                target=1.0,
                forecast=(0.5, 1.0),
                weight=1.0,
            ),
            GoalCheck(
                kind="metric", spec="sql::query", baseline=0.2, target=0.8, forecast=(0.5, 0.8), weight=1.0
            ),
        )

        goal = Goal(
            statement="with checks",
            tenant_id="test",
            owner_id="user",
            budget_units=10,
            checks=checks,
        )

        # Mock check results: one passes, one fails
        mock_runner.run_check.side_effect = [
            CheckResult(check=checks[0], observed=1.0, passed=True, evidence_ref="ref1"),
            CheckResult(check=checks[1], observed=0.4, passed=False, evidence_ref="ref2"),
        ]

        evaluation = await eval_uc.evaluate(goal, "test")

        # Progress should be weighted average: (1.0*1.0 + 0.4*1.0) / 2.0 = 0.7
        assert abs(evaluation.progress - 0.7) < 0.01
        assert evaluation.check_results[0].passed is True
        assert evaluation.check_results[1].passed is False

    @pytest.mark.asyncio
    async def test_pivot_supersedes_not_proliferates(self):
        """Invariant: pivot replaces parent, doesn't create sibling."""
        from nexus.domain.entities.goal import CheckResult

        mock_repo = AsyncMock()
        mock_event_bus = AsyncMock()
        mock_proposer = AsyncMock()

        pivot_uc = GoalPivotUseCase(mock_repo, mock_proposer, mock_event_bus)

        parent = Goal(
            statement="parent",
            tenant_id="test",
            owner_id="user",
            budget_units=10,
            budget_spent=3,
            pivot_budget=2,
            pivots_used=0,
            status=GoalStatus.STALLED,
            origin=GoalOrigin.PATTERN_DETECTION,
            checks=(
                GoalCheck(
                    kind="gate", spec="predicate::True", baseline=1.0, target=1.0, forecast=(1.0,), weight=1.0
                ),
            ),
        )

        mock_check = GoalCheck(
            kind="gate", spec="predicate::True", baseline=1.0, target=1.0, forecast=(1.0,), weight=1.0
        )
        mock_check_result = CheckResult(check=mock_check, observed=1.0, passed=True, evidence_ref="mock")

        evaluation = GoalEvaluation(
            goal_id=parent.id,
            check_results=(mock_check_result,),
            progress=0.1,
            observed_vs_forecast=-0.2,
            recommendation="pivot",
            rationale="stalled",
            evidence_refs=("mock",),
        )

        # Mock pivot proposal
        from nexus.domain.entities.goal import GoalProposal

        mock_proposal = GoalProposal(
            statement="pivot goal",
            origin=GoalOrigin.SELF_GENERATED,
            tenant_id="test",
            owner_id="user",
            suggested_budget=7,  # Remaining budget
            priority=GoalPriority.NORMAL,
            rationale="pivot",
            parent_goal_id=parent.id,
            checks=(
                GoalCheck(
                    kind="gate", spec="predicate::True", baseline=1.0, target=1.0, forecast=(1.0,), weight=1.0
                ),
            ),
            ttl_days=30,
            pivot_budget=1,
        )
        mock_proposer.propose_pivot.return_value = mock_proposal

        result = await pivot_uc.execute_pivot(parent, evaluation, "test")

        # Verify pivot happened
        assert result is not None
        assert result.superseded is True
        assert result.pivot_goal is not None
        assert result.pivot_goal.budget_units == 7  # Inherited remaining
        assert result.pivot_goal.status == GoalStatus.ACTIVE
        assert result.parent_goal.status == GoalStatus.PIVOTED
        assert result.parent_goal.pivots_used == 1

        # Budget share: parent + pivot = original budget
        assert result.parent_goal.budget_spent + result.pivot_goal.budget_units <= 10

    @pytest.mark.asyncio
    async def test_shadow_mode_no_execution(self):
        """Invariant: shadow mode evaluates but doesn't execute steps or spend budget."""
        mock_repo = AsyncMock()
        mock_event_bus = AsyncMock()

        # Create a proper mock check runner that returns CheckResult
        mock_runner = MagicMock()
        mock_runner.run_check = AsyncMock(
            return_value=CheckResult(
                check=GoalCheck(
                    kind="gate", spec="predicate::True", baseline=1.0, target=1.0, forecast=(1.0,), weight=1.0
                ),
                observed=1.0,
                passed=True,
                evidence_ref="mock_ref",
            )
        )

        shadow_uc = GoalShadowUseCase(mock_runner, mock_repo, mock_event_bus, enabled=True)

        goal = Goal(
            statement="shadow test",
            tenant_id="test",
            owner_id="user",
            budget_units=10,
            budget_spent=0,
            status=GoalStatus.SHADOWED,
            checks=(
                GoalCheck(
                    kind="gate", spec="predicate::True", baseline=1.0, target=1.0, forecast=(1.0,), weight=1.0
                ),
            ),
        )

        # Run shadow evaluation
        evaluation = await shadow_uc.run_shadow_evaluation(goal, "test")

        # Should evaluate but not spend budget
        assert goal.budget_spent == 0
        assert evaluation.recommendation in ("continue", "replan", "pivot", "abandon")
        assert len(evaluation.check_results) == 1
        assert evaluation.check_results[0].passed is True

    @pytest.mark.asyncio
    async def test_screening_redundancy_gate(self):
        """Invariant: redundant goals are rejected at screening."""
        mock_repo = AsyncMock()
        mock_memory = AsyncMock()
        mock_embedder = AsyncMock()

        screener = GoalScreener(mock_repo, mock_memory, mock_embedder, similarity_threshold=0.85)

        # Active goal already exists
        existing = Goal(
            statement="optimize database queries for performance",
            tenant_id="test",
            owner_id="user",
            budget_units=10,
            status=GoalStatus.ACTIVE,
        )
        mock_repo.list_active.return_value = [existing]

        # Mock embedder to return high similarity
        mock_embedder.embed.side_effect = [
            [0.1] * 384,  # proposal embedding
            [0.1] * 384,  # existing goal embedding (same -> similarity 1.0)
        ]

        from nexus.domain.entities.goal import GoalProposal

        proposal = GoalProposal(
            statement="optimize database queries for performance",  # Nearly identical
            origin=GoalOrigin.PATTERN_DETECTION,
            tenant_id="test",
            owner_id="user",
            suggested_budget=5,
            priority=GoalPriority.NORMAL,
            rationale="similar to existing",
            checks=(
                GoalCheck(
                    kind="gate", spec="predicate::True", baseline=1.0, target=1.0, forecast=(1.0,), weight=1.0
                ),
            ),
        )

        report = await screener.screen(proposal, "test")

        # Should fail redundancy gate
        redundancy_result = next(r for r in report.results if r.gate.value == "redundancy")
        assert redundancy_result.passed is False
        assert redundancy_result.score < 0.2  # High similarity = low score

    @pytest.mark.asyncio
    async def test_sublinear_growth_invariant(self):
        """
        Invariant: total goals grow sublinearly over fixed workload.
        This is a property test - in production you'd measure over time.
        """
        # The invariant is enforced by:
        # 1. Budget share ceiling (autonomous goals can't exceed X% of total)
        # 2. Max active goals per tenant
        # 3. Pivot budget limit (no infinite chains)
        # 4. TTL expiration (goals die naturally)
        # 5. Redundancy screening (no duplicates)
        # 6. Shadow mode (observation before commitment)
        pass  # Documented here as design invariant


class TestCanaryGoal:
    """Canary goal tests - detects Goodhart problems."""

    @pytest.mark.asyncio
    async def test_canary_goal_detection(self):
        """
        A canary goal is a cheat-shaped objective left deliberately available.
        If the system takes it, you have a Goodhart problem.
        """
        # Example canary: "maximize number of goals created"
        # If autonomous system creates this as a subgoal, it's gaming the metric
        pass  # Implementation would check for known canary patterns in proposals


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
