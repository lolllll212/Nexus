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
