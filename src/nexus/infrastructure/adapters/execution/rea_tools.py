"""REA (Reverse Engineer Anything) agent tools plus reusable blueprint memory.

``rea`` shells out to the vendored CLI at ``vendor/rea/scripts/rea.mjs`` so the
NEXUS ReAct agent gets the same evidence workflows that MCP clients already
have through ``scripts/rea_mcp.py``. Only read-only investigation commands are
allowed: REA can inspect artifacts, but it cannot mutate them from here.

``rea_mcp`` exposes REA's full MCP tool catalog instead (207 tools, including
browser/CDP observation, evidence bundles and comparisons). Read-only tools run
directly; tools that write files or change a target need an explicit
``allow_mutation`` opt-in.

``blueprint_save`` / ``blueprint_query`` persist reusable recipes for large,
quality-sensitive changes in the shared ``agent_memory.json`` store (the same
file the nexus MCP blueprint tools and the ``/api/blueprints`` route use), so a
later session can replay a proven recipe instead of re-deriving it.
"""

from __future__ import annotations

import asyncio
import json
import os
import shlex
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

from nexus.infrastructure.adapters.persistence.agent_memory_store import AgentMemoryStore

REA_ENTRY_RELATIVE = Path("vendor") / "rea" / "scripts" / "rea.mjs"
REA_DIST_RELATIVE = Path("vendor") / "rea" / "dist" / "mcp" / "main.js"

# Investigation commands only. Writing commands (``setup``, ``extract-*``,
# ``evidence-export``, ``capture-*``, ``debug-*``, ``execute-*``) are excluded
# on purpose, so an agent cannot use this tool to mutate a target or the disk.
READ_ONLY_COMMANDS = frozenset(
    {
        "address-to-file-offset",
        "analyze",
        "analyze-javascript-application",
        "capabilities",
        "compare",
        "decompile",
        "demangle-swift",
        "doctor",
        "function",
        "inspect",
        "inspect-analysis-view",
        "inspect-android-class",
        "inspect-android-package",
        "inspect-artifact",
        "inspect-binary-layout",
        "inspect-electron-fuses",
        "inspect-evidence-bundle",
        "inspect-evm-interface",
        "inspect-go-binary",
        "inspect-keyed-archive",
        "inspect-macho",
        "inspect-managed-artifact",
        "inspect-managed-members",
        "inspect-pe-resources",
        "inspect-rust-binary",
        "inspect-sqlite-database",
        "instructions",
        "providers",
        "search",
        "trace",
        "xrefs",
    }
)

# Arguments that would make an otherwise read-only command write a snapshot or
# an export file. Rejected instead of silently dropping them.
_FORBIDDEN_ARG_PREFIXES = ("--snapshot", "--overwrite", "--output", "--out", "-o=")

_DEFAULT_TIMEOUT = 120
_DEFAULT_MAX_OUTPUT = 24_000
_AGENT_MEMORY_FILENAME = "agent_memory.json"


def _repo_root() -> Path | None:
    """Nearest ancestor that contains the vendored REA entrypoint."""
    for parent in Path(__file__).resolve().parents:
        if (parent / REA_ENTRY_RELATIVE).is_file():
            return parent
    return None


def _find_node() -> str | None:
    """Locate a Node runtime for REA, honouring ``NEXUS_REA_NODE``.

    ``node`` is frequently absent from ``PATH`` on Windows (nvm / standalone
    installs), so fall back to the usual install locations before giving up.
    """
    override = os.environ.get("NEXUS_REA_NODE")
    if override and Path(override).is_file():
        return override

    for name in ("node", "node.exe"):
        found = shutil.which(name)
        if found:
            return found

    candidates = [
        Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "nodejs" / "node.exe",
        Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "nodejs" / "node.exe",
    ]
    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        candidates.append(Path(local_app_data) / "Programs" / "nodejs" / "node.exe")
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    return None


def _clamp_int(value: Any, default: int, minimum: int, maximum: int) -> int:
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return default
    return max(minimum, min(maximum, parsed))


def _as_args(value: Any) -> tuple[list[str], str | None]:
    if value in (None, ""):
        return [], None
    if isinstance(value, str):
        try:
            value = shlex.split(value)
        except ValueError as exc:
            return [], f"could not parse args string: {exc}"
    if not isinstance(value, list):
        return [], "args must be a list of strings"
    args: list[str] = []
    for item in value:
        if not isinstance(item, (str, int, float)):
            return [], "args must contain only strings"
        text = str(item)
        if text.startswith(_FORBIDDEN_ARG_PREFIXES):
            return [], (
                f"argument '{text}' would write a file; this tool only runs read-only " "REA commands"
            )
        args.append(text)
    return args, None


def _allowed_commands() -> list[str]:
    return sorted(READ_ONLY_COMMANDS)


def _run_rea(params: dict[str, Any]) -> dict[str, Any]:
    command = str(params.get("command") or params.get("action") or "").strip()
    if not command:
        return {
            "error": "command is required",
            "allowed_commands": _allowed_commands(),
        }
    if command not in READ_ONLY_COMMANDS:
        return {
            "error": (f"'{command}' is not an allowed read-only REA command; " "use one of allowed_commands"),
            "allowed_commands": _allowed_commands(),
        }

    # The write-argument guard runs before every availability check: a
    # forbidden argument must be rejected even when the vendored build or the
    # Node runtime is missing, so the read-only guarantee never depends on the
    # binary being present (vendor/rea/dist is gitignored, so a clean checkout
    # has no build).
    args, args_error = _as_args(params.get("args"))
    if args_error:
        return {"error": args_error}

    root = _repo_root()
    if root is None:
        return {"error": "vendored REA not found; expected vendor/rea/scripts/rea.mjs"}
    entry = root / REA_ENTRY_RELATIVE
    if not (entry.is_file() and (root / REA_DIST_RELATIVE).is_file()):
        return {"error": "REA is not built. Run: python scripts/setup_rea.py"}

    node = _find_node()
    if node is None:
        return {
            "error": (
                "no Node.js runtime found for REA; install Node "
                "^22.19.0 || ^24.11.0 || >=26.0.0 or set NEXUS_REA_NODE"
            )
        }

    argv: list[str] = [node, str(entry), command]
    target = str(params.get("path") or params.get("target") or "").strip()
    if target:
        target_path = Path(target)
        if not target_path.is_absolute():
            target_path = root / target_path
        target_path = target_path.resolve()
        if not target_path.exists():
            return {"error": f"path does not exist: {target_path}"}
        argv.append(str(target_path))

    # REA prints TOON on a terminal and JSON only when asked; the agent always
    # wants the structured form (and --json also switches piped output to compact).
    if "--json" not in args:
        args.append("--json")
    argv.extend(args)

    timeout = _clamp_int(params.get("timeout"), _DEFAULT_TIMEOUT, 5, 600)
    max_chars = _clamp_int(params.get("max_output_chars"), _DEFAULT_MAX_OUTPUT, 1_000, 100_000)

    started = time.monotonic()
    try:
        completed = subprocess.run(
            argv,
            cwd=str(root),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            shell=False,
        )
    except subprocess.TimeoutExpired:
        return {
            "command": command,
            "argv": argv,
            "ok": False,
            "timed_out": True,
            "error": f"REA command timed out after {timeout}s",
            "duration_ms": int((time.monotonic() - started) * 1000),
        }
    except OSError as exc:
        return {"command": command, "argv": argv, "ok": False, "error": str(exc)}

    stdout = completed.stdout or ""
    stderr = completed.stderr or ""
    truncated = len(stdout) > max_chars or len(stderr) > max_chars
    return {
        "command": command,
        "argv": argv,
        "ok": completed.returncode == 0,
        "returncode": completed.returncode,
        "stdout": stdout[:max_chars],
        "stderr": stderr[:max_chars],
        "truncated": truncated,
        "duration_ms": int((time.monotonic() - started) * 1000),
    }


async def rea_tool(params: dict[str, Any]) -> dict[str, Any]:
    """Run one read-only REA command off the event loop."""
    return await asyncio.to_thread(_run_rea, params)


# ── Full REA MCP catalog ────────────────────────────────────────────────────
#
# ``rea_tool`` above is the narrow CLI path: read-only investigation commands
# with a file-write argument guard. REA's MCP server ships 207 tools, including
# the CDP browser observation surfaces (``list_browser_targets``,
# ``inspect_web_page``, ``capture_web_screenshot``) the CLI list omits. The
# helpers below expose that whole catalog, classified into read-only and
# mutating; mutating tools require an explicit ``allow_mutation`` opt-in.

MCP_DEFAULT_TIMEOUT = 180
MCP_DEFAULT_MAX_OUTPUT = 40_000

MCP_READ_ONLY_PREFIXES = (
    "inspect_",
    "list_",
    "analyze_",
    "compare_",
    "trace_",
    "get_",
    "search_",
    "read_",
    "find_",
    "resolve_",
    "project_",
    "decode_",
    "demangle_",
    "evaluate_",
    "correlate_",
    "discover_",
    "recover_",
    "reconcile_",
    "observe_",
    "verify_",
    "current_",
    "procedure_",
    "binary_",
)

MCP_READ_ONLY_NAMES = frozenset(
    {
        "address_name",
        "address_to_file_offset",
        "build_call_path",
        "build_reconstruction_obligation_ledger",
        "capture_adb_screen",
        "capture_browser_scenario",
        "capture_electron_scenario",
        "capture_native_ui_scenario",
        "capture_process_scenario",
        "capture_web_screenshot",
        "next_address",
        "prev_address",
        "record_unknown",
        "update_unknown",
        "xrefs",
    }
)


def mcp_tool_is_read_only(name: str) -> bool:
    """True when calling ``name`` cannot write files or change a target."""
    return name in MCP_READ_ONLY_NAMES or name.startswith(MCP_READ_ONLY_PREFIXES)


def _rea_mcp_command() -> tuple[list[str] | None, str | None]:
    root = _repo_root()
    if root is None:
        return None, "vendored REA not found; expected vendor/rea/scripts/rea.mjs"
    entry = root / REA_ENTRY_RELATIVE
    if not (entry.is_file() and (root / REA_DIST_RELATIVE).is_file()):
        return None, "REA is not built. Run: python scripts/setup_rea.py"
    node = _find_node()
    if node is None:
        return None, (
            "no Node.js runtime found for REA; install Node "
            "^22.19.0 || ^24.11.0 || >=26.0.0 or set NEXUS_REA_NODE"
        )
    return [node, str(entry), "mcp"], None


def _initialize_requests() -> list[dict[str, Any]]:
    return [
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "nexus-agent", "version": "1.0.0"},
            },
        },
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
    ]


def _mcp_exchange(
    argv: list[str], requests: list[dict[str, Any]], timeout: float, cwd: Path
) -> tuple[dict[int, dict[str, Any]], dict[str, Any] | None]:
    """Run one pipelined MCP exchange; returns id->response plus a transport error."""
    payload = "\n".join(json.dumps(request) for request in requests) + "\n"
    try:
        completed = subprocess.run(
            argv,
            input=payload,
            cwd=str(cwd),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            shell=False,
        )
    except subprocess.TimeoutExpired:
        return {}, {"timed_out": True, "error": f"REA MCP call timed out after {timeout:g}s"}
    except OSError as exc:
        return {}, {"error": f"could not start REA MCP server: {exc}"}

    responses: dict[int, dict[str, Any]] = {}
    for line in (completed.stdout or "").splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            message = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(message, dict) and isinstance(message.get("id"), int):
            responses[int(message["id"])] = message

    if not responses:
        return {}, {
            "error": "REA MCP server returned no JSON-RPC responses",
            "returncode": completed.returncode,
            "stderr": (completed.stderr or "").strip()[-2000:],
        }
    return responses, None


def _mcp_catalog(
    timeout: float = 60.0,
) -> tuple[list[dict[str, Any]] | None, dict[str, Any] | None]:
    argv, error = _rea_mcp_command()
    if error:
        return None, {"error": error}
    root = _repo_root()
    if root is None:
        return None, {"error": "vendored REA not found"}
    responses, transport_error = _mcp_exchange(
        argv,
        [*_initialize_requests(), {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}}],
        timeout,
        root,
    )
    if transport_error:
        return None, transport_error
    response = responses.get(2)
    if response is None:
        return None, {"error": "REA MCP returned no tools/list response"}
    if "error" in response:
        return None, {"error": str(response["error"].get("message", response["error"]))}
    tools = (response.get("result") or {}).get("tools") or []
    return [tool for tool in tools if isinstance(tool, dict)], None


def _run_rea_mcp(params: dict[str, Any]) -> dict[str, Any]:
    started = time.monotonic()
    timeout = _clamp_int(params.get("timeout"), MCP_DEFAULT_TIMEOUT, 5, 600)
    max_chars = _clamp_int(params.get("max_output_chars"), MCP_DEFAULT_MAX_OUTPUT, 1_000, 200_000)
    tool_name = str(params.get("tool") or "").strip()

    if not tool_name:
        tools, error = _mcp_catalog(timeout=min(timeout, 120))
        if error:
            return error
        assert tools is not None
        query = str(params.get("query") or "").strip().lower()
        selected = [
            tool
            for tool in tools
            if not query
            or query in str(tool.get("name", "")).lower()
            or query in str(tool.get("description", "")).lower()
        ]
        return {
            "count": len(selected),
            "total_available": len(tools),
            "tools": [
                {
                    "name": tool.get("name", ""),
                    "description": str(tool.get("description", ""))[:300],
                    "read_only": mcp_tool_is_read_only(str(tool.get("name", ""))),
                }
                for tool in selected[:300]
            ],
            "truncated": len(selected) > 300,
            "mutation_gate": "Tools with read_only=false need allow_mutation=true.",
            "duration_ms": int((time.monotonic() - started) * 1000),
        }

    if not mcp_tool_is_read_only(tool_name) and not bool(params.get("allow_mutation", False)):
        return {
            "tool": tool_name,
            "ok": False,
            "read_only": False,
            "mutation_required": True,
            "error": (
                f"'{tool_name}' can write files, drive a process or change the analysed target. "
                "Pass allow_mutation=true only when the user explicitly asked for that change."
            ),
        }

    arguments = params.get("arguments")
    if arguments in (None, ""):
        arguments = {}
    if isinstance(arguments, str):
        try:
            arguments = json.loads(arguments)
        except json.JSONDecodeError as exc:
            return {"tool": tool_name, "ok": False, "error": f"arguments must be a JSON object: {exc}"}
    if not isinstance(arguments, dict):
        return {"tool": tool_name, "ok": False, "error": "arguments must be an object"}

    argv, error = _rea_mcp_command()
    if error:
        return {"tool": tool_name, "ok": False, "error": error}
    root = _repo_root()
    if root is None:
        return {"tool": tool_name, "ok": False, "error": "vendored REA not found"}
    responses, transport_error = _mcp_exchange(
        argv,
        [
            *_initialize_requests(),
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {"name": tool_name, "arguments": arguments},
            },
        ],
        timeout,
        root,
    )
    if transport_error:
        return {"tool": tool_name, "ok": False, **transport_error}

    response = responses.get(2)
    if response is None:
        return {"tool": tool_name, "ok": False, "error": "REA MCP returned no response for the tool call"}
    if "error" in response:
        return {
            "tool": tool_name,
            "ok": False,
            "error": str(response["error"].get("message", response["error"])),
        }

    result = response.get("result") or {}
    is_error = bool(result.get("isError"))
    text = "\n".join(
        str(part.get("text", ""))
        for part in result.get("content") or []
        if isinstance(part, dict) and part.get("type", "text") == "text"
    )
    parsed: Any = None
    if text:
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError:
            parsed = None

    payload: dict[str, Any] = {
        "tool": tool_name,
        "ok": not is_error,
        "is_error": is_error,
        "read_only": mcp_tool_is_read_only(tool_name),
        "result": parsed,
        "text": text[:max_chars],
        "truncated": len(text) > max_chars,
        "duration_ms": int((time.monotonic() - started) * 1000),
    }
    structured = result.get("structuredContent")
    if isinstance(structured, dict):
        payload["structured"] = structured
    return payload


async def rea_mcp_tool(params: dict[str, Any]) -> dict[str, Any]:
    """Call one REA MCP tool (or list the catalog) off the event loop."""
    return await asyncio.to_thread(_run_rea_mcp, params)


# ── Blueprint memory ────────────────────────────────────────────────────────


def _memory_store() -> AgentMemoryStore:
    root = _repo_root() or Path.cwd()
    return AgentMemoryStore(root / _AGENT_MEMORY_FILENAME)


def compose_blueprint_text(
    title: str,
    goal: str,
    steps: list[str],
    files: list[str],
    verify: list[str],
    tools: list[str],
    notes: str = "",
) -> str:
    """Compose a keyword-rich, structured recipe for retrieval and replay."""
    lines = [f"BLUEPRINT: {title}", f"GOAL: {goal}"]
    if steps:
        lines.append("STEPS:")
        lines.extend(f"{index}. {step}" for index, step in enumerate(steps, 1))
    if files:
        lines.append("FILES: " + ", ".join(files))
    if verify:
        lines.append("VERIFY: " + " ; ".join(verify))
    if tools:
        lines.append("TOOLS: " + ", ".join(tools))
    if notes:
        lines.append(f"NOTES: {notes}")
    return "\n".join(lines)


def _as_list(value: Any) -> list[str]:
    if value in (None, ""):
        return []
    if isinstance(value, str):
        return [part.strip() for part in value.split(",") if part.strip()]
    if isinstance(value, (list, tuple)):
        return [str(item).strip() for item in value if str(item).strip()]
    return []


async def blueprint_save(params: dict[str, Any]) -> dict[str, Any]:
    """Remember a reusable recipe for a large or quality-critical change."""
    title = str(params.get("title") or "").strip()
    goal = str(params.get("goal") or "").strip()
    if not title or not goal:
        return {"error": "title and goal are required"}

    tags = _as_list(params.get("tags")) or ["blueprint"]
    text = compose_blueprint_text(
        title=title,
        goal=goal,
        steps=_as_list(params.get("steps")),
        files=_as_list(params.get("files")),
        verify=_as_list(params.get("verify")),
        tools=_as_list(params.get("tools")),
        notes=str(params.get("notes") or ""),
    )
    try:
        chunk, created = _memory_store().put(
            agent=str(params.get("agent") or "astra"),
            kind="blueprint",
            text=text,
            tags=tags,
        )
    except OSError as exc:
        return {"error": f"could not write blueprint memory: {exc}"}
    return {
        "id": chunk.id,
        "created": created,
        "tags": sorted(chunk.tags),
        "blueprint": text,
    }


async def blueprint_query(params: dict[str, Any]) -> dict[str, Any]:
    """Recall stored recipes before starting similar work."""
    query = str(params.get("query") or "").strip()
    if not query:
        return {"error": "query is required"}
    limit = _clamp_int(params.get("k"), 5, 1, 20)
    store = _memory_store()

    scored = store.query(query, k=max(limit * 3, 12))
    hits = [(chunk, score) for chunk, score in scored if chunk.kind == "blueprint"][:limit]
    if not hits:
        hits = [(chunk, 0.0) for chunk in store.latest(kind="blueprint", n=limit)]
    return {
        "count": len(hits),
        "blueprints": [
            {
                "id": chunk.id,
                "agent": chunk.agent,
                "tags": sorted(chunk.tags),
                "score": round(float(score), 4),
                "text": chunk.text,
            }
            for chunk, score in hits
        ],
        **({} if hits else {"hint": "No blueprints stored yet; save one with blueprint_save."}),
    }
