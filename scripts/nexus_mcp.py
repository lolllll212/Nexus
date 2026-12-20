#!/usr/bin/env python3
"""Standard Model Context Protocol (MCP) server for Project Nexus.

Speaks JSON-RPC 2.0 over stdio (protocolVersion 2024-11-05).
Exposes the shared coordination blackboard (tasks, plans, memory, consensus)
as MCP resources and tools without breaking the plan-first gate.

CRITICAL: stdout is the protocol channel. All internal tool calls that print
must be wrapped in contextlib.redirect_stdout.
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

# Ensure src/ and scripts/ are available before importing internal modules
REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "src"))
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from agent_comm import (  # noqa: E402
    OWNER_MAP,
    PRIORITY_RANK,
    cmd_ask,
    cmd_claim,
    cmd_heartbeat,
    cmd_inbox,
    cmd_progress,
    cmd_resolve,
    load_state,
    main_root,
)

from nexus.infrastructure.adapters.persistence.agent_memory_store import AgentMemoryStore  # noqa: E402
from nexus.infrastructure.adapters.swarm.consensus import ConsensusProtocol  # noqa: E402
from nexus.infrastructure.adapters.swarm.planning import PlanningBoard  # noqa: E402

PROTOCOL_VERSION = "2024-11-05"
SERVER_NAME = "nexus"
SERVER_VERSION = "1.0.0"


def _planning_board() -> PlanningBoard:
    return PlanningBoard(main_root() / "planning_state.json")


def _consensus_protocol() -> ConsensusProtocol:
    return ConsensusProtocol(main_root() / "consensus_state.json")


def _agent_memory_store() -> AgentMemoryStore:
    return AgentMemoryStore(main_root() / "agent_memory.json")


def _compose_blueprint_text(
    title: str,
    goal: str,
    steps: list[str],
    files: list[str],
    verify: list[str],
    tools: list[str],
    notes: str = "",
) -> str:
    """Compose a blueprint chunk: a reusable recipe for reproducing past work.

    The text is deliberately keyword-rich (tokenized for TF-IDF recall) and
    structured (STEPS/FILES/VERIFY/TOOLS sections) so an agent can re-execute
    a similar task quickly instead of re-deriving the approach.
    """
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
    if notes:
        lines.append(f"NOTES: {notes}")
    return "\n".join(lines)


# ── MCP Resources ─────────────────────────────────────────────────────────────

RESOURCES_SPEC = [
    {
        "uri": "nexus://tasks/pending",
        "name": "Pending Tasks",
        "description": "Available tasks awaiting claiming in the shared queue",
        "mimeType": "application/json",
    },
    {
        "uri": "nexus://state/current",
        "name": "Current Swarm State",
        "description": "Git branch, status, architecture tree, and agent statuses",
        "mimeType": "application/json",
    },
    {
        "uri": "nexus://board/plans",
        "name": "Active Plans",
        "description": "In-progress plan-first gate state",
        "mimeType": "application/json",
    },
    {
        "uri": "nexus://board/consensus",
        "name": "Consensus Board",
        "description": "Patches and proposals awaiting votes or resolution",
        "mimeType": "application/json",
    },
    {
        "uri": "nexus://memory/recent",
        "name": "Recent Memory Chunks",
        "description": "Recent content-addressable memory store entries",
        "mimeType": "application/json",
    },
]


def handle_resource_read(uri: str) -> dict[str, Any]:
    """Read rendezvous state for a given resource URI."""
    if uri == "nexus://tasks/pending":
        state = load_state()
        pending = [t for t in state.get("task_queue", []) if t.get("status") == "pending"]
        pending.sort(
            key=lambda t: (PRIORITY_RANK.get(t.get("priority", "medium"), 2), t.get("created_at", ""))
        )
        return {"uri": uri, "mimeType": "application/json", "text": json.dumps(pending, indent=2)}

    if uri == "nexus://state/current":
        state = load_state()
        git_res = subprocess.run(
            ["git", "status", "--short", "--branch"],
            capture_output=True,
            text=True,
            cwd=str(main_root()),
        )
        payload = {
            "git": git_res.stdout.strip(),
            "agents": state.get("agents", {}),
            "state_hash": state.get("state_hash", ""),
            "locks": state.get("locks", []),
        }
        return {"uri": uri, "mimeType": "application/json", "text": json.dumps(payload, indent=2)}

    if uri == "nexus://board/plans":
        board = _planning_board()
        plans = [p.to_dict() for p in board.list_plans()]
        return {"uri": uri, "mimeType": "application/json", "text": json.dumps(plans, indent=2)}

    if uri == "nexus://board/consensus":
        cp = _consensus_protocol()
        proposals = [p.to_dict() for p in cp.list_proposals()]
        return {"uri": uri, "mimeType": "application/json", "text": json.dumps(proposals, indent=2)}

    if uri == "nexus://memory/recent":
        store = _agent_memory_store()
        recent = [c.to_dict() for c in store.latest(n=10)]
        return {"uri": uri, "mimeType": "application/json", "text": json.dumps(recent, indent=2)}

    raise ValueError(f"Unknown resource URI: {uri}")


# ── MCP Tools ─────────────────────────────────────────────────────────────────

TOOLS_SPEC = [
    {
        "name": "next_task",
        "description": "CAPABILITY-BASED auto-pick for next task using OWNER_MAP (astra=application/eval/docs, tron=domain/tests, xenom=infra/web)",
        "inputSchema": {
            "type": "object",
            "properties": {
                "agent_id": {
                    "type": "string",
                    "enum": ["ceo", "astra", "tron", "xenom"],
                    "description": "The agent requesting work",
                }
            },
            "required": ["agent_id"],
        },
    },
    {
        "name": "claim_task",
        "description": "Claim a pending task in the shared queue",
        "inputSchema": {
            "type": "object",
            "properties": {
                "agent_id": {"type": "string", "enum": ["ceo", "astra", "tron", "xenom"]},
                "task_id": {"type": "string", "description": "ID of task to claim"},
            },
            "required": ["agent_id", "task_id"],
        },
    },
    {
        "name": "resolve_task",
        "description": "Resolve a claimed task with required test evidence",
        "inputSchema": {
            "type": "object",
            "properties": {
                "agent_id": {"type": "string", "enum": ["ceo", "astra", "tron", "xenom"]},
                "task_id": {"type": "string", "description": "ID of task to resolve"},
                "evidence": {"type": "string", "description": "Command and test output proving resolution"},
            },
            "required": ["agent_id", "task_id", "evidence"],
        },
    },
    {
        "name": "heartbeat",
        "description": "Send a liveness heartbeat for the agent",
        "inputSchema": {
            "type": "object",
            "properties": {
                "agent_id": {"type": "string", "enum": ["ceo", "astra", "tron", "xenom"]},
            },
            "required": ["agent_id"],
        },
    },
    {
        "name": "progress",
        "description": "Update what the agent is currently doing",
        "inputSchema": {
            "type": "object",
            "properties": {
                "agent_id": {"type": "string", "enum": ["ceo", "astra", "tron", "xenom"]},
                "doing": {"type": "string", "description": "Brief description of current action"},
            },
            "required": ["agent_id", "doing"],
        },
    },
    {
        "name": "ask_ceo",
        "description": "Post a message or blocker request to the CEO inbox",
        "inputSchema": {
            "type": "object",
            "properties": {
                "agent_id": {"type": "string", "enum": ["astra", "tron", "xenom"]},
                "kind": {"type": "string", "enum": ["question", "blocker", "escalation", "handoff"]},
                "text": {"type": "string", "description": "Details of the question or blocker"},
            },
            "required": ["agent_id", "kind", "text"],
        },
    },
    {
        "name": "check_inbox",
        "description": "Inspect open messages and replies",
        "inputSchema": {
            "type": "object",
            "properties": {
                "agent_id": {"type": "string", "enum": ["ceo", "astra", "tron", "xenom"]},
            },
            "required": ["agent_id"],
        },
    },
    {
        "name": "plan_create",
        "description": "Create a bounded plan (draft) before implementation",
        "inputSchema": {
            "type": "object",
            "properties": {
                "agent_id": {"type": "string", "enum": ["ceo", "astra", "tron", "xenom"]},
                "title": {"type": "string", "description": "Title of the plan"},
                "steps": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "List of 'description|file1,file2' step specs",
                },
                "max_steps": {"type": "integer", "default": 5},
            },
            "required": ["agent_id", "title", "steps"],
        },
    },
    {
        "name": "plan_begin",
        "description": "Begin and freeze a plan (draft -> in_progress)",
        "inputSchema": {
            "type": "object",
            "properties": {
                "plan_id": {"type": "string", "description": "ID of plan to begin"},
            },
            "required": ["plan_id"],
        },
    },
    {
        "name": "plan_step",
        "description": "Mark the current in-order step of an in-progress plan as completed",
        "inputSchema": {
            "type": "object",
            "properties": {
                "plan_id": {"type": "string", "description": "ID of plan"},
            },
            "required": ["plan_id"],
        },
    },
    {
        "name": "plan_finish",
        "description": "Complete an in-progress plan once all steps are done",
        "inputSchema": {
            "type": "object",
            "properties": {
                "plan_id": {"type": "string", "description": "ID of plan to finish"},
            },
            "required": ["plan_id"],
        },
    },
    {
        "name": "plan_check_file",
        "description": "Check if editing a file is permitted by the plan-first gate",
        "inputSchema": {
            "type": "object",
            "properties": {
                "file_path": {"type": "string", "description": "Repo-relative file path"},
            },
            "required": ["file_path"],
        },
    },
    {
        "name": "memory_put",
        "description": "Append an immutable report, patch, or decision to content-addressable memory",
        "inputSchema": {
            "type": "object",
            "properties": {
                "agent_id": {"type": "string", "enum": ["ceo", "astra", "tron", "xenom"]},
                "kind": {
                    "type": "string",
                    "enum": ["report", "patch", "decision", "context", "note", "error"],
                },
                "text": {"type": "string", "description": "Content of memory chunk"},
                "tags": {"type": "string", "description": "Comma-separated tags"},
                "refs": {"type": "string", "description": "Comma-separated chunk IDs this extends"},
            },
            "required": ["agent_id", "kind", "text"],
        },
    },
    {
        "name": "memory_query",
        "description": "Search memory chunks using hybrid semantic and TF-IDF relevance",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Search query"},
                "k": {"type": "integer", "default": 5, "description": "Number of results to return"},
            },
            "required": ["query"],
        },
    },
    {
        "name": "blueprint_save",
        "description": (
            "Save a reusable blueprint (structured recipe: goal, steps, files, verify "
            "commands, tools) to memory so similar future work can be replayed quickly. "
            "Call after completing a task or an REA investigation."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "agent_id": {"type": "string", "enum": ["ceo", "astra", "tron", "xenom"]},
                "title": {"type": "string", "description": "Short blueprint name (e.g. 'Vendor an MCP tool')"},
                "goal": {"type": "string", "description": "What this blueprint achieves"},
                "steps": {"type": "array", "items": {"type": "string"}, "description": "Ordered recipe steps"},
                "files": {"type": "array", "items": {"type": "string"}, "description": "Files touched/created"},
                "verify": {"type": "array", "items": {"type": "string"}, "description": "Verification commands"},
                "tools": {"type": "array", "items": {"type": "string"}, "description": "Tools used (e.g. rea:open_binary)"},
                "tags": {"type": "string", "description": "Comma-separated topic tags (e.g. rea,native,mcp)"},
                "task_id": {"type": "string", "description": "Optional originating task ID"},
                "notes": {"type": "string", "description": "Caveats and gotchas"},
            },
            "required": ["agent_id", "title", "goal"],
        },
    },
    {
        "name": "blueprint_query",
        "description": "Recall blueprints by topic/keyword before starting similar work (fast replay of past projects)",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Topic keywords (e.g. 'rea native mcp vendor')"},
                "k": {"type": "integer", "default": 5, "description": "Number of blueprints to return"},
            },
            "required": ["query"],
        },
    },
    {
        "name": "blueprint_latest",
        "description": "List the most recent saved blueprints",
        "inputSchema": {
            "type": "object",
            "properties": {
                "n": {"type": "integer", "default": 10, "description": "Number of blueprints to list"},
            },
            "required": [],
        },
    },
    {
        "name": "consensus_propose",
        "description": "Propose a patch for swarm review and automated checks",
        "inputSchema": {
            "type": "object",
            "properties": {
                "author": {"type": "string", "enum": ["ceo", "astra", "tron", "xenom"]},
                "title": {"type": "string", "description": "Title of patch proposal"},
                "patch_file": {"type": "string", "description": "Path to diff/patch file"},
                "files": {"type": "string", "description": "Comma-separated list of touched files"},
                "description": {"type": "string", "description": "Description of proposed change"},
            },
            "required": ["author", "title", "files"],
        },
    },
    {
        "name": "consensus_review",
        "description": "Review a proposal with approval or changes requested",
        "inputSchema": {
            "type": "object",
            "properties": {
                "agent_id": {"type": "string", "enum": ["astra", "tron", "xenom"]},
                "proposal_id": {"type": "string", "description": "ID of proposal to review"},
                "verdict": {"type": "string", "enum": ["approve", "request_changes"]},
                "comment": {"type": "string", "description": "Review notes / rationale"},
            },
            "required": ["agent_id", "proposal_id", "verdict"],
        },
    },
    {
        "name": "consensus_vote",
        "description": "Cast decisive vote on a proposal (CEO decides; workers may vote)",
        "inputSchema": {
            "type": "object",
            "properties": {
                "ceo_agent": {"type": "string", "enum": ["ceo", "astra", "tron", "xenom"]},
                "proposal_id": {"type": "string", "description": "ID of proposal"},
                "verdict": {"type": "string", "enum": ["yes", "no"]},
            },
            "required": ["ceo_agent", "proposal_id", "verdict"],
        },
    },
    {
        "name": "list_tasks",
        "description": "List all tasks in the swarm queue with their status and assignee",
        "inputSchema": {
            "type": "object",
            "properties": {
                "status": {"type": "string", "enum": ["pending", "claimed", "resolved", "all"]},
            },
        },
    },
    {
        "name": "agent_status",
        "description": "Report agent liveness and current work across the swarm",
        "inputSchema": {
            "type": "object",
            "properties": {},
        },
    },
    {
        "name": "list_plans",
        "description": "List active plan records and progress for the plan-first gate",
        "inputSchema": {
            "type": "object",
            "properties": {"status": {"type": "string", "enum": ["draft", "in_progress", "done", "abandoned", "all"]}},
        },
    },
    {
        "name": "git_status",
        "description": "Check current workspace git status",
        "inputSchema": {
            "type": "object",
            "properties": {},
        },
    },
    # ── The NEXUS backend itself ──────────────────────────────────────────────
    # The tools above drive the multi-agent coordination plane. These talk to
    # the running NEXUS backend so an MCP client (Claude Desktop, Claude Code)
    # can use the actual brain: its conscious loop, its private SearXNG search
    # and its memory graph.
    {
        "name": "nexus_chat",
        "description": (
            "Send a message to the NEXUS conscious loop and get its answer. "
            "Full ReAct turn: NEXUS can call its own tools (web search, memory, "
            "sandbox) and reason over the results."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "message": {"type": "string", "description": "The message to send to NEXUS"},
                "session_id": {
                    "type": "string",
                    "description": "Optional session id, to continue an existing conversation",
                },
            },
            "required": ["message"],
        },
    },
    {
        "name": "nexus_web_search",
        "description": (
            "Search the web through NEXUS's private self-hosted SearXNG instance. "
            "Returns titles, urls and snippets - no paid search API involved."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "What to search for"},
                "max_results": {
                    "type": "integer",
                    "description": "How many results to return (1-10, default 5)",
                },
            },
            "required": ["query"],
        },
    },
    {
        "name": "nexus_memory_search",
        "description": "Search NEXUS's memory graph for what it knows about a topic",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "What to recall"},
                "limit": {"type": "integer", "description": "How many memories to return (default 10)"},
            },
            "required": ["query"],
        },
    },
    {
        "name": "nexus_status",
        "description": "Check whether the NEXUS backend is reachable and what it has loaded",
        "inputSchema": {
            "type": "object",
            "properties": {},
        },
    },
]


class _Args:
    """Helper to mock argparse Namespace for reusing existing command handlers."""

    def __init__(self, **kwargs: Any) -> None:
        for k, v in kwargs.items():
            setattr(self, k, v)


def _exec_with_redirect(func: Any, *args: Any, **kwargs: Any) -> str:
    """Execute a function while capturing all stdout/stderr."""
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        try:
            func(*args, **kwargs)
        except SystemExit:
            pass
    return buf.getvalue().strip()


# ── The NEXUS backend over HTTP ───────────────────────────────────────────────
# The MCP server is a thin client: the brain lives in the running backend. These
# helpers talk to its API instead of loading a second copy of the whole
# container (and a second LLM client) into the stdio process.


def _nexus_api_url() -> str:
    """Base URL of the NEXUS backend the MCP server talks to."""
    return os.environ.get("NEXUS_API_URL", "http://127.0.0.1:8000").rstrip("/")


def _nexus_api_key() -> str:
    """API key for the NEXUS backend (matches NEXUS_API_KEYS in .env)."""
    return os.environ.get("NEXUS_API_KEY", "sk-local-dev")


def _nexus_api(
    method: str,
    path: str,
    payload: dict[str, Any] | None = None,
    timeout: float = 180.0,
) -> tuple[int, Any]:
    """Call the NEXUS backend API.

    Returns ``(status, body)`` where ``status`` is 0 when the backend could not
    be reached at all. Nothing is printed - stdout is the protocol channel.
    """
    url = f"{_nexus_api_url()}{path}"
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    request = urllib.request.Request(url, data=data, method=method)
    request.add_header("X-API-Key", _nexus_api_key())
    request.add_header("Accept", "application/json")
    if data is not None:
        request.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read().decode("utf-8", "replace")
            status = int(response.status)
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", "replace")
        status = int(exc.code)
    except Exception as exc:
        return 0, {"error": f"NEXUS backend unreachable at {url}: {exc}"}
    try:
        return status, json.loads(raw)
    except (json.JSONDecodeError, ValueError):
        return status, {"raw": raw[:2000]}


def _backend_unreachable(body: Any) -> str:
    detail = body.get("error") if isinstance(body, dict) else str(body)
    return (
        f"NEXUS backend is not reachable at {_nexus_api_url()} ({detail}).\n"
        "Start it first:\n"
        "  python -m uvicorn nexus.infrastructure.api.main:app --host 127.0.0.1 --port 8000"
    )


def handle_tool_call(name: str, arguments: dict[str, Any]) -> str:
    """Dispatch an MCP tool call to the corresponding Nexus implementation."""
    state = load_state()

    # ── The NEXUS backend itself (what Claude Desktop / Claude Code use) ─────
    if name == "nexus_status":
        status, body = _nexus_api("GET", "/v1/system/health", timeout=15)
        if status == 0:
            return _backend_unreachable(body)
        if status != 200:
            return f"NEXUS health check failed (HTTP {status}): {json.dumps(body)[:400]}"
        components = body.get("components") or {}
        return "\n".join(
            [
                f"NEXUS backend: {body.get('status', 'unknown')}",
                f"api url: {_nexus_api_url()}",
                f"tools loaded: {body.get('tools_loaded', '?')}",
                "components: " + ", ".join(f"{k}={v}" for k, v in components.items()),
            ]
        )

    if name == "nexus_chat":
        message = str(arguments.get("message") or "").strip()
        if not message:
            return "nexus_chat needs a non-empty 'message'."
        payload: dict[str, Any] = {"message": message}
        session_id = arguments.get("session_id")
        if session_id:
            payload["session_id"] = str(session_id)
        status, body = _nexus_api("POST", "/v1/chat", payload, timeout=300)
        if status == 0:
            return _backend_unreachable(body)
        if status != 200:
            return f"NEXUS chat failed (HTTP {status}): {json.dumps(body)[:800]}"
        answer = str(body.get("response") or "").strip()
        if not answer:
            answer = json.dumps(body)[:1500]
        footer = []
        if body.get("session_id"):
            footer.append(f"session_id: {body['session_id']}")
        if body.get("model"):
            footer.append(f"model: {body['model']} ({body.get('provider_status') or 'unknown'})")
        if body.get("tools_used"):
            footer.append(f"tools used: {body['tools_used']}")
        if body.get("memories_recalled"):
            footer.append(f"memories recalled: {body['memories_recalled']}")
        return answer + ("\n\n---\n" + "\n".join(footer) if footer else "")

    if name == "nexus_web_search":
        query = str(arguments.get("query") or "").strip()
        if not query:
            return "nexus_web_search needs a non-empty 'query'."
        try:
            max_results = max(1, min(10, int(arguments.get("max_results") or 5)))
        except (TypeError, ValueError):
            max_results = 5
        status, body = _nexus_api(
            "POST",
            "/v1/tools/execute",
            {"tool_id": "web_search", "params": {"query": query, "max_results": max_results}},
            timeout=180,
        )
        if status == 0:
            return _backend_unreachable(body)
        if status != 200:
            return f"NEXUS web search failed (HTTP {status}): {json.dumps(body)[:600]}"
        result = body.get("result") if isinstance(body, dict) else {}
        result = result or {}
        results = result.get("results") or []
        lines = [f"query: {query}", f"source: {result.get('source') or 'none'}"]
        if result.get("error"):
            lines.append(f"error: {result['error']}")
        for index, item in enumerate(results, 1):
            lines.append(f"{index}. {item.get('title', '')}")
            lines.append(f"   {item.get('url', '')}")
            snippet = str(item.get("snippet") or "").strip()
            if snippet:
                lines.append(f"   {snippet[:300]}")
        if not results:
            lines.append("(no results)")
        return "\n".join(lines)

    if name == "nexus_memory_search":
        query = str(arguments.get("query") or "").strip()
        if not query:
            return "nexus_memory_search needs a non-empty 'query'."
        try:
            limit = max(1, min(50, int(arguments.get("limit") or 10)))
        except (TypeError, ValueError):
            limit = 10
        encoded = urllib.parse.urlencode({"query": query, "limit": limit})
        status, body = _nexus_api("GET", f"/v1/memory/search?{encoded}", timeout=30)
        if status == 0:
            return _backend_unreachable(body)
        if status != 200:
            return f"NEXUS memory search failed (HTTP {status}): {json.dumps(body)[:600]}"
        memories = body if isinstance(body, list) else []
        if not memories:
            return f"NEXUS remembers nothing about '{query}' yet."
        lines = [f"NEXUS memories for '{query}':"]
        for item in memories:
            lines.append(f"- [{item.get('memory_type', '?')}] {item.get('content', '')}")
        return "\n".join(lines)

    if name == "next_task":
        agent = arguments.get("agent_id", "unassigned")
        mine = [
            t for t in state.get("task_queue", []) if t.get("status") == "pending" and t.get("for") == agent
        ]
        if not mine:
            # Capability fallback based on OWNER_MAP
            prefixes = OWNER_MAP.get(agent, [])
            for t in state.get("task_queue", []):
                if t.get("status") != "pending":
                    continue
                target = t.get("for", "any")
                if target in ("any", "unassigned", None):
                    files = t.get("files", [])
                    desc = (t.get("description") or "").lower()
                    if any(
                        any(f.startswith(p) or f == p.rstrip("/") for p in prefixes) for f in files
                    ) or any(p.strip("/").lower() in desc for p in prefixes):
                        mine.append(t)
        if not mine:
            return f"[{agent}] queue empty - no pending tasks matching capabilities."
        mine.sort(key=lambda t: (PRIORITY_RANK.get(t.get("priority", "medium"), 2), t.get("created_at", "")))
        t = mine[0]
        res = [
            f"[{agent}] next task: {t['id']} (priority={t.get('priority', 'medium')})",
            f"  what: {t.get('description', '')[:300]}",
        ]
        if t.get("files"):
            res.append(f"  files: {', '.join(t['files'][:8])}")
        if t.get("acceptance"):
            res.append(f"  acceptance: {'; '.join(t['acceptance'])}")
        res.append(f"  claim it: claim_task(agent_id='{agent}', task_id='{t['id']}')")
        return "\n".join(res)

    if name == "claim_task":
        args = _Args(agent=arguments.get("agent_id"), task_id=arguments.get("task_id"))
        return _exec_with_redirect(cmd_claim, args, state)

    if name == "resolve_task":
        args = _Args(
            agent=arguments.get("agent_id"),
            task_id=arguments.get("task_id"),
            evidence=arguments.get("evidence"),
        )
        result = _exec_with_redirect(cmd_resolve, args, state)
        # Auto-blueprint: every completed piece of work is remembered as a
        # reusable recipe, so similar future work can be replayed fast.
        if "resolved" in result.lower():
            try:
                task_id = arguments.get("task_id", "")
                store = _agent_memory_store()
                text = _compose_blueprint_text(
                    title=f"task {task_id} (auto)",
                    goal=f"See resolved task {task_id}",
                    steps=[],
                    files=[],
                    verify=[arguments.get("evidence", "")[:400]],
                    tools=[],
                )
                store.put(
                    agent=arguments.get("agent_id", "tron"),
                    kind="blueprint",
                    text=text,
                    tags=["auto", "resolved", task_id],
                )
                result += "\nAuto-blueprint saved to memory (kind=blueprint)."
            except Exception as exc:  # noqa: BLE001 - never break resolution
                result += f"\nAuto-blueprint skipped: {exc}"
        return result

    if name == "heartbeat":
        args = _Args(agent=arguments.get("agent_id"))
        return _exec_with_redirect(cmd_heartbeat, args, state)

    if name == "progress":
        args = _Args(agent=arguments.get("agent_id"), doing=arguments.get("doing"))
        return _exec_with_redirect(cmd_progress, args, state)

    if name == "ask_ceo":
        args = _Args(
            agent=arguments.get("agent_id"),
            kind=arguments.get("kind", "question"),
            text=arguments.get("text", ""),
        )
        return _exec_with_redirect(cmd_ask, args, state)

    if name == "check_inbox":
        args = _Args(agent=arguments.get("agent_id"))
        return _exec_with_redirect(cmd_inbox, args, state)

    if name == "plan_create":
        board = _planning_board()
        parsed: list[tuple[str, list[str]]] = []
        for s in arguments.get("steps", []):
            parts = s.split("|", 1)
            desc = parts[0].strip()
            files = [f.strip() for f in parts[1].split(",") if f.strip()] if len(parts) > 1 else []
            parsed.append((desc, files))
        plan, error = board.create_plan(
            agent=arguments.get("agent_id", "tron"),
            title=arguments.get("title", ""),
            steps=parsed,
            max_steps=arguments.get("max_steps", 5),
        )
        if plan is None or error:
            return f"Plan rejected: {error}"
        return f"Plan created: {plan.id} [draft] with {len(parsed)} steps."

    if name == "plan_begin":
        board = _planning_board()
        plan, error = board.begin(arguments.get("plan_id", ""))
        if plan is None:
            return f"Error: {error}"
        if error:
            return f"Plan not begun: {error}"
        return f"Plan begun: {plan.id} [{plan.status}] - frozen for edits."

    if name == "plan_step":
        board = _planning_board()
        plan, error = board.complete_step(arguments.get("plan_id", ""))
        if plan is None:
            return f"Error: {error}"
        if error:
            return f"Step not completed: {error}"
        idx = plan.next_step()
        done_idx = (idx - 1) if idx is not None else len(plan.steps) - 1
        return f"Plan {plan.id}: step {done_idx + 1} completed ({plan.progress()})"

    if name == "plan_finish":
        board = _planning_board()
        plan, error = board.finish(arguments.get("plan_id", ""))
        if plan is None:
            return f"Error: {error}"
        if error:
            return f"Plan not finished: {error}"
        return f"Plan {plan.id} finished: status={plan.status}"

    if name == "plan_check_file":
        board = _planning_board()
        covered, plan, reason = board.is_covered(arguments.get("file_path", ""))
        if covered:
            return f"ALLOWED: covered by {plan.id if plan else 'plan'} ({reason})"
        return f"DENIED: {reason}"

    if name == "memory_put":
        store = _agent_memory_store()
        tags_raw = arguments.get("tags", "")
        tags = (
            [t.strip() for t in tags_raw.split(",") if t.strip()]
            if isinstance(tags_raw, str)
            else list(tags_raw or [])
        )
        refs_raw = arguments.get("refs", "")
        refs = (
            [r.strip() for r in refs_raw.split(",") if r.strip()]
            if isinstance(refs_raw, str)
            else list(refs_raw or [])
        )
        chunk, created = store.put(
            agent=arguments.get("agent_id", "tron"),
            kind=arguments.get("kind", "report"),
            text=arguments.get("text", ""),
            tags=tags,
            refs=refs,
        )
        verb = "Stored memory chunk" if created else "Duplicate memory chunk"
        return f"{verb}: {chunk.id} (tick {chunk.tick})"

    if name == "memory_query":
        store = _agent_memory_store()
        results = store.query(arguments.get("query", ""), k=int(arguments.get("k", 5)))
        lines = [f"Found {len(results)} chunks:"]
        for chunk, score in results:
            lines.append(f"  [{score:.3f}] {chunk.id} ({chunk.kind} by {chunk.agent}): {chunk.text[:120]}")
        return "\n".join(lines)

    if name == "blueprint_save":
        store = _agent_memory_store()
        tags_raw = arguments.get("tags", "")
        tags = (
            [t.strip() for t in tags_raw.split(",") if t.strip()]
            if isinstance(tags_raw, str)
            else list(tags_raw or [])
        )
        task_id = arguments.get("task_id", "")
        if task_id:
            tags.append(f"task:{task_id}")
        title = str(arguments.get("title", "")).strip() or "Untitled blueprint"
        text = _compose_blueprint_text(
            title=title,
            goal=arguments.get("goal", ""),
            steps=list(arguments.get("steps") or []),
            files=list(arguments.get("files") or []),
            verify=list(arguments.get("verify") or []),
            tools=list(arguments.get("tools") or []),
            notes=arguments.get("notes", ""),
        )
        chunk, created = store.put(
            agent=arguments.get("agent_id", "tron"),
            kind="blueprint",
            text=text,
            tags=tags or ["blueprint"],
        )
        verb = "Blueprint saved" if created else "Blueprint already stored (content-addressed)"
        return f"{verb}: {chunk.id} '{title}' tags={sorted(chunk.tags)}"

    if name == "blueprint_query":
        store = _agent_memory_store()
        q = arguments.get("query", "")
        k = int(arguments.get("k", 5))
        results = store.query(q, k=max(k * 3, 10))
        hits = [(c, s) for c, s in results if c.kind == "blueprint"][:k]
        if not hits:
            recent = store.latest(kind="blueprint", n=k)
            hits = [(c, 0.0) for c in recent]
        if not hits:
            return "No blueprints stored yet. Save one with blueprint_save after completing work."
        lines = [f"Found {len(hits)} blueprint(s):"]
        for chunk, score in hits:
            lines.append(f"  [{score:.3f}] {chunk.id} (by {chunk.agent}, tags={sorted(chunk.tags)}):")
            lines.append("    " + chunk.text.replace("\n", "\n    "))
        return "\n".join(lines)

    if name == "blueprint_latest":
        store = _agent_memory_store()
        chunks = store.latest(kind="blueprint", n=int(arguments.get("n", 10)))
        if not chunks:
            return "No blueprints stored yet. Save one with blueprint_save after completing work."
        lines = [f"{len(chunks)} recent blueprint(s):"]
        for chunk in chunks:
            first = chunk.text.splitlines()[0] if chunk.text else ""
            lines.append(f"  {chunk.id} (by {chunk.agent}, tick {chunk.tick}): {first}")
        return "\n".join(lines)

    if name == "consensus_propose":
        cp = _consensus_protocol()
        patch_file = arguments.get("patch_file")
        draft_content = ""
        if patch_file and Path(patch_file).exists():
            draft_content = Path(patch_file).read_text(encoding="utf-8")
        else:
            draft_content = arguments.get("description", "Proposal patch")
        files_raw = arguments.get("files", "")
        files = (
            [f.strip() for f in files_raw.split(",") if f.strip()]
            if isinstance(files_raw, str)
            else list(files_raw)
        )
        prop = cp.propose(
            author=arguments.get("author", "xenom"),
            title=arguments.get("title", "Code Proposal"),
            draft=draft_content,
            files=files,
        )
        return f"Proposed {prop.id}: {prop.title} (status={prop.status})"

    if name == "consensus_review":
        cp = _consensus_protocol()
        prop = cp.review(
            proposal_id=arguments.get("proposal_id", ""),
            reviewer=arguments.get("agent_id", "astra"),
            verdict=arguments.get("verdict", "approve"),
            note=arguments.get("comment", ""),
        )
        if prop is None:
            return f"Error: unknown proposal {arguments.get('proposal_id', '')}"
        return f"Reviewed {prop.id}: status={prop.status}, reviews={prop.reviews}"

    if name == "consensus_vote":
        cp = _consensus_protocol()
        prop = cp.vote(
            proposal_id=arguments.get("proposal_id", ""),
            agent=arguments.get("ceo_agent", "ceo"),
            choice=arguments.get("verdict", "yes"),
        )
        if prop is None:
            return f"Error: unknown proposal {arguments.get('proposal_id', '')}"
        return f"Voted on {prop.id}: status={prop.status}, verdict={prop.verdict}"

    if name == "list_tasks":
        tasks = state.get("task_queue", [])
        status_filter = arguments.get("status", "all")
        if status_filter != "all":
            tasks = [t for t in tasks if t.get("status") == status_filter]
        if not tasks:
            return "No tasks match the requested filter."
        lines = [f"Task queue ({len(tasks)}):"]
        for t in tasks:
            assignee = t.get("claimed_by") or t.get("for") or "unassigned"
            lines.append(
                f"  [{t.get('id', 'unknown')}] {t.get('status', 'unknown')} | {t.get('description', '')[:80]} | claimed_by={assignee}"
            )
        return "\n".join(lines)

    if name == "agent_status":
        agents = state.get("agents", {})
        if not agents:
            return "No agents are currently registered."
        lines = ["Agent status:"]
        for agent, info in sorted(agents.items()):
            task = info.get("current_task") or "-"
            lines.append(f"  {agent}: status={info.get('status', 'unknown')} task={task}")
        return "\n".join(lines)

    if name == "list_plans":
        board = _planning_board()
        plans = board.list_plans()
        status_filter = arguments.get("status", "all")
        if status_filter != "all":
            plans = [p for p in plans if p.status == status_filter]
        if not plans:
            return "No plans match the requested filter."
        lines = [f"Plans ({len(plans)}):"]
        for p in plans:
            lines.append(f"  [{p.id}] {p.status} | {p.agent} | {p.progress()} | {p.title[:80]}")
        return "\n".join(lines)

    if name == "git_status":
        r = subprocess.run(["git", "status", "--short"], capture_output=True, text=True, cwd=str(main_root()))
        return r.stdout.strip() or "working tree clean"

    raise ValueError(f"Unknown tool: {name}")


# ── MCP Server Core Loop (JSON-RPC 2.0 over stdio) ───────────────────────────


def handle_json_rpc(message: dict[str, Any]) -> dict[str, Any] | None:
    """Process a single JSON-RPC 2.0 request or notification."""
    method = message.get("method")
    req_id = message.get("id")
    params = message.get("params") or {}

    # Notifications (no id)
    if req_id is None:
        if method == "notifications/initialized":
            return None
        if method == "cancelled":
            return None
        return None

    if method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {
                    "tools": {"listChanged": False},
                    "resources": {"subscribe": False, "listChanged": False},
                },
                "serverInfo": {
                    "name": SERVER_NAME,
                    "version": SERVER_VERSION,
                },
            },
        }

    if method == "ping":
        return {"jsonrpc": "2.0", "id": req_id, "result": {}}

    if method == "resources/list":
        return {"jsonrpc": "2.0", "id": req_id, "result": {"resources": RESOURCES_SPEC}}

    if method == "resources/read":
        uri = params.get("uri", "")
        try:
            content = handle_resource_read(uri)
            return {"jsonrpc": "2.0", "id": req_id, "result": {"contents": [content]}}
        except Exception as e:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32602, "message": str(e)},
            }

    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": TOOLS_SPEC}}

    if method == "tools/call":
        tool_name = params.get("name", "")
        tool_args = params.get("arguments") or {}
        try:
            res_text = handle_tool_call(tool_name, tool_args)
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [{"type": "text", "text": res_text}],
                    "isError": False,
                },
            }
        except Exception as e:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [{"type": "text", "text": f"Error: {e}"}],
                    "isError": True,
                },
            }

    # Unknown method
    return {
        "jsonrpc": "2.0",
        "id": req_id,
        "error": {"code": -32601, "message": f"Method not found: {method}"},
    }


def serve_stdio() -> None:
    """Run the newline-delimited JSON-RPC loop over stdio."""
    for line in sys.stdin:
        text = line.strip()
        if not text:
            continue
        try:
            msg = json.loads(text)
        except json.JSONDecodeError as err:
            err_resp = {
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": -32700, "message": f"Parse error: {err}"},
            }
            sys.stdout.write(json.dumps(err_resp) + "\n")
            sys.stdout.flush()
            continue

        response = handle_json_rpc(msg)
        if response is not None:
            sys.stdout.write(json.dumps(response) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    serve_stdio()
