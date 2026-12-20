# NEXUS

A new kind of AI brain - dual-loop architecture with subconscious synthesis,
dreaming, and self-evolution.

## What NEXUS Is

NEXUS is not a chatbot wrapper. It is a cerebral architecture with two loops:

- **The conscious loop** (`/v1/chat`) - a ReAct reasoning engine with tool use,
  multimodal I/O (vision + speech), session-level emotional state, runtime
  AI guardrails, cited hybrid memory context (vector + graph), adaptive
  execution effort, native-tool fallback, and verified final-answer quality.
- **The subconscious loop** - asynchronous synthesis, pattern detection,
  autonomic self-healing, nocturnal dreaming, conscious goal pursuit, and
  multi-agent swarms.

The two loops communicate over an event bus. The cortex never blocks on the
subcortex; the subcortex reshapes memory, tools, and strategies overnight.

## Getting Started

```bash
pip install -e ".[dev]"
uvicorn nexus.infrastructure.api.main:app --host 127.0.0.1 --port 8000 --reload
```

Then:

- `POST /v1/chat` - talk to the conscious engine
- `POST /v1/chat/stream` - watch it think, event by event (SSE)
- `POST /v1/chat/completions` - the same brain, OpenAI-compatible, for any
  OpenAI client (see [NEXUS as an API](api.md))
- `GET /api/ai/capabilities` - inspect guardrail, context, execution-quality, and feedback features
- `POST /api/ai/feedback` - rate a response by its returned `response_id`
- `GET /dashboard` - the live brain dashboard
- `POST /v1/system/dream` - trigger a dreaming cycle
- `POST /v1/swarms/{id}/run` - fan a task out to a swarm

### The `nexus` CLI (PyPI package)

```bash
nexus serve                  # run the server (uvicorn)
nexus dream                  # run a dreaming cycle, print the report
nexus dream --local          # same, but fully in-process (no Docker needed)
nexus eval                   # golden-set eval vs live LLM (see eval/README)
nexus backup                 # snapshot Qdrant + dump Neo4j (see Backup & DR)
nexus train <add|search|...> # coding-training data CLI
```

## Architecture Docs

- [Dual-Loop Architecture](dual-loop.md) - the conscious/subconscious split
- [Clean Architecture & Dependency Rule](clean-architecture.md) - layering
  enforced by tests
- [Memory System](memory.md) - synaptic graph + vector + working memory
- [Modern AI Platform](ai-platform.md) - runtime guardrails, hybrid RRF/MMR
  context packing with citations, adaptive effort/native tools/answer repair,
  response feedback, and quality metrics
- [Dreaming Pipeline](dreaming.md) - the 4-phase overnight cycle
- [Self-Evolution](self-evolution.md) - dynamic tool generation
- [Autonomous Goals](autonomous-goals.md) - P2 budget/approval/audit guardrails
- [Swarm](swarm.md) - P4 multi-agent leader/worker orchestration
- [Backup & DR](backup-dr.md) - snapshots, retention, and restore runbook
- [Upgrade Spaces](upgrade-spaces.md) - the 10-space autonomous-operation plan,
  status, and how to enable each landed space
- [NEXUS as an API](api.md) - the OpenAI-compatible surface: point any
  OpenAI client at `/v1/chat/completions` and get the conscious loop
- [MCP Server](mcp.md) - standard JSON-RPC 2.0 over stdio; 28 tools + 5
  resources for any MCP client
- [REA (Reverse Engineer Anything)](rea.md) - vendored reverse-engineering MCP
  server under `vendor/rea/`, built and registered alongside `nexus`
- [Fast Tool Execution](fast-tool-execution.md) - warm-worker Rust execution
  daemon (`nexus-fast-exec`) and optional C helper
- [NexusScript DSL & VM](nexus-script.md) - deterministic capability-metered
  bytecode VM, `.nxb` binary format, and replay traces
- [Cognitive WAL](cognitive-wal.md) - proof-carrying append-only memory log with
  Merkle inclusion proofs and time-travel replay
- [Swarm Mesh Protocol](swarm-mesh.md) - LWW CRDT blackboard and signed,
  attenuated capability delegation tickets
- [Hybrid Vector + Graph Kernel](hybrid-kernel.md) - Rust CSR k-hop graph and
  cosine top-k kernel with pure-Python fallback
- [RL Training](training.md) - how to train the framework: hard-question
  corpus, tool-grounded rounds, judge, reward store, and day-by-day stats
- [Voice Architecture](voice.md) - how NEXUS listens and speaks: Web Speech
  API input, natural-voice output, and the speakable-text sanitizer
- [Workspace Cockpit](workspace-cockpit.md) - the light-mode workspace UI:
  six live views, whisper-flow voice input, and the multi-modal query cockpit
- [Security & Secrets](security.md) - auth, secret stores, SSRF, sandbox, path
  confinement, and container hardening
- [Deployment](deploy.md) - Railway (backend) and Vercel (frontend) runbook,
  env vars, and rollback
- [Self-Hosted Search (SearXNG)](SEARXNG_SETUP.md) - run the private
  metasearch backend that `web_search` prefers, and wire `SEARXNG_URL`
- [Architecture Map](architecture-map.md) - every port and the adapter the DI
  container binds to it, plus every ops env var
- [Agent Onboarding](agent-onboarding.md) - read this before your first change
- [Development Guide](development.md) - one-command local stack, the separated
  Workplace OS and Chat entries, and day-to-day verification commands
- [Multi-Agent Coordination](AGENT_COORDINATION.md) - who owns which directory,
  and how handoffs work

The architecture map is not maintained by hand: it is cross-checked against
`di/container.py` by `tests/eval/test_architecture_map.py`, and the links on
every page in this directory are checked by `tests/eval/test_docs_integrity.py`.
If you change a binding, change the map in the same commit or CI will say so.

## Ops

- `NEXUS_INFRA_BACKEND=memory` — offline/in-memory backend (dreaming + evals without Docker).
- `NEXUS_QUOTA_CHAT_PER_DAY`, `NEXUS_QUOTA_TOOL_GEN_PER_DAY`, `NEXUS_QUOTA_MEMORIES_PER_DAY` — per-tenant daily quotas (0 = unlimited); `NEXUS_GOALS_MAX_ACTIVE` caps active goals.
- `NEXUS_AI_GUARDRAILS_ENABLED`, `NEXUS_AI_GUARDRAIL_REDACT_PII`, and `NEXUS_AI_FEEDBACK_PATH` — configure the modern AI guardrail and feedback layer.
- `NEXUS_AI_QUALITY_GATE_ENABLED`, `NEXUS_AI_NATIVE_TOOL_CALLING_ENABLED`, `NEXUS_AI_QUALITY_MAX_REPAIRS`, and `NEXUS_AI_DEFAULT_EFFORT` — configure adaptive effort, provider-native tools, and bounded answer repair.

## Multi-modal I/O (P3)

`/v1/chat` accepts images and audio and can reply in speech:

- **Vision**: `image_urls: ["https://.../a.png"]` attach as OpenAI content blocks.
- **Audio in**: `audio: "data:audio/mpeg;base64,..."` is transcribed via Whisper.
- **Audio out**: `voice: "nova"` synthesizes the response to an `audio` data URI.

## Swarm (P4)

Multi-agent orchestration over the same brain - register agents with persona
prompts and tool allowlists, name a leader + workers, and run them:

- **Agents**: `POST /v1/agents` registers a persona with its own `system_prompt`
  and a `tools` allowlist (empty = all tools).
- **Swarms**: `POST /v1/swarms` names a leader + workers (all in the tenant).
  `POST /v1/swarms/{id}/run` fans the task out to active workers (bounded by
  `NEXUS_SWARM_MAX_WORKERS`), then the leader synthesizes the final answer.
- **Dashboard**: `GET /v1/memory/graph` renders the synaptic knowledge graph;
  `GET /v1/system/dreams` and `GET /v1/swarms/runs` surface recent activity.