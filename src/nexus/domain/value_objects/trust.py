"""Trust ladder for plugins, skills, and generated tools.

Nothing an untrusted actor ships becomes routable just because it imported
cleanly. Every plugin starts at :attr:`TrustState.QUARANTINED` with routing
weight ``0.0`` and must earn :attr:`TrustState.PROBATION` and then
:attr:`TrustState.TRUSTED` through deterministic, host-collected evidence:

* the sandbox run passed,
* the declared effect scope matched what the code actually attempted,
* the output matched the declared contract (parity), and
* there were zero failures across the required number of trials.

Promotion is one step at a time and a single failure sends the actor back to
quarantine. Evidence is passed *in*; a plugin cannot promote itself, and this
module never reads runtime quality verdicts - so a plugin can never overturn a
``REFUTED``/``UNKNOWN`` result produced by the host's verification path.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

PROBATION_TRIALS = 1
TRUSTED_TRIALS = 3


class TrustState(str, Enum):
    QUARANTINED = "quarantined"
    PROBATION = "probation"
    TRUSTED = "trusted"


ROUTING_WEIGHTS: dict[TrustState, float] = {
    TrustState.QUARANTINED: 0.0,
    TrustState.PROBATION: 0.5,
    TrustState.TRUSTED: 1.0,
}


def routing_weight(state: TrustState) -> float:
    """How much routing influence a state carries (quarantine = 0.0)."""
    return ROUTING_WEIGHTS[state]


@dataclass(frozen=True)
class TrustEvidence:
    """Deterministic evidence gathered by the host about one candidate."""

    sandbox_passed: bool = False
    effects_verified: bool = False
    parity_passed: bool = False
    trials: int = 0
    failures: int = 0

    def __post_init__(self) -> None:
        if self.trials < 0:
            raise ValueError("trials cannot be negative")
        if self.failures < 0:
            raise ValueError("failures cannot be negative")
        if self.failures > self.trials:
            raise ValueError("failures cannot exceed trials")

    @property
    def clean(self) -> bool:
        """All gates passed with no failures."""
        return (
            self.sandbox_passed
            and self.effects_verified
            and self.parity_passed
            and self.trials > 0
            and self.failures == 0
        )


def evaluate_promotion(current: TrustState, evidence: TrustEvidence) -> TrustState:
    """Return the next trust state; promotions are one rung at a time.

    Any recorded failure demotes straight to quarantine. Missing or failed
    evidence leaves the current state untouched (no accidental promotion).
    """
    if evidence.failures > 0:
        return TrustState.QUARANTINED
    if not evidence.clean:
        return current
    if current is TrustState.QUARANTINED and evidence.trials >= PROBATION_TRIALS:
        return TrustState.PROBATION
    if current is TrustState.PROBATION and evidence.trials >= TRUSTED_TRIALS:
        return TrustState.TRUSTED
    return current


def demote(reason: str | None = None) -> TrustState:
    """Quarantine an actor after a runtime failure (reason is for the audit log)."""
    del reason
    return TrustState.QUARANTINED
