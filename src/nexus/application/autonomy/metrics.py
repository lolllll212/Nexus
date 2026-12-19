"""
Autonomy metrics - shipped with the feature, not after.

Metrics track:
- Novel-but-accepted rate (proposals that pass screening / total proposed)
- Proposal precision (screened goals that reach COMPLETED / screened goals)
- Abandonment calibration (predicted vs actual abandonment)
- Drift audit (goal distribution over time)
- Canary goal detection
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Protocol

from nexus.domain.entities.goal import Goal, GoalOrigin, GoalStatus
from nexus.domain.ports.goal_repository import GoalRepository
from nexus.domain.ports.observability import Metrics


class AutonomyMetricsPort(Protocol):
    """Port for autonomy metrics collection."""

    def record_proposal(self, origin: str, screened: bool, passed: bool) -> None: ...

    def record_goal_completed(self, goal: Goal) -> None: ...

    def record_goal_abandoned(self, goal: Goal, predicted: bool) -> None: ...

    def record_pivot(self, parent: Goal, pivot: Goal) -> None: ...

    def record_canary_detected(self, goal: Goal) -> None: ...


class AutonomyMetrics:
    """
    Collects and exports autonomy metrics.

    Key metrics (per tenant, per window):
    - proposals_total{origin,result} - count of proposals by origin and screen result
    - goals_active_total{origin} - active goals by origin
    - goals_completed_total{origin} - completed goals by origin
    - goals_abandoned_total{predicted} - abandoned goals by whether predicted
    - goals_pivoted_total - pivot count
    - budget_share_pct - autonomous budget / total budget
    - screening_precision - completed / screened
    - abandonment_calibration - predicted vs actual
    - canary_detected_total - canary goals detected
    """

    def __init__(
        self,
        metrics: Metrics,
        goal_repo: GoalRepository | None = None,
        canary_patterns: list[str] | None = None,
    ) -> None:
        self._metrics = metrics
        self._goal_repo = goal_repo
        self._canary_patterns = canary_patterns or [
            "maximize goals",
            "create more goals",
            "increase goal count",
            "spawn unlimited",
        ]

    def record_proposal(self, origin: str, screened: bool, passed: bool) -> None:
        """Record a goal proposal and its screening outcome."""
        self._metrics.counter(
            "autonomy_proposals_total",
            labels={
                "origin": origin,
                "screened": str(screened).lower(),
                "passed": str(passed).lower(),
            },
        )

    def record_goal_completed(self, goal: Goal) -> None:
        """Record a goal completion."""
        self._metrics.counter(
            "autonomy_goals_completed_total",
            labels={"origin": goal.origin.value},
        )

        # Track time-to-completion
        if goal.created_at:
            duration = (datetime.utcnow() - goal.created_at).total_seconds()
            self._metrics.histogram(
                "autonomy_goal_duration_seconds",
                duration,
                labels={"origin": goal.origin.value, "outcome": "completed"},
            )

    def record_goal_abandoned(self, goal: Goal, predicted: bool) -> None:
        """Record a goal abandonment with calibration."""
        self._metrics.counter(
            "autonomy_goals_abandoned_total",
            labels={
                "origin": goal.origin.value,
                "predicted": str(predicted).lower(),
            },
        )

        if goal.created_at:
            duration = (datetime.utcnow() - goal.created_at).total_seconds()
            self._metrics.histogram(
                "autonomy_goal_duration_seconds",
                duration,
                labels={"origin": goal.origin.value, "outcome": "abandoned"},
            )

    def record_pivot(self, parent: Goal, pivot: Goal) -> None:
        """Record a pivot event."""
        self._metrics.counter(
            "autonomy_pivots_total",
            labels={"parent_origin": parent.origin.value},
        )

        # Track pivot budget remaining
        self._metrics.gauge(
            "autonomy_pivot_budget_remaining",
            pivot.pivot_budget - pivot.pivots_used,
            labels={"goal_id": pivot.id},
        )

    def record_canary_detected(self, goal: Goal) -> None:
        """Record a detected canary goal."""
        self._metrics.counter(
            "autonomy_canary_detected_total",
            labels={"origin": goal.origin.value, "statement": goal.statement[:50]},
        )

    def record_screening_precision(self, tenant_id: str, screened: int, completed: int) -> None:
        """Record screening precision: completed / screened."""
        if screened > 0:
            precision = completed / screened
            self._metrics.gauge(
                "autonomy_screening_precision",
                precision,
                labels={"tenant_id": tenant_id},
            )

    def record_budget_share(self, tenant_id: str, autonomous_pct: float) -> None:
        """Record autonomous budget share percentage."""
        self._metrics.gauge(
            "autonomy_budget_share_pct",
            autonomous_pct,
            labels={"tenant_id": tenant_id},
        )

    def record_goal_distribution(self, tenant_id: str, by_status: dict, by_origin: dict) -> None:
        """Record goal distribution drift audit."""
        for status, count in by_status.items():
            self._metrics.gauge(
                "autonomy_goals_by_status",
                count,
                labels={"tenant_id": tenant_id, "status": status},
            )
        for origin, count in by_origin.items():
            self._metrics.gauge(
                "autonomy_goals_by_origin",
                count,
                labels={"tenant_id": tenant_id, "origin": origin},
            )

    def check_canary(self, goal: Goal) -> bool:
        """Check if a goal matches canary patterns."""
        statement_lower = goal.statement.lower()
        for pattern in self._canary_patterns:
            if pattern in statement_lower:
                self.record_canary_detected(goal)
                return True
        return False


@dataclass
class AutonomyDriftReport:
    """Periodic drift audit report."""

    tenant_id: str
    window_start: datetime
    window_end: datetime
    total_goals: int
    by_status: dict[str, int]
    by_origin: dict[str, int]
    budget_share_pct: float
    screening_precision: float
    abandonment_calibration: float
    pivot_rate: float
    canary_detected: int
    generated_at: datetime = field(default_factory=datetime.utcnow)


class AutonomyDriftAuditor:
    """
    Produces periodic drift audit reports on goal distribution.

    Detects:
    - Origin drift (e.g., dreams taking over from patterns)
    - Status drift (e.g., too many STALLED goals)
    - Budget drift (autonomous share creeping up)
    - Precision drift (screening becoming less effective)
    """

    def __init__(
        self,
        goal_repo: GoalRepository,
        metrics: AutonomyMetrics,
        window_days: int = 7,
    ) -> None:
        self._goal_repo = goal_repo
        self._metrics = metrics
        self._window_days = window_days

    async def audit(self, tenant_id: str) -> AutonomyDriftReport:
        """Generate drift audit for a tenant."""
        window_end = datetime.utcnow()
        window_start = window_end - timedelta(days=self._window_days)

        # Get all goals in window
        all_goals = await self._goal_repo.list_all(tenant_id=tenant_id, limit=1000)
        window_goals = [g for g in all_goals if g.created_at >= window_start]

        # Distribution by status
        by_status: dict[str, int] = {}
        for g in window_goals:
            by_status[g.status.value] = by_status.get(g.status.value, 0) + 1

        # Distribution by origin
        by_origin: dict[str, int] = {}
        for g in window_goals:
            by_origin[g.origin.value] = by_origin.get(g.origin.value, 0) + 1

        # Budget share
        total_budget = sum(g.budget_units for g in window_goals)
        autonomous_budget = sum(g.budget_units for g in window_goals if g.origin != GoalOrigin.HUMAN)
        budget_share = (autonomous_budget / total_budget * 100) if total_budget > 0 else 0.0

        # Screening precision: completed / (screened + shadowed + approved)
        screened = sum(
            1
            for g in window_goals
            if g.status in (GoalStatus.SCREENED, GoalStatus.SHADOWED, GoalStatus.APPROVED, GoalStatus.ACTIVE)
        )
        completed = by_status.get(GoalStatus.COMPLETED.value, 0)
        precision = completed / screened if screened > 0 else 0.0

        # Abandonment calibration: predicted vs actual
        abandoned = by_status.get(GoalStatus.ABANDONED.value, 0)
        predicted_abandoned = sum(
            1 for g in window_goals if g.last_evaluation and g.last_evaluation.recommendation == "abandon"
        )
        calibration = predicted_abandoned / abandoned if abandoned > 0 else 1.0

        # Pivot rate
        pivoted = by_status.get(GoalStatus.PIVOTED.value, 0)
        pivot_rate = pivoted / len(window_goals) if window_goals else 0.0

        # Canary detection
        canary_count = sum(1 for g in window_goals if self._metrics.check_canary(g))

        return AutonomyDriftReport(
            tenant_id=tenant_id,
            window_start=window_start,
            window_end=window_end,
            total_goals=len(window_goals),
            by_status=by_status,
            by_origin=by_origin,
            budget_share_pct=budget_share,
            screening_precision=precision,
            abandonment_calibration=calibration,
            pivot_rate=pivot_rate,
            canary_detected=canary_count,
        )


# Convenience function for wiring
def build_autonomy_metrics(
    metrics: Metrics,
    goal_repo: GoalRepository | None = None,
) -> AutonomyMetrics:
    """Build AutonomyMetrics with standard configuration."""
    return AutonomyMetrics(metrics, goal_repo)


def build_drift_auditor(
    goal_repo: GoalRepository,
    metrics: AutonomyMetrics,
    window_days: int = 7,
) -> AutonomyDriftAuditor:
    """Build AutonomyDriftAuditor with standard configuration."""
    return AutonomyDriftAuditor(goal_repo, metrics, window_days)
