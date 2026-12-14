"""Computer-use routes - the operator's window onto the desktop gate.

The agent may drive the desktop (mouse, keyboard, screen capture). Two rules
stand between it and the operator's screen:

* an **approval** - every action needs a human decision unless the policy
  explicitly allows that kind to run unattended, and
* a **kill switch** - one brake that stops every action until an operator
  releases it.

These routes expose exactly those two controls: what is waiting for a
decision, how to answer it, and the brake itself. Nothing here can make an
action run that the application gate would refuse - the routes only *decide*,
the gate still *enforces*.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from nexus.application.computer_use.computer_use_service import ComputerUseService
from nexus.domain.value_objects.computer_use import ApprovalDecision
from nexus.infrastructure.api.dependencies import get_container, require_admin, require_identity
from nexus.infrastructure.di.container import Container

router = APIRouter(
    prefix="/v1/computer-use",
    tags=["computer-use"],
    dependencies=[Depends(require_identity)],
)


class ApprovalDecisionBody(BaseModel):
    """A human's answer to one pending request."""

    decision: str = Field(default="approved", description="'approved' or 'denied'")
    note: str = Field(default="", description="Optional note kept with the audit trail")
    by: str = Field(default="operator", description="Who decided")


class KillSwitchBody(BaseModel):
    """Pull or release the brake."""

    engaged: bool = Field(default=True, description="True pulls the brake, False releases it")
    reason: str = Field(default="", description="Why the brake was pulled")
    by: str = Field(default="operator", description="Who pulled it")


def _service(container: Container) -> ComputerUseService:
    service = getattr(container, "computer_use", None)
    if service is None:
        raise HTTPException(status_code=503, detail="computer use is not configured")
    return service


@router.get("/state")
async def computer_use_state(container: Container = Depends(get_container)) -> dict[str, Any]:
    """The gate's whole state: policy, brake and pending decisions."""
    return _service(container).state()


@router.get("/approvals")
async def pending_approvals(container: Container = Depends(get_container)) -> dict[str, Any]:
    """Every action waiting for a human decision."""
    service = _service(container)
    return {
        "approvals": service.pending_approvals(),
        "kill_switch": service.kill_switch.to_dict(),
        "enabled": service.policy.enabled,
    }


@router.post("/approvals/{request_id}")
async def decide_approval(
    request_id: str,
    body: ApprovalDecisionBody,
    identity: Any = Depends(require_admin),
    container: Container = Depends(get_container),
) -> dict[str, Any]:
    """Approve or deny one pending request.

    Admin-only: an approval is a grant of desktop control, so it is an
    operator decision, not something the agent can arrange for itself.
    """
    raw = str(body.decision or "").strip().lower()
    if raw not in {"approved", "denied"}:
        raise HTTPException(status_code=400, detail="decision must be 'approved' or 'denied'")
    decision = ApprovalDecision.APPROVED if raw == "approved" else ApprovalDecision.DENIED
    who = body.by or getattr(identity, "user_id", "operator")
    try:
        return _service(container).decide(request_id, decision, by=who)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/kill-switch")
async def set_kill_switch(
    body: KillSwitchBody,
    identity: Any = Depends(require_admin),
    container: Container = Depends(get_container),
) -> dict[str, Any]:
    """Pull or release the brake.

    Pulling it denies every pending approval as well - an approval asked for
    before the brake must not be honoured after it.
    """
    service = _service(container)
    if body.engaged:
        who = body.by or getattr(identity, "user_id", "operator")
        return service.engage_kill_switch(body.reason, by=who)
    return service.release_kill_switch()
