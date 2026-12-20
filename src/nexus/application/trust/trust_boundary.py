"""The trust boundary: the host's verification verdict is the last word.

NEXUS has two ways of learning that an actor is good:

* **evidence** - deterministic facts the host collected (sandbox passed, the
  declared effect scope matched, the output matched the contract, no
  failures), and
* a **verdict** - the tri-state result of the host's verification path
  (``PROVED`` / ``REFUTED`` / ``UNKNOWN``).

Evidence can move an actor up the ladder. A verdict can *pin* one: a
``REFUTED`` actor was actively disproved, an ``UNKNOWN`` actor could not be
proved. Both are terminal for promotion purposes, so:

* a plugin cannot promote itself (it cannot supply host-collected evidence),
* a learner cannot promote an actor (a learning example is not evidence), and
* a self-report is not a verdict.

This service is the only place where a verdict reaches the registry, and it
refuses to promote anything. :meth:`TrustBoundaryService.record_verdict`
takes the certificate the host produced - not a claim by the actor - and
folds it into the ledger.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

from nexus.domain.ports.plugin_registry import PluginRecord, PluginRegistry
from nexus.domain.value_objects.trust import TrustState, apply_verdict, is_pinned

logger = logging.getLogger("nexus.trust.boundary")

VALID_VERDICTS = ("PROVED", "REFUTED", "UNKNOWN")


class TrustBoundaryError(RuntimeError):
    """Raised when a caller tries to move an actor across the trust boundary."""


@dataclass(frozen=True)
class TrustDecision:
    """What the boundary did with one verdict, and why."""

    plugin_id: str
    verdict: str
    trust_before: TrustState
    trust_after: TrustState
    pinned: bool
    reason: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "plugin_id": self.plugin_id,
            "verdict": self.verdict,
            "trust_before": self.trust_before.value,
            "trust_after": self.trust_after.value,
            "pinned": self.pinned,
            "reason": self.reason,
        }


class TrustBoundaryService:
    """Applies host verdicts to the plugin ledger and holds the line."""

    def __init__(self, registry: PluginRegistry) -> None:
        self._registry = registry

    @property
    def registry(self) -> PluginRegistry:
        return self._registry

    def record_verdict(
        self,
        plugin_id: str,
        verdict: str,
        reason: str = "",
    ) -> TrustDecision:
        """Fold a host verdict into the ledger.

        ``REFUTED`` and ``UNKNOWN`` pin the actor immediately. ``PROVED`` only
        records the verdict: a proof is evidence, and the evidence ladder
        decides how far the actor may climb.
        """
        normalized = str(verdict or "").strip().upper()
        if normalized not in VALID_VERDICTS:
            raise TrustBoundaryError(
                f"invalid verdict {verdict!r}; expected one of {', '.join(VALID_VERDICTS)}"
            )
        record = self._registry.get(plugin_id)
        if record is None:
            raise TrustBoundaryError(f"unknown plugin: {plugin_id}")

        before = record.trust
        updated = self._registry.apply_verdict(plugin_id, normalized, reason or None)
        after = updated.trust
        pinned = is_pinned(after)
        if pinned:
            logger.warning(
                "plugin %s pinned at %s by the host verdict %s",
                plugin_id,
                after.value,
                normalized,
            )
        return TrustDecision(
            plugin_id=plugin_id,
            verdict=normalized,
            trust_before=before,
            trust_after=after,
            pinned=pinned,
            reason=reason,
        )

    def assert_promotable(self, plugin_id: str) -> None:
        """Raise when the actor is pinned and therefore cannot be promoted."""
        record = self._require(plugin_id)
        if record.is_pinned:
            raise TrustBoundaryError(
                f"plugin {plugin_id} is pinned at {record.trust.value}; "
                "only an operator can change a host verdict"
            )

    def is_promotable(self, plugin_id: str) -> bool:
        """True when evidence may still move this actor up the ladder."""
        record = self._registry.get(plugin_id)
        if record is None:
            return False
        return not record.is_pinned

    def ledger(self) -> list[dict[str, Any]]:
        """Every actor with its trust rung and verdict, for the operator view."""
        return [record.to_dict() for record in self._registry.list_all()]

    def pinned_actors(self) -> list[PluginRecord]:
        return [record for record in self._registry.list_all() if record.is_pinned]

    def _require(self, plugin_id: str) -> PluginRecord:
        record = self._registry.get(plugin_id)
        if record is None:
            raise TrustBoundaryError(f"unknown plugin: {plugin_id}")
        return record


def state_for_verdict(current: TrustState, verdict: str) -> TrustState:
    """The rung a verdict maps onto (exposed for callers that hold the state)."""
    return apply_verdict(current, verdict)
