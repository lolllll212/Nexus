# MCP Server

NEXUS speaks **standard MCP (JSON-RPC 2.0 over stdio, protocolVersion
`2024-11-05`)** — any MCP client (VS Code Copilot, Antigravity, opencode)
connects natively with zero copy-paste. The server is `scripts/nexus_mcp.py`,
and it is wired in `.vscode/mcp.json` + `.agent/mcp_config.json` (and
`opencode.json`) as `python scripts/nexus_mcp.py`.

## What it gives an MCP client

### Resources (read)

- `nexus://tasks/pending` — the ticket queue
- `nexus://state/current` — git + agents
- `nexus://board/plans` — the plan-first gate's drafts
- `nexus://board/consensus` — consensus proposals and verdicts
- `nexus://memory/recent` — the content-addressable agent memory

### Tools (the blackboard pattern)

24 coordination tools: `next_task(agent_id)` — capability-based auto-pick;
`claim_task`, `resolve_task(evidence)`, `heartbeat`, `progress`, `ask_ceo`,
`check_inbox`; the plan-first gate as tools —
`plan_create` / `plan_begin` / `plan_step` / `plan_finish` / `plan_check_file`;
`memory_put` / `memory_query`; `blueprint_save` / `blueprint_query` /
`blueprint_latest`; `consensus_propose` / `consensus_review` /
`consensus_vote`; `list_tasks`, `agent_status`, `list_plans`; and `git_status`.

### Tools (the NEXUS backend itself)

4 more tools drive the running backend, so an MCP client can use the actual
brain rather than just the coordination blackboard:

| Tool | Calls | What it is for |
|---|---|---|
| `nexus_chat(message, session_id?)` | `POST /v1/chat` | A full conscious-loop turn. NEXUS reasons, calls its own tools, and answers. |
| `nexus_web_search(query, max_results?)` | `POST /v1/tools/execute` | The private self-hosted SearXNG instance — no paid search API. |
| `nexus_memory_search(query, limit?)` | `GET /v1/memory/search` | What NEXUS's memory graph knows about a topic. |
| `nexus_status()` | `GET /v1/system/health` | Is the backend up, and how many tools did it load? |

These talk to the backend over HTTP rather than loading a second copy of the
container (and a second LLM client) into the stdio process. Two knobs control
the target — `NEXUS_API_URL` (default `http://127.0.0.1:8000`) and
`NEXUS_API_KEY` (default `sk-local-dev`, the local development key; it must
match a key in `NEXUS_API_KEYS`).

**The backend must be running** for these four to answer. The coordination
tools work without it:

```powershell
python -m uvicorn nexus.infrastructure.api.main:app --host 127.0.0.1 --port 8000
```

## Claude Desktop

Claude Desktop speaks MCP over stdio and reads its server list from
`%APPDATA%\Claude\claude_desktop_config.json`. The installer writes that file
without touching any other server already configured there:

```powershell
.\scripts\install_claude_desktop_mcp.ps1 -Verify
```

It points Claude Desktop at this checkout's `scripts\nexus_mcp.py` using an
**absolute Python path** — Claude Desktop spawns the server without a login
shell, so a bare `python` is not always resolvable. `-Verify` runs a real
`initialize` handshake afterwards and prints `VERIFY OK`.

The resulting entry (the `env` block also carries the Windows essentials —
`SystemRoot` and friends — because Python needs them to import `asyncio`):

```json
{
  "mcpServers": {
    "nexus": {
      "command": "C:\\Users\\ashut\\AppData\\Local\\Programs\\Python\\Python311\\python.exe",
      "args": ["C:\\Users\\ashut\\nexus\\scripts\\nexus_mcp.py"],
      "env": {
        "NEXUS_API_URL": "http://127.0.0.1:8000",
        "NEXUS_API_KEY": "sk-local-dev",
        "SystemRoot": "C:\\Windows"
      }
    }
  }
}
```

Restart Claude Desktop afterwards — it reads the config at start-up.

Claude Code uses the same server and needs no config file:

```powershell
claude mcp add nexus -- <python> "C:\Users\ashut\nexus\scripts\nexus_mcp.py"
```

`claude mcp list` then reports `nexus: ... ✔ Connected`.

**Troubleshooting**

- *Claude Desktop shows no NEXUS tools* — restart it after running the
  installer, and check the config file is valid JSON.
- *`NEXUS backend is not reachable`* — the backend is down. Start it (command
  above); the message says so explicitly.
- *The server dies at start-up* — run it by hand to see the error:
  `python scripts\nexus_mcp.py`. It prints one JSON line per request on
  stdout, and **nothing else may be printed there**.
- *`OSError: [WinError 10106] The requested service provider could not be
  loaded or initialized`* — the server was started without `SystemRoot`.
  Python resolves the Winsock extension `_overlapped` through
  `%SystemRoot%\System32` when it imports `asyncio`, so without that variable
  the server dies before it can answer a single request. The installer copies
  `SystemRoot` (and the other Windows essentials) into the config's `env`
  block for exactly this reason; hand-written configs must do the same.

## CRITICAL: stdout is the protocol channel

Every reuse of an `agent_comm` command function inside the server must be
wrapped in `contextlib.redirect_stdout` — a bare `print` corrupts the JSON-RPC
stream and the client sees garbage. Reuse the real APIs instead of shelling
out: `PlanningBoard.list_plans()`, `AgentMemoryStore.latest(n=)`,
`store.put()` (returns `(chunk, created)`), `board.begin/finish/complete_step`
(return `(plan, error)`), `cp.review(...)`, `cp.vote(...)`.

Malformed JSON, unknown methods and bad arguments return JSON-RPC errors
(`-32700`, `-32601`, `-32602`) — the server never crashes mid-stream.

## Hermetic tests

`tests/unit/test_nexus_mcp.py` — a subprocess round-trip covering the
handshake, the full tools list, resources, `next_task`, and the three error
codes, plus unit tests for the JSON-RPC handler, the plan lifecycle, the
memory/consensus tools and the four backend tools (each with the HTTP call
stubbed, so no server is needed). Verified end-to-end: the handshake returns
protocolVersion `2024-11-05` and `tools/list` returns all 28 tools.

## Enabling it

Already wired in all three apps — VS Code Copilot (`.vscode/mcp.json`),
Antigravity (`.agent/mcp_config.json`) and opencode (`opencode.json`), each
pointing at `python scripts/nexus_mcp.py`. Claude Desktop is configured by
`scripts/install_claude_desktop_mcp.ps1` (see above). If a client shows no
NEXUS tools, check the server is reachable and that no other process is
holding stdout.
