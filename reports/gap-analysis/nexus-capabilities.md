# NEXUS Current Capabilities

**Source of truth:** Codebase audit of `src/nexus/` as of 2026-11-01.

## Architecture

| Capability | Status | Details |
|------------|--------|---------|
| Hexagonal (ports & adapters) | ✅ Enforced | CI import-linter verifies domain never imports infrastructure |
| Dependency injection container | ✅ | Single place (`infrastructure/di/container.py`) where concrete adapters are chosen |
| ReAct loop | ✅ Sequential | One tool call per turn, loop guard tracks `(tool_name, params_hash)` |
| Native tool calling | ✅ (partial) | `complete_with_tools()` wraps native provider calls back into ReAct envelope |
| Parallel memory retrieval | ✅ | `asyncio.gather()` for vector + graph recall |
| Parallel tool execution | ❌ | Sequential only; no `asyncio.gather` across multiple tool calls |
| Extended thinking / reasoning | ❌ | No chain-of-thought or thinking mode |
| Artifacts / interactive code | ❌ | Tool outputs only, no live preview or artifacts |
| Computer use / browser automation | ❌ | No screen, mouse, or keyboard control |

## LLM Providers

| Provider | Status | Model | Notes |
|----------|--------|-------|-------|
| NVIDIA NIM | ✅ | nemotron-3.5-lightning-30b-a3b, nemotron-3-ultra-550b-a55b | Live API, 120s timeout |
| OpenAI-compatible | ✅ | LM Studio, Ollama, local | `openai-compatible` provider |
| Routing | ⚠️ Disabled | `NEXUS_MODEL_ROUTING=0` | Router exists but disabled by default |
| Fallback on error | ⚠️ Simulated | `_simulated_response()` | NIM returns canned text on failure (being fixed) |

## Tools (20+ built-in)

| Category | Tools |
|----------|-------|
| Execution | `run_python`, `run_shell`, `pytest_runner` |
| Workspace | `read_file`, `write_file`, `edit_file`, `delete_file`, `create_directory`, `list_directory`, `find_files`, `grep`, `diff_text` |
| Research | `web_search`, `web_fetch`, `find_databases`, `query_database` |
| Git | `git_info`, `git_diff` |
| Utility | `calculator`, `hash_text`, `base64_encode`, `json_query`, `json_transform`, `current_datetime`, `system_info`, `http_request` |
| Perception | `multimodal_perception` (OCR, frame sampling, transcription) |
| Repository | `create_repository` (python-fastapi template scaffolding) |
| Coding | `project_scan`, `code_diagnostics`, `project_checks` |

## Memory Layer

| Component | Status | Details |
|-----------|--------|---------|
| Qdrant (vectors) | ✅ Adapter available | Semantic memory |
| Neo4j (graph) | ✅ Adapter available | Synaptic/concept graph |
| Redis (streams) | ✅ Adapter available | Event bus, short-term memory |
| In-memory fakes | ✅ | Full fake implementations for testing |

## Modern AI Platform

| Feature | Status |
|---------|--------|
| Runtime guardrails | ✅ PII/secret redaction, tool-bypass blocking, prompt-override detection |
| Hybrid context packing | ✅ MMR + RRF + citations, 1,200-token budget |
| Execution quality gate | ✅ Evidence, verification, repair, bounded repairs (max 3) |
| Quality feedback | ✅ Thumbs/star/category per `response_id` |
| Observability | ✅ Guardrail/feedback counters through metrics port |

## Subcortex (Background)

| Feature | Status |
|---------|--------|
| Entity synthesis | ✅ From conversation events |
| Pattern detection | ✅ Concept clustering |
| Dreaming (nightly cron) | ✅ 03:00 UTC, Fourier grid consolidation |
| GenerateToolUseCase | ✅ Synthesize + compile + register tools at runtime |
| SelfHealUseCase | ✅ Pytest-driven patch generation + consensus review |
| SwarmCoordinator | ✅ Multi-agent task fan-out |

## Infrastructure

| Feature | Status |
|---------|--------|
| SSRF guard | ✅ IP pinning, DNS rebinding protection, blocks private/metadata ranges |
| Fail-closed autonomy | ✅ Cryptographic action hashes (`tool:action:{sha256}`) |
| RBAC | ✅ Admin/User roles, 403 for unauthorized |
| Sandbox | ✅ Subprocess (dev), Docker (prod option) |
| Prometheus metrics | ✅ `/metrics` text exposition |
| Health/readiness probes | ✅ `/healthz`, `/readyz` |
| WebSocket telemetry | ✅ `/ws/telemetry` |
| Docker Compose | ✅ Redis, Neo4j, Qdrant, Celery |

## Workspace Continuity (New)

| Feature | Status |
|---------|--------|
| CurrentWorkspace entity | ✅ Tenant-scoped active workspace |
| WorkspaceRepository port + impl | ✅ File-backed JSON persistence |
| ReAct context injection | ✅ Workspace path injected into system prompt |
| Tool path fallback | ✅ `resolve_workspace_path()` uses workspace when path omitted |
| REST API | ✅ `GET/POST/DELETE /v1/workspace/current`, `GET /candidates`, `POST /auto-detect` |

## Missing: Evaluation / Comparison

| Feature | Status |
|---------|--------|
| Claude comparison eval | ❌ No comparative benchmarking |
| A/B testing framework | ❌ Cannot compare models side-by-side |
| Cost tracking | ❌ No token cost monitoring |
| Prompt versioning | ❌ Hardcoded `REACT_SYSTEM_PROMPT` |
| Golden eval dataset | ❌ No regression test set for model comparison |
