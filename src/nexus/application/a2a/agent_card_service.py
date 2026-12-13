"""Build and sign A2A agent cards from the brain's own surface.

The service turns the same sources the chat surface sees (tools, skills) into
an :class:`AgentCard`, then signs it so a peer can verify the publisher.
Signing is optional: without a cluster key the card is exposed unsigned (the
endpoint still serves the discovery document).

A source is a plain dict with the card fields plus ``tools`` (list of tool
ids) - the container feeds the built-in tools plus plugin-registered tool ids.
"""

from __future__ import annotations

from typing import Any

from nexus.domain.value_objects.a2a import AgentCard, AgentSkill, SignedAgentCard
from nexus.domain.value_objects.jws import HS256Signer

__all__ = ["AgentCardService", "SourceError"]


class SourceError(ValueError):
    """Raised when a source dict does not carry the required card fields."""


def _as_skill(raw: dict[str, Any]) -> AgentSkill:
    if not isinstance(raw, dict):
        raise SourceError(f"skill must be a dict, got {type(raw).__name__}")
    skill_id = raw.get("id")
    name = raw.get("name")
    description = raw.get("description", "")
    if not skill_id or not name:
        raise SourceError("skill needs id and name")
    return AgentSkill(id=skill_id, name=name, description=description, input_schema=raw.get("inputSchema"))


def _as_skill_list(raw: Any) -> list[AgentSkill]:
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise SourceError("skills must be a list")
    return [_as_skill(item) for item in raw]


class AgentCardService:
    """Collects sources into one card and optionally signs it."""

    def __init__(self, signer: HS256Signer | None = None) -> None:
        self._signer = signer
        self._sources: list[dict[str, Any]] = []

    def add_source(self, source: dict[str, Any]) -> None:
        if not isinstance(source, dict):
            raise SourceError(f"source must be a dict, got {type(source).__name__}")
        for field in ("name", "description", "url"):
            if not source.get(field):
                raise SourceError(f"source needs {field}")
        self._sources.append(source)

    @property
    def sources(self) -> list[dict[str, Any]]:
        return list(self._sources)

    def card(self) -> AgentCard:
        if not self._sources:
            raise SourceError("no source added - cannot build a card")
        name = self._sources[0]["name"]
        description = self._sources[0]["description"]
        url = self._sources[0]["url"]
        version = self._sources[0].get("version", "1.0")
        capabilities: list[str] = []
        skills: list[AgentSkill] = []
        for source in self._sources:
            capabilities.extend(source.get("capabilities") or [])
            skills.extend(_as_skill_list(source.get("skills")))
        return AgentCard(
            name=name,
            description=description,
            url=url,
            version=version,
            capabilities=list(dict.fromkeys(capabilities)),
            skills=skills,
        )

    def signed_card(self) -> SignedAgentCard:
        card = self.card()
        if self._signer is None:
            raise SourceError("no signer configured - cannot sign the card")
        return SignedAgentCard.sign(card, self._signer)
