"""
Workspace dashboard API - durable operator UI state + live cockpit overview.

The ARTEX-style workspace stores every panel's UI state (view, conversations,
tasks, findings, tools, approvals, theme, …) in the browser. These routes make
that state follow the operator across devices and expose one aggregate snapshot
of the live backend for the Workspace dashboard cards.

All state is scoped to the verified ``(tenant_id, user_id)``; a caller can never
read or write another operator's state. Storage lives in ``DashboardStateStore``
(file-backed JSON, atomic writes).
"""

from __future__ import annotations

import inspect
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from nexus.application.subcortex.dreaming.dream_session import DreamSessionUseCase
from nexus.application.tools.self_heal import SELF_HEAL_ACTION, SelfHealUseCase
from nexus.domain.value_objects.identity import Identity
from nexus.infrastructure.adapters.persistence.dashboard_state_store import (
    CONVERSATIONS_MAX_SECTION_BYTES,
    DEFAULT_MAX_SECTION_BYTES,
    MAX_TOTAL_BYTES,
    DashboardStateStore,
    DashboardStateValidationError,
)
from nexus.infrastructure.adapters.persistence.workspace_view_store import (
    WorkspaceViewStore,
)
from nexus.infrastructure.api.dependencies import get_container, require_identity
from nexus.infrastructure.api.routes.system import (
    dream_history,
    get_autonomy_store,
    self_heal_history,
)
from nexus.infrastructure.di.container import Container

router = APIRouter(
    prefix="/api/dashboard",
    tags=["dashboard"],
    dependencies=[Depends(require_identity)],
)


class DashboardStateUpdate(BaseModel):
    sections: dict[str, Any] = Field(default_factory=dict)


def _get_store(container: Container) -> DashboardStateStore:
    store = getattr(container, "dashboard_state_store", None)
    if store is None:
        # Fallback for containers built before dashboard wiring (e.g. test
        # fakes): a process-local store attached to the container.
        store = DashboardStateStore(path=None)
        container.dashboard_state_store = store
    return store


async def _resolve(value: Any) -> Any:
    if inspect.isawaitable(value):
        return await value
    return value


def _validation_status(message: str) -> int:
    lowered = message.lower()
    if "too large" in lowered or "exceeds" in lowered:
        return 413
    return 400


def _state_response(identity: Identity, state: dict[str, Any]) -> dict[str, Any]:
    return {
        "sections": state.get("sections") or {},
        "updated_at": state.get("updated_at"),
        "tenant_id": identity.tenant_id,
        "user_id": identity.user_id,
    }


@router.get("/state")
async def get_dashboard_state(
    identity: Identity = Depends(require_identity),
    container: Container = Depends(get_container),
) -> dict[str, Any]:
    """Return the caller's persisted dashboard sections (empty when unset)."""
    store = _get_store(container)
    state = await _resolve(store.get_state(identity.user_id, identity.tenant_id))
    return _state_response(identity, state)


@router.put("/state")
async def put_dashboard_state(
    req: DashboardStateUpdate,
    identity: Identity = Depends(require_identity),
    container: Container = Depends(get_container),
) -> dict[str, Any]:
    """Merge a partial section update. ``null`` removes a section."""
    store = _get_store(container)
    try:
        update_async = getattr(store, "update_sections_async", None)
        if callable(update_async):
            state = await update_async(identity.user_id, identity.tenant_id, req.sections)
        else:
            state = store.update_sections(identity.user_id, identity.tenant_id, req.sections)
    except DashboardStateValidationError as exc:
        raise HTTPException(status_code=_validation_status(str(exc)), detail=str(exc)) from exc
    return _state_response(identity, state)


@router.delete("/state")
async def delete_dashboard_state(
    identity: Identity = Depends(require_identity),
    container: Container = Depends(get_container),
) -> dict[str, Any]:
    """Clear every stored section for the caller."""
    store = _get_store(container)
    clear_async = getattr(store, "clear_async", None)
    if callable(clear_async):
        cleared = await clear_async(identity.user_id, identity.tenant_id)
    else:
        cleared = store.clear(identity.user_id, identity.tenant_id)
    return {"cleared": bool(cleared)}


@router.delete("/state/sections/{section}")
async def delete_dashboard_section(
    section: str,
    identity: Identity = Depends(require_identity),
    container: Container = Depends(get_container),
) -> dict[str, Any]:
    """Remove one section from the caller's stored dashboard state."""
    store = _get_store(container)
    try:
        delete_async = getattr(store, "delete_section_async", None)
        if callable(delete_async):
            result = await delete_async(identity.user_id, identity.tenant_id, section)
        else:
            result = store.delete_section(identity.user_id, identity.tenant_id, section)
    except DashboardStateValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {
        "section": section,
        "deleted": bool(result.get("deleted")),
        "updated_at": result.get("updated_at"),
    }


# ── Live overview ────────────────────────────────────────────────────── #


async def _optional_count(owner: Any, *method_names: str) -> int | None:
    """Call an optional count/list method on an adapter, returning None if absent."""
    if owner is None:
        return None
    for name in method_names:
        fn = getattr(owner, name, None)
        if not callable(fn):
            continue
        try:
            value = await _resolve(fn())
        except Exception:
            continue
        if isinstance(value, bool):
            continue
        if isinstance(value, int):
            return value
        if isinstance(value, (list, tuple, set, dict)):
            return len(value)
    return None


async def _mcp_counts(container: Container) -> dict[str, int]:
    builtin_names: set[str] = set()
    tool_count = 0
    try:
        from nexus.infrastructure.api.routes.mcp import MCP_TOOLS

        builtin_names = {tool.name for tool in MCP_TOOLS}
        tool_count = len(builtin_names)
    except Exception:
        pass

    mcp_server = getattr(container, "mcp_server", None)
    if mcp_server is not None:
        list_tools = getattr(mcp_server, "list_tools", None)
        if callable(list_tools):
            try:
                items = await _resolve(list_tools())
                for item in items or []:
                    name = item.get("name") if isinstance(item, dict) else getattr(item, "name", None)
                    if name and name not in builtin_names:
                        builtin_names.add(name)
                        tool_count += 1
            except Exception:
                pass

    resources: int | None = None
    if mcp_server is not None:
        list_resources = getattr(mcp_server, "list_resources", None)
        if callable(list_resources):
            try:
                items = await _resolve(list_resources())
                resources = len(items or [])
            except Exception:
                resources = None
    return {"tools": tool_count, "resources": resources if resources is not None else 0}


def _skill_count(container: Container) -> int:
    skill_service = getattr(container, "skill_service", None)
    list_skills = getattr(skill_service, "list_skills", None)
    if callable(list_skills):
        try:
            return len(list_skills())
        except Exception:
            pass
    card_service = getattr(container, "agent_card_service", None)
    card = getattr(card_service, "card", None)
    if callable(card):
        try:
            return len(card().skills)
        except Exception:
            pass
    return 0


def _model_summary(container: Container) -> dict[str, Any]:
    try:
        from nexus.infrastructure.adapters.llm.nvidia_nim_provider import SUPPORTED_NIM_MODELS
    except Exception:  # pragma: no cover - defensive
        SUPPORTED_NIM_MODELS = []

    provider = getattr(container, "nim_provider", None)
    active_model = getattr(provider, "model", None) if provider is not None else None
    has_key = bool(getattr(provider, "has_api_key", False)) if provider is not None else False
    effort = None
    execution_config = getattr(container, "ai_execution_config", None)
    if isinstance(execution_config, dict):
        effort = execution_config.get("default_effort")
    return {
        "count": 1 + len(SUPPORTED_NIM_MODELS),
        "active_model": active_model or "auto",
        "provider_status": "live" if has_key else "simulation",
        "has_api_key": has_key,
        "default_effort": effort or "auto",
    }


def _cost_summary(container: Container, tenant_id: str) -> dict[str, Any]:
    tracker = getattr(container, "cost_tracker", None)
    if tracker is None:
        return {
            "tenant_id": tenant_id,
            "requests": 0,
            "prompt_tokens": 0,
            "completion_tokens": 0,
            "total_tokens": 0,
            "priced_requests": 0,
            "unpriced_requests": 0,
            "cost_usd": 0.0,
        }
    try:
        summary = tracker.summary(tenant_id)
        as_dict = getattr(summary, "as_dict", None)
        if callable(as_dict):
            return as_dict()
        if isinstance(summary, dict):
            return summary
    except Exception:
        pass
    return {
        "tenant_id": tenant_id,
        "requests": 0,
        "prompt_tokens": 0,
        "completion_tokens": 0,
        "total_tokens": 0,
        "priced_requests": 0,
        "unpriced_requests": 0,
        "cost_usd": 0.0,
    }


async def _project_count(container: Container, tenant_id: str) -> int:
    repo = getattr(container, "project_repository", None)
    list_projects = getattr(repo, "list", None)
    if callable(list_projects):
        try:
            projects = await _resolve(list_projects(tenant_id))
            return len(projects or [])
        except Exception:
            pass
    return 0


def _conversation_count(container: Container, identity: Identity) -> int:
    store = getattr(container, "history_store", None)
    list_sessions = getattr(store, "list_sessions", None)
    if callable(list_sessions):
        try:
            sessions = list_sessions(identity.user_id, identity.tenant_id, limit=500)
            return len(sessions or [])
        except Exception:
            pass
    return 0


@router.get("/overview")
async def get_dashboard_overview(
    identity: Identity = Depends(require_identity),
    container: Container = Depends(get_container),
) -> dict[str, Any]:
    """Aggregate live platform data for the Workspace dashboard cards."""
    tools = await _optional_count(getattr(container, "tool_registry", None), "list_all")
    tools_loaded = tools or 0
    mcp_counts = await _mcp_counts(container)
    memory_counts = {
        "memories": await _optional_count(
            getattr(container, "memory_repo", None), "count", "count_memories", "list_all"
        ),
        "concepts": await _optional_count(
            getattr(container, "concept_repo", None), "count", "count_concepts", "list_all"
        ),
    }
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "identity": {
            "user_id": identity.user_id,
            "tenant_id": identity.tenant_id,
            "role": identity.role.value,
            "display_name": identity.display_name or "",
        },
        "health": {"status": "healthy", "tools_loaded": tools_loaded},
        "tools": {"count": tools_loaded},
        "mcp": mcp_counts,
        "skills": {"count": _skill_count(container)},
        "models": _model_summary(container),
        "projects": {"count": await _project_count(container, identity.tenant_id)},
        "conversations": {"count": _conversation_count(container, identity)},
        "memory": memory_counts,
        "costs": _cost_summary(container, identity.tenant_id),
        "limits": {
            "default_section_bytes": DEFAULT_MAX_SECTION_BYTES,
            "conversations_section_bytes": CONVERSATIONS_MAX_SECTION_BYTES,
            "total_bytes": MAX_TOTAL_BYTES,
        },
    }


# ── Live workspace view collections ──────────────────────────────────── #


def _workspace_state_root(container: Container) -> Path:
    """Directory holding the shared workspace state files (repo root)."""
    mcp_server = getattr(container, "mcp_server", None)
    root = getattr(mcp_server, "workspace_root", None)
    if root:
        return Path(root)
    return Path(__file__).resolve().parents[5]


async def _optional_call(owner: Any, method_name: str, *args: Any, **kwargs: Any) -> Any:
    fn = getattr(owner, method_name, None)
    if not callable(fn):
        return None
    try:
        return await _resolve(fn(*args, **kwargs))
    except Exception:
        return None


@router.get("/workspace")
async def get_dashboard_workspace(
    identity: Identity = Depends(require_identity),
    container: Container = Depends(get_container),
) -> dict[str, Any]:
    """Return live view collections for the Workspace dashboard panels.

    Shapes match the dashboard record contracts (tasks, findings, traffic,
    tool executions, LLM recordings, logs, approvals, notifications). Each
    collection is derived from real runtime artifacts and may be empty when
    the workspace has no data yet; the frontend keeps its local fallback then.
    """
    store = WorkspaceViewStore(
        _workspace_state_root(container),
        history_store=getattr(container, "history_store", None),
        feedback_store=getattr(container, "ai_feedback_store", None),
        activity_feed=getattr(container, "activity_feed", None),
    )
    policy = getattr(container, "autonomy_policy", None)
    entries = await _optional_call(policy, "pending_approvals", identity.tenant_id) or []
    audit_events = await _optional_call(policy, "audit_log", identity.tenant_id) or []
    goal_repo = getattr(container, "goal_repository", None)
    goals = await _optional_call(goal_repo, "list_all", identity.tenant_id) or []

    tasks = store.tasks()
    findings = store.findings(tenant_id=identity.tenant_id, user_id=identity.user_id)
    approvals = store.approvals(
        entries=entries if isinstance(entries, list) else [],
        audit_events=audit_events if isinstance(audit_events, list) else [],
        goals=goals if isinstance(goals, list) else [],
    )
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "identity": {
            "user_id": identity.user_id,
            "tenant_id": identity.tenant_id,
            "role": identity.role.value,
            "display_name": identity.display_name or "",
        },
        "tasks": tasks,
        "findings": findings,
        "traffic": store.traffic(tenant_id=identity.tenant_id, user_id=identity.user_id),
        "tool_executions": store.tool_executions(tenant_id=identity.tenant_id, user_id=identity.user_id),
        "llm_recordings": store.llm_recordings(tenant_id=identity.tenant_id, user_id=identity.user_id),
        "logs": store.logs(tenant_id=identity.tenant_id, user_id=identity.user_id),
        "approvals": approvals,
        "notifications": store.notifications(
            findings=findings,
            approvals=approvals,
            tasks=tasks,
        ),
    }


# ── Dream & self-heal autonomy view ─────────────────────────────────────────


def _shape_tools(tools: Any, threshold: float) -> list[dict[str, Any]]:
    snapshot: list[dict[str, Any]] = []
    for tool in tools or []:
        try:
            status = getattr(tool, "status", None)
            status_value = getattr(status, "value", None) or (str(status) if status is not None else "ready")
            is_self_generated = bool(getattr(tool, "is_self_generated", False))
            use_count = int(getattr(tool, "use_count", 0) or 0)
            success_rate = float(getattr(tool, "success_rate", 1.0))
            is_active = str(status_value) != "deprecated"
            degraded = is_active and (
                (is_self_generated and use_count > 0 and success_rate < threshold)
                or str(status_value) == "failed"
            )
            snapshot.append(
                {
                    "id": str(getattr(tool, "id", "")),
                    "name": str(getattr(tool, "name", "")),
                    "description": str(getattr(tool, "description", "")),
                    "status": str(status_value),
                    "is_self_generated": is_self_generated,
                    "use_count": use_count,
                    "success_rate": success_rate,
                    "healthy": not degraded,
                }
            )
        except Exception:
            continue
    return snapshot


async def _autonomy_tool_snapshot(container: Container, threshold: float) -> list[dict[str, Any]]:
    registry = getattr(container, "tool_registry", None)
    list_all = getattr(registry, "list_all", None)
    if not callable(list_all):
        return []
    try:
        tools = await _resolve(list_all())
    except Exception:
        return []
    return _shape_tools(tools, threshold)


@router.get("/autonomy")
async def get_dashboard_autonomy(
    identity: Identity = Depends(require_identity),
    container: Container = Depends(get_container),
) -> dict[str, Any]:
    """Dream schedule/history and tool self-heal health for the workspace view."""
    store = get_autonomy_store(container)
    dreams = [entry.model_dump(mode="json") for entry in dream_history(container, limit=20)]
    heals = self_heal_history(container, limit=20)
    counts = store.counts()
    threshold = float(getattr(SelfHealUseCase, "FAILURE_THRESHOLD", 0.4))
    tools = await _autonomy_tool_snapshot(container, threshold)
    degraded = sum(1 for tool in tools if not tool["healthy"])
    last_dream = dreams[0] if dreams else None
    last_heal = heals[0] if heals else None
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "identity": {
            "user_id": identity.user_id,
            "tenant_id": identity.tenant_id,
            "role": identity.role.value,
            "display_name": identity.display_name or "",
        },
        "dream": {
            "schedule": {
                "enabled": True,
                "interval": "daily",
                "hour_utc": 3,
                "next_dream_at": DreamSessionUseCase.next_dream_time().isoformat(),
            },
            "last_run": last_dream,
            "history": dreams,
            "total_runs": int(counts.get("dreams", len(dreams))),
            "latest_recall_delta": (last_dream.get("recall_delta") if isinstance(last_dream, dict) else None),
        },
        "self_heal": {
            "action": SELF_HEAL_ACTION,
            "failure_threshold": threshold,
            "tenant_id": "default",
            "last_run": last_heal,
            "history": heals,
            "total_runs": int(counts.get("self_heal", len(heals))),
            "tools": tools,
            "tools_checked": len(tools),
            "degraded_tools": degraded,
        },
    }


# ── Live Tool Execution + Intelligence Diagnostics ───────────────────── #

_INTEL_CACHE: dict[str, Any] = {"ts": 0.0, "spectral": None, "hexagonal": None}
_INTEL_CACHE_TTL_S = 60.0


class SmtVerifyRequest(BaseModel):
    code: str | None = Field(default=None, max_length=60_000)
    path: str | None = Field(default=None, max_length=400)


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[5]


def _scan_hexagonal(root: Path) -> dict[str, Any]:
    """AST-level check of domain purity, application independence, and route coupling."""
    import ast

    domain_forb = (
        "nexus.infrastructure",
        "nexus.application",
        "fastapi",
        "pydantic",
        "redis",
        "neo4j",
        "qdrant",
        "httpx",
        "aiohttp",
        "openai",
        "celery",
        "z3",
        "numpy",
    )
    app_forb = (
        "nexus.infrastructure",
        "fastapi",
        "starlette",
        "redis",
        "neo4j",
        "qdrant",
        "celery",
        "uvicorn",
    )

    def _scan_dir(rel: str, forbidden: tuple[str, ...]) -> list[dict[str, Any]]:
        base = root / rel
        if not base.exists():
            return []
        found: list[dict[str, Any]] = []
        for py_file in sorted(base.rglob("*.py")):
            try:
                tree = ast.parse(py_file.read_text(encoding="utf-8-sig"))
            except (OSError, SyntaxError, UnicodeDecodeError):
                continue
            for node in ast.walk(tree):
                mods: list[str] = []
                if isinstance(node, ast.Import):
                    mods = [alias.name for alias in node.names]
                elif isinstance(node, ast.ImportFrom) and node.module:
                    mods = [node.module]
                for mod in mods:
                    if any(mod == f or mod.startswith(f + ".") for f in forbidden):
                        found.append(
                            {
                                "file": py_file.relative_to(root).as_posix(),
                                "line": getattr(node, "lineno", 0),
                                "import": mod,
                            }
                        )
        return found

    domain_violations = _scan_dir("src/nexus/domain", domain_forb)
    app_violations = _scan_dir("src/nexus/application", app_forb)
    route_adapter_imports = _scan_dir(
        "src/nexus/infrastructure/api/routes", ("nexus.infrastructure.adapters",)
    )
    return {
        "domain_pure": len(domain_violations) == 0,
        "application_independent": len(app_violations) == 0,
        "domain_violations": domain_violations[:25],
        "application_violations": app_violations[:25],
        "route_adapter_import_count": len(route_adapter_imports),
        "route_adapter_imports": route_adapter_imports[:25],
    }


def _scan_spectral(root: Path) -> dict[str, Any]:
    from nexus.application.analysis.spectral import Constraint, RepoScanner

    target = root / "src" / "nexus"
    scanner = RepoScanner(target, max_files=80, max_entities=120)
    graph = scanner.scan()
    constraints = [
        Constraint(id="domain", paths=("domain",)),
        Constraint(id="application", paths=("application",)),
        Constraint(id="infrastructure", paths=("infrastructure",)),
    ]
    coupling = graph.coupling(constraints)
    report = coupling.report(chi_max=4, tau=0.15)
    return {
        "summary": coupling.summary(chi_max=4, tau=0.15),
        "entanglement": report.as_dict(),
        "density": round(coupling.density(), 6),
        "files_scanned": len(graph.modules),
        "entities": len(graph.entities),
        "dependencies": int(sum(len(c) for c in graph.edges.values())),
        "truncated": bool(graph.truncated),
        "top_entities": [{"entity": name, "weight": round(w, 2)} for name, w in coupling.top_rows(k=8)],
    }


@router.get("/tool-executions")
async def get_dashboard_tool_executions(
    limit: int = 100,
    container: Container = Depends(get_container),
) -> dict[str, Any]:
    """Recent tool execution telemetry and error-kind breakdown from the live executor."""
    executor = getattr(container, "tool_executor", None)
    recent_fn = getattr(executor, "recent_executions", None)
    stats_fn = getattr(executor, "execution_stats", None)
    executions = recent_fn(limit=max(1, min(limit, 200))) if callable(recent_fn) else []
    stats = (
        stats_fn()
        if callable(stats_fn)
        else {
            "total": 0,
            "succeeded": 0,
            "failed": 0,
            "success_rate": 1.0,
            "avg_duration_ms": 0.0,
            "by_error_kind": {},
            "top_failing_tools": [],
        }
    )
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "live": callable(recent_fn),
        "executions": executions,
        "stats": stats,
    }


@router.get("/intelligence")
async def get_dashboard_intelligence(
    refresh: bool = False,
    container: Container = Depends(get_container),
) -> dict[str, Any]:
    """Live Z3, spectral entropy, hexagonal architecture, and plan-gate status."""
    import asyncio
    import time

    from nexus.application.analysis import smt as smt_module
    from nexus.infrastructure.adapters.swarm.planning import PLAN_EDITABLE_ROOTS, PlanningBoard

    root = _repo_root()
    now = time.monotonic()
    if refresh or (now - _INTEL_CACHE["ts"]) > _INTEL_CACHE_TTL_S or _INTEL_CACHE["spectral"] is None:
        spectral, hexagonal = await asyncio.gather(
            asyncio.to_thread(_scan_spectral, root),
            asyncio.to_thread(_scan_hexagonal, root),
        )
        _INTEL_CACHE["ts"] = now
        _INTEL_CACHE["spectral"] = spectral
        _INTEL_CACHE["hexagonal"] = hexagonal

    z3_version: str | None = None
    if smt_module.SMT_AVAILABLE and smt_module.z3 is not None:
        try:
            z3_version = str(smt_module.z3.get_version_string())
        except Exception:
            z3_version = None

    board = PlanningBoard(root / "planning_state.json")
    active = board.list_plans(status="in_progress")
    drafts = board.list_plans(status="draft")
    done_count = len(board.list_plans(status="done"))

    executor = getattr(container, "tool_executor", None)
    stats_fn = getattr(executor, "execution_stats", None)

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "z3": {
            "available": bool(smt_module.SMT_AVAILABLE),
            "version": z3_version,
            "obligations": ["div_by_zero", "sqrt_domain", "log_domain", "index_bounds"],
        },
        "spectral": _INTEL_CACHE["spectral"],
        "hexagonal": _INTEL_CACHE["hexagonal"],
        "plans": {
            "active": [
                {"id": p.id, "title": p.title, "agent": p.agent, "progress": p.progress(), "files": p.files()}
                for p in active
            ],
            "draft": [
                {"id": p.id, "title": p.title, "agent": p.agent, "progress": p.progress(), "files": p.files()}
                for p in drafts
            ],
            "done_count": done_count,
            "editable_roots": list(PLAN_EDITABLE_ROOTS),
        },
        "tool_stats": stats_fn() if callable(stats_fn) else None,
    }


@router.post("/intelligence/smt-verify")
async def smt_verify_source(req: SmtVerifyRequest) -> dict[str, Any]:
    """Run Z3 arithmetic/domain/bounds verification on a snippet or workspace Python file."""
    import asyncio

    from nexus.application.analysis.smt import prove_source

    if req.code is not None and req.code.strip():
        report = await asyncio.to_thread(prove_source, req.path or "<snippet>", req.code)
        return report.as_dict()
    if req.path:
        root = _repo_root().resolve()
        candidate = (root / req.path.lstrip("/\\")).resolve()
        try:
            rel = candidate.relative_to(root).as_posix()
        except ValueError as exc:
            raise HTTPException(status_code=400, detail="path escapes repository root") from exc
        if any(part.startswith(".env") or part in ("secrets", ".git") for part in candidate.parts):
            raise HTTPException(status_code=403, detail="path is not inspectable")
        if not candidate.is_file() or candidate.suffix != ".py":
            raise HTTPException(status_code=404, detail=f"Python file not found: {rel}")
        source = candidate.read_text(encoding="utf-8-sig", errors="replace")
        report = await asyncio.to_thread(prove_source, rel, source)
        return report.as_dict()
    raise HTTPException(status_code=400, detail="provide either 'code' or 'path'")


@router.get("/intelligence/plan-check")
async def check_plan_coverage(path: str) -> dict[str, Any]:
    """Check whether a path is allowed by the plan-first gate before editing."""
    from nexus.infrastructure.adapters.swarm.planning import PlanningBoard

    board = PlanningBoard(_repo_root() / "planning_state.json")
    return board.gate_diagnostic(path)
