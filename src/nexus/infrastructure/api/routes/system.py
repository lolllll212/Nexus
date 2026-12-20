"""System routes - health checks, dream history, and self-healing triggers."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from nexus.infrastructure.adapters.persistence.autonomy_run_store import AutonomyRunStore
from nexus.infrastructure.api.dependencies import get_container, require_admin, require_identity
from nexus.infrastructure.di.container import Container

router = APIRouter(prefix="/v1/system", tags=["system"])


class HealthOut(BaseModel):
    status: str
    components: dict
    tools_loaded: int


@router.get("/health", response_model=HealthOut)
async def health(container: Container = Depends(get_container)):
    tools = await container.tool_registry.list_all()
    return HealthOut(
        status="healthy",
        components={
            "event_bus": "configured",
            "memory_repo": "configured",
            "concept_repo": "configured",
            "llm": "configured",
        },
        tools_loaded=len(tools),
    )


class DreamResponse(BaseModel):
    triggered: bool
    session_id: str
    next_dream_at: str
    tenant_id: str = "default"
    status: str = "completed"
    started_at: str | None = None
    completed_at: str | None = None
    duration_seconds: float = 0.0
    recall_probes: int = 0
    recall_hit_rate_before: float | None = None
    recall_hit_rate_after: float | None = None
    recall_delta: float | None = None
    memory_entropy_before: float | None = None
    memory_entropy_after: float | None = None
    entropy_delta: float | None = None
    errors: list[str] = Field(default_factory=list)
    compression: Any = None
    pruning: Any = None
    simulation: Any = None
    consolidation: Any = None
    summary: str | None = None


class DreamLogEntry(BaseModel):
    session_id: str
    duration_seconds: float = 0.0
    tenant_id: str = "default"
    status: str = "completed"
    started_at: str | None = None
    completed_at: str | None = None
    recall_probes: int = 0
    recall_hit_rate_before: float | None = None
    recall_hit_rate_after: float | None = None
    recall_delta: float | None = None
    memory_entropy_before: float | None = None
    memory_entropy_after: float | None = None
    entropy_delta: float | None = None
    errors: list[str] = Field(default_factory=list)
    compression: Any = None
    pruning: Any = None
    simulation: Any = None
    consolidation: Any = None
    summary: str | None = None


class SelfHealDiagnosticOut(BaseModel):
    tool_id: str
    name: str
    outcome: str
    reason: str = ""
    success_rate: float = 1.0
    use_count: int = 0
    failure_count: int = 0
    self_generated: bool = False
    replacement_id: str | None = None
    recent_errors: list[str] = Field(default_factory=list)
    recommended_action: str = ""


class SelfHealResponse(BaseModel):
    status: str = "ok"
    message: str
    run_id: str = ""
    tenant_id: str = "default"
    checked: int = 0
    threshold: float = 0.4
    min_uses: int = 1
    regenerated: list[str] = Field(default_factory=list)
    healthy: list[str] = Field(default_factory=list)
    blocked: list[str] = Field(default_factory=list)
    failed: list[str] = Field(default_factory=list)
    degraded_builtins: list[str] = Field(default_factory=list)
    denied_reason: str = ""
    started_at: str | None = None
    completed_at: str | None = None
    duration_seconds: float = 0.0
    diagnostics: list[SelfHealDiagnosticOut] = Field(default_factory=list)


def get_autonomy_store(container: Container) -> AutonomyRunStore:
    """Return the container's autonomy history store, attaching one if absent."""
    store = getattr(container, "autonomy_run_store", None)
    if store is None:
        store = AutonomyRunStore(path=None)
        container.autonomy_run_store = store
    return store


def _phase_dict(value: Any) -> Any:
    return value if isinstance(value, dict) else None


def _dream_entry_from_payload(entry: dict[str, Any]) -> DreamLogEntry:
    """Normalize a durable or legacy activity-feed payload into a log entry."""
    return DreamLogEntry(
        session_id=str(entry.get("session_id") or "?"),
        duration_seconds=float(entry.get("duration_seconds") or 0.0),
        tenant_id=str(entry.get("tenant_id") or "default"),
        status=str(entry.get("status") or "completed"),
        started_at=entry.get("started_at"),
        completed_at=entry.get("completed_at"),
        recall_probes=int(entry.get("recall_probes") or 0),
        recall_hit_rate_before=entry.get("recall_hit_rate_before"),
        recall_hit_rate_after=entry.get("recall_hit_rate_after"),
        recall_delta=entry.get("recall_delta"),
        memory_entropy_before=entry.get("memory_entropy_before"),
        memory_entropy_after=entry.get("memory_entropy_after"),
        entropy_delta=entry.get("entropy_delta"),
        errors=list(entry.get("errors") or []) if isinstance(entry.get("errors"), list) else [],
        compression=_phase_dict(entry.get("compression")),
        pruning=_phase_dict(entry.get("pruning")),
        simulation=_phase_dict(entry.get("simulation")),
        consolidation=_phase_dict(entry.get("consolidation")),
        summary=entry.get("summary"),
    )


def dream_history(container: Container, limit: int = 20) -> list[DreamLogEntry]:
    """Newest-first dream history: durable store first, activity feed fallback."""
    limit = max(1, min(limit, 200))
    store = get_autonomy_store(container)
    entries: list[DreamLogEntry] = []
    seen_keys: set[tuple[str, str]] = set()
    seen_sessions: set[str] = set()
    for item in store.list_dreams(limit=limit):
        try:
            entry = _dream_entry_from_payload(item)
        except Exception:
            continue
        key = (entry.session_id, str(entry.started_at or ""))
        if key in seen_keys:
            continue
        seen_keys.add(key)
        seen_sessions.add(entry.session_id)
        entries.append(entry)

    feed = getattr(container, "activity_feed", None)
    recent = getattr(feed, "recent", None)
    if callable(recent):
        try:
            feed_items = recent("dream", limit=limit)
        except Exception:
            feed_items = []
        for item in feed_items or []:
            if not isinstance(item, dict):
                continue
            session_id = str(item.get("session_id") or "?")
            if session_id in seen_sessions:
                continue
            try:
                entry = _dream_entry_from_payload(item)
            except Exception:
                continue
            seen_sessions.add(entry.session_id)
            entries.append(entry)
    return entries[:limit]


def self_heal_history(container: Container, limit: int = 20) -> list[dict[str, Any]]:
    store = get_autonomy_store(container)
    return store.list_self_heal(limit=max(1, min(limit, 200)))


def _record_activity_once(container: Container, kind: str, payload: dict[str, Any]) -> None:
    """Record an activity entry unless the event listener already did."""
    feed = getattr(container, "activity_feed", None)
    record = getattr(feed, "record", None)
    if not callable(record):
        return
    identifier = payload.get("session_id") or payload.get("run_id")
    recent = getattr(feed, "recent", None)
    if callable(recent) and identifier:
        try:
            existing = recent(kind, limit=5)
        except Exception:
            existing = []
        for item in existing or []:
            if isinstance(item, dict) and identifier in {
                item.get("session_id"),
                item.get("run_id"),
            }:
                return
    try:
        record(kind, payload)
    except Exception:
        pass


@router.get("/dreams", response_model=list[DreamLogEntry], dependencies=[Depends(require_identity)])
async def recent_dreams(
    limit: int = 20,
    container: Container = Depends(get_container),
):
    """Recent completed dream cycles (durable history with activity-feed fallback)."""
    return dream_history(container, limit=limit)


@router.post("/dream", response_model=DreamResponse, dependencies=[Depends(require_admin)])
async def trigger_dream(container: Container = Depends(get_container)):
    from nexus.application.subcortex.dreaming.dream_session import DreamSessionUseCase

    result = await container.dream_session.run()
    report = result.to_dict()
    try:
        get_autonomy_store(container).record_dream(report)
    except Exception:
        pass
    _record_activity_once(container, "dream", report)
    return DreamResponse(
        triggered=True,
        next_dream_at=DreamSessionUseCase.next_dream_time().isoformat(),
        **report,
    )


@router.post("/self-heal", response_model=SelfHealResponse, dependencies=[Depends(require_admin)])
async def trigger_self_heal(container: Container = Depends(get_container)):
    """Run the autonomous tool self-healing pass and persist the report."""
    use_case = getattr(container, "self_heal", None)
    if use_case is None:
        return SelfHealResponse(
            status="ok",
            message="Self-healing is not configured for this instance.",
        )
    try:
        result = await use_case.run()
    except Exception as exc:
        return SelfHealResponse(status="error", message=f"Self-healing failed: {exc}")

    to_dict = getattr(result, "to_dict", None)
    if callable(to_dict):
        report = to_dict()
    else:
        report = {
            "status": "ok",
            "message": "Self-healing checks completed",
            "regenerated": list(getattr(result, "regenerated", [])),
            "healthy": list(getattr(result, "healthy", [])),
            "blocked": list(getattr(result, "blocked", [])),
            "denied_reason": str(getattr(result, "denied_reason", "")),
        }
    try:
        get_autonomy_store(container).record_self_heal(report)
    except Exception:
        pass
    _record_activity_once(container, "self_heal", report)
    return SelfHealResponse(**report)
