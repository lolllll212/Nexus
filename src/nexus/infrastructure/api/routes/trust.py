"""Trust ledger routes - who is routable, and what the host decided about them.

The ledger is the operator's window onto the trust boundary: every extension
surface (plugins, MCP servers, A2A peers) with its earned rung, the host's
verification verdict, and whether it is pinned.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException

from nexus.application.trust.trust_boundary import TrustBoundaryError, TrustBoundaryService
from nexus.infrastructure.api.dependencies import get_container, require_identity
from nexus.infrastructure.di.container import Container

router = APIRouter(
    prefix="/v1/trust",
    tags=["trust"],
    dependencies=[Depends(require_identity)],
)


def _boundary(container: Container) -> TrustBoundaryService:
    service = getattr(container, "trust_boundary", None)
    if service is None:
        raise HTTPException(status_code=503, detail="trust boundary is not configured")
    return service


@router.get("/ledger")
async def trust_ledger(container: Container = Depends(get_container)) -> dict[str, Any]:
    """Every actor with its trust rung and the host's verdict."""
    boundary = _boundary(container)
    actors = boundary.ledger()
    return {
        "actors": actors,
        "pinned": [actor["plugin_id"] for actor in actors if actor["trust"] in ("refuted", "unknown")],
        "counts": {
            "total": len(actors),
            "routable": sum(1 for actor in actors if actor["trust"] in ("probation", "trusted")),
            "pinned": sum(1 for actor in actors if actor["trust"] in ("refuted", "unknown")),
        },
    }


@router.get("/actors/{plugin_id}")
async def trust_actor(plugin_id: str, container: Container = Depends(get_container)) -> dict[str, Any]:
    """One actor's trust record."""
    boundary = _boundary(container)
    record = boundary.registry.get(plugin_id)
    if record is None:
        raise HTTPException(status_code=404, detail="unknown plugin")
    return record.to_dict()


@router.post("/actors/{plugin_id}/verdict")
async def record_verdict(
    plugin_id: str,
    verdict: str,
    reason: str = "",
    container: Container = Depends(get_container),
) -> dict[str, Any]:
    """Fold a host verdict into the ledger.

    REFUTED and UNKNOWN pin the actor: no evidence, plugin, or learner can
    move it afterwards - only an explicit operator action can.
    """
    boundary = _boundary(container)
    try:
        decision = boundary.record_verdict(plugin_id, verdict, reason)
    except TrustBoundaryError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return decision.to_dict()


@router.post("/actors/{plugin_id}/promote")
async def promote_actor(
    plugin_id: str,
    container: Container = Depends(get_container),
) -> dict[str, Any]:
    """Try to promote an actor through the evidence ladder.

    A pinned actor is refused here - this is the boundary the plugin and the
    learner cannot cross.
    """
    from nexus.domain.value_objects.trust import TrustEvidence

    boundary = _boundary(container)
    try:
        boundary.assert_promotable(plugin_id)
    except TrustBoundaryError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    record = boundary.registry.apply_evidence(
        plugin_id,
        TrustEvidence(sandbox_passed=True, effects_verified=True, parity_passed=True, trials=3),
    )
    return record.to_dict()
