# Remediation Plan: NEXUS vs Claude Gap Closure

**Based on:** `reports/gap-analysis/gaps-and-priorities.md`
**Approach:** Address P0 gaps first (sequential delivery), then P1, then P2. Each phase includes success criteria.

---

## Phase 1: P0 — Critical Gaps (Weeks 1-6)

### 1.1 Parallel Tool Execution

**Goal:** Enable multiple independent tool calls in a single ReAct turn.

**Changes:**
- `src/nexus/application/cortex/process_message.py` — Modify `_complete_react_turn` to detect multiple `TOOL_CALL:` markers in reasoning and execute them with `asyncio.gather`
- `src/nexus/infrastructure/adapters/execution/extended_tools.py` — Ensure all mutating tools handle concurrent execution safely (file locks for write operations)
- `src/nexus/domain/ports/tool_registry.py` — Add `execute_parallel()` method to `ToolRegistry` port

**Success criteria:**
- A single turn can call `read_file` + `list_directory` in parallel
- Concurrent writes to different files don't corrupt each other
- Loop guard still tracks `(tool_name, params_hash)` across parallel calls

**Files:** `process_message.py`, `extended_tools.py`, `tool_registry.py`
**Estimated:** 2 weeks

### 1.2 Extended Thinking / Reasoning Mode

**Goal:** Add chain-of-thought reasoning before tool calls, similar to Claude's thinking mode.

**Changes:**
- `src/nexus/application/cortex/react_prompt.py` — Add `REACT_THINKING_PROMPT` with explicit reasoning steps: analyze → plan → tool → observe → reflect
- `src/nexus/application/cortex/process_message.py` — Add `thinking_budget` parameter to `ExecutionProfile`; prepend thinking prompt to context when enabled
- `src/nexus/infrastructure/api/routes/chat.py` — Add `extended_thinking` request field (already exists as boolean; wire it to thinking budget)
- `src/nexus/domain/value_objects/execution_quality.py` — Add thinking trace to quality assessment

**Success criteria:**
- Model produces reasoning trace before tool calls on complex tasks
- Quality gate scores reasoning quality separately from final answer
- `extended_thinking=true` produces measurably better results on multi-step tasks

**Files:** `react_prompt.py`, `process_message.py`, `chat.py`, `execution_quality.py`
**Estimated:** 2 weeks

### 1.3 Artifacts / Interactive Code

**Goal:** Return tool outputs as interactive artifacts with live preview capability.

**Changes:**
- `src/nexus/domain/value_objects/` — Add `Artifact` value object (id, type, content, preview, metadata)
- `src/nexus/application/cortex/process_message.py` — Wrap `run_python`, `pytest_runner`, `code_diagnostics` outputs as artifacts
- `src/nexus/infrastructure/api/routes/chat.py` — Stream artifacts as SSE frames with `artifact` type
- `frontend/` — Artifact panel component (React) with code preview and output display

**Success criteria:**
- `run_python` returns artifact with executable code + output
- Frontend renders artifact side-by-side with chat
- Artifacts persist in conversation history

**Files:** New `artifact.py` value object, `process_message.py`, `chat.py`, frontend components
**Estimated:** 2 weeks

---

## Phase 2: P1 — Significant Gaps (Weeks 7-12)

### 2.1 Projects / Knowledge Bases

**Goal:** Persistent project workspaces with file context across sessions.

**Changes:**
- `src/nexus/domain/entities/` — Add `Project` entity (id, name, path, tenant_id, file_index, created_at, updated_at)
- `src/nexus/domain/ports/` — Add `ProjectRepository` port
- `src/nexus/infrastructure/adapters/persistence/` — In-memory + file-backed `ProjectRepository` impl
- `src/nexus/application/cortex/process_message.py` — Inject project file index into context when project is active
- `src/nexus/infrastructure/api/routes/projects.py` — CRUD endpoints for projects
- Extend workspace continuity to be project-scoped

**Success criteria:**
- User can create a project and add files to its index
- Subsequent chat turns reference project files without re-uploading
- Project context persists across conversation sessions

**Files:** New `project.py` entity, `project_repository.py` port/impl, `process_message.py`, `projects.py` routes
**Estimated:** 3 weeks

### 2.2 JSON Mode / Structured Output

**Goal:** Enforce structured output from LLM calls.

**Changes:**
- `src/nexus/domain/value_objects/schema.py` — Extend `JSONSchema` with output enforcement flag
- `src/nexus/infrastructure/adapters/llm/nvidia_nim_provider.py` — Pass `response_format` to NIM API when structured output requested
- `src/nexus/infrastructure/adapters/llm/openai_provider.py` — Pass `response_format` to OpenAI-compatible API
- `src/nexus/application/cortex/process_message.py` — Add `structured_output` parameter to ReAct loop; validate tool arguments against schema

**Success criteria:**
- Tool calls produce schema-valid JSON arguments
- Final answers can be requested in JSON format
- Invalid structured output triggers repair loop

**Files:** `schema.py`, `nvidia_nim_provider.py`, `openai_provider.py`, `process_message.py`
**Estimated:** 2 weeks

### 2.3 System Prompt Engineering / Versioning

**Goal:** Versioned, testable system prompts.

**Changes:**
- `src/nexus/domain/value_objects/` — Add `SystemPrompt` value object (id, version, content, variables)
- `src/nexus/application/cortex/react_prompt.py` — Load prompts from versioned store instead of hardcoded constant
- `src/nexus/infrastructure/api/routes/prompts.py` — CRUD endpoints for prompt versions
- `src/nexus/application/cortex/process_message.py` — Accept `prompt_version` parameter; fall back to default

**Success criteria:**
- Prompts can be versioned and rolled back
- A/B testing of prompt versions possible
- No code changes needed for prompt edits

**Files:** New `system_prompt.py` value object, `react_prompt.py`, `prompts.py` routes, `process_message.py`
**Estimated:** 2 weeks

### 2.4 Prompt Caching

**Goal:** Cache repeated context (system prompt, tools, memories) for cost/latency.

**Changes:**
- `src/nexus/domain/ports/` — Add `PromptCache` port
- `src/nexus/infrastructure/adapters/persistence/` — In-memory `PromptCache` impl (Redis option later)
- `src/nexus/application/cortex/process_message.py` — Hash context prefix; check cache before sending to LLM
- `src/nexus/infrastructure/adapters/llm/` — Pass cache control headers to providers that support it

**Success criteria:**
- Repeated context (system prompt + tools) served from cache on subsequent turns
- Measurable latency reduction on multi-turn conversations
- Cache invalidation when tools or system prompt change

**Files:** New `prompt_cache.py` port/impl, `process_message.py`, LLM providers
**Estimated:** 2 weeks

### 2.5 Cost Tracking

**Goal:** Per-request token counting and cost estimation.

**Changes:**
- `src/nexus/domain/value_objects/` — Add `TokenUsage` value object (input_tokens, output_tokens, cost_usd, model, timestamp)
- `src/nexus/domain/ports/` — Add `CostTracker` port
- `src/nexus/application/cortex/process_message.py` — Record token usage per LLM call; expose in `ChatResponse`
- `src/nexus/infrastructure/api/routes/ai.py` — Cost summary endpoint per tenant/session

**Success criteria:**
- Every chat response includes token count and estimated cost
- Tenant-level cost summary available via API
- Cost data persists for billing/analysis

**Files:** New `token_usage.py` value object, `cost_tracker.py` port/impl, `process_message.py`, cost endpoint
**Estimated:** 2 weeks

### 2.6 Rate Limit Handling / Backoff

**Goal:** Graceful degradation under rate limits.

**Changes:**
- `src/nexus/infrastructure/adapters/llm/nvidia_nim_provider.py` — Parse `Retry-After` header; implement exponential backoff
- `src/nexus/infrastructure/adapters/llm/openai_provider.py` — Same for OpenAI-compatible providers
- `src/nexus/domain/ports/llm_provider.py` — Add `RateLimitExceededError` to port exceptions
- `src/nexus/application/cortex/process_message.py` — Catch `RateLimitExceededError`; wait and retry or degrade gracefully

**Success criteria:**
- 429 responses trigger backoff and retry
- No silent failures on rate limits
- User sees clear message when rate limited

**Files:** `nvidia_nim_provider.py`, `openai_provider.py`, `llm_provider.py`, `process_message.py`
**Estimated:** 1 week

---

## Phase 3: P2 — Nice-to-Have (Weeks 13-16)

### 3.1 Tool Choice Control

**Goal:** Programmatic control over tool usage (`required`, `none`, `auto`, `any`).

**Changes:**
- `src/nexus/domain/value_objects/execution_quality.py` — Add `tool_choice` to `ExecutionProfile`
- `src/nexus/application/cortex/process_message.py` — Honor `tool_choice` when deciding whether to call tools
- `src/nexus/infrastructure/api/routes/chat.py` — Expose `tool_choice` in `ChatRequest`

**Estimated:** 1 week

### 3.2 Evaluation Harness vs Claude

**Goal:** Objective quality comparison against Claude.

**Changes:**
- `tests/eval/` — Add `test_claude_comparison.py` golden set (same tasks run against both models)
- `reports/eval/` — Side-by-side comparison report (pass rate, quality, latency, cost)
- `scripts/` — `compare_models.py` script to run both models on same tasks and diff results

**Success criteria:**
- Automated comparison runs on CI
- Quality gap quantified per task category
- Regression detection when NEXUS changes affect quality

**Estimated:** 2 weeks

### 3.3 MCP Client Support

**Goal:** Connect to third-party Model Context Protocol servers.

**Changes:**
- `src/nexus/domain/ports/` — Add `MCPClient` port
- `src/nexus/infrastructure/adapters/mcp/` — MCP client implementation (stdio + HTTP)
- `src/nexus/infrastructure/adapters/execution/extended_tools.py` — MCP tools registered as NEXUS tools

**Estimated:** 2 weeks

---

## Success Metrics (Overall)

| Metric | Before | Target (Post-Phase 1) | Target (Post-Phase 2) |
|--------|--------|----------------------|----------------------|
| Multi-step task success rate | ~30% | ~55% | ~75% |
| Avg. turn count per task | 8-12 | 5-8 | 3-5 |
| Parallel tool usage | 0% | 40% of multi-tool turns | 70% |
| Reasoning trace quality | N/A | Baseline established | Measurably better than no-thinking |
| Cost per 1k tasks | Untracked | Tracked | Optimized via caching |

---

## Immediate Next Steps (This Week)

1. **Create `reports/gap-analysis/`** — ✅ Done (4 documents)
2. **Review gap analysis with stakeholders** — Prioritize P0 items
3. **Create GitHub Milestone "v0.5 — Claude Parity"** — Track P0/P1 issues
4. **Start Phase 1.1 (Parallel Tool Execution)** — First code change
5. **Add `test_claude_comparison.py`** — Establish baseline before making changes

---

## Files Created

| File | Purpose |
|------|---------|
| `reports/gap-analysis/nexus-capabilities.md` | NEXUS capability inventory |
| `reports/gap-analysis/claude-capabilities.md` | Claude capability reference |
| `reports/gap-analysis/gaps-and-priorities.md` | Gap identification + prioritization |
| `reports/gap-analysis/remediation-plan.md` | This document |
