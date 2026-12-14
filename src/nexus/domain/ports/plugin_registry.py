"""Plugin registry port - declared capability plus earned trust for extensions.

Every extension surface (in-process Python plugin, MCP server, A2A peer) is
described by one :class:`PluginRecord`. The record is what the orchestrator
reads to decide whether a sub-agent may even *see* the plugin's tools:

* ``capability`` - the effect envelope the plugin declares. It is intersected
  with the caller's envelope; a plugin can never widen it.
* ``trust`` - the earned rung on the trust ladder. Quarantined plugins have
  ``routing_weight == 0.0`` and their tools are hidden from every agent until
  deterministic evidence promotes them.

The registry stores records; it never executes anything. Concrete storage
(in-memory, SQLite, Redis) lives in infrastructure.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Mapping

from nexus.domain.value_objects.capability import CapabilityScope
from nexus.domain.value_objects.trust import TrustEvidence, TrustState, routing_weight


class PluginKind(str, Enum):
    """Where the extension comes from - the trust defaults differ by kind."""

    TOOL = "tool"  # local Python module under plugins/
    MCP = "mcp"  # external MCP server
    A2A = "a2a"  # peer agent speaking A2A


@dataclass(frozen=True)
class PluginRecord:
    """Declared metadata and earned trust for one plugin."""

    plugin_id: str
    name: str
    kind: PluginKind = PluginKind.TOOL
    capability: CapabilityScope = field(default_factory=CapabilityScope.none)
    trust: TrustState = TrustState.QUARANTINED
    version: str = "0"
    source: str = ""
    tool_ids: tuple[str, ...] = ()
    metadata: Mapping[str, Any] = field(default_factory=dict)
    #: The host's verification verdict: "", "PROVED", "REFUTED" or "UNKNOWN".
    #: A REFUTED/UNKNOWN verdict pins the actor - see
    #: :func:`nexus.domain.value_objects.trust.is_pinned`.
    verdict: str = ""

    def __post_init__(self) -> None:
        if not self.plugin_id:
            raise ValueError("plugin_id cannot be empty")

    @property
    def routing_weight(self) -> float:
        return routing_weight(self.trust)

    @property
    def is_routable(self) -> bool:
        """Quarantined, refuted and unproved plugins are never routable."""
        return self.routing_weight > 0.0

    @property
    def is_pinned(self) -> bool:
        """True when a host verdict has pinned this actor's trust."""
        return self.trust in {TrustState.REFUTED, TrustState.UNKNOWN}

    def to_dict(self) -> dict[str, Any]:
        return {
            "plugin_id": self.plugin_id,
            "name": self.name,
            "kind": self.kind.value,
            "capability": self.capability.to_dict(),
            "trust": self.trust.value,
            "version": self.version,
            "source": self.source,
            "tool_ids": list(self.tool_ids),
            "metadata": dict(self.metadata),
            "verdict": self.verdict,
        }


class PluginRegistry(ABC):
    """Storage and trust transitions for plugin records."""

    @abstractmethod
    def register(self, record: PluginRecord) -> PluginRecord:
        """Insert or replace a record, preserving an already-earned trust rung."""

    @abstractmethod
    def get(self, plugin_id: str) -> PluginRecord | None: ...

    @abstractmethod
    def list_all(
        self,
        *,
        kind: PluginKind | None = None,
        routable_only: bool = False,
    ) -> list[PluginRecord]: ...

    @abstractmethod
    def set_trust(self, plugin_id: str, state: TrustState) -> PluginRecord:
        """Explicit trust transition (host/operator action).

        This is the only way off a pinned rung, and it is an operator action:
        evidence, self-reports and learners cannot call their way out.
        """

    @abstractmethod
    def apply_evidence(self, plugin_id: str, evidence: TrustEvidence) -> PluginRecord:
        """Advance (or demote) trust from host-collected evidence.

        A pinned actor is never advanced by evidence.
        """

    @abstractmethod
    def apply_verdict(
        self,
        plugin_id: str,
        verdict: str,
        reason: str | None = None,
    ) -> PluginRecord:
        """Pin the actor to the host's verification verdict.

        ``REFUTED`` and ``UNKNOWN`` pin the actor immediately; ``PROVED`` only
        records the verdict and leaves the evidence ladder in charge.
        """

    @abstractmethod
    def quarantine(self, plugin_id: str, reason: str | None = None) -> PluginRecord:
        """Immediately drop a plugin to quarantine."""
