"""A2A protocol value objects.

A2A (Agent-to-Agent) is the peer-agent protocol: one agent publishes an
``AgentCard`` describing what it can do, and peers consume it to route work.
The card is a plain JSON document; each card is additionally offered as a
signed form so a client can verify who published it.

The shape mirrors the A2A schema (name, description, url, version, capabilities)
plus a small skill list. The card is deliberately small so it can be validated
without a schema library.

The ``SignedAgentCard`` wraps a card and the JWS produced over its canonical
bytes; verification is the caller's job (it needs a key).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from nexus.domain.value_objects.canonical_json import canonical_bytes
from nexus.domain.value_objects.jws import HS256Signer

__all__ = ["AgentCard", "AgentSkill", "SignedAgentCard", "AgentCardError"]


class AgentCardError(ValueError):
    """Raised when a card does not satisfy the A2A card invariants."""


@dataclass(frozen=True)
class AgentSkill:
    """One capability an agent advertises (an A2A skill)."""

    id: str
    name: str
    description: str
    input_schema: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "description": self.description,
            "inputSchema": self.input_schema,
        }


@dataclass(frozen=True)
class AgentCard:
    """The wire shape of an A2A agent card."""

    name: str
    description: str
    url: str
    version: str = "1.0"
    capabilities: list[str] = field(default_factory=list)
    skills: list[AgentSkill] = field(default_factory=list)
    tags: list[str] = field(default_factory=list)
    provider: dict[str, Any] | None = None

    def __post_init__(self) -> None:
        if not self.name:
            raise AgentCardError("name is required")
        if not self.url:
            raise AgentCardError("url is required")
        for skill in self.skills:
            if not skill.id or not skill.name:
                raise AgentCardError("every skill needs id and name")

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "name": self.name,
            "description": self.description,
            "url": self.url,
            "version": self.version,
            "capabilities": list(self.capabilities),
            "skills": [skill.to_dict() for skill in self.skills],
            "tags": list(self.tags),
        }
        if self.provider is not None:
            payload["provider"] = self.provider
        return payload

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> "AgentCard":
        """Rebuild a card from its wire shape (including nested skills)."""
        if not isinstance(payload, dict):
            raise AgentCardError("agent card must be a JSON object")
        skills = []
        for raw in payload.get("skills", []):
            if not isinstance(raw, dict):
                raise AgentCardError("every skill must be an object")
            skills.append(
                AgentSkill(
                    id=raw.get("id", ""),
                    name=raw.get("name", ""),
                    description=raw.get("description", ""),
                    input_schema=raw.get("inputSchema"),
                )
            )
        return cls(
            name=payload.get("name", ""),
            description=payload.get("description", ""),
            url=payload.get("url", ""),
            version=payload.get("version", "1.0"),
            capabilities=list(payload.get("capabilities", [])),
            skills=skills,
            tags=list(payload.get("tags", [])),
            provider=payload.get("provider"),
        )


@dataclass(frozen=True)
class SignedAgentCard:
    """A card plus its JWS over the canonical card bytes."""

    card: AgentCard
    token: str
    signature: str
    key_id: str = "a2a"

    def signed_payload(self) -> dict[str, Any]:
        """The card payload (what the token's signature covers)."""
        return self.card.to_dict()

    @classmethod
    def sign(
        cls,
        card: AgentCard,
        signer: HS256Signer,
    ) -> "SignedAgentCard":
        payload = canonical_bytes(card.to_dict())
        token = signer.sign(payload)
        encoded_signature = token.rsplit(".", 1)[-1]
        return cls(card=card, token=token, signature=encoded_signature, key_id=signer.kid or "a2a")

    def verify(self, signer: HS256Signer) -> AgentCard:
        """Verify the signature and return the card it binds.

        Raises :class:`JWSError` (via the JWS check) on any tamper, and
        :class:`AgentCardError` if the recovered bytes are not a valid card.
        """
        from nexus.domain.value_objects.jws import JWSError

        if self.signature != self.token.rsplit(".", 1)[-1]:
            raise JWSError("token and signature do not match")
        payload = signer.verify(self.token)
        if payload != canonical_bytes(self.card.to_dict()):
            raise JWSError("signed payload does not match the presented card")
        import json

        card_dict = json.loads(payload.decode("utf-8"))
        return AgentCard.from_dict(card_dict)
