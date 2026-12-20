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

The ladder has two terminal rungs, :attr:`TrustState.REFUTED` and
:attr:`TrustState.UNKNOWN`. They are what the host's verification path writes
when it produced a verdict, and they are **pinned**: no amount of evidence -
evidence supplied by the plugin itself, by a learner, or by a self-report -
moves an actor off them. Only an explicit operator action can. That is the
boundary: an actor that the host refuted, or that the host could not prove,
never becomes routable on its own say-so.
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
    # Terminal rungs written by the host's verification path. REFUTED means the
    # host actively disproved the actor; UNKNOWN means it could not prove it.
    # Both are pinned - see is_pinned().
    REFUTED = "refuted"
    UNKNOWN = "unknown"


ROUTING_WEIGHTS: dict[TrustState, float] = {
    TrustState.QUARANTINED: 0.0,
    TrustState.PROBATION: 0.5,
    TrustState.TRUSTED: 1.0,
    # A refuted or unproved actor carries no routing influence at all.
    TrustState.REFUTED: 0.0,
    TrustState.UNKNOWN: 0.0,
}

#: Rungs that no evidence can move an actor off. The only way out is an
#: explicit operator decision, which is a different, auditable action.
PINNED_STATES: frozenset[TrustState] = frozenset({TrustState.REFUTED, TrustState.UNKNOWN})


def routing_weight(state: TrustState) -> float:
    """How much routing influence a state carries (quarantine = 0.0)."""
    return ROUTING_WEIGHTS[state]


def is_pinned(state: TrustState) -> bool:
    """True when the state is terminal for promotion purposes."""
    return state in PINNED_STATES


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
    A **pinned** state (:attr:`TrustState.REFUTED`, :attr:`TrustState.UNKNOWN`)
    is never promoted and never demoted by evidence: the host's verification
    result stands until an operator explicitly changes it.
    """
    if is_pinned(current):
        return current
    if evidence.failures > 0:
        return TrustState.QUARANTINED
    if not evidence.clean:
        return current
    if current is TrustState.QUARANTINED and evidence.trials >= PROBATION_TRIALS:
        return TrustState.PROBATION
    if current is TrustState.PROBATION and evidence.trials >= TRUSTED_TRIALS:
        return TrustState.TRUSTED
    return current


def apply_verdict(current: TrustState, verdict: str) -> TrustState:
    """Fold a host verification verdict into the ladder.

    ``PROVED`` changes nothing by itself - a proof is the *evidence*, and the
    evidence ladder still decides how far the actor may climb. ``REFUTED`` and
    ``UNKNOWN`` pin the actor immediately: they are the host's word, and no
    plugin, learner, or self-report can overturn them.
    """
    normalized = str(verdict or "").strip().upper()
    if normalized == "PROVED":
        return current
    if normalized == "REFUTED":
        return TrustState.REFUTED
    if normalized == "UNKNOWN":
        return TrustState.UNKNOWN
    raise ValueError(f"invalid verdict {verdict!r}; expected PROVED, REFUTED, or UNKNOWN")


def demote(reason: str | None = None) -> TrustState:
    """Quarantine an actor after a runtime failure (reason is for the audit log)."""
    del reason
    return TrustState.QUARANTINED
