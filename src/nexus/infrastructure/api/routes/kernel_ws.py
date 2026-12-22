"""NEXUS v3.0 Unified Kernel Surface: REST controls + multiplexed ``/ws/kernel`` RPC hub."""

from __future__ import annotations

import asyncio
import time
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, Field

from nexus.domain.cortex_v3 import (
    ArbiterRequest,
    ArtifactArena,
    DagNode,
    DagValidationError,
    ExecutionDag,
    TieredComputeArbiter,
)
from nexus.domain.evolution import CapabilityManifest, run_challenger_gate
from nexus.domain.opencode_plus import (
    PermissionRule,
    analyze_context_usage,
    analyze_patch,
    build_default_nexus_policy,
    discover_instructions,
    generate_unified_diff,
)
from nexus.domain.ports.embodiment import ActuatorCommand
from nexus.domain.subcortex_v3 import CausalCrdtLog, CrdtOp
from nexus.infrastructure.adapters.llm.llm_pool import get_global_nim_breaker_registry
from nexus.infrastructure.adapters.persistence.temporal_store import build_default_temporal_store
from nexus.infrastructure.adapters.spatial import (
    NativeSpatialArena,
    SafetyWatchdogEmbodiment,
)
from nexus.infrastructure.api.dependencies import get_container, require_identity
from nexus.infrastructure.di.container import Container

router = APIRouter(tags=["kernel-v3"])

_STARTED_AT = time.monotonic()
_ARENA = ArtifactArena()
_ARBITER = TieredComputeArbiter()
_TEMPORAL_GRAPH = build_default_temporal_store()
_CRDT_LOG = CausalCrdtLog(node_id="kernel-primary")
_SPATIAL_ARENA = NativeSpatialArena()
_EMBODIMENT = SafetyWatchdogEmbodiment()
_REPO_ROOT = Path(__file__).resolve().parents[5]


def get_kernel_arena() -> ArtifactArena:
    return _ARENA


class _KernelWsHub:
    """In-process pub/sub topic router for multiplexed ``/ws/kernel`` sockets."""

    def __init__(self) -> None:
        self._lock = asyncio.Lock()
        self._topics: dict[str, set[WebSocket]] = {}

    async def subscribe(self, ws: WebSocket, topic: str) -> None:
        async with self._lock:
            self._topics.setdefault(topic, set()).add(ws)

    async def unsubscribe(self, ws: WebSocket, topic: str) -> None:
        async with self._lock:
            subs = self._topics.get(topic)
            if subs:
                subs.discard(ws)
                if not subs:
                    self._topics.pop(topic, None)

    async def disconnect(self, ws: WebSocket) -> None:
        async with self._lock:
            empty: list[str] = []
            for topic, subs in self._topics.items():
                subs.discard(ws)
                if not subs:
                    empty.append(topic)
            for topic in empty:
                self._topics.pop(topic, None)

    async def publish(self, topic: str, payload: dict[str, Any]) -> int:
        async with self._lock:
            targets = list(self._topics.get(topic, ()))
        delivered = 0
        dead: list[WebSocket] = []
        frame = {"type": "event", "topic": topic, "payload": payload, "ts": time.time()}
        for ws in targets:
            try:
                await ws.send_json(frame)
                delivered += 1
            except Exception:
                dead.append(ws)
        for ws in dead:
            await self.disconnect(ws)
        return delivered

    def stats(self) -> dict[str, Any]:
        return {
            "topic_count": len(self._topics),
            "subscriber_count": sum(len(v) for v in self._topics.values()),
            "topics": sorted(self._topics.keys()),
        }


_HUB = _KernelWsHub()


def get_kernel_ws_hub() -> _KernelWsHub:
    return _HUB


# ── Pydantic request schemas ────────────────────────────────────────────


class DagNodeIn(BaseModel):
    id: str = Field(..., min_length=1, max_length=120)
    tool: str = Field(..., min_length=1, max_length=120)
    params: dict[str, Any] = Field(default_factory=dict)
    depends_on: list[str] = Field(default_factory=list)
    read_only: bool = True
    timeout_s: float = Field(default=30.0, gt=0.05, le=300.0)


class DagPlanRequest(BaseModel):
    nodes: list[DagNodeIn] = Field(default_factory=list)


class ArbiterRouteRequest(BaseModel):
    task_kind: str = Field(default="chat", min_length=1, max_length=64)
    estimated_tokens: int = Field(default=512, ge=0, le=2_000_000)
    complexity: float = Field(default=0.4, ge=0.0, le=1.0)
    requires_vision: bool = False
    requires_code: bool = False
    available_vram_mb: int = Field(default=4096, ge=0, le=1_048_576)
    local_edge_ready: bool = False


class EvolutionValidateRequest(BaseModel):
    tool_name: str = Field(..., min_length=1, max_length=120)
    source: str = Field(..., min_length=1, max_length=200_000)
    allowed_fs_globs: list[str] = Field(default_factory=list)
    allowed_egress_domains: list[str] = Field(default_factory=list)
    max_wall_ms: int = Field(default=5000, ge=1, le=60_000)
    max_memory_bytes: int = Field(default=128 * 1024 * 1024, ge=1, le=1024 * 1024 * 1024)
    allow_subprocess: bool = False
    version: str = Field(default="1.0.0", max_length=32)


class TemporalFactIn(BaseModel):
    subject: str = Field(..., min_length=1, max_length=200)
    predicate: str = Field(..., min_length=1, max_length=200)
    value: Any
    epistemic_weight: float = Field(default=0.85, ge=0.0, le=1.0)
    source: str = Field(default="cortex", max_length=120)
    supersede_active: bool = True


class CrdtAppendIn(BaseModel):
    collection: str = Field(..., min_length=1, max_length=120)
    key: str = Field(..., min_length=1, max_length=200)
    value: Any = None
    deleted: bool = False


class CrdtMergeIn(BaseModel):
    ops: list[dict[str, Any]] = Field(default_factory=list)


class SpatialStepIn(BaseModel):
    linear_vel: float = 0.0
    angular_vel: float = 0.0
    dt_s: float = Field(default=0.1, gt=0.01, le=1.0)


class EmbodimentCmdIn(BaseModel):
    linear_vel: float = 0.0
    angular_vel: float = 0.0
    source: str = Field(default="cortex", max_length=80)


class PermissionEvalIn(BaseModel):
    action: str = Field(..., min_length=1, max_length=80)
    resource: str = Field(default="*", max_length=500)
    extra_rules: list[dict[str, Any]] = Field(default_factory=list)


class ContextClassifyIn(BaseModel):
    messages: list[dict[str, Any]] = Field(default_factory=list)
    context_window: int = Field(default=131_072, ge=1024, le=2_000_000)
    system_prompt: str = Field(default="", max_length=200_000)


class InstructionDiscoverIn(BaseModel):
    start_dir: str = Field(default=".", max_length=400)
    max_total_chars: int = Field(default=40_000, ge=500, le=200_000)


class PatchAnalyzeIn(BaseModel):
    patch_text: str = Field(default="", max_length=500_000)
    file_path: str = Field(default="", max_length=300)
    before: str | None = None
    after: str | None = None
    truncated: bool = False


# ── Authenticated REST control plane ────────────────────────────────────


@router.get("/api/kernel/status", dependencies=[Depends(require_identity)])
async def kernel_status(container: Container = Depends(get_container)) -> dict[str, Any]:
    breakers = get_global_nim_breaker_registry().snapshot()
    tools = await container.tool_registry.list_all()
    return {
        "kernel_version": "3.0.0-alpha",
        "uptime_s": round(max(0.0, time.monotonic() - _STARTED_AT), 1),
        "tools_loaded": len(tools),
        "arena": _ARENA.stats(),
        "ws_hub": _HUB.stats(),
        "breakers": {
            "total_models": breakers["total_models"],
            "open_count": breakers["open_count"],
            "degraded_count": breakers["degraded_count"],
            "healthy_count": breakers["healthy_count"],
        },
        "surfaces": {
            "unified_api": "src/nexus/infrastructure/api/main.py",
            "unified_ws": "/ws/kernel",
            "legacy_surfaces_present": [],
        },
    }


@router.post("/api/kernel/dag/plan", dependencies=[Depends(require_identity)])
async def plan_dag(req: DagPlanRequest) -> dict[str, Any]:
    nodes = tuple(
        DagNode(
            id=n.id,
            tool=n.tool,
            params=n.params,
            depends_on=tuple(n.depends_on),
            read_only=n.read_only,
            timeout_s=n.timeout_s,
        )
        for n in req.nodes
    )
    try:
        return ExecutionDag(nodes=nodes).as_plan_dict()
    except DagValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/api/kernel/arena/{ref_id:path}", dependencies=[Depends(require_identity)])
async def page_arena_artifact(
    ref_id: str,
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=80, ge=1, le=500),
) -> dict[str, Any]:
    sliced = _ARENA.page(ref_id, offset=offset, limit=limit)
    if sliced is None:
        raise HTTPException(status_code=404, detail=f"Unknown or expired arena ref: {ref_id}")
    return sliced


@router.post("/api/kernel/arbiter/route", dependencies=[Depends(require_identity)])
async def route_compute(req: ArbiterRouteRequest) -> dict[str, Any]:
    snap = get_global_nim_breaker_registry().snapshot()
    open_models = frozenset(str(m["model_id"]) for m in snap.get("models", []) if m.get("is_open"))
    decision = _ARBITER.route(
        ArbiterRequest(
            task_kind=req.task_kind,
            estimated_tokens=req.estimated_tokens,
            complexity=req.complexity,
            requires_vision=req.requires_vision,
            requires_code=req.requires_code,
            available_vram_mb=req.available_vram_mb,
            local_edge_ready=req.local_edge_ready,
            open_models=open_models,
        )
    )
    return decision.as_dict()


@router.post("/api/kernel/evolution/validate", dependencies=[Depends(require_identity)])
async def validate_capability(req: EvolutionValidateRequest) -> dict[str, Any]:
    manifest = CapabilityManifest(
        tool_name=req.tool_name,
        allowed_fs_globs=tuple(req.allowed_fs_globs),
        allowed_egress_domains=tuple(req.allowed_egress_domains),
        max_wall_ms=req.max_wall_ms,
        max_memory_bytes=req.max_memory_bytes,
        allow_subprocess=req.allow_subprocess,
        version=req.version,
    )
    verdict = run_challenger_gate(req.source, manifest)
    return {"manifest": manifest.as_dict(), "verdict": verdict.as_dict()}


@router.post("/api/kernel/subcortex/facts", dependencies=[Depends(require_identity)])
async def assert_temporal_fact(req: TemporalFactIn) -> dict[str, Any]:
    fact = _TEMPORAL_GRAPH.assert_fact(
        req.subject,
        req.predicate,
        req.value,
        epistemic_weight=req.epistemic_weight,
        source=req.source,
        supersede_active=req.supersede_active,
    )
    return {
        "fact": fact.as_dict(),
        "edges": [e.as_dict() for e in _TEMPORAL_GRAPH.edges_for(fact.fact_id)],
    }


@router.get("/api/kernel/subcortex/facts", dependencies=[Depends(require_identity)])
async def list_temporal_facts(subject: str | None = None) -> dict[str, Any]:
    active = _TEMPORAL_GRAPH.active_facts(subject)
    return {"facts": [f.as_dict() for f in active], "snapshot": _TEMPORAL_GRAPH.snapshot()}


@router.post("/api/kernel/crdt/append", dependencies=[Depends(require_identity)])
async def crdt_append(req: CrdtAppendIn) -> dict[str, Any]:
    op = _CRDT_LOG.append(req.collection, req.key, req.value, deleted=req.deleted)
    return {"op": op.as_dict(), "stats": _CRDT_LOG.stats()}


@router.post("/api/kernel/crdt/merge", dependencies=[Depends(require_identity)])
async def crdt_merge(req: CrdtMergeIn) -> dict[str, Any]:
    try:
        ops = [CrdtOp.from_dict(raw) for raw in req.ops]
    except Exception as exc:
        raise HTTPException(status_code=422, detail=f"Invalid CRDT op payload: {exc}") from exc
    applied = _CRDT_LOG.merge(ops)
    return {"applied": applied, "stats": _CRDT_LOG.stats()}


@router.get("/api/kernel/crdt/state/{collection}", dependencies=[Depends(require_identity)])
async def crdt_state(collection: str) -> dict[str, Any]:
    return {"collection": collection, "state": _CRDT_LOG.materialize(collection), "stats": _CRDT_LOG.stats()}


@router.get("/api/kernel/spatial/state", dependencies=[Depends(require_identity)])
async def spatial_state() -> dict[str, Any]:
    return _SPATIAL_ARENA.snapshot().as_dict()


@router.post("/api/kernel/spatial/step", dependencies=[Depends(require_identity)])
async def spatial_step(req: SpatialStepIn) -> dict[str, Any]:
    guard = _EMBODIMENT.apply_command(ActuatorCommand(req.linear_vel, req.angular_vel, source="spatial_api"))
    snap = _SPATIAL_ARENA.step(
        linear_vel=guard.clamped_linear_vel,
        angular_vel=guard.clamped_angular_vel,
        dt_s=req.dt_s,
    )
    frame = snap.as_dict()
    await _HUB.publish("spatial", frame)
    return {"watchdog": guard.as_dict(), "snapshot": frame}


@router.post("/api/kernel/embodiment/command", dependencies=[Depends(require_identity)])
async def embodiment_command(req: EmbodimentCmdIn) -> dict[str, Any]:
    res = _EMBODIMENT.apply_command(ActuatorCommand(req.linear_vel, req.angular_vel, source=req.source))
    return res.as_dict()


@router.get("/api/kernel/embodiment/status", dependencies=[Depends(require_identity)])
async def embodiment_status() -> dict[str, Any]:
    return {"status": _EMBODIMENT.status(), "deadman": _EMBODIMENT.check_deadman().as_dict()}


@router.post("/api/kernel/opencode/permission/evaluate", dependencies=[Depends(require_identity)])
async def opencode_permission_evaluate(req: PermissionEvalIn) -> dict[str, Any]:
    engine = build_default_nexus_policy()
    if req.extra_rules:
        parsed_rules: list[PermissionRule] = []
        for raw in req.extra_rules:
            eff = str(raw.get("effect") or "ask")
            if eff not in {"allow", "ask", "deny"}:
                raise HTTPException(status_code=422, detail=f"Invalid effect: {eff}")
            parsed_rules.append(
                PermissionRule(
                    action=str(raw.get("action") or "*"),
                    resource=str(raw.get("resource") or "*"),
                    effect=eff,  # type: ignore[arg-type]
                    expires_at=float(raw["expires_at"]) if raw.get("expires_at") is not None else None,
                    max_uses=int(raw["max_uses"]) if raw.get("max_uses") is not None else None,
                    note=str(raw.get("note") or ""),
                )
            )
        engine.add_override_layer("session", parsed_rules)
    return engine.evaluate(req.action, req.resource).as_dict()


@router.post("/api/kernel/opencode/context/classify", dependencies=[Depends(require_identity)])
async def opencode_context_classify(req: ContextClassifyIn) -> dict[str, Any]:
    return analyze_context_usage(
        req.messages,
        context_window=req.context_window,
        system_prompt=req.system_prompt,
    ).as_dict()


@router.post("/api/kernel/opencode/instructions/discover", dependencies=[Depends(require_identity)])
async def opencode_instructions_discover(req: InstructionDiscoverIn) -> dict[str, Any]:
    target = (_REPO_ROOT / req.start_dir).resolve()
    if target != _REPO_ROOT and _REPO_ROOT not in target.parents:
        raise HTTPException(status_code=400, detail="start_dir must stay within the repository root")
    items = discover_instructions(target, _REPO_ROOT, max_total_chars=req.max_total_chars)
    return {"count": len(items), "instructions": [i.as_dict() for i in items]}


@router.post("/api/kernel/opencode/patch/analyze", dependencies=[Depends(require_identity)])
async def opencode_patch_analyze(req: PatchAnalyzeIn) -> dict[str, Any]:
    diff_text = req.patch_text
    if not diff_text.strip() and req.before is not None and req.after is not None:
        diff_text = generate_unified_diff(req.file_path or "file.txt", req.before, req.after)
    analysis = analyze_patch(diff_text, truncated=req.truncated).as_dict()
    analysis["diff"] = diff_text
    return analysis


# ── Multiplexed bidirectional RPC WebSocket ─────────────────────────────


@router.websocket("/ws/kernel")
async def websocket_kernel(websocket: WebSocket) -> None:
    """Single persistent multiplexed socket for telemetry, pub/sub topics, and kernel RPC."""
    await websocket.accept()
    await websocket.send_json(
        {
            "type": "welcome",
            "kernel_version": "3.0.0-alpha",
            "channels": ["telemetry", "swarm", "voice", "diffs", "spatial"],
            "ts": time.time(),
        }
    )
    try:
        while True:
            msg = await websocket.receive_json()
            if not isinstance(msg, dict):
                await websocket.send_json({"type": "error", "detail": "Frame must be a JSON object"})
                continue
            action = str(msg.get("type") or "").strip().lower()
            req_id = msg.get("id")

            if action == "ping":
                await websocket.send_json({"type": "pong", "id": req_id, "ts": time.time()})
            elif action == "subscribe":
                topic = str(msg.get("topic") or "").strip()
                if topic:
                    await _HUB.subscribe(websocket, topic)
                await websocket.send_json({"type": "subscribed", "id": req_id, "topic": topic})
            elif action == "unsubscribe":
                topic = str(msg.get("topic") or "").strip()
                if topic:
                    await _HUB.unsubscribe(websocket, topic)
                await websocket.send_json({"type": "unsubscribed", "id": req_id, "topic": topic})
            elif action == "publish":
                topic = str(msg.get("topic") or "").strip()
                payload = msg.get("payload") if isinstance(msg.get("payload"), dict) else {}
                delivered = await _HUB.publish(topic, payload) if topic else 0
                await websocket.send_json(
                    {"type": "published", "id": req_id, "topic": topic, "delivered": delivered}
                )
            elif action == "rpc":
                method = str(msg.get("method") or "").strip()
                params = msg.get("params") if isinstance(msg.get("params"), dict) else {}
                if method == "kernel.status":
                    await websocket.send_json(
                        {
                            "type": "rpc_result",
                            "id": req_id,
                            "result": {
                                "uptime_s": round(max(0.0, time.monotonic() - _STARTED_AT), 1),
                                "arena": _ARENA.stats(),
                                "ws_hub": _HUB.stats(),
                            },
                        }
                    )
                elif method == "arbiter.route":
                    dec = _ARBITER.route(
                        ArbiterRequest(
                            task_kind=str(params.get("task_kind") or "chat"),
                            estimated_tokens=int(params.get("estimated_tokens") or 512),
                            complexity=float(params.get("complexity") or 0.4),
                            available_vram_mb=int(params.get("available_vram_mb") or 4096),
                            local_edge_ready=bool(params.get("local_edge_ready") or False),
                        )
                    )
                    await websocket.send_json({"type": "rpc_result", "id": req_id, "result": dec.as_dict()})
                elif method == "spatial.step":
                    guard = _EMBODIMENT.apply_command(
                        ActuatorCommand(
                            float(params.get("linear_vel") or 0.0),
                            float(params.get("angular_vel") or 0.0),
                            source="ws_rpc",
                        )
                    )
                    snap = _SPATIAL_ARENA.step(
                        linear_vel=guard.clamped_linear_vel,
                        angular_vel=guard.clamped_angular_vel,
                        dt_s=float(params.get("dt_s") or 0.1),
                    )
                    frame = snap.as_dict()
                    await _HUB.publish("spatial", frame)
                    await websocket.send_json(
                        {
                            "type": "rpc_result",
                            "id": req_id,
                            "result": {"watchdog": guard.as_dict(), "snapshot": frame},
                        }
                    )
                else:
                    await websocket.send_json(
                        {"type": "rpc_error", "id": req_id, "detail": f"Unknown RPC method: {method}"}
                    )
            else:
                await websocket.send_json(
                    {"type": "error", "id": req_id, "detail": f"Unknown action: {action}"}
                )
    except WebSocketDisconnect:
        pass
    except Exception:
        pass
    finally:
        await _HUB.disconnect(websocket)
