<div align="center">

# NEXUS • Autonomous Cognitive Architecture

### Dual-Loop Cortex/Subcortex • NVIDIA NIM Acceleration • Recursive Self-Evolution • CRDT State Sync

[![Python 3.11+](https://img.shields.io/badge/python-3.11+-blue.svg)](https://www.python.org/downloads/)
[![Node 22+](https://img.shields.io/badge/node-22+-green.svg)](https://nodejs.org/)
[![License: Apache 2.0](https://img.shields.io/badge/license-Apache%202.0-blue.svg)](LICENSE)
[![Tests: 735+ passing](https://img.shields.io/badge/tests-735%2B%20passing-brightgreen)](#testing)
[![Architecture: Hexagonal](https://img.shields.io/badge/architecture-hexagonal-orange)](#system-architecture)
[![CI](https://github.com/lolllll212/Nexus/actions/workflows/ci.yml/badge.svg)](https://github.com/lolllll212/Nexus/actions/workflows/ci.yml)

</div>

---

## Elevator Pitch

**NEXUS** is an autonomous AI cognitive operating system that merges high-velocity interactive reasoning (**The Cortex**) with continuous background memory consolidation and synthesis (**The Subcortex**). It features a strict hexagonal architecture (ports & adapters), 20+ built-in tools, recursive self-evolution via tool synthesis, and enterprise-grade security (SSRF guard, fail-closed autonomy, RBAC). Deploy locally with zero external dependencies or scale to production with Docker Compose (Redis, Neo4j, Qdrant, Celery).

---

## Overview

The system features four dedicated spatial operating modes and interconnected frontend experiences:
0. **PRIMARY WORKSPACE DASHBOARD (Light-Canvas Interface)**: The app's front door — a premium off-white (`#F9FAFB`) light-mode workspace with a fixed thin line-art navigation rail, the "Hi Nixtio, Ready to Achieve Great Things?" header, an animated onboarding hero (a friendly 3D robot companion, NIX-7, inside a floating translucent chat bubble), and a three-card feature matrix (Fast Start · orange geometric icon, Collaborate with Team · multi-colored collaborative grid, Planning · blue application calendar). The **Advanced System Cockpit** floats at the bottom: a dark graphite (`#0B0F19`) pill console with a textarea and four integrated action chips — **Deep Research** (`POST /api/research/execute`, dark-cyan border + background execution stream), **Make an Image** (`POST /api/workspace/image`, procedural art engine), **Search** (`POST /api/workspace/search`, unified multi-modal retrieval), and **Create music** (`POST /api/workspace/music`, generative WAV synthesis). While the server works, the console renders an active dual-layer cyan + violet pulse aura visualising the live `THINKING` / `STREAMING` states. The console also takes **whisper-flow voice input** (mic button; live Web Speech transcription with an amplitude-reactive flowing-ribbon canvas that breathes with your voice, and a real MediaRecorder → `POST /api/audio/stt` fallback) and **multimodal attachments** — images, video, audio and documents staged via picker, drag-and-drop or paste, then really uploaded (images/video/docs → `POST /api/multimodal/process`, audio → `POST /api/audio/stt`) with a rich perception dossier in the result sheet.
1. **LIVING KNOWLEDGE GRAPH (Tactical OS)**: A full-screen graphite/near-black operating canvas featuring a real-time D3 force-directed knowledge graph, 18 node categories, 5 major enterprise clusters, 3D isometric perspective projection, animated edge data streams, holographic tooltips, and an 11-action tactical context menu.
2. **WEB-BASED ANALYTICS DASHBOARD**: High-density widescreen command center with KPI telemetry matrix, synchronized compute/memory histograms, and autonomous agent swarm monitoring.
3. **MOBILE COMPACT COCKPIT UI**: High-velocity thumb-accessible mobile interface with 48px touch targets, quick-switch mode dock, and ambient readability.
4. **AUTONOMOUS DEEP RESEARCH MODE**: Multi-hop recursive research engine with directed claim trees, competing hypothesis branches, automated citation corroboration, and one-click graph ingestion.
5. **AUTONOMOUS WORKFLOW CANVAS**: Visual DAG step orchestrator with live status telemetry, execution logs, agent handoffs, and instant knowledge conversion.
6. **HEXAGONAL ARCHITECTURE VIEWER**: Interactive diagram of Ports & Adapters, showing strict domain isolation, adapter latencies, and communication protocols.
7. **AUTONOMOUS AGENT ORCHESTRATION LAYER**: Live telemetry HUD for 10 autonomous enterprise agents (Researcher, Coder, Planner, Browser, Vision, Data Analyst, Writer, Executor, Memory, Fact Checker) with status, tasks, models, tools, latencies, tokens, and animated inter-agent message bus.
8. **EXTERNAL INTEGRATION UNIVERSE**: Dedicated interface for 16 enterprise integrations (GitHub, Google Drive, Google Calendar, Slack, Discord, Notion, Jira, Linear, Gmail, Postgres, REST APIs, Webhooks, Ollama, OpenAI, Anthropic, Groq).
9. **NEXUS Coding & Research Studio**: A dedicated Claude-style coding environment featuring chain-of-thought `<thinking>` accordions, real-time tool execution cards, an isolated Python execution sandbox, interactive split-view artifacts, and GitHub/web research integration.

---

## NEXUS OS — Premium Workspace & Multi-Modal Cockpit

A light-mode product front door for the operating system, served buildless at
**`/workspace`** by the FastAPI backend: an off-white canvas dashboard (hero greeting,
3D robot companion, Fast Start / Collaborate with Team / Planning feature matrix,
today's runway, recent threads) with a floating **graphite console** pinned to the
bottom of the viewport.

The console is a real control surface, not a mockup — four chips map to four backend
routes and stream over SSE:

| Chip | Route | What the backend actually does |
|---|---|---|
| **Deep Research** | `/api/workspace/runs` → `deep_research` | Retrieves repository passages, grounds the briefing in citations, or streams from a live model when one is reachable |
| **Make an Image** | …`image` | Renders a deterministic 1200×860 vector poster server-side and returns a downloadable SVG |
| **Search** | …`search` | BM25-lite ranking across `docs/`, `README.md` and the sample notes, with per-passage match scores |
| **Create music** | …`music` | Maps the prompt to key/tempo/mood, then synthesizes a real 8-second WAV stem |

The `THINKING → STREAMING` state is driven by SSE frames landing on a single
`data-state` attribute, which lights the console's **dual-layer cyan + violet aura**,
ticks the execution steps, types the answer out and streams artifact cards. Works
fully offline (grounding engine + procedural renderer/synth) with every answer
labelled by provenance — `llm`, `local-grounding`, or `local-primer` — so nothing is
passed off as model output when no model ran.

```bash
python -m uvicorn nexus.infrastructure.api.main:app --host 127.0.0.1 --port 8000  # → http://127.0.0.1:8000/workspace
pytest tests/unit/test_workspace_cockpit.py -q     # 33 cockpit API tests
```

Details: [`docs/workspace-cockpit.md`](docs/workspace-cockpit.md).

---

## Design Philosophy: Four Visual Pillars & Three UI Varieties

NEXUS OS is engineered around four core visual pillars ensuring visual hierarchy, ergonomic scanning, and cognitive clarity across diverse computing environments:

### The Four Primary Visual Pillars
1. **Visual Pillar 1: Visual Hierarchy & Flow**:
   - Standardized priority pipeline directing the operator's eye to high-urgency system health data, active cognitive threads, and critical alerts.
   - High-contrast glowing typography (`text-cyan-400`, `text-emerald-400`, `text-amber-400`), prominent sizing scales, and layered translucent card framing (`bg-[#0a0f1d]/80` with fine cyber borders).
2. **Visual Pillar 2: Interface Consistency**:
   - Monospace font standardization (`font-mono`) across all system telemetry, CPU load, timestamps, memory metrics, and conversational streams.
   - Unified corner rounding geometry: `rounded-2xl` external containers, `rounded-xl` interior cards, and `rounded-lg` interactive control buttons.
   - Standardized hover and active state transitions (`transition-all duration-200`) across all buttons, tabs, and canvas nodes.
3. **Visual Pillar 3: Contrast & System States**:
   - Explicit machine state indicators communicating active neural cognition:
     - **IDLE**: Ambient cyan rhythmic pulsation.
     - **LISTENING**: High-sensitivity emerald acoustic ripple.
     - **THINKING**: High-frequency cyan and violet concentric spinning vortex.
     - **SPEAKING**: Dynamic golden amber oscillation with audio wave synchronization.
   - Dynamic task difficulty and severity color shifts (green &rarr; amber &rarr; crimson) for instant situational awareness.
4. **Visual Pillar 4: Scannable Spacing**:
   - Clean grid systems and strategic whitespace grouping related features to eliminate operational noise and prevent operator fatigue.
   - Contextual drawer and modal architecture ensuring advanced tools only populate the viewport when summoned.

### The Three UI Design Varieties
NEXUS OS adapts fluidly across three specialized interface varieties:

* **1. Tactical HUD (FUI - Future User Interface)**:
  - Deep obsidian base canvas (`#020408`) anchored by the central Arc Reactor Cybernetic Orb.
  - Three concentric telemetry rings (Inner Quantum Core, Synaptic Lattice, Outer Event Horizon) pulsing with real-time AI states.
  - Flanking telemetry columns displaying live CPU compute load, memory saturation, network packets, and active UTC/local clocks.
  - Monospace conversational terminal stream with direct microphone input and synchronized speech synthesis.
* **2. Web-Based Analytics Dashboard**:
  - High-density widescreen layout with modular sidebar paths and structured card boundaries.
  - **4-Column KPI Matrix**: Total Inferences (42.8k), Qdrant Memory Synapses (12.4k), Active Swarm Agents (10/10), and Subcortex Coherence (99.4%).
  - **Synchronized Telemetry Histograms**: Dual 24-step distribution bars tracking CPU load and memory pressure over time.
  - **Autonomous Agent Swarm Table**: Live telemetry for all 10 specialized agents showing active status, assigned tasks, token velocity, and foundation model bindings.
* **3. Mobile Application UI (Compact Thumb Cockpit)**:
  - High-velocity thumb ergonomics optimized for narrow mobile viewports.
  - 48px touch targets meeting strict mobile accessibility guidelines.
  - Bottom-docked quick-action thumb cockpit: Voice Cortex, Vision Scanner, Code Studio, Canvas, and UI Variety Switcher.
  - Crisp typography for ambient reading and single-tap mode transitions.

---

## Multimodal Fallback Perception Skill (Image & Video)

When connected to foundation models that lack native vision or video capabilities (such as text-only LLMs or local lightweight models), NEXUS autonomously invokes its built-in **`multimodal_perception`** skill:

* **Image Decomposition & OCR**:
  - Automatically loads and analyzes images using Pillow-based edge detection, color histogram extraction, and OCR text distillation.
  - Generates structured visual descriptions, reading text, signs, diagrams, and UI elements.
* **Video Frame Sampling & Scene Detection**:
  - Samples keyframes across video timestamps, performs scene transition detection, and summarizes visual progression over time.
  - Transcribes accompanying audio tracks and aligns them with keyframe visual timestamps.
* **Zero-Failure Context Injection**:
  - Synthesizes findings into structured `<visual_observation>` blocks injected directly into the ReAct reasoning loop, allowing text-only models to reason over images and videos with zero upstream errors.

---

## System Architecture

NEXUS enforces clean hexagonal separation where core domain entities are isolated from concrete infrastructure drivers:

```
┌──────────────────────────────────────────────────────────────────────────────────┐
│  INTERFACES & FRONTENDS                                                          │
│   J.A.R.V.I.S. Holographic Second Brain (React + D3)                             │
│   Claude-Style Coding & Artifacts Studio (React + Tailwind)                      │
│   REST API (/api/*, /v1/*)  &bull;  SSE Token Streaming  &bull;  WebSockets      │
├──────────────────────────────────────────────────────────────────────────────────┤
│  THE CORTEX (Conscious Loop)                                                     │
│   ProcessMessageUseCase  &bull;  ReAct Multi-Step Tool Chaining                  │
│   NVIDIA NIM Provider (Llama 3.3 70B &bull; Nemotron 70B &bull; Llama 3.1 8B)   │
│   20+ Built-In & Self-Generated Tools  &bull;  Subprocess / Docker Sandbox       │
├──────────────────────────────────────────────────────────────────────────────────┤
│  THE SUBCORTEX (Subconscious Loop & Self-Evolution)                              │
│   EntitySynthesis  &bull;  PatternDetection  &bull;  DreamSession (Nightly Cron) │
│   GenerateToolUseCase  &bull;  SelfHealUseCase  &bull;  SwarmCoordinator         │
│   Autonomous Deep Web Researcher &bull; Recursive Self-Evolution Engine          │
├──────────────────────────────────────────────────────────────────────────────────┤
│  PERSISTENCE & EVENT BUS ADAPTERS                                                │
│   Redis 7 (Event Streams, Quotas, Limits)  &bull;  Neo4j 5 (Synaptic Graph)      │
│   Qdrant (Quantized Vector Memory)         &bull;  Prometheus Observability      │
└──────────────────────────────────────────────────────────────────────────────────┘
```

---

## Core Capabilities

### 1. Dedicated Claude-Style Coding & Research Studio
* **Chain-of-Thought `<thinking>`**: Collapsible reasoning view detailing problem formulation, edge-case analysis, and tool planning before generating code.
* **Real-Time Tool Calling Cards**: Visual telemetry for `run_python`, `web_search`, `read_file`, and `git_info` invocations.
* **Claude Artifacts Split-View**:
  * **Code View**: Syntax-highlighted code editor with line counts and copy actions.
  * **Live Sandbox Output**: Direct execution in the Python sandbox with stdout, stderr, and timing metrics.
  * **HTML / Component Preview**: Sandboxed iframe for live web artifacts.
  * **Research Reports**: Synthesized intelligence dossiers with citations.
* **Prompt Templates**: Quick starters for LRU Cache, Asyncio Debugging, HNSW Vector Benchmarks, and GitHub PR generation.

### 2. Autonomous Deep Research with Recursive Self-Evolution
* **Multi-Site Web Crawler**: Crawls DuckDuckGo and verified technical documentation with automated boilerplate removal.
* **Recursive Self-Evolution ("How Can I Upgrade Myself?")**:
  * Reflects upon research findings to discover architectural gaps in its own codebase.
  * Formulates capability boosts and writes executable Python code for a synthesized tool.
  * One-click **Apply Self-Upgrade**: Compiles the tool into the active runtime `ToolRegistry`, binds an execution handler, and creates a dynamic node in the Second Brain knowledge graph.

### 3. Production Hardening & Observability
* **SSRF Guard (`ssrf.py`)**: Intercepts all outgoing crawler and HTTP requests, blocking loopback (`127.0.0.1`), cloud metadata (`169.254.169.254`), and private RFC 1918 subnets.
* **Prometheus Metrics (`/metrics`)**: Standard text exposition format reporting uptime, active tools, NIM status, graph entities, and request counts.
* **Live WebSocket Telemetry (`/ws/telemetry`)**: 2-second push stream delivering system pulses to connected HUDs.
* **Probes & Tracing**: Liveness (`/healthz`) and readiness (`/readyz`) supporting both `GET` and `HEAD` requests, with `X-Request-ID` correlation and `X-Response-Time-Ms` timing headers.

### 4. Four Main Spatial Operating Modes
* **Mode 1: Living Knowledge Graph (`GRAPH`)**:
  * Real-time Canvas & D3 force-directed knowledge graph with 18 node categories and 5 major enterprise clusters (Deep Research Lab, Claude Coding Studio, Cognitive Memory, Autonomous Workflows, Integration Universe).
  * **Tactical Controls**: `FIT`, `FOCUS`, `RESET`, `ZOOM (+/-)`, `LAYOUT (Force, Ring, Cluster, Radial)`, `TRACE`, `EXPAND`, `2D/3D`.
  * **3D Isometric View**: Perspective projection with elevation pillars, z-depth based on node importance, ground shadows, and perspective grid.
  * **Intelligent Right-Click Context Menu**:
    * `RESEARCH`: Deep Research Node
    * `TRACE CONNECTIONS`: High-intensity synaptic pulse tracing
    * `OPEN SOURCE`: View source document and citations
    * `ADD TO WORKFLOW`: Append to autonomous execution canvas
    * `CREATE TASK`: Decompose into actionable planner task
    * `ASK NEXUS`: Natural language query via Command Center
    * `SUMMARIZE`: Instant executive synthesis dossier
    * `MEMORIZE`: Subcortex Qdrant vector checkpointing
    * `EXECUTE`: Dispatch directly to Claude Coding Studio
    * `PIN / UNPIN`: Lock or release physics simulation coordinate
    * `FILTER`: Filter graph viewport by node category
  * **Compact Holographic Tooltip**: HUD-styled metadata card with category, confidence %, importance score, hub, source, and synapse counts.
* **Mode 2: Deep Research Mode (`RESEARCH`)**:
  * Visual multi-stage research pipeline: Query Formulation &rarr; Broad Crawl &rarr; Citation Graph &rarr; Contradiction Detection &rarr; Synthesis.
  * Competing hypothesis tree with empirical claim verification badges and real-time operational trace.
  * Direct "Inject Into Graph" artifact publisher.
* **Mode 3: Autonomous Workflow Canvas (`WORKFLOW`)**:
  * Step-by-step DAG pipeline execution view with real-time logs, duration metrics, agent assignments, and tool telemetry.
  * Interactive step inspection and dynamic "Export to Knowledge Universe" action.
* **Mode 4: Hexagonal Ports & Adapters Architecture (`ARCHITECTURE`)**:
  * Interactive architectural diagram showing Core Domain Entities isolated from Primary Adapters (REST, SSE, WebSockets, CLI) and Secondary Adapters (NVIDIA NIM, OpenAI, Anthropic, Qdrant, Neo4j, Redis, Sandboxes).
  * Live adapter ping latency, protocol inspection, and fault isolation telemetry.

### 5. Autonomous Agent Orchestration Layer (10 Enterprise Agents)
A multi-agent swarm architecture coordinating specialized autonomous agents over a shared message bus:
1. **Researcher Agent**: Multi-hop arXiv preprint crawling and paper extraction.
2. **Coder Agent**: Sandbox code generation, AST validation, and test repair.
3. **Planner Agent**: Hierarchical task decomposition and DAG dependency scheduling.
4. **Browser Agent**: Headless web crawling, DOM extraction, and SSRF security guard.
5. **Vision Agent**: MediaPipe gesture tracking, camera HUD reticles, and diagram parsing.
6. **Data Analyst Agent**: Fourier spatial grid analysis, vector clustering, and stats profiling.
7. **Writer Agent**: Executive synthesis dossiers, citation formatting, and LaTeX exports.
8. **Executor Agent**: Isolated Docker/cgroup sandbox container process execution.
9. **Memory Agent**: Subcortex Fourier grid indexing and Qdrant vector consolidation.
10. **Fact Checker Agent**: Cross-source empirical validation and contradiction scoring.

### 6. External Integration Universe (16 Enterprise Integrations)
A complete unified integration cockpit connecting NEXUS to the modern enterprise ecosystem:
* **Code & CI/CD**: GitHub Enterprise (repos, PRs, issues, webhooks)
* **Storage & Cloud**: Google Drive (docs, PDFs, spreadsheets)
* **Productivity & Issues**: Google Calendar, Notion, Jira, Linear
* **Communication**: Slack Enterprise, Discord Bot & Voice, Gmail Workspace
* **Databases & APIs**: PostgreSQL + pgvector, REST API Engine, HMAC Webhooks
* **Foundation LLMs**: Ollama (Air-gapped local execution), OpenAI API, Anthropic Claude (Extended Thinking), Groq (480+ t/s LPU), NVIDIA NIM (Llama 3.3 70B & Nemotron)

### 7. Real-Time Cortex vs. Subcortex Information Flow Ticker
A cybernetic telemetry ticker monitoring conscious ReAct thoughts alongside unconscious background operations:
* **`[CORTEX]` ReAct Engine & Thalamus Router**: Active reasoning steps, multi-modal perception routing, and tool execution.
* **`[SUBCORTEX]` Basal Ganglia & Amygdala**: Habit policy enforcement, emotional valence scoring, and safety validation.
* **`[SUBCORTEX]` Dreaming & Fourier Grid Cells**: Nightly memory consolidation, stale synapse pruning, and 6-fold spatial lattice routing.

### 8. Modern AI Platform Layer
* **Runtime Guardrails**: Deterministic input/output checks redact high-confidence secrets and PII, block direct secret-exfiltration and tool-bypass requests before the model runs, and flag prompt-override attempts without exposing matched values.
* **Hybrid Cited Context**: Semantic and graph memory candidates are fused with weighted reciprocal-rank fusion, deduplicated, diversified with MMR, and packed into a 1,200-token evidence budget with `[M1]`-style citations and source/rank provenance.
* **Elite Execution Engine**: Auto/Fast/Balanced/Deep/Max profiles adapt sampling, token budget, evidence requirements, and—on NVIDIA NIM Auto—fast/flagship/vision model routing. Provider-native tool calls are canonicalized through the same approval/audit path with textual ReAct fallback, then a deterministic quality gate checks evidence, calculations, constraints, formats, tool outcomes, and verification before a bounded repair pass. Chat responses expose `execution` and `quality` metadata; the goal is stronger grounded work than a raw single-pass prompt, not an unsupported claim of universal superiority over a frontier base model.
* **Closed-Loop Quality Feedback**: Every chat answer receives a `response_id`; users can submit thumbs/star/category feedback, while personal and admin-tenant summaries expose quality trends by category and model.
* **AI Observability**: Guardrail decision/finding counters and feedback counters flow through the existing metrics port. See [`docs/ai-platform.md`](docs/ai-platform.md).

---

## Registered Tool Matrix (20 Built-In Tools)

| Tool ID | Category | Description |
|---|---|---|
| `run_python` | Execution | Runs Python code inside the isolated sandbox |
| `run_shell` | Execution | Runs shell commands with output and exit code capture |
| `read_file` | Workspace | Reads file content with path normalization |
| `write_file` | Workspace | Creates or overwrites files with directory creation |
| `list_directory` | Workspace | Lists directory contents with sizes and file types |
| `grep` | Workspace | Regex search across codebase files |
| `diff_text` | Coding | Computes unified diffs between two code buffers |
| `web_search` | Research | DuckDuckGo search with SSRF validation |
| `web_fetch` | Research | Fetches and cleans webpage HTML content |
| `git_info` | Git | Extracts branch name, commit hash, and dirty status |
| `calculator` | Utility | Safe AST-based mathematical expression evaluator |
| `hash_text` | Utility | Cryptographic hashing (SHA-256, MD5, SHA-1) |
| `base64_encode` | Utility | Base64 string encoding |
| `json_query` | Utility | Extracts values from nested JSON structures |
| `json_transform` | Utility | Safe evaluation of Python expressions over JSON data |
| `current_datetime` | Utility | Returns UTC ISO timestamps and unix epoch |
| `system_info` | System | Reports CPU, memory, OS platform, and Python version |
| `http_request` | Network | Outgoing HTTP requests protected by SSRF guard |
| `find_databases` | Database | Scans workspace for SQLite and database files |
| `query_database` | Database | Executes read-only SQL queries against SQLite databases |
| `multimodal_perception` | Perception | Fallback OCR, frame sampling, and scene transcription for non-vision models |

---

## Cortex vs. Subcortex: Cost & Resource Profiling

NEXUS divides cognitive workload between two distinct engines:

| Engine | Component | Model Tier | Trigger | Cost Profile |
|---|---|---|---|---|
| **The Cortex** | Conscious ReAct Loop | Flagship (Llama 3.3 70B, GPT-4o) | User prompts, API requests | **Highest per-minute cost during active sessions** |
| **The Subcortex** | Entity Synthesis & Dreaming | Compact/Local (Llama 3.1 8B, Qwen 2.5) | Redis events, Celery Beat cron | **Highest background cumulative cost if unthrottled** |

### Detailed Analysis:
1. **Why the Cortex charges most during active work:**
   * Every step in an autonomous ReAct loop feeds the entire scratchpad history (system prompt, 20 tool schemas, retrieved episodic memories, scraped web HTML, and code diffs) back into the high-parameter model.
   * A single complex 5-step coding or research turn can consume **25,000 to 60,000 tokens**.
2. **Why the Subcortex can accumulate higher cumulative costs:**
   * The Subcortex runs asynchronously 24/7.
   * **Entity Synthesis** fires on every message event in the Redis bus.
   * **Nightly Dreaming (`03:00 UTC`)** iterates over the entire Qdrant vector memory and Neo4j concept graph to reweight edges, simulate counterfactual solutions, and prune stale nodes.
3. **Cost Optimization Best Practice:**
   Set `NEXUS_BACKGROUND_LLM_BASE_URL` to a free local endpoint (e.g. Ollama or LM Studio running an 8B model) and restrict `NEXUS_AUTONOMY_HOURLY_BUDGET=20` so background dreaming costs nothing.

---

## Quick Start Guide

### 1. Installation

```bash
# Clone and enter directory
cd Nexus

# Create the Python development environment
python3 -m venv .venv
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m pip install -e . --no-deps

# Install frontend dependencies for BOTH web surfaces
# (Workplace OS at / and standalone Chat UI at /chat.html)
cd web && npm ci && cd ..
```

For the full local-development workflow, see
[`docs/development.md`](docs/development.md).

### 2. Configuration

Create your environment configuration:

```bash
cp .env.example .env
```

The template ships a working local key (`sk-local-dev`) and `NEXUS_INFRA_BACKEND=memory`
for zero external services. Replace `NEXUS_API_KEYS` with your own keys before
any real deployment - auth is fail-closed (a request without a valid Bearer
token returns 401). Configure your LLM provider and backend:

```env
# Self-contained local mode (zero external database requirements)
NEXUS_INFRA_BACKEND=memory

# NVIDIA NIM Configuration
NVIDIA_API_KEY=nvapi-your-key-here
NEXUS_LLM_PROVIDER=nvidia
NEXUS_NIM_MODEL=meta/llama-3.3-70b-instruct
NEXUS_NIM_BASE_URL=https://integrate.api.nvidia.com/v1

# Security & CORS
NEXUS_CORS_ORIGINS=*
NEXUS_JSON_LOGS=true

# Modern AI guardrails + response feedback
NEXUS_AI_GUARDRAILS_ENABLED=true
NEXUS_AI_GUARDRAIL_REDACT_PII=true
NEXUS_AI_FEEDBACK_PATH=data/ai_feedback.json
NEXUS_AI_QUALITY_GATE_ENABLED=true
NEXUS_AI_NATIVE_TOOL_CALLING_ENABLED=true
NEXUS_AI_QUALITY_MAX_REPAIRS=3
NEXUS_AI_DEFAULT_EFFORT=auto
```

### 3. Preflight Check

Verify the environment is ready in one command (Python, package import, `.env`,
API keys, LLM reachability, sandbox backend, and infra mode):

```bash
python scripts/preflight.py           # human-readable report
python scripts/preflight.py --json    # machine-readable, exits 1 on failure
python scripts/preflight.py --strict  # treat warnings as failures
```

### 4. Launch Services

Recommended one-command development stack (API + IDE bridge + Vite):

```bash
bash scripts/dev.sh --setup   # first run only: creates .venv and web deps
bash scripts/dev.sh           # later runs
```

Or start services manually. Start the conscious API engine (FastAPI / Cortex
& Second Brain fallback):

```bash
PYTHONPATH=src .venv/bin/python -m uvicorn nexus.infrastructure.api.main:app --host 0.0.0.0 --port 8000
```

Start the IDE bridge used by live workspace/swarm views:

```bash
NEXUS_BRIDGE_TOKEN=bridge-test-token .venv/bin/python scripts/ide_bridge.py --port 8765 --poll 5
```

Start the Vite development frontend. The same dev server serves two separate
entries: Workplace OS at `/` and the standalone Chat UI at `/chat.html`:

```bash
VITE_BRIDGE_TOKEN=bridge-test-token npm run dev --prefix web -- --host 0.0.0.0 --port 3000
```

Hand-gesture tracking runs client-side in `web/src/workers/gesture.worker.ts` alongside
the `SpatialArenaViewport` tab in ARTEX Lab (no standalone Python `:4890` server needed).

### 5. Access Interfaces & Ports

* **Workplace OS Frontend (`Port 3000`)**: `http://localhost:3000/`
  * **Tactical HUD (FUI)**: Arc Reactor orb, telemetry flanks, and voice cortex
  * **Analytics Dashboard**: `http://localhost:3000/` (select `ANALYTICS` in top bar)
  * **Claude Coding & Research Studio**: press <kbd>C</kbd> inside Workplace OS
  * **Spatial Arena & Gesture Cockpit**: open **ARTEX Lab → Spatial Arena**
  * **Mobile Cockpit**: Automatically active on mobile viewports (< 768px) with 48px touch targets
* **Standalone Nexus Chat UI (`Port 3000`)**: `http://localhost:3000/chat.html`
  * Separate Vite entry/controller from Workplace OS; use this for the
    Claude-style chat, model changer, tools/files, repositories, voice, and
    backend history.
* **Unified Cortex Kernel API & Documentation (`Port 8000`)**: `http://localhost:8000/docs`
  * **Workspace OS Cockpit**: `http://localhost:8000/workspace`
  * **Multiplexed Kernel WebSocket**: `ws://localhost:8000/ws/kernel`
  * **Prometheus Metrics**: `http://localhost:8000/metrics`
  * **Health & Readiness**: `http://localhost:8000/healthz` and `/readyz`

### v3.0 Cognitive & Embodied Architecture Highlights

* **Unified `:8000` FastAPI Kernel & `/ws/kernel` RPC Bus**: All cockpit, chat, ARTEX, memory, and spatial control planes share one FastAPI ASGI app (`nexus.infrastructure.api.main:app`) with zero split-brain servers, and observability/search configs live under [`infra/`](infra/).
* **DAG Cortex & Arena Paging (`domain/cortex_v3/`)**: Adaptive `<dag_plan>` parallel wave execution (`asyncio.TaskGroup`), `sha256:` `ArtifactArena` context paging via `<artifact_ref />` + `read_artifact_page`, and the 4-tier VRAM-aware `TieredComputeArbiter`.
* **Challenger-Gated Self-Evolution (`domain/evolution/`)**: Fail-closed `CapabilityManifest` + AST taint/fuzz `run_challenger_gate()` + `SkillLineageLedger` before registering synthesized tools in `/v1/tools/generate` and `/api/research/apply-upgrade`.
* **HLC CRDT & Temporal Subcortex (`domain/subcortex_v3/`, `domain/swarm_mesh/`)**: `CrdtBlackboard` unified with `HybridLogicalClock` envelopes and `CognitiveWal` replay, plus `TemporalHypergraph` (`SUPERSEDES`/`CONTRADICTS`/`CORROBORATES` edges) backed by `JsonlTemporalStore` and optional Neo4j.
* **Zero-Dependency C99 `native/nexus_world` Spatial Engine**: Strict C99 shared library bound via `ctypes` (`NativeSpatialArena` implementing `SpatialArenaPort` with pure-Python `DeterministicSpatialArena` fallback) and rendered live in `SpatialArenaViewport`.

---

## Production Deployment (Docker Compose)

For high-availability production environments with persistent storage:

```bash
# Launch Redis 7, Neo4j 5, Qdrant, Celery workers, Cortex, and Prometheus
docker compose -f docker-compose.prod.yml up -d --build
```

### Production Stack Components:
* **`nexus-cortex`**: Multi-worker Uvicorn API with container health checks.
* **`nexus-worker`**: Celery worker pool executing background research and tool generation.
* **`nexus-beat`**: Celery beat dreaming scheduler (03:00 UTC).
* **`redis`**: Persistent AOF cache and event bus with 2GB RAM limits.
* **`neo4j`**: Synaptic graph database with APOC plugins and tuned heap limits.
* **`qdrant`**: Vector memory cluster with scalar quantization.
* **`prometheus`**: Automated metrics scraper querying `nexus-cortex:8000/metrics`.

---

## API Reference

### Workspace OS (`/api/workspace/*`)

Powers both the authenticated React Workspace Dashboard and the buildless Screen 1/2
cockpit served at `/workspace` on the unified `:8000` FastAPI kernel (`src/nexus`, see
[`docs/workspace-cockpit.md`](docs/workspace-cockpit.md)).

| Endpoint | Method | Description |
|---|---|---|
| `/api/workspace/bootstrap` | GET | Live workspace state: personalised greeting, onboarding hero, feature-matrix cards, and system telemetry (uptime, agent roster, recent memories, NIM status) |
| `/api/workspace/search` | POST | Unified multi-modal search across episodic memory, knowledge-graph concepts, research history, and the multimodal corpus — merged and relevance-ranked |
| `/api/workspace/image` | POST | Deterministic procedural art synthesis (aurora / blueprint / horizon styles) seeded by the prompt hash; returns an SVG data URI + palette |
| `/api/workspace/music` | POST | Generative audio synthesis: key/scale selection by prompt mood, chord progression, arpeggios, bass, and percussion rendered to a 16-bit WAV data URI |

#### Workspace suite — six live light-mode views (React, `web/`)

The primary dashboard (`web/`, Vite dev on :3000 or the prebuilt bundle in
`frontend/`) ships its own light-mode versions of the OS's six power surfaces as
internal workspace routes — reachable from the fixed left nav rail, wired to the
live :8000 API, never navigating away to the legacy dark pages:

| Route | View | Live backend |
|---|---|---|
| **Knowledge Graph** | Full-d3 force graph of the Second Brain (hub filters, node inspector, focus/relink) — "Research this topic" hands the node to the cockpit in Deep Research mode | `GET /api/graph?limit=…` |
| **Deep Research** | Autonomous research workbench — run new queries, replay the full dossier (findings, concepts, corroborated sources) and browse prior history | `POST /api/research/execute` · `GET /api/research/history` |
| **Workflow Canvas** | Seeded workflow cards with animated step-by-step execution log replay and per-step service/status badges | `GET /api/workflows` · `POST /api/workflows/run/{id}` |
| **Architecture** | Hexagonal ports-and-adapters diagram where the adapter chips and route counts are read straight from the running API's own schema | `GET /openapi.json` |
| **Analytics** | Live counters, uptime, tool inventory, graph volume and component-health panel with auto-refreshing chips | `GET /api/system/telemetry` · `GET /v1/system/health` |
| **Agents** | Swarm roster (live registrations with a labelled standby fallback), real agent commissioning form, and a mesh-bus activity simulation | `GET /v1/agents` · `POST /v1/agents` |

Every view degrades honestly: when an endpoint is unreachable the surface shows
an offline chip plus fallback data instead of dead widgets.

The cockpit itself is multi-modal on the input side too:

| Input | Route | What actually happens |
|---|---|---|
| **Voice (whisper flow)** | `POST /api/audio/stt` | Mic button opens a Web Audio analyser that drives an amplitude-reactive flowing-ribbon canvas while Web Speech Recognition streams live interim text into the console; where recognition is unavailable, a MediaRecorder captures a real audio blob and uploads it to the server-side transcriber |
| **Image / video attachments** | `POST /api/multimodal/process` | Real multipart upload to the perception bridge — Pillow-derived dimensions, quantized palette, luminance/contrast, extracted text and scene entities (images) or a keyframe timeline (video), answered by the LLM with an offline fallback |
| **Audio attachments** | `POST /api/audio/stt` | Uploaded to the Whisper-1 transcriber; the transcript, confidence and engine land in the result sheet |
| **Documents (.txt/.md/.csv/.json/.pdf)** | `POST /api/multimodal/process` | Uploaded and run through the bridge's byte-level text extraction heuristic — real file content surfaces in the extracted-text chips |

Attachments stage as preview chips (thumbnails for images/video, icons for the
rest), arrive via the picker, drag-and-drop or clipboard paste, and the typed
question is forwarded to the bridge as the analysis question.

### Coding & Research Studio (`/api/coding/*`)

| Endpoint | Method | Description |
|---|---|---|
| `/api/coding/chat` | POST | Conversational coding with ReAct tool chaining and artifacts |
| `/api/coding/execute` | POST | Executes Python code in the sandbox runner |
| `/api/coding/test-runner` | POST | Runs unit test suites and reports assertion outcomes |
| `/api/coding/templates` | GET | Returns preset coding, algorithm, and research templates |

### Autonomous Deep Research (`/api/research/*`)

| Endpoint | Method | Description |
|---|---|---|
| `/api/research/execute` | POST | Crawls websites, extracts text, and generates self-evolution analysis |
| `/api/research/apply-upgrade` | POST | Registers synthesized tool into ToolRegistry and Second Brain |
| `/api/research/history` | GET | Returns past research dossiers |

### NVIDIA NIM Cortex (`/api/nim/*`)

| Endpoint | Method | Description |
|---|---|---|
| `/api/nim/status` | GET | Current NIM connection status and active model |
| `/api/nim/models` | GET | List available NIM foundation models |
| `/api/nim/chat` | POST | Direct query to NVIDIA NIM LLM |
| `/api/nim/chat/stream` | POST | Server-Sent Events (SSE) token-by-token streaming |
| `/api/nim/configure` | POST | Dynamically update NIM API key or active model |

### Modern AI Platform (`/api/ai/*`)

`POST /v1/chat` accepts an `effort` selection and returns `response_id`, safe
`guardrail` metadata, `context_sources`, `execution`, and `quality`; SSE
clients receive the resolved effort up front, optional `quality_repair`
progress, and the same settled metadata in a `metadata` frame before `done`.
`GET /api/models` also publishes execution discovery metadata for the model
and effort controls.

| Endpoint | Method | Description |
|---|---|---|
| `/api/ai/capabilities` | GET | Enabled guardrail, hybrid-context, execution-quality, feedback, and metric features |
| `/api/ai/feedback` | POST | Create or update the caller's thumbs/star/category feedback for one `response_id` |
| `/api/ai/feedback` | GET | List only the caller's feedback records |
| `/api/ai/feedback/summary` | GET | Caller's quality totals, category mix, and per-model positive rates |
| `/api/ai/quality` | GET | Admin-only aggregate tenant quality summary (no comments or user IDs) |

### Telemetry & Observability

| Endpoint | Method | Description |
|---|---|---|
| `/healthz` | GET, HEAD | Lightweight liveness probe |
| `/readyz` | GET, HEAD | Deep dependency readiness probe |
| `/metrics` | GET | Prometheus text exposition format |
| `/ws/telemetry` | WebSocket | Real-time push stream for HUD telemetry |
| `/api/system/telemetry` | GET | JSON telemetry summary for HUD gauges |

---

## Testing & Security Hardening

NEXUS includes a 735+ test suite covering unit operations, production hardening, real-world algorithmic problems, and self-evolution:

```bash
# Run full unit test suite
pytest tests/unit/ -k "not test_neo4j and not test_qdrant and not test_inmemory_backend" -v

# Run golden-set and dreaming Fourier evaluation harness
pytest tests/eval/ -v

# Run security audit hardening tests (SSRF, AST escape, command hashes, path confinement)
pytest tests/unit/test_security_audit_hardening.py -v

# Run role-based route authentication and admin authorization tests
pytest tests/unit/test_route_authentication.py -v

# Run modern AI guardrail, context-packing, feedback, and API tests
pytest tests/unit/test_modern_ai_platform.py -v

# Run adaptive effort, native-tool fallback, answer-quality, and eval-gate tests
pytest tests/unit/test_execution_quality.py tests/eval/test_eval_gate.py -v

# Run real-world coding assistant and sandbox tests
pytest tests/unit/test_coding_assistant_real_world.py -v

# Run recursive self-evolution tests
pytest tests/unit/test_self_evolution_research.py -v

# Run production hardening tests (SSRF IP pinning, metrics, probes, webhooks)
pytest tests/unit/test_production_hardening.py -v
```

### Security Architecture & Auditing Controls

1. **Fail-Closed Autonomous Execution Gate**:
   - `run_shell` and `write_file` strictly require approval policies. When no policy is configured, execution immediately fails closed.
   - Approvals are cryptographically keyed on SHA-256 command and path hashes (`tool:run_shell:{cmd_hash}`) rather than broad per-tool authorizations.
   - Tenant and actor identities are strictly pulled from request/session context (`set_execution_context`), preventing prompt injection attacks from overriding security identities.
2. **Scrubbed Sandbox Shell Execution**:
   - Shell commands execute in a clean environment where host environment variables, tokens, and API keys are completely stripped.
3. **Database Confinement & Read-Only Enforcement**:
   - SQLite queries are strictly confined to the workspace root via `resolve_confined_path(..., must_exist=True)` and opened in read-only mode (`mode=ro`).
   - Write operations (`INSERT`, `UPDATE`, `DELETE`, `DROP`, `ALTER`, `CREATE`, `ATTACH`, `DETACH`) are permanently blocked.
   - Network databases (PostgreSQL, MySQL, Redis) enforce an allowlisted host policy (`NEXUS_ALLOWED_DB_HOSTS`) and resolve credentials from secure environment/vault variables.
4. **SSRF Guard with IP Pinning**:
   - URLs are validated against private, loopback, and cloud metadata ranges (`169.254.169.254`, `100.100.100.200`, `metadata.google.internal`).
   - The resolved IP address is pinned on connection to eliminate DNS rebinding (TOCTOU) attacks.
5. **Secrets & Keys Denylist**:
   - `resolve_confined_path` and `_grep` reject access to `.env*`, `*.pem`, `*.key`, `id_rsa*`, `.git/config`, `credentials*`, and `secrets.json`.
6. **Agent Loop Reliability & Prompt Injection Delimiters**:
   - Tool calls are parsed before checking for final answer, preventing accidental termination.
   - Loop guard tracks `(tool_name, params_hash)` rather than raw tool names.
   - Tool observation outputs are enclosed in `<tool_output>` untrusted data boundaries with anti-prompt-injection directives.
   - Dynamic tool catalogs in error feedback allow autonomous model self-correction.
7. **Admin RBAC Enforcement**:
   - Administrative endpoints (`/v1/system/dream`, `/v1/system/self-heal`, `/v1/tools/generate`, `/api/nim/configure`, `/api/research/apply-upgrade`, `/v1/goals/approvals/grant`) require verified `Role.ADMIN` credentials, rejecting standard users with `403 Forbidden`.

---

## License

Apache 2.0 © 2026 NEXUS contributors.
