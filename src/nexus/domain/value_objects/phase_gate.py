"""Pure policy for the phased execution gate.

The roadmap has two phases:

* **pre-board** (through March 2027): passive repository indexing, concept-graph
  seeding and nightly evaluations only. Defensive monitoring and error handling
  are always allowed - they are safety work, not training.
* **post-board** (from 1 April 2027): full training, simulation rollouts,
  autonomous theorem synthesis and internet learning *additionally* require the
  golden-set eval gate to pass.

Keeping this in the domain makes the gate testable without clocks, files or
environment variables; ``application.autonomy.phase_gate`` supplies those.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class ExecutionPhase(str, Enum):
    PRE_BOARD = "pre_board"
    POST_BOARD = "post_board"


PRE_BOARD_CAPABILITIES = frozenset(
    {
        "passive_indexing",
        "concept_graph_seeding",
        "nightly_eval",
        "defensive_monitoring",
        "error_handling",
        "corpus_curation",
    }
)

POST_BOARD_CAPABILITIES = frozenset(
    {
        "full_training",
        "simulation_rollout",
        "autonomous_theorem_synthesis",
        "internet_learning",
        "robotics_training",
        "live_osint_collection",
        "autonomous_goal_execution",
    }
)

ALL_CAPABILITIES = PRE_BOARD_CAPABILITIES | POST_BOARD_CAPABILITIES

# Capabilities that must clear the golden-set eval gate even after the exam phase.
EVAL_GATED_CAPABILITIES = frozenset(
    {
        "full_training",
        "simulation_rollout",
        "autonomous_theorem_synthesis",
        "internet_learning",
        "robotics_training",
        "autonomous_goal_execution",
    }
)


@dataclass(frozen=True)
class PhaseDecision:
    capability: str
    phase: ExecutionPhase
    allowed: bool
    reason: str

    def to_dict(self) -> dict[str, str | bool]:
        return {
            "capability": self.capability,
            "phase": self.phase.value,
            "allowed": self.allowed,
            "reason": self.reason,
        }


def decide(
    phase: ExecutionPhase,
    capability: str,
    *,
    eval_passed: bool = True,
    eval_reason: str = "",
) -> PhaseDecision:
    """One deterministic decision; no ambient state, no I/O."""
    if capability not in ALL_CAPABILITIES:
        return PhaseDecision(capability, phase, False, f"unknown capability {capability!r}")
    if capability in POST_BOARD_CAPABILITIES and phase is ExecutionPhase.PRE_BOARD:
        return PhaseDecision(
            capability,
            phase,
            False,
            f"{capability} is gated until the board-exam phase ends (pre_board)",
        )
    if capability in EVAL_GATED_CAPABILITIES:
        if not eval_passed:
            return PhaseDecision(
                capability,
                phase,
                False,
                f"eval gate blocked {capability}: {eval_reason or 'golden-set pass rate below threshold'}",
            )
        return PhaseDecision(capability, phase, True, f"{capability} allowed: eval gate passed")
    return PhaseDecision(capability, phase, True, f"{capability} allowed in {phase.value}")
