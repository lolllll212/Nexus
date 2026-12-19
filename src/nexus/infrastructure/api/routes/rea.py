"""REA workbench + blueprint memory endpoints."""

import asyncio
import contextlib
import json
import sys
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from nexus.domain.value_objects.identity import Identity
from nexus.infrastructure.api.dependencies import (
    get_container,
    require_identity,
)
from nexus.infrastructure.di.container import Container

ROOT_DIR = Path(__file__).resolve().parent.parent.parent.parent.parent.parent


class ReaAnalyzeRequest(BaseModel):
    tool: str
    path: str
    extra_args: dict[str, Any] = {}


class BlueprintSaveRequest(BaseModel):
    title: str
    goal: str = ""
    steps: list[str] = []
    files: list[str] = []
    verify: list[str] = []
    tools: list[str] = []
    tags: str = "rea"


router = APIRouter()

# ─── REA workbench + blueprint memory ─────────────────────────────────────────

from nexus.infrastructure.adapters.persistence.agent_memory_store import (  # noqa: E402
    AgentMemoryStore,
)

REA_ROOT = ROOT_DIR / "vendor" / "rea"
REA_ENTRY = REA_ROOT / "scripts" / "rea.mjs"
REA_DIST = REA_ROOT / "dist" / "mcp" / "main.js"

# Curated, read-only analysis tools exposed to the REA workbench UI.
REA_TOOLS: dict[str, str] = {
    "inspect_pe_resources": "Static PE32/PE32+ resource inventory (fast)",
    "inspect_electron_fuses": "Electron fuse wire bytes + derived implications (fast)",
    "inspect_sqlite_database": "Offline SQLite schema + sampled rows (fast)",
    "analyze_javascript_application": "Execution-free JavaScript app graph (slow)",
    # ── Blender / 3D asset analysis ──────────────────────────────────────
    "blender_inspect_blend": "Inspect a .blend file: objects, materials, meshes, cameras, lights (fast)",
    "blender_create_object": "Create a 3D object in Blender via bpy (mesh primitives)",
    "blender_set_transform": "Set location, rotation, scale of a Blender object",
    "blender_set_material": "Create/assign a material with base color to a Blender object",
    "blender_physics_sim": "Add physics simulation (rigid body, soft body, cloth, collision)",
    "blender_render_scene": "Render the Blender scene to a PNG image file",
}


def _memory() -> AgentMemoryStore:
    return AgentMemoryStore(ROOT_DIR / "agent_memory.json")


def _compose_blueprint(
    title: str, goal: str, steps: list[str], files: list[str], verify: list[str], tools: list[str]
) -> str:
    lines = [f"BLUEPRINT: {title}", f"GOAL: {goal}"]
    if steps:
        lines.append("STEPS:")
        lines.extend(f"{i}. {s}" for i, s in enumerate(steps, 1))
    if files:
        lines.append(f"FILES: {', '.join(files)}")
    if verify:
        lines.append("VERIFY: " + " ; ".join(verify))
    if tools:
        lines.append(f"TOOLS: {', '.join(tools)}")
    return "\n".join(lines)


async def _rea_mcp_call(
    tool: str, args: dict[str, Any], timeout: float = 120.0
) -> tuple[str | None, str | None]:
    """Drive the vendored REA MCP server over stdio without blocking the event loop."""
    if not (REA_ENTRY.is_file() and REA_DIST.is_file()):
        return None, "REA is not built. Run: python scripts/setup_rea.py"
    proc = await asyncio.create_subprocess_exec(
        sys.executable,
        str(ROOT_DIR / "scripts" / "rea_mcp.py"),
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
        cwd=str(ROOT_DIR),
    )
    try:
        assert proc.stdin is not None and proc.stdout is not None

        async def _send(obj: dict[str, Any]) -> None:
            assert proc.stdin is not None
            proc.stdin.write((json.dumps(obj) + "\n").encode("utf-8"))
            await proc.stdin.drain()

        async def _exchange() -> tuple[str | None, str | None]:
            assert proc.stdout is not None
            await _send(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "initialize",
                    "params": {
                        "protocolVersion": "2024-11-05",
                        "capabilities": {},
                        "clientInfo": {"name": "nexus-cosmos", "version": "1.0.0"},
                    },
                }
            )
            await proc.stdout.readline()  # initialize response
            await _send({"jsonrpc": "2.0", "method": "notifications/initialized"})
            await _send(
                {
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "tools/call",
                    "params": {"name": tool, "arguments": args},
                }
            )
            while True:
                raw_line = await proc.stdout.readline()
                if not raw_line:
                    return None, "REA server closed unexpectedly"
                line = raw_line.decode("utf-8", errors="replace")
                with contextlib.suppress(json.JSONDecodeError):
                    obj = json.loads(line)
                    if obj.get("id") == 2:
                        if "error" in obj:
                            return None, str(obj["error"].get("message", "REA error"))
                        content = obj.get("result", {}).get("content", [])
                        text = content[0].get("text", "") if content else ""
                        return text, None

        return await asyncio.wait_for(_exchange(), timeout=timeout)
    except TimeoutError:
        return None, f"REA call timed out after {timeout:.0f}s"
    finally:
        with contextlib.suppress(ProcessLookupError):
            proc.kill()
        with contextlib.suppress(Exception):
            await proc.wait()


@router.post("/api/rea/analyze")
async def api_rea_analyze(
    req: ReaAnalyzeRequest,
    identity: Identity = Depends(require_identity),
    container: Container = Depends(get_container),
):
    """Run one whitelisted REA analysis tool and return its evidence text.

    Blender tools (``blender_*``) are executed through the internal tool
    executor; all other tools go through the vendored REA MCP server.
    """
    if req.tool not in REA_TOOLS:
        return JSONResponse(
            {"ok": False, "error": f"Tool '{req.tool}' is not in the workbench whitelist"},
            status_code=400,
        )

    # ── Blender tools: execute via the internal tool executor ──────────────
    if req.tool.startswith("blender_"):
        args = dict(req.extra_args or {})
        try:
            exec_result = await container.executor.execute(req.tool, args)
        except Exception as exc:  # noqa: BLE001
            return JSONResponse(
                {"ok": False, "error": f"Blender tool '{req.tool}' failed: {exc}"},
                status_code=502,
            )
        return JSONResponse(
            {
                "ok": True,
                "tool": req.tool,
                "path": req.path,
                "result": exec_result,
                "source": "nexus-internal",
            }
        )

    # ── All other tools: run through the vendored REA MCP server ──────────
    args = dict(req.extra_args or {})
    if "path" not in args:
        target = Path(req.path)
        if not target.is_absolute():
            target = (ROOT_DIR / target).resolve()
        args["path"] = str(target)
    text, err = await _rea_mcp_call(req.tool, args)
    if err:
        return JSONResponse({"ok": False, "error": err}, status_code=502)
    return JSONResponse({"ok": True, "tool": req.tool, "path": req.path, "result": text[:20000]})


@router.get("/api/rea/tools")
async def api_rea_tools(identity: Identity = Depends(require_identity)):
    ready = REA_ENTRY.is_file() and REA_DIST.is_file()
    return JSONResponse({"tools": REA_TOOLS, "ready": ready})


@router.get("/api/blueprints")
async def api_blueprints(q: str = "", k: int = 8, identity: Identity = Depends(require_identity)):
    """Query (or list) saved blueprints from the shared memory store."""
    store = _memory()
    if q.strip():
        hits = store.query(q, k=max(k * 3, 12))
        chunks = [c for c, _score in hits if c.kind == "blueprint"][:k]
    else:
        chunks = store.latest(kind="blueprint", n=k)
    return JSONResponse(
        {
            "blueprints": [
                {"id": c.id, "agent": c.agent, "tags": sorted(c.tags), "text": c.text} for c in chunks
            ]
        }
    )


@router.post("/api/blueprints")
async def api_save_blueprint(req: BlueprintSaveRequest, identity: Identity = Depends(require_identity)):
    store = _memory()
    tags = [t.strip() for t in req.tags.split(",") if t.strip()]
    text = _compose_blueprint(req.title, req.goal, req.steps, req.files, req.verify, req.tools)
    chunk, created = store.put(agent="holo", kind="blueprint", text=text, tags=tags or ["blueprint"])
    return JSONResponse({"ok": True, "id": chunk.id, "created": created})
