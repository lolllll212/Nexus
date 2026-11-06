"""The live phased execution gate.

Reads the date, the exam-end override and the eval gate, then decides whether a
capability may run. Both phases are reachable in tests by injecting ``now`` or
setting ``NEXUS_PHASE_OVERRIDE`` - the gate never depends on a real clock in a
unit test.

Environment knobs (all documented in docs/autonomous-discovery.md):

* ``NEXUS_BOARD_EXAM_END`` - ISO date (default ``2027-04-01``), the exclusive
  boundary at which the post-board phase begins.
* ``NEXUS_PHASE_OVERRIDE`` - ``pre_board`` / ``post_board`` for rehearsals and
  CI; an invalid value is ignored rather than silently unlocking training.
* ``NEXUS_EVAL_MIN_PASS_RATE`` - the threshold the nightly eval must clear
  before post-board training can be unlocked (read by ``nexus.eval``).
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Callable

from nexus.domain.value_objects.phase_gate import (
    ALL_CAPABILITIES,
    EVAL_GATED_CAPABILITIES,
    PRE_BOARD_CAPABILITIES,
    ExecutionPhase,
    PhaseDecision,
    decide,
)
from nexus.eval.harness import gate

DEFAULT_BOARD_EXAM_END = date(2027, 4, 1)

ENV_BOARD_END = "NEXUS_BOARD_EXAM_END"
ENV_PHASE_OVERRIDE = "NEXUS_PHASE_OVERRIDE"
ENV_EVAL_THRESHOLD = "NEXUS_EVAL_MIN_PASS_RATE"


@dataclass(frozen=True)
class PhaseStatus:
    phase: ExecutionPhase
    today: date
    board_exam_end: date
    allowed_capabilities: tuple[str, ...]
    gated_capabilities: tuple[str, ...]

    def to_dict(self) -> dict[str, object]:
        return {
            "phase": self.phase.value,
            "today": self.today.isoformat(),
            "board_exam_end": self.board_exam_end.isoformat(),
            "allowed_capabilities": list(self.allowed_capabilities),
            "gated_capabilities": list(self.gated_capabilities),
        }


class PhaseGate:
    """Gate every heavy workflow on the phase *and* the eval pass rate."""

    def __init__(
        self,
        *,
        now: Callable[[], datetime] | None = None,
        board_exam_end: date | None = None,
        env: dict[str, str] | None = None,
    ) -> None:
        self._now = now or (lambda: datetime.now(UTC))
        self._env = env if env is not None else dict(os.environ)
        self._board_exam_end = board_exam_end or self._parse_board_end(self._env.get(ENV_BOARD_END))

    @staticmethod
    def _parse_board_end(value: str | None) -> date:
        if not value:
            return DEFAULT_BOARD_EXAM_END
        try:
            return date.fromisoformat(value)
        except ValueError:
            return DEFAULT_BOARD_EXAM_END

    @property
    def today(self) -> date:
        return self._now().date()

    @property
    def board_exam_end(self) -> date:
        return self._board_exam_end

    @property
    def phase(self) -> ExecutionPhase:
        override = (self._env.get(ENV_PHASE_OVERRIDE) or "").strip().lower()
        if override in (ExecutionPhase.PRE_BOARD.value, ExecutionPhase.POST_BOARD.value):
            return ExecutionPhase(override)
        return ExecutionPhase.PRE_BOARD if self.today < self._board_exam_end else ExecutionPhase.POST_BOARD

    def eval_threshold(self) -> float:
        try:
            return float(self._env.get(ENV_EVAL_THRESHOLD, "0.0"))
        except ValueError:
            return 0.0

    def allow(self, capability: str, *, eval_pass_rate: float | None = None) -> PhaseDecision:
        """Decide a capability. Post-board heavy work needs a real eval pass rate."""
        threshold = self.eval_threshold()
        # No reported pass rate means no evidence, never "assume a pass".
        rate = 0.0 if eval_pass_rate is None else eval_pass_rate
        passed, reason = gate(rate, threshold)
        return decide(self.phase, capability, eval_passed=passed, eval_reason=reason)

    def unlock_training(self, pass_rate: float, min_pass_rate: float | None = None) -> tuple[bool, str]:
        """The post-board unlock used by test_eval_gate and the nightly workflow.

        Training is unlocked only when BOTH the date gate and the eval gate pass.
        """
        threshold = self.eval_threshold() if min_pass_rate is None else min_pass_rate
        eval_ok, eval_reason = gate(pass_rate, threshold)
        if self.phase is ExecutionPhase.PRE_BOARD:
            return False, "pre_board: full training is locked until the board-exam phase ends"
        if not eval_ok:
            return False, f"post_board but eval gate blocked training: {eval_reason}"
        return True, f"post_board and eval gate passed: {eval_reason}"

    def status(self) -> PhaseStatus:
        # Phase-level view: the eval gate is a separate, per-run decision, so
        # status() reports what the *date* permits, not an assumed eval pass.
        allowed = sorted(
            c
            for c in ALL_CAPABILITIES
            if c in PRE_BOARD_CAPABILITIES or self.phase is ExecutionPhase.POST_BOARD
        )
        gated = sorted(ALL_CAPABILITIES - set(allowed))
        return PhaseStatus(
            phase=self.phase,
            today=self.today,
            board_exam_end=self._board_exam_end,
            allowed_capabilities=tuple(allowed),
            gated_capabilities=tuple(gated),
        )

    @property
    def pre_board_capabilities(self) -> frozenset[str]:
        return PRE_BOARD_CAPABILITIES

    @property
    def eval_gated_capabilities(self) -> frozenset[str]:
        return EVAL_GATED_CAPABILITIES
