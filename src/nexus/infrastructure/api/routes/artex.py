"""
ARTEX-inspired operational & RSI routes for NEXUS.

Exposes:
- Process-wide LLM circuit breaker health and reset controls
- Dual-graph exploration lineage (goal / intent / fact / finding / hint)
- Evidence-gated RSI lessons (always admitted as ``candidate``; owner-only decision)
- Skill gaps (persisted + live auto-surfaced tool failures from tool executor)
- Dreamer candidate facts backed by verbatim quotes
- ``/api/artex/btw`` non-interrupting side-question lane
"""

from __future__ import annotations

import sys
import time
from datetime import datetime, timezone
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from nexus.domain.value_objects.identity import Identity
from nexus.infrastructure.adapters.llm.llm_pool import get_global_nim_breaker_registry
from nexus.infrastructure.adapters.llm.nvidia_nim_provider import (
    NvidiaNimProvider,
    _nim_auto_fallback,
    _nim_max_retries,
    _nim_timeout,
    get_cached_nim_models,
)
from nexus.infrastructure.adapters.persistence.artex_store import ArtexStore
from nexus.infrastructure.api.dependencies import get_container, require_identity
from nexus.infrastructure.api.routes.audio import detect_stt_backend
from nexus.infrastructure.di.container import Container

router = APIRouter(
    prefix="/api/artex",
    tags=["artex"],
    dependencies=[Depends(require_identity)],
)

_STARTED_MONO = time.monotonic()


def _get_store(container: Container) -> ArtexStore:
    store = getattr(container, "artex_store", None)
    if store is None:
        store = ArtexStore()
        container.artex_store = store
    return store


def _known_nim_model_ids() -> list[str]:
    try:
        return [str(m["id"]) for m in get_cached_nim_models() if m.get("id")]
    except Exception:
        return []


def _auto_surfaced_skill_gaps(container: Container) -> list[dict[str, Any]]:
    executor = getattr(container, "tool_executor", None)
    stats_fn = getattr(executor, "execution_stats", None) if executor is not None else None
    if not callable(stats_fn):
        return []
    try:
        stats = stats_fn()
    except Exception:
        return []
    top_failing = stats.get("top_failing_tools") or []
    recent_fn = getattr(executor, "recent_executions", None)
    recent: list[dict[str, Any]] = []
    if callable(recent_fn):
        try:
            recent = list(recent_fn(limit=100))
        except Exception:
            recent = []

    surfaced: list[dict[str, Any]] = []
    for entry in top_failing:
        tool_id = str(entry.get("tool_id") or "").strip()
        failures = int(entry.get("failures") or 0)
        if not tool_id or failures <= 0:
            continue
        sample = next(
            (item for item in recent if item.get("tool_id") == tool_id and item.get("status") != "success"),
            None,
        )
        error_kind = str((sample or {}).get("error_kind") or "tool_error")
        error_msg = str((sample or {}).get("error") or f"{failures} recent failure(s)")[:220]
        severity = "high" if failures >= 5 else ("medium" if failures >= 2 else "low")
        surfaced.append(
            {
                "id": f"auto_{tool_id}",
                "tool_name": tool_id,
                "symptom": f"{failures} failure(s) ({error_kind})",
                "evidence": error_msg,
                "severity": severity,
                "status": "open",
                "occurrences": failures,
                "source": "tool_executor",
                "suggested_fix": "Inspect recent tool execution error and update schema aliases or plan gate.",
                "created_at": (sample or {}).get("started_at") or "",
                "updated_at": (sample or {}).get("started_at") or "",
            }
        )
    return surfaced


# ── Pydantic request models ─────────────────────────────────────────────


class LessonCreateRequest(BaseModel):
    cue: str = Field(..., min_length=1, max_length=400)
    action: str = Field(..., min_length=1, max_length=800)
    evidence: str = Field(..., min_length=1, max_length=1200)
    source: str = Field(default="operator", max_length=120)
    tags: list[str] = Field(default_factory=list)


class LessonStatusRequest(BaseModel):
    status: Literal["candidate", "adopted", "rejected"]
    note: str = Field(default="", max_length=600)


class SkillGapCreateRequest(BaseModel):
    tool_name: str = Field(..., min_length=1, max_length=160)
    symptom: str = Field(..., min_length=1, max_length=400)
    evidence: str = Field(default="", max_length=1000)
    severity: Literal["low", "medium", "high"] = "medium"
    suggested_fix: str = Field(default="", max_length=600)
    occurrences: int = Field(default=1, ge=1, le=100000)


class SkillGapStatusRequest(BaseModel):
    status: Literal["open", "planned", "resolved"]


class ExplorationNodeCreateRequest(BaseModel):
    kind: Literal["goal", "intent", "fact", "finding", "hint"] = "fact"
    title: str = Field(..., min_length=1, max_length=240)
    detail: str = Field(default="", max_length=1200)
    source: str = Field(default="operator", max_length=120)
    task_id: str | None = Field(default=None, max_length=120)
    confidence: float = Field(default=0.8, ge=0.0, le=1.0)
    tags: list[str] = Field(default_factory=list)


class ExplorationEdgeCreateRequest(BaseModel):
    from_id: str = Field(..., min_length=1, max_length=120)
    to_id: str = Field(..., min_length=1, max_length=120)
    kind: Literal["spawns", "derived_from", "yields", "proves"] = "derived_from"
    rationale: str = Field(default="", max_length=400)


class DreamerCandidateCreateRequest(BaseModel):
    fact: str = Field(..., min_length=1, max_length=600)
    verbatim_quotes: list[str] = Field(..., min_length=1)
    topic: str = Field(default="general", max_length=120)
    confidence: float = Field(default=0.75, ge=0.0, le=1.0)
    source_session: str = Field(default="", max_length=160)


class BtwRequest(BaseModel):
    question: str = Field(..., min_length=1, max_length=2000)
    session_context: str = Field(default="", max_length=4000)
    model: str | None = Field(default=None, max_length=200)


# ── Overview & LLM circuit breaker health ───────────────────────────────


@router.get("/overview")
async def artex_overview(
    container: Container = Depends(get_container),
) -> dict[str, Any]:
    store = _get_store(container)
    breakers = get_global_nim_breaker_registry().snapshot(known_models=_known_nim_model_ids())
    auto_gaps = _auto_surfaced_skill_gaps(container)
    overview = store.overview()
    overview["auto_skill_gap_count"] = len(auto_gaps)
    overview["llm_health"] = {
        "total_models": breakers["total_models"],
        "open_count": breakers["open_count"],
        "degraded_count": breakers["degraded_count"],
        "healthy_count": breakers["healthy_count"],
    }
    return overview


@router.get("/llm-health")
async def get_llm_health() -> dict[str, Any]:
    return get_global_nim_breaker_registry().snapshot(known_models=_known_nim_model_ids())


@router.get("/diagnostics")
async def get_artex_diagnostics(
    container: Container = Depends(get_container),
) -> dict[str, Any]:
    """Live runtime diagnostics across NIM resilience, STT pipeline, and tool execution."""
    nim = getattr(container, "nim_provider", None)
    breakers = get_global_nim_breaker_registry().snapshot(known_models=_known_nim_model_ids())
    executor = getattr(container, "tool_executor", None)
    stats_fn = getattr(executor, "execution_stats", None) if executor is not None else None
    tool_stats: dict[str, Any] = {}
    if callable(stats_fn):
        try:
            tool_stats = dict(stats_fn())
        except Exception:
            tool_stats = {}
    return {
        "nim": {
            "configured": bool(nim and getattr(nim, "has_api_key", False)),
            "model": getattr(nim, "model", None) if nim is not None else None,
            "base_url": getattr(nim, "base_url", None) if nim is not None else None,
            "auto_fallback": _nim_auto_fallback(),
            "max_retries": _nim_max_retries(),
            "timeout_s": _nim_timeout(),
            "connection_retries": 2,
            "open_breakers": breakers["open_count"],
            "degraded_breakers": breakers["degraded_count"],
            "healthy_breakers": breakers["healthy_count"],
            "total_models": breakers["total_models"],
        },
        "stt": detect_stt_backend(),
        "tools": {
            "total": tool_stats.get("total", 0),
            "succeeded": tool_stats.get("succeeded", 0),
            "failed": tool_stats.get("failed", 0),
            "success_rate": tool_stats.get("success_rate", 1.0),
            "avg_duration_ms": tool_stats.get("avg_duration_ms", 0.0),
        },
    }


@router.get("/pulse")
async def get_artex_pulse(
    identity: Identity = Depends(require_identity),
    container: Container = Depends(get_container),
) -> dict[str, Any]:
    """Unified live runtime pulse across uptime, NIM, breakers, STT, tools, history, and costs."""
    nim = getattr(container, "nim_provider", None)
    breakers = get_global_nim_breaker_registry().snapshot(known_models=_known_nim_model_ids())
    executor = getattr(container, "tool_executor", None)
    stats_fn = getattr(executor, "execution_stats", None) if executor is not None else None
    tool_stats: dict[str, Any] = {}
    if callable(stats_fn):
        try:
            tool_stats = dict(stats_fn())
        except Exception:
            tool_stats = {}

    history_store = getattr(container, "history_store", None)
    session_count = 0
    message_count = 0
    storage_bytes = 0
    persistent_history = False
    if history_store is not None:
        try:
            sessions = history_store.list_sessions(identity.user_id, identity.tenant_id, limit=200)
            session_count = len(sessions)
            message_count = sum(int(s.get("message_count") or 0) for s in sessions)
        except Exception:
            pass
        hist_path = getattr(history_store, "_path", None)
        if hist_path is not None:
            persistent_history = True
            try:
                if hist_path.exists():
                    storage_bytes = int(hist_path.stat().st_size)
            except OSError:
                storage_bytes = 0

    tracker = getattr(container, "cost_tracker", None)
    if tracker is not None:
        try:
            costs = tracker.summary(identity.tenant_id).as_dict()
        except Exception:
            costs = {
                "tenant_id": identity.tenant_id,
                "requests": 0,
                "prompt_tokens": 0,
                "completion_tokens": 0,
                "cached_tokens": 0,
                "total_tokens": 0,
                "cost_usd": 0.0,
                "by_model": {},
            }
    else:
        costs = {
            "tenant_id": identity.tenant_id,
            "requests": 0,
            "prompt_tokens": 0,
            "completion_tokens": 0,
            "cached_tokens": 0,
            "total_tokens": 0,
            "cost_usd": 0.0,
            "by_model": {},
        }

    return {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "uptime_s": round(max(0.0, time.monotonic() - _STARTED_MONO), 1),
        "python_version": sys.version.split()[0],
        "nim": {
            "configured": bool(nim and getattr(nim, "has_api_key", False)),
            "model": getattr(nim, "model", None) if nim is not None else None,
            "base_url": getattr(nim, "base_url", None) if nim is not None else None,
            "auto_fallback": _nim_auto_fallback(),
            "max_retries": _nim_max_retries(),
            "timeout_s": _nim_timeout(),
        },
        "breakers": {
            "total_models": breakers["total_models"],
            "open_count": breakers["open_count"],
            "degraded_count": breakers["degraded_count"],
            "healthy_count": breakers["healthy_count"],
        },
        "stt": detect_stt_backend(),
        "tools": {
            "total": tool_stats.get("total", 0),
            "succeeded": tool_stats.get("succeeded", 0),
            "failed": tool_stats.get("failed", 0),
            "success_rate": tool_stats.get("success_rate", 1.0),
            "avg_duration_ms": tool_stats.get("avg_duration_ms", 0.0),
            "top_failing_tools": list(tool_stats.get("top_failing_tools") or [])[:5],
        },
        "history": {
            "session_count": session_count,
            "message_count": message_count,
            "storage_bytes": storage_bytes,
            "persistent": persistent_history,
        },
        "costs": costs,
    }


@router.post("/diagnostics/probe")
async def probe_nim_latency(
    container: Container = Depends(get_container),
) -> dict[str, Any]:
    """Run a live timed connectivity probe against the configured NVIDIA NIM endpoint."""
    nim = getattr(container, "nim_provider", None)
    checked_at = datetime.now(timezone.utc).isoformat()
    if nim is None:
        return {
            "connected": False,
            "status": "unconfigured",
            "latency_ms": 0.0,
            "model": None,
            "base_url": None,
            "message": "No NVIDIA NIM provider configured.",
            "checked_at": checked_at,
        }
    verify_fn = getattr(nim, "verify_connection", None)
    if not callable(verify_fn):
        return {
            "connected": False,
            "status": "unsupported",
            "latency_ms": 0.0,
            "model": getattr(nim, "model", None),
            "base_url": getattr(nim, "base_url", None),
            "message": "Provider does not expose verify_connection().",
            "checked_at": checked_at,
        }
    started = time.perf_counter()
    try:
        result = dict(await verify_fn())
    except Exception as exc:
        result = {"connected": False, "status": "error", "message": str(exc)}
    elapsed_ms = round((time.perf_counter() - started) * 1000.0, 2)
    result["latency_ms"] = elapsed_ms
    result["checked_at"] = checked_at
    return result


# ── Portable Knowledge Bundle Export / Import ───────────────────────────


@router.get("/export")
async def export_artex_bundle(
    container: Container = Depends(get_container),
) -> dict[str, Any]:
    return _get_store(container).export_bundle()


@router.post("/import")
async def import_artex_bundle(
    bundle: dict[str, Any],
    container: Container = Depends(get_container),
) -> dict[str, Any]:
    try:
        return _get_store(container).import_bundle(bundle)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


# ── Deletes ─────────────────────────────────────────────────────────────


@router.delete("/exploration/nodes/{node_id}")
async def delete_exploration_node(
    node_id: str,
    container: Container = Depends(get_container),
) -> dict[str, Any]:
    if not _get_store(container).delete_node(node_id):
        raise HTTPException(status_code=404, detail=f"Unknown node: {node_id}")
    return {"deleted": True, "id": node_id}


@router.delete("/lessons/{lesson_id}")
async def delete_rsi_lesson(
    lesson_id: str,
    container: Container = Depends(get_container),
) -> dict[str, Any]:
    if not _get_store(container).delete_lesson(lesson_id):
        raise HTTPException(status_code=404, detail=f"Unknown lesson: {lesson_id}")
    return {"deleted": True, "id": lesson_id}


@router.delete("/skill-gaps/{gap_id}")
async def delete_skill_gap(
    gap_id: str,
    container: Container = Depends(get_container),
) -> dict[str, Any]:
    if not _get_store(container).delete_skill_gap(gap_id):
        raise HTTPException(status_code=404, detail=f"Unknown skill gap: {gap_id}")
    return {"deleted": True, "id": gap_id}


@router.post("/llm-health/reset-all")
async def reset_all_llm_breakers() -> dict[str, Any]:
    cleared = get_global_nim_breaker_registry().reset(None)
    return {
        "reset": cleared,
        "snapshot": get_global_nim_breaker_registry().snapshot(known_models=_known_nim_model_ids()),
    }


@router.post("/llm-health/reset/{model_id:path}")
async def reset_llm_breaker(model_id: str) -> dict[str, Any]:
    cleaned = model_id.strip()
    if not cleaned:
        raise HTTPException(status_code=400, detail="model_id is required")
    reset_ok = get_global_nim_breaker_registry().reset(cleaned)
    return {
        "model_id": cleaned,
        "reset": reset_ok,
        "snapshot": get_global_nim_breaker_registry().snapshot(known_models=_known_nim_model_ids()),
    }


# ── Evidence-gated RSI lessons ──────────────────────────────────────────


@router.get("/lessons")
async def list_rsi_lessons(
    status: str | None = Query(default=None),
    container: Container = Depends(get_container),
) -> dict[str, Any]:
    items = _get_store(container).list_lessons(status=status)
    return {"lessons": items, "count": len(items)}


@router.post("/lessons")
async def create_rsi_lesson(
    body: LessonCreateRequest,
    container: Container = Depends(get_container),
) -> dict[str, Any]:
    try:
        lesson = _get_store(container).add_lesson(
            cue=body.cue,
            action=body.action,
            evidence=body.evidence,
            source=body.source,
            tags=body.tags,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return lesson.to_dict()


@router.post("/lessons/{lesson_id}/status")
async def update_rsi_lesson_status(
    lesson_id: str,
    body: LessonStatusRequest,
    identity: Identity = Depends(require_identity),
    container: Container = Depends(get_container),
) -> dict[str, Any]:
    try:
        return _get_store(container).set_lesson_status(
            lesson_id,
            body.status,
            decided_by=identity.user_id,
            note=body.note,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


# ── Skill gaps ──────────────────────────────────────────────────────────


@router.get("/skill-gaps")
async def list_skill_gaps(
    status: str | None = Query(default=None),
    container: Container = Depends(get_container),
) -> dict[str, Any]:
    manual = _get_store(container).list_skill_gaps(status=status)
    auto = _auto_surfaced_skill_gaps(container)
    if status and status != "open":
        auto = []
    combined = [*auto, *manual]
    return {
        "skill_gaps": combined,
        "manual_count": len(manual),
        "auto_surfaced_count": len(auto),
        "count": len(combined),
    }


@router.post("/skill-gaps")
async def create_skill_gap(
    body: SkillGapCreateRequest,
    container: Container = Depends(get_container),
) -> dict[str, Any]:
    try:
        gap = _get_store(container).add_skill_gap(
            tool_name=body.tool_name,
            symptom=body.symptom,
            evidence=body.evidence,
            severity=body.severity,
            suggested_fix=body.suggested_fix,
            occurrences=body.occurrences,
            source="manual",
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return gap.to_dict()


@router.post("/skill-gaps/{gap_id}/status")
async def update_skill_gap_status(
    gap_id: str,
    body: SkillGapStatusRequest,
    container: Container = Depends(get_container),
) -> dict[str, Any]:
    try:
        return _get_store(container).update_skill_gap_status(gap_id, body.status)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


# ── Dual-graph exploration lineage ──────────────────────────────────────


@router.get("/exploration")
async def get_exploration_graph(
    container: Container = Depends(get_container),
) -> dict[str, Any]:
    return _get_store(container).get_exploration()


@router.post("/exploration/nodes")
async def create_exploration_node(
    body: ExplorationNodeCreateRequest,
    container: Container = Depends(get_container),
) -> dict[str, Any]:
    try:
        node = _get_store(container).add_node(
            title=body.title,
            kind=body.kind,
            detail=body.detail,
            source=body.source,
            task_id=body.task_id,
            confidence=body.confidence,
            tags=body.tags,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return node.to_dict()


@router.post("/exploration/edges")
async def create_exploration_edge(
    body: ExplorationEdgeCreateRequest,
    container: Container = Depends(get_container),
) -> dict[str, Any]:
    try:
        edge = _get_store(container).add_edge(
            from_id=body.from_id,
            to_id=body.to_id,
            kind=body.kind,
            rationale=body.rationale,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return edge.to_dict()


# ── Dreamer candidate facts ─────────────────────────────────────────────


@router.get("/dreamer-candidates")
async def list_dreamer_candidates(
    container: Container = Depends(get_container),
) -> dict[str, Any]:
    items = _get_store(container).list_dreamer_candidates()
    return {"candidates": items, "count": len(items)}


@router.post("/dreamer-candidates")
async def create_dreamer_candidate(
    body: DreamerCandidateCreateRequest,
    container: Container = Depends(get_container),
) -> dict[str, Any]:
    try:
        cand = _get_store(container).add_dreamer_candidate(
            fact=body.fact,
            verbatim_quotes=body.verbatim_quotes,
            topic=body.topic,
            confidence=body.confidence,
            source_session=body.source_session,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return cand.to_dict()


# ── Non-interrupting /btw side question ─────────────────────────────────


@router.post("/btw")
async def ask_btw_side_question(
    body: BtwRequest,
    container: Container = Depends(get_container),
) -> dict[str, Any]:
    """Answer a quick side question without altering the active chat session."""
    question = body.question.strip()
    if not question:
        raise HTTPException(status_code=400, detail="question must not be empty")

    system_prompt = (
        "You are answering a quick, non-interrupting /btw side question alongside "
        "an active NEXUS conversation. Be concise, direct, and grounded. Do not "
        "pretend to modify workspace files or session state."
    )
    messages: list[dict[str, str]] = [{"role": "system", "content": system_prompt}]
    if body.session_context.strip():
        messages.append(
            {
                "role": "user",
                "content": f"Active conversation snapshot (read-only context):\n{body.session_context.strip()}",
            }
        )
    messages.append({"role": "user", "content": question})

    nim = getattr(container, "nim_provider", None)
    llm = getattr(container, "llm", None)
    target = llm or nim
    model_used = getattr(target, "model", "default") if target is not None else "none"

    if body.model and isinstance(nim, NvidiaNimProvider):
        target = nim.clone_for_model(body.model.strip())
        model_used = body.model.strip()

    if target is None:
        raise HTTPException(status_code=503, detail="No LLM provider configured")

    try:
        answer = await target.complete(messages, temperature=0.35, max_tokens=600)
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"/btw request failed: {exc}") from exc

    return {
        "question": question,
        "answer": answer,
        "model": model_used,
        "ephemeral": True,
    }
