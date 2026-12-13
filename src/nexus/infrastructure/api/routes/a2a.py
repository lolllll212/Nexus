"""A2A routes - agent-card discovery, signed card, and skill list."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends

from nexus.application.a2a.agent_card_service import SourceError
from nexus.infrastructure.api.dependencies import get_container, require_identity
from nexus.infrastructure.di.container import Container

router = APIRouter(
    prefix="/v1/a2a",
    tags=["a2a"],
    dependencies=[Depends(require_identity)],
)


@router.get("/card")
async def agent_card(container: Container = Depends(get_container)) -> dict[str, Any]:
    """Unsigned agent card - the discovery document for A2A peers."""
    return container.agent_card_service.card().to_dict()


@router.get("/signed-card")
async def signed_agent_card(container: Container = Depends(get_container)) -> dict[str, Any]:
    """The same card, signed with the cluster key.

    When no key is configured the card is served unsigned (the endpoint still
    returns the card payload) so a deployment without signing can still be
    discovered; signature verification is impossible until the key is set.
    """
    service = container.agent_card_service
    try:
        signed = service.signed_card()
    except SourceError:
        # No cluster key configured: serve the unsigned card payload.
        return {"card": service.card().to_dict()}
    return {
        "card": service.card().to_dict(),
        "token": signed.token,
        "signature": signed.signature,
        "key_id": signed.key_id,
    }


@router.get("/skills")
async def agent_skills(container: Container = Depends(get_container)) -> list[dict[str, Any]]:
    """The skills advertised by this agent (A2A skill list)."""
    return [skill.to_dict() for skill in container.agent_card_service.card().skills]
