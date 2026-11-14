"""Token usage and cost reporting (real provider-reported counts only)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends

from nexus.domain.value_objects.identity import Identity
from nexus.infrastructure.api.dependencies import get_container, require_identity
from nexus.infrastructure.di.container import Container

router = APIRouter(prefix="/v1/costs", tags=["costs"])


@router.get("")
async def get_costs(
    identity: Identity = Depends(require_identity),
    container: Container = Depends(get_container),
) -> dict[str, Any]:
    """Return this tenant's aggregated token usage and (known) USD cost.

    Tokens come straight from provider response usage blocks. Models without a
    registered price are counted in ``unpriced_requests`` and contribute no
    cost, so the total is never a guess.
    """
    tracker = getattr(container, "cost_tracker", None)
    if tracker is None:
        return {
            "tenant_id": identity.tenant_id,
            "requests": 0,
            "prompt_tokens": 0,
            "completion_tokens": 0,
            "cached_tokens": 0,
            "total_tokens": 0,
            "priced_requests": 0,
            "unpriced_requests": 0,
            "cost_usd": 0.0,
            "by_model": {},
            "note": "cost tracking is not configured on this deployment",
        }
    return tracker.summary(identity.tenant_id).as_dict()
