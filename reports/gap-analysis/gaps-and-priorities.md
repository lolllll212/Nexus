# Gap Analysis: NEXUS vs Claude

**Method:** Capability-by-capability comparison between NEXUS codebase (src/nexus/) and Claude public capabilities.
**Priority scale:** P0 = blocks core value prop, P1 = significant competitive disadvantage, P2 = nice-to-have parity.

## P0 — Critical Gaps (Blocks Core Value Prop)

| # | Gap | Claude Has | NEXUS Has | Impact |
|---|-----|------------|-----------|--------|
| P0-1 | **Parallel tool execution** | Multiple independent tools in one turn | Sequential ReAct, one tool per turn | 3-5x slower on multi-step tasks; cannot fetch + analyze + write in parallel |
| P0-2 | **Extended thinking / reasoning** | Visible chain-of-thought with thinking budget | No reasoning mode; single-pass ReAct | Complex multi-step reasoning fails; no self-correction before acting |
| P0-3 | **Artifacts / interactive code** | Live code execution with preview, side-by-side | Tool outputs only, no interactive artifacts | Cannot demonstrate/run code results interactively; no "run and see" workflow |
| P0-4 | **Computer use / browser automation** | Screen, mouse, keyboard control | No GUI/desktop automation | Cannot automate desktop apps, web UIs without APIs |
| P0-5 | **Native citations / sources** | Automatic source attribution with quotes | Manual context citations only | Answers lack verifiable provenance; harder to trust outputs |

## P1 — Significant Competitive Disadvantage

| # | Gap | Claude Has | NEXUS Has | Impact |
|---|-----|------------|-----------|--------|
| P1-1 | **Projects / knowledge bases** | Persistent project workspaces with file context | No project concept; workspace continuity just added (basic) | Users must re-upload/re-explain context every session |
| P1-2 | **Native multimodal (vision)** | Native image understanding in model | Fallback perception (OCR, frame sampling) | Slower, less accurate image understanding; extra tool round-trips |
| P1-3 | **JSON mode / structured output** | `response_format: { type: "json_object" }` | No structured output enforcement | Parsing LLM output is fragile; requires regex/post-processing |
| P1-4 | **System prompt engineering / versioning** | Detailed system prompts, role definitions | Hardcoded `REACT_SYSTEM_PROMPT` | Cannot iterate on prompts without code changes; no A/B testing |
| P1-5 | **Prompt caching** | Cache repeated context for cost/latency | No caching | Repeated context (system prompt, tools, memories) re-processed every turn |
| P1-6 | **Cost tracking** | Per-request token counting and cost | No cost monitoring | Users cannot track or predict API spend |
| P1-7 | **Rate limit handling / backoff** | Exponential backoff, retry-after | Basic retry only | Burst failures under load; no graceful degradation |

## P2 — Nice-to-Have Parity

| # | Gap | Claude Has | NEXUS Has | Impact |
|---|-----|------------|-----------|--------|
| P2-1 | **Tool choice control** | `required`, `none`, `auto`, `any` | Implicit tool use | Cannot force or forbid tool use programmatically |
| P2-2 | **Evaluation harness vs Claude** | N/A (competitive benchmarking) | No Claude comparison eval | Cannot measure quality gap objectively; no regression detection |
| P2-3 | **MCP server support** | Model Context Protocol servers | No MCP client | Cannot connect to third-party MCP tools |
| P2-4 | **Top-k / top-p sampling** | Sampling controls | Temperature only | Less fine-grained output control |

## Evidence from Codebase

### Parallel tool execution missing
- `src/nexus/application/cortex/process_message.py::_complete_react_turn()` — single `active_llm.complete()` or `complete_with_tools()` call per turn
- No `asyncio.gather` across multiple tool invocations
- Memory retrieval uses `asyncio.gather` but tool execution does not

### Extended thinking missing
- `src/nexus/application/cortex/react_prompt.py` — `REACT_SYSTEM_PROMPT` is a static string, no thinking budget or reasoning trace
- No `extended_thinking` parameter in chat request beyond a boolean flag

### Artifacts missing
- `src/nexus/infrastructure/adapters/execution/extended_tools.py` — tool outputs returned as dict, no live preview or artifact rendering
- No `artifacts` concept in `ChatResponse` or `EvalResult`

### Computer use missing
- `src/nexus/infrastructure/adapters/execution/extended_tools.py` — no `capture_screenshot`, `mouse_click`, `keyboard_type` tools
- No desktop automation handler in `EXTENDED_HANDLERS`

### Citations missing
- `src/nexus/domain/value_objects/context_pack.py` — `ContextPack.render()` produces text with `[M1]`-style citations but no automatic source attribution from model responses
- No citation extraction or verification in quality gate

### Structured output missing
- `src/nexus/domain/value_objects/schema.py` — `JSONSchema` exists for tool definitions but no `response_format` enforcement on LLM calls
- `extract_structured()` in NIM provider returns dict but doesn't enforce schema at the model level

### Projects missing
- No `Project` entity in `src/nexus/domain/entities/`
- No project-scoped file context or conversation history
- Workspace continuity (just added) is tenant-scoped but not project-scoped

## Prioritization Rationale

**P0 items** directly affect whether NEXUS can complete complex autonomous tasks reliably. Without parallel tools and extended thinking, NEXUS cannot match Claude's effectiveness on multi-step coding/research tasks.

**P1 items** affect developer experience and operational viability. Without Projects, users face high context-reassembly costs. Without cost tracking, production deployment is risky.

**P2 items** are polish but important for long-term competitiveness. MCP support and evaluation harnesses are essential for ecosystem growth.
