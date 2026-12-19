"""Goals API - autonomous objective lifecycle with executable verification."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from nexus.domain.entities.goal import GoalCheck, GoalOrigin, GoalPriority, GoalProposal, GoalStatus
from nexus.domain.exceptions import GoalNotFoundError, GoalStatusError
from nexus.domain.value_objects.identity import Identity
from nexus.infrastructure.api.dependencies import get_container, require_admin, require_identity
from nexus.infrastructure.di.container import Container

router = APIRouter(
    prefix="/v1/goals",
    tags=["goals"],
    dependencies=[Depends(require_identity)],
)

autonomy_router = APIRouter(
    prefix="/api/autonomy",
    tags=["autonomy"],
    dependencies=[Depends(require_identity)],
)


class GrantApprovalRequest(BaseModel):
    action: str
    tenant_id: str | None = None


class GoalCheckRequest(BaseModel):
    kind: str = Field(..., pattern="^(verifier|metric|gate)$")
    spec: str = Field(..., min_length=1)
    baseline: float = Field(..., ge=0.0, le=1.0)
    target: float = Field(..., ge=0.0, le=1.0)
    forecast: list[float] = Field(default_factory=list)
    weight: float = Field(default=1.0, ge=0.0)


class CreateGoalRequest(BaseModel):
    statement: str = Field(..., min_length=3)
    priority: GoalPriority = GoalPriority.NORMAL
    budget_units: int | None = None
    requires_approval: bool = True
    origin: GoalOrigin = GoalOrigin.HUMAN
    parent_goal_id: str | None = None
    checks: list[GoalCheckRequest] = Field(default_factory=list)
    ttl_days: int = Field(default=30, ge=1)
    pivot_budget: int = Field(default=2, ge=0)
    metadata: dict = Field(default_factory=dict)

    def get_checks_or_default(self) -> list[GoalCheckRequest]:
        """Return checks or a default no-op check for human-origin goals."""
        if self.checks:
            return self.checks
        if self.origin == GoalOrigin.HUMAN:
            # Default: a simple gate check that always passes
            return [GoalCheckRequest(kind="gate", spec="predicate::True", baseline=1.0, target=1.0)]
        return []


class GoalOut(BaseModel):
    id: str
    statement: str
    status: str
    priority: str
    budget_units: int
    budget_spent: int
    budget_remaining: int
    owner_id: str
    requires_approval: bool
    approved_by: str | None
    created_at: str
    updated_at: str
    plan: list
    history: list
    result: str | None
    origin: str
    parent_goal_id: str | None
    checks: list
    ttl_days: int
    pivot_budget: int
    pivots_used: int
    is_expired: bool
    last_evaluation: dict | None


class ApproveGoalRequest(BaseModel):
    action: str = "goal"


class AuditEntry(BaseModel):
    kind: str
    detail: str
    actor: str
    ts: str


def _to_out(goal) -> GoalOut:
    last_eval = None
    if goal.last_evaluation:
        last_eval = {
            "progress": goal.last_evaluation.progress,
            "recommendation": goal.last_evaluation.recommendation,
            "rationale": goal.last_evaluation.rationale,
            "evaluated_at": goal.last_evaluation.evaluated_at.isoformat(),
        }

    return GoalOut(
        id=goal.id,
        statement=goal.statement,
        status=goal.status.value,
        priority=goal.priority.value,
        budget_units=goal.budget_units,
        budget_spent=goal.budget_spent,
        budget_remaining=goal.budget_remaining,
        owner_id=goal.owner_id,
        requires_approval=goal.requires_approval,
        approved_by=goal.approved_by,
        created_at=goal.created_at.isoformat(),
        updated_at=goal.updated_at.isoformat(),
        plan=[
            {
                "description": s.description,
                "status": s.status.value,
                "tool": s.tool,
                "output": s.output,
                "error": s.error,
            }
            for s in goal.plan
        ],
        history=[
            {"kind": e.kind, "detail": e.detail, "actor": e.actor, "ts": e.ts.isoformat()}
            for e in goal.history
        ],
        result=goal.result,
        origin=goal.origin.value,
        parent_goal_id=goal.parent_goal_id,
        checks=[
            {
                "kind": c.kind,
                "spec": c.spec,
                "baseline": c.baseline,
                "target": c.target,
                "forecast": list(c.forecast),
                "weight": c.weight,
            }
            for c in goal.checks
        ],
        ttl_days=goal.ttl_days,
        pivot_budget=goal.pivot_budget,
        pivots_used=goal.pivots_used,
        is_expired=goal.is_expired,
        last_evaluation=last_eval,
    )


@router.post("", response_model=GoalOut, status_code=201)
async def create_goal(
    req: CreateGoalRequest,
    identity: Identity = Depends(require_identity),
    container: Container = Depends(get_container),
) -> GoalOut:
    """Create a goal with executable checks."""
    budget = req.budget_units or container.config.autonomy_default_budget
    check_requests = req.get_checks_or_default()
    checks = tuple(
        GoalCheck(
            kind=c.kind,
            spec=c.spec,
            baseline=c.baseline,
            target=c.target,
            forecast=tuple(c.forecast),
            weight=c.weight,
        )
        for c in check_requests
    )

    if not checks:
        raise HTTPException(status_code=400, detail="At least one GoalCheck is required")

    goal = await container.create_goal.execute(
        statement=req.statement,
        tenant_id=identity.tenant_id,
        owner_id=identity.user_id,
        budget_units=budget,
        priority=req.priority,
        requires_approval=req.requires_approval,
        origin=req.origin,
        parent_goal_id=req.parent_goal_id,
        checks=checks,
        ttl_days=req.ttl_days,
        pivot_budget=req.pivot_budget,
        metadata=req.metadata,
    )
    return _to_out(goal)


@router.get("", response_model=list[GoalOut])
async def list_goals(
    status: GoalStatus | None = None,
    identity: Identity = Depends(require_identity),
    container: Container = Depends(get_container),
) -> list[GoalOut]:
    goals = await container.list_goals.execute(tenant_id=identity.tenant_id, status=status)
    return [_to_out(g) for g in goals]


@router.get("/audit", response_model=list[AuditEntry])
async def audit_log(
    identity: Identity = Depends(require_identity),
    container: Container = Depends(get_container),
) -> list[AuditEntry]:
    from nexus.domain.entities.goal import GoalEvent

    events: list[GoalEvent] = []
    for goal in await container.list_goals.list_all(identity.tenant_id):
        events.extend(goal.history)
    events.extend(await container.autonomy_policy.audit_log(identity.tenant_id))
    events.sort(key=lambda e: e.ts)
    return [AuditEntry(kind=e.kind, detail=e.detail, actor=e.actor, ts=e.ts.isoformat()) for e in events]


@router.get("/{goal_id}", response_model=GoalOut)
async def get_goal(
    goal_id: str,
    identity: Identity = Depends(require_identity),
    container: Container = Depends(get_container),
) -> GoalOut:
    try:
        goal = await container.get_goal.execute(goal_id=goal_id, tenant_id=identity.tenant_id)
    except GoalNotFoundError:
        raise HTTPException(status_code=404, detail=f"Goal not found: {goal_id}")
    return _to_out(goal)


@router.post("/{goal_id}/approve", response_model=GoalOut)
async def approve_goal(
    goal_id: str,
    req: ApproveGoalRequest,
    identity: Identity = Depends(require_admin),
    container: Container = Depends(get_container),
) -> GoalOut:
    try:
        goal = await container.approve_goal.execute(
            goal_id=goal_id, tenant_id=identity.tenant_id, approver=identity.user_id
        )
    except GoalNotFoundError:
        raise HTTPException(status_code=404, detail=f"Goal not found: {goal_id}")
    except GoalStatusError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    await container.autonomy_policy.grant_approval(req.action, identity.user_id, identity.tenant_id)
    return _to_out(goal)


@router.post("/approvals/grant")
@autonomy_router.post("/approvals/grant")
async def grant_action_approval(
    req: GrantApprovalRequest,
    identity: Identity = Depends(require_admin),
    container: Container = Depends(get_container),
) -> dict:
    """Grant approval for a sensitive autonomous action (Admin only)."""
    target_tenant = req.tenant_id or identity.tenant_id
    policy = container.autonomy_policy
    if policy:
        await policy.grant_approval(req.action, approver=identity.user_id, tenant_id=target_tenant)
    return {"status": "approved", "action": req.action, "approver": identity.user_id}


@router.post("/{goal_id}/cancel", response_model=GoalOut)
async def cancel_goal(
    goal_id: str,
    identity: Identity = Depends(require_identity),
    container: Container = Depends(get_container),
) -> GoalOut:
    try:
        goal = await container.cancel_goal.execute(
            goal_id=goal_id, tenant_id=identity.tenant_id, actor=identity.user_id
        )
    except GoalNotFoundError:
        raise HTTPException(status_code=404, detail=f"Goal not found: {goal_id}")
    except GoalStatusError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    return _to_out(goal)


@router.post("/{goal_id}/run", response_model=GoalOut)
async def run_goal(
    goal_id: str,
    identity: Identity = Depends(require_identity),
    container: Container = Depends(get_container),
) -> GoalOut:
    try:
        goal = await container.get_goal.execute(goal_id=goal_id, tenant_id=identity.tenant_id)
    except GoalNotFoundError:
        raise HTTPException(status_code=404, detail=f"Goal not found: {goal_id}")
    if goal.status in (GoalStatus.PROPOSED, GoalStatus.SCREENED, GoalStatus.SHADOWED):
        raise HTTPException(status_code=409, detail="Goal must be approved before it can run")
    goal = await container.autonomy_loop.run_goal(goal, identity.tenant_id)
    return _to_out(goal)


# ---- Autonomous Goal Formation: Real System Endpoints ----


class GoalProposalRequest(BaseModel):
    statement: str = Field(..., min_length=3)
    origin: GoalOrigin = GoalOrigin.PATTERN_DETECTION
    priority: GoalPriority = GoalPriority.NORMAL
    suggested_budget: int = Field(..., ge=1)
    rationale: str = Field(..., min_length=10)
    parent_goal_id: str | None = None
    checks: list[GoalCheckRequest] = Field(..., min_length=1)
    ttl_days: int = Field(default=30, ge=1)
    pivot_budget: int = Field(default=2, ge=0)
    metadata: dict = Field(default_factory=dict)


class GoalProposalOut(BaseModel):
    id: str
    statement: str
    origin: str
    tenant_id: str
    owner_id: str
    suggested_budget: int
    priority: str
    rationale: str
    parent_goal_id: str | None
    checks: list
    ttl_days: int
    pivot_budget: int
    metadata: dict
    created_at: str


def _to_proposal_out(proposal: GoalProposal) -> GoalProposalOut:
    return GoalProposalOut(
        id=proposal.id,
        statement=proposal.statement,
        origin=proposal.origin.value,
        tenant_id=proposal.tenant_id,
        owner_id=proposal.owner_id,
        suggested_budget=proposal.suggested_budget,
        priority=proposal.priority.value,
        rationale=proposal.rationale,
        parent_goal_id=proposal.parent_goal_id,
        checks=[
            {
                "kind": c.kind,
                "spec": c.spec,
                "baseline": c.baseline,
                "target": c.target,
                "forecast": list(c.forecast),
                "weight": c.weight,
            }
            for c in proposal.checks
        ],
        ttl_days=proposal.ttl_days,
        pivot_budget=proposal.pivot_budget,
        metadata=proposal.metadata,
        created_at=proposal.created_at.isoformat(),
    )


class ScreeningReportOut(BaseModel):
    proposal: GoalProposalOut
    results: list
    overall_passed: bool
    overall_score: float


@router.post("/screen", response_model=ScreeningReportOut)
async def screen_proposal(
    req: GoalProposalRequest,
    identity: Identity = Depends(require_identity),
    container: Container = Depends(get_container),
) -> ScreeningReportOut:
    """Screen a goal proposal through all gates (verifiability, VOI, blast radius, redundancy, etc.)."""
    if container.goal_screener is None:
        raise HTTPException(status_code=503, detail="Goal screening not enabled")

    checks = tuple(
        GoalCheck(
            kind=c.kind,
            spec=c.spec,
            baseline=c.baseline,
            target=c.target,
            forecast=tuple(c.forecast),
            weight=c.weight,
        )
        for c in req.checks
    )

    proposal = GoalProposal(
        statement=req.statement,
        origin=req.origin,
        tenant_id=identity.tenant_id,
        owner_id=identity.user_id,
        suggested_budget=req.suggested_budget,
        priority=req.priority,
        rationale=req.rationale,
        parent_goal_id=req.parent_goal_id,
        checks=checks,
        ttl_days=req.ttl_days,
        pivot_budget=req.pivot_budget,
        metadata=req.metadata,
    )

    report = await container.goal_screener.screen(proposal, identity.tenant_id)

    return ScreeningReportOut(
        proposal=_to_proposal_out(report.proposal),
        results=[
            {"gate": r.gate.value, "passed": r.passed, "score": r.score, "detail": r.detail}
            for r in report.results
        ],
        overall_passed=report.overall_passed,
        overall_score=report.overall_score,
    )


@router.post("/propose", response_model=GoalOut)
async def create_from_proposal(
    req: GoalProposalRequest,
    identity: Identity = Depends(require_identity),
    container: Container = Depends(get_container),
) -> GoalOut:
    """Screen a proposal and if it passes, create the goal (goes to SCREENED or SHADOWED)."""
    if container.goal_screener is None or container.goal_shadow is None:
        raise HTTPException(status_code=503, detail="Autonomous goal pipeline not enabled")

    checks = tuple(
        GoalCheck(
            kind=c.kind,
            spec=c.spec,
            baseline=c.baseline,
            target=c.target,
            forecast=tuple(c.forecast),
            weight=c.weight,
        )
        for c in req.checks
    )

    proposal = GoalProposal(
        statement=req.statement,
        origin=req.origin,
        tenant_id=identity.tenant_id,
        owner_id=identity.user_id,
        suggested_budget=req.suggested_budget,
        priority=req.priority,
        rationale=req.rationale,
        parent_goal_id=req.parent_goal_id,
        checks=checks,
        ttl_days=req.ttl_days,
        pivot_budget=req.pivot_budget,
        metadata=req.metadata,
    )

    # Screen
    report = await container.goal_screener.screen(proposal, identity.tenant_id)

    if not report.overall_passed:
        raise HTTPException(
            status_code=400,
            detail=f"Proposal failed screening: {', '.join(r.detail for r in report.results if not r.passed)}",
        )

    # Create goal (starts as SCREENED)
    goal = await container.create_goal_from_proposal.execute(
        proposal, identity.tenant_id, requires_approval=True
    )

    # Enter shadow mode if enabled
    goal = await container.goal_shadow.enter_shadow(goal, identity.tenant_id)

    return _to_out(goal)


@router.post("/{goal_id}/shadow-eval", response_model=dict)
async def shadow_evaluate(
    goal_id: str,
    identity: Identity = Depends(require_identity),
    container: Container = Depends(get_container),
) -> dict:
    """Run shadow evaluation on a SHADOWED goal (checks only, no step execution)."""
    if container.goal_shadow is None:
        raise HTTPException(status_code=503, detail="Shadow mode not enabled")

    try:
        goal = await container.get_goal.execute(goal_id=goal_id, tenant_id=identity.tenant_id)
    except GoalNotFoundError:
        raise HTTPException(status_code=404, detail=f"Goal not found: {goal_id}")

    if goal.status != GoalStatus.SHADOWED:
        raise HTTPException(
            status_code=409,
            detail=f"Goal must be SHADOWED for shadow evaluation, current: {goal.status.value}",
        )

    evaluation = await container.goal_shadow.run_shadow_evaluation(goal, identity.tenant_id)

    return {
        "goal_id": evaluation.goal_id,
        "progress": evaluation.progress,
        "forecast_residual": evaluation.observed_vs_forecast,
        "recommendation": evaluation.recommendation,
        "rationale": evaluation.rationale,
        "check_results": [
            {
                "check_kind": r.check.kind,
                "check_spec": r.check.spec,
                "passed": r.passed,
                "observed": r.observed,
                "evidence_ref": r.evidence_ref,
            }
            for r in evaluation.check_results
        ],
    }


@router.post("/{goal_id}/shadow-exit", response_model=GoalOut)
async def exit_shadow(
    goal_id: str,
    approve: bool = True,
    identity: Identity = Depends(require_admin),
    container: Container = Depends(get_container),
) -> GoalOut:
    """Exit shadow mode: approve for execution or abandon."""
    if container.goal_shadow is None:
        raise HTTPException(status_code=503, detail="Shadow mode not enabled")

    try:
        goal = await container.get_goal.execute(goal_id=goal_id, tenant_id=identity.tenant_id)
    except GoalNotFoundError:
        raise HTTPException(status_code=404, detail=f"Goal not found: {goal_id}")

    if goal.status != GoalStatus.SHADOWED:
        raise HTTPException(status_code=409, detail=f"Goal must be SHADOWED, current: {goal.status.value}")

    goal = await container.goal_shadow.exit_shadow(goal, identity.tenant_id, approve=approve)
    return _to_out(goal)


class PivotOut(BaseModel):
    parent_goal_id: str
    pivot_goal_id: str
    superseded: bool
    budget_inherited: int
    pivots_remaining: int


@router.post("/{goal_id}/pivot", response_model=PivotOut)
async def execute_pivot(
    goal_id: str,
    dry_run: bool = False,
    identity: Identity = Depends(require_identity),
    container: Container = Depends(get_container),
) -> PivotOut:
    """Evaluate and execute pivot if recommended (supersedes parent goal)."""
    if container.goal_pivot is None or container.goal_evaluation_use_case is None:
        raise HTTPException(status_code=503, detail="Pivot system not enabled")

    try:
        goal = await container.get_goal.execute(goal_id=goal_id, tenant_id=identity.tenant_id)
    except GoalNotFoundError:
        raise HTTPException(status_code=404, detail=f"Goal not found: {goal_id}")

    if not goal.can_pivot:
        raise HTTPException(
            status_code=409, detail="Goal cannot pivot (exhausted pivot budget or terminal state)"
        )

    # Evaluate first
    evaluation = await container.goal_evaluation_use_case.evaluate(goal, identity.tenant_id)

    if evaluation.recommendation != "pivot":
        raise HTTPException(
            status_code=409,
            detail=f"Pivot not recommended. Current recommendation: {evaluation.recommendation}",
        )

    if dry_run:
        # Return what the pivot would look like without executing
        from nexus.application.autonomy.goal_pivot import LLMPivotProposer

        proposer = LLMPivotProposer(llm=container.background_llm)
        proposal = await proposer.propose_pivot(goal, evaluation, identity.tenant_id)
        if not proposal:
            raise HTTPException(status_code=500, detail="Could not generate pivot proposal")
        return {
            "parent_goal_id": goal.id,
            "pivot_goal_id": "dry-run",
            "superseded": False,
            "budget_inherited": proposal.suggested_budget,
            "pivots_remaining": goal.pivot_budget - goal.pivots_used - 1,
            "proposal": _to_proposal_out(proposal),
        }

    result = await container.goal_pivot.execute_pivot(goal, evaluation, identity.tenant_id)
    if not result:
        raise HTTPException(status_code=500, detail="Pivot execution failed")

    return PivotOut(
        parent_goal_id=result.parent_goal.id,
        pivot_goal_id=result.pivot_goal.id,
        superseded=result.superseded,
        budget_inherited=result.pivot_goal.budget_units,
        pivots_remaining=goal.pivot_budget - goal.pivots_used,
    )


class AutonomousCycleResult(BaseModel):
    pattern_proposals: int
    dream_proposals: int
    synthesis_proposals: int
    total_generated: int


@router.post("/cycle", response_model=AutonomousCycleResult)
async def run_autonomous_cycle(
    identity: Identity = Depends(require_admin),
    container: Container = Depends(get_container),
) -> AutonomousCycleResult:
    """Run a full autonomous goal generation cycle (admin only)."""
    if container.autonomous_goal_cycle is None:
        raise HTTPException(status_code=503, detail="Autonomous goal cycle not enabled")
    result = await container.autonomous_goal_cycle.run_cycle(
        tenant_id=identity.tenant_id, owner_id=identity.user_id
    )
    return AutonomousCycleResult(
        pattern_proposals=len(result.pattern_proposals),
        dream_proposals=len(result.dream_proposals),
        synthesis_proposals=len(result.synthesis_proposals),
        total_generated=result.total_generated,
    )


class CheckRunRequest(BaseModel):
    check: GoalCheckRequest


class CheckResultOut(BaseModel):
    check_kind: str
    check_spec: str
    passed: bool
    observed: float
    evidence_ref: str


@router.post("/{goal_id}/check", response_model=CheckResultOut)
async def run_single_check(
    goal_id: str,
    req: CheckRunRequest,
    identity: Identity = Depends(require_identity),
    container: Container = Depends(get_container),
) -> CheckResultOut:
    """Run a single check against a goal (for testing/debugging)."""
    if container.goal_check_runner is None:
        raise HTTPException(status_code=503, detail="Check runner not available")

    try:
        goal = await container.get_goal.execute(goal_id=goal_id, tenant_id=identity.tenant_id)
    except GoalNotFoundError:
        raise HTTPException(status_code=404, detail=f"Goal not found: {goal_id}")

    check = GoalCheck(
        kind=req.check.kind,
        spec=req.check.spec,
        baseline=req.check.baseline,
        target=req.check.target,
        forecast=tuple(req.check.forecast),
        weight=req.check.weight,
    )

    result = await container.goal_check_runner.run_check(check, goal, identity.tenant_id)

    return CheckResultOut(
        check_kind=result.check.kind,
        check_spec=result.check.spec,
        passed=result.passed,
        observed=result.observed,
        evidence_ref=result.evidence_ref,
    )
