"""GoalSelector - basal ganglia action selection circuit with lateral inhibition (§5)."""

from __future__ import annotations

from typing import Mapping, Sequence

from nexus.domain.entities.drive import WorldState
from nexus.domain.entities.goal import Goal, GoalStatus
from nexus.domain.ports.goal_selection import GoalSelectorPort
from nexus.domain.ports.world_model import PredictiveModelPort


class BasalGangliaGoalSelector(GoalSelectorPort):
    """
    Candidate goals compete for ONE action channel.
    Selection is biased by:
        urgency(drive) * salience * expected_gain / max(cost, eps)
    subject to lateral inhibition so the winner suppresses close competitors.
    """

    def __init__(
        self,
        inhibition_threshold: float = 0.90,
        inhibition_factor: float = 0.70,
        min_urgency_epsilon: float = 1e-4,
    ) -> None:
        self._inhibition_threshold = inhibition_threshold
        self._inhibition_factor = inhibition_factor
        self._eps = min_urgency_epsilon

    def select(
        self,
        goals: Sequence[Goal],
        drives: Mapping[str, float],
        world_model: PredictiveModelPort,
        remaining_budget_share: float,
    ) -> Goal | None:
        """
        Select the single most pressing actionable goal.
        Returns None if no candidate qualifies or budget exhausted (allows idling).
        """
        scored: list[tuple[float, Goal]] = []
        dummy_state = WorldState()

        for g in goals:
            # Only goals in SEEKING or ACTIVE can execute
            if g.status not in (GoalStatus.SEEKING, GoalStatus.ACTIVE):
                continue

            # Drive urgency * salience
            drive_urgency = drives.get(g.drive, 0.0)
            u = drive_urgency * g.salience
            if u <= self._eps:
                continue

            # Forecast expected gain and cost from world model
            forecast = world_model.forecast(dummy_state, g)
            ev = forecast.expected_outcome
            cost = max(g.max_cost_per_step, 0.1)

            # Cost gating against remaining budget share
            if cost > remaining_budget_share:
                continue

            # Score = (u * ev) / cost
            score = (u * ev) / max(cost, self._eps)
            scored.append((score, g))

        if not scored:
            return None

        # Winner-take-all
        top_score, winner = max(scored, key=lambda t: t[0])

        # Lateral inhibition: suppress close competitors this cycle
        for score, g in scored:
            if g is not winner and score >= self._inhibition_threshold * top_score:
                g.salience *= self._inhibition_factor

        return winner
