"""Hologram props endpoints.

Lists the .glb props available for the holo.html 3D viewer. Blender-based
generation (services/blender_gen.py) is deliberately NOT included: Blender is
not installed on this machine, so a bpy-execution service could never be
tested here. Add it only when a local Blender (>= 4.0, background mode)
exists.
"""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter
from fastapi.responses import JSONResponse

router = APIRouter()

BACKEND_DIR = Path(__file__).resolve().parent.parent
ROOT_DIR = BACKEND_DIR.parent
PROPS_DIR = ROOT_DIR / "frontend" / "props"


@router.get("/api/holo/props")
async def api_holo_props():
    """List every .glb prop served under /props/ for the hologram viewer."""
    props = []
    if PROPS_DIR.is_dir():
        for child in sorted(PROPS_DIR.iterdir()):
            if child.suffix.lower() == ".glb" and child.is_file():
                props.append(
                    {
                        "name": child.stem,
                        "url": f"/props/{child.name}",
                        "bytes": child.stat().st_size,
                    }
                )
    return JSONResponse({"count": len(props), "props": props})


# ── Virtual robot training (NVIDIA-inspired embodied simulation) ────────────
# Scenario definitions come from the NIM provider; the deterministic physics
# comes from the application-layer world simulator. No GPU, no Isaac Sim and no
# external network call: this is an offline virtual training episode.

from pydantic import BaseModel  # noqa: E402


class RobotTrainingRequest(BaseModel):
    scenario_id: str = "goal_seeking"
    steps: int = 200


def _nexus_imports():
    """Import the src/ package whether the router was loaded by main.py or alone."""
    import sys

    root = ROOT_DIR
    if str(root / "src") not in sys.path:
        sys.path.insert(0, str(root / "src"))
    from nexus.application.autonomy.phase_gate import PhaseGate
    from nexus.application.subcortex.dreaming.multi_physics import SimulationSpec, WorldSimulation
    from nexus.infrastructure.adapters.llm.nvidia_nim_provider import (
        build_robot_training_prompt,
        robot_training_plan,
        robot_training_scenarios,
    )

    return (
        PhaseGate,
        SimulationSpec,
        WorldSimulation,
        build_robot_training_prompt,
        robot_training_plan,
        robot_training_scenarios,
    )


@router.get("/api/holo/robotics/scenarios")
async def api_robot_training_scenarios():
    """List the virtual robotics curriculum (read-only, available pre-board)."""
    try:
        _pg, _spec, _world, _prompt, _plan, scenarios = _nexus_imports()
        items = scenarios()
        return JSONResponse({"count": len(items), "scenarios": items, "source": "nvidia_nim_provider"})
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=500)


@router.post("/api/holo/robotics/simulate")
async def api_robot_training_simulate(req: RobotTrainingRequest):
    """Run one gated virtual episode. Pre-board requests are refused, not faked."""
    try:
        PhaseGate, SimulationSpec, WorldSimulation, build_prompt, plan, _ = _nexus_imports()
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=500)

    gate = PhaseGate()
    decision = gate.allow("robotics_training")
    if not decision.allowed:
        return JSONResponse(
            {
                "allowed": False,
                "phase": decision.phase.value,
                "reason": decision.reason,
                "hint": "Client-side preview is available; full rollouts unlock after the board-exam phase.",
            }
        )

    try:
        scenario = plan(req.scenario_id)
    except KeyError as exc:
        return JSONResponse({"error": str(exc)}, status_code=404)
    steps = max(10, min(int(req.steps), 2000))
    spec = SimulationSpec("robotics", scenario["id"], dict(scenario["params"]), steps=steps)
    report = WorldSimulation().run(spec)
    telemetry = {"final_distance": round(report.max_error, 4), "steps": steps, "verified": report.verified}
    return JSONResponse(
        {
            "allowed": True,
            "phase": "post_board",
            "scenario": scenario,
            "report": report.to_dict(),
            "nim_prompt": build_prompt(req.scenario_id, telemetry),
            "note": "Virtual episode only - no physical robot was controlled.",
        }
    )


# ── Knowledge Nexus: one human-facing surface over everything committed ────
# These endpoints are read-only, offline and deterministic. They make the
# corpus, curriculum, exact identities, invented paradigms, phase gate,
# simulators, defensive audit and specialist agents usable "like a human",
# but with exhaustive recall, citations and explicit uncertainty.

from functools import lru_cache  # noqa: E402
from typing import Any  # noqa: E402

from fastapi import Depends, Request  # noqa: E402


def _ensure_src() -> None:
    """Make the src/ package importable when this router is loaded standalone."""
    import sys

    src = str(ROOT_DIR / "src")
    if src not in sys.path:
        sys.path.insert(0, src)


@lru_cache(maxsize=1)
def _knowledge_nexus() -> Any:
    _ensure_src()
    from nexus.application.knowledge import KnowledgeNexus

    return KnowledgeNexus()


@lru_cache(maxsize=1)
def _knowledge_council() -> Any:
    _ensure_src()
    from nexus.application.knowledge import KnowledgeCouncil

    return KnowledgeCouncil(_knowledge_nexus())


async def _knowledge_identity(request: Request) -> Any:
    """Lazy identity dependency: keeps src/ importable for standalone loads."""
    _ensure_src()
    from nexus.infrastructure.api.dependencies import require_identity

    return await require_identity(request)


def _knowledge_container(request: Request) -> Any:
    _ensure_src()
    from nexus.infrastructure.api.dependencies import get_container

    return get_container(request)


class NexusAskRequest(BaseModel):
    question: str
    depth: int = 5
    tenant_id: str = "default"


class NexusCouncilRequest(BaseModel):
    question: str
    tenant_id: str = "default"


class NexusBootstrapRequest(BaseModel):
    tenant_id: str = "default"


@router.get("/api/nexus/status")
async def api_nexus_status():
    """Counts and validation problems for the knowledge base and its agents."""
    return JSONResponse(_knowledge_nexus().status())


@router.get("/api/nexus/capabilities")
async def api_nexus_capabilities():
    """Intents, tools, agents and the checks that make answers verifiable."""
    return JSONResponse(_knowledge_nexus().capabilities())


@router.get("/api/nexus/tools")
async def api_nexus_tools(container: Any = Depends(_knowledge_container)):
    """The ten new tools, plus whether they reached the live DI registry."""
    _ensure_src()
    from nexus.application.knowledge.agents import KNOWLEDGE_TOOL_IDS

    registered: list[str] = []
    try:
        tools = await container.tool_registry.list_all()
        registered = sorted(tool.id for tool in tools if tool.id.startswith("nexus_"))
    except Exception:
        registered = []
    return JSONResponse(
        {
            "tools": list(KNOWLEDGE_TOOL_IDS),
            "registered": registered,
            "all_registered": set(KNOWLEDGE_TOOL_IDS) <= set(registered),
        }
    )


@router.post("/api/nexus/ask")
async def api_nexus_ask(req: NexusAskRequest):
    """Ask anything; get a cited answer, reasoning trace and limitations."""
    if not req.question.strip():
        return JSONResponse({"error": "question must not be empty"}, status_code=400)
    answer = await _knowledge_nexus().ask(
        req.question,
        tenant_id=req.tenant_id,
        max_evidence=max(1, min(req.depth, 20)),
    )
    return JSONResponse(answer.to_dict())


@router.get("/api/nexus/agents")
async def api_nexus_agents():
    """Catalogue of the eight deterministic specialist knowledge agents."""
    _ensure_src()
    from nexus.application.knowledge import KnowledgeAgentFactory

    agents = KnowledgeAgentFactory.catalog()
    return JSONResponse({"count": len(agents), "agents": agents})


@router.post("/api/nexus/council")
async def api_nexus_council(req: NexusCouncilRequest):
    """Fan a question out to every specialist, then synthesise with the leader."""
    if not req.question.strip():
        return JSONResponse({"error": "question must not be empty"}, status_code=400)
    return JSONResponse(await _knowledge_council().deliberate(req.question, tenant_id=req.tenant_id))


@router.post("/api/nexus/agents/bootstrap")
async def api_nexus_bootstrap(
    req: NexusBootstrapRequest,
    identity: Any = Depends(_knowledge_identity),
    container: Any = Depends(_knowledge_container),
):
    """Persist the specialist agents into the tenant's swarm repository.

    Requires identity so an unauthenticated caller cannot write agent state.
    Bootstrap is idempotent: agents already present are reused, not duplicated.
    """
    _ensure_src()
    from nexus.application.knowledge import KnowledgeAgentFactory

    factory = KnowledgeAgentFactory(container.agent_repo)
    agents = await factory.bootstrap(tenant_id=identity.tenant_id, owner_id=identity.user_id)
    return JSONResponse(
        {
            "count": len(agents),
            "tenant_id": identity.tenant_id,
            "requested_tenant_id": req.tenant_id,
            "agents": [{"id": agent.id, "name": agent.name, "role": agent.role} for agent in agents],
            "idempotent": True,
        }
    )
