"""
RL strategy selector - deep reinforcement learning action selection.

Nexus treats every tool call / error-recovery decision as a reinforcement
learning problem:

* state_key  - a compact fingerprint of the current situation
               (e.g. "duckduckgo:rate_limit", "python:syntax_error")
* action_id  - the tool or recovery approach to try
               (e.g. "web_search", "web_search:lite", "edit_file", "undo")
* reward     - +1.0 for success, -1.0 for failure, shaped values in between

The basal ganglia (ActionPolicyStore) holds state-action Q-values.  The
selector picks actions with epsilon-greedy exploration: early on it explores
(bottom), and as Q-values converge it exploits the best-known action
(advance).  Every outcome is recorded so the 48-hour improvement curve can
be measured and displayed.

This is intentionally dependency-light: it only needs the ActionPolicyStore
port, so it works with the in-memory store in tests and Redis in production.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from nexus.domain.ports.cognition import ActionPolicyStore


@dataclass(frozen=True)
class RLActionSelection:
    state_key: str
    action_id: str
    q_value: float
    explored: bool  # True when epsilon-groove picked a random action
    timestamp: str


class RLStrategySelector:
    """Epsilon-greedy RL action selector over the basal-ganglia Q-table.

    Usage:
        selector = RLStrategySelector(policy_store)
        pick = selector.select_action(
            "duckduckgo:rate_limit",
            ["web_search", "web_search:lite", "web_fetch"],
            epsilon=0.2,
        )
        # ... execute pick.action_id ...
        selector.record_outcome(
            pick.state_key, pick.action_id, reward=1.0, succeeded=True
        )
    """

    def __init__(self, policy_store: ActionPolicyStore, rng: random.Random | None = None) -> None:
        self._store = policy_store
        self._rng = rng or random.Random()

    # ------------------------------------------------------------------ #
    #  Action selection
    # ------------------------------------------------------------------ #

    async def select_action(
        self,
        state_key: str,
        candidate_actions: list[str],
        *,
        epsilon: float = 0.1,
    ) -> RLActionSelection:
        """Pick an action for ``state_key`` using epsilon-greedy over Q-values.

        With probability ``epsilon`` a random candidate is chosen (exploration,
        the "bottom" of the curve).  Otherwise the action with the highest
        Q-value is chosen (exploitation, the "advance" of the curve).
        """
        if not candidate_actions:
            raise ValueError("candidate_actions must not be empty")
        epsilon = max(0.0, min(1.0, float(epsilon)))

        q_values: dict[str, float] = {}
        for action_id in candidate_actions:
            q_values[action_id] = await self._store.get_value(state_key, action_id)

        best_action = max(candidate_actions, key=lambda a: q_values[a])
        best_q = q_values[best_action]

        if self._rng.random() < epsilon and len(candidate_actions) > 1:
            # Explore: pick a non-best action to keep learning.
            non_best = [a for a in candidate_actions if a != best_action]
            action_id = self._rng.choice(non_best) if non_best else best_action
            explored = True
        else:
            action_id = best_action
            explored = False

        return RLActionSelection(
            state_key=state_key,
            action_id=action_id,
            q_value=q_values[action_id],
            explored=explored,
            timestamp=datetime.now(UTC).isoformat(),
        )

    async def select_action_softmax(
        self,
        state_key: str,
        candidate_actions: list[str],
        *,
        temperature: float = 1.0,
    ) -> RLActionSelection:
        """Pick an action using softmax (Boltzmann) exploration over Q-values.

        Higher temperature -> more exploration; lower temperature -> more
        exploitation.  This is the "deep RL" flavour: the policy smoothly
        shifts from random to deterministic as Q-values separate.
        """
        if not candidate_actions:
            raise ValueError("candidate_actions must not be empty")
        temperature = max(1e-6, float(temperature))

        q_values = {a: await self._store.get_value(state_key, a) for a in candidate_actions}
        max_q = max(q_values.values())
        # Numerically stable softmax.
        exp_values = {a: math.exp((q - max_q) / temperature) for a, q in q_values.items()}
        total = sum(exp_values.values())
        probs = {a: v / total for a, v in exp_values.items()}

        draw = self._rng.random()
        cumulative = 0.0
        chosen = candidate_actions[-1]
        for action_id in candidate_actions:
            cumulative += probs[action_id]
            if draw <= cumulative:
                chosen = action_id
                break

        # Treated as "explored" whenever the chosen action isn't the strict best.
        best_action = max(candidate_actions, key=lambda a: q_values[a])
        explored = chosen != best_action

        return RLActionSelection(
            state_key=state_key,
            action_id=chosen,
            q_value=q_values[chosen],
            explored=explored,
            timestamp=datetime.now(UTC).isoformat(),
        )

    # ------------------------------------------------------------------ #
    #  Outcome recording + improvement measurement
    # ------------------------------------------------------------------ #

    async def record_outcome(
        self,
        state_key: str,
        action_id: str,
        reward: float,
        *,
        succeeded: bool,
        occurred_at: datetime | None = None,
        context: dict[str, Any] | None = None,
    ) -> None:
        """Record an outcome trace and update the Q-value (Q-learning step)."""
        await self._store.record_outcome(
            state_key,
            action_id,
            reward,
            succeeded=succeeded,
            occurred_at=occurred_at,
            context=context,
        )
        # Simple Q-learning update: Q(s,a) <- Q(s,a) + lr * (reward - Q(s,a))
        current = await self._store.get_value(state_key, action_id)
        lr = 0.2
        updated = current + lr * (float(reward) - current)
        await self._store.set_value(state_key, action_id, updated)

    async def improvement_metrics(
        self,
        *,
        window_hours: int = 48,
        from_timestamp: datetime | None = None,
        to_timestamp: datetime | None = None,
    ) -> dict[str, Any]:
        """Return RL improvement metrics for the trailing window.

        The ``stage`` field describes where Nexus is on the bottom->advance
        curve: cold_start, learning, advancing, advanced.
        """
        return await self._store.improvement_metrics(
            window_hours=window_hours,
            from_timestamp=from_timestamp,
            to_timestamp=to_timestamp,
        )

    async def recent_outcomes(
        self,
        *,
        window_hours: int = 48,
        limit: int = 200,
    ) -> list[dict[str, Any]]:
        return await self._store.recent_outcomes(window_hours=window_hours, limit=limit)
