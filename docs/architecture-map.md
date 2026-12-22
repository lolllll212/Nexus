# Architecture Map

Every port, entity, and value object, and the concrete adapter the DI container
binds to each one. **Generated from the code, not from memory** — the
port→adapter table is cross-checked by
[`tests/eval/test_architecture_map.py`](../tests/eval/test_architecture_map.py),
which fails if the container drifts from this page.

Source of truth for the bindings: `src/nexus/infrastructure/di/container.py`
(one `_build_*` method per port). Swap an adapter by editing that file and
nothing else.

## Layers

```
src/nexus/
  domain/          pure entities + value objects + ports    (zero imports from the layers above)
  application/     use cases, depends only on ports
  infrastructure/  adapters, FastAPI routes, DI container, workers, CLI
  eval/            golden-set harness shared by pytest and the nightly job
  training/        coding-training CLI + store
```

`domain/` never imports `application/` or `infrastructure/`. Enforced in CI by
import-linter (`.github/workflows/importlinter.toml`) and by
`tests/unit/test_domain_clean_architecture.py`.

## Ports (22 modules, 43 abstract types)

`NEXUS_INFRA_BACKEND` selects a column. Only six ports branch on it.

Class names in the adapter columns are the only thing the container source is
checked against, so env-var names are deliberately left un-backticked here —
they are read by the `Config` dataclass at the top of `container.py`, not by
the `Container` class. See [Ops configuration](#ops-configuration).

| Port (module) | Abstract type | `external` (default) | `memory` |
|---|---|---|---|
| `ports/secrets.py` | `SecretStore` | `EnvSecretStore`, or `ChainedSecretStore` over `JsonFileSecretStore` when NEXUS_SECRET_BACKEND is set to json:<path> | same |
| `ports/auth.py` | `Authenticator` | `ApiKeyAuthenticator` | same |
| `ports/auth.py` | `AuthProvider` | `EnterpriseAuthProvider` | same |
| `ports/auth.py` | `TokenService` | `JWTTokenService` / `HS256TokenService` | same |
| `ports/auth.py` | `PermissionService` | `EnterprisePermissionService` | same |
| `ports/auth.py` | `UserRepository` | `RedisUserRepository` | `InMemoryUserRepository` |
| `ports/auth.py` | `OrganizationRepository` | `RedisOrganizationRepository` | `InMemoryOrganizationRepository` |
| `ports/auth.py` | `OrganizationMemberRepository` | `RedisOrganizationMemberRepository` | `InMemoryOrganizationMemberRepository` |
| `ports/auth.py` | `ProjectRepository` | `RedisProjectRepository` | `InMemoryProjectRepository` |
| `ports/auth.py` | `ProjectMemberRepository` | `RedisProjectMemberRepository` | `InMemoryProjectMemberRepository` |
| `ports/auth.py` | `APIKeyRepository` | `RedisAPIKeyRepository` | `InMemoryAPIKeyRepository` |
| `ports/auth.py` | `SessionRepository` | `RedisSessionRepository` | `InMemorySessionRepository` |
| `ports/auth.py` | `AuditLogRepository` | `RedisAuditLogRepository` | `InMemoryAuditLogRepository` |
| `ports/observability.py` | `Tracer` | `OTELTracer` if `config.otel_enabled`, else `LoggingTracer` | same |
| `ports/observability.py` | `Metrics` | `OTELMetrics` if `config.otel_enabled`, else `InMemoryMetrics` | same |
| `ports/activity_feed.py` | `ActivityFeed` | `RedisActivityFeed` | `InMemoryActivityFeed` |
| `ports/clarification.py` | `ClarificationStore` | `RedisClarificationStore` | `InMemoryClarificationStore` |
| `ports/cost_tracker.py` | `CostTracker` | `RedisCostTracker` | `InMemoryCostTracker` |
| `ports/prompt_store.py` | `PromptStore` | `RedisPromptStore` | `InMemoryPromptStore` |
| `ports/prompt_cache.py` | `PromptCache` | `RedisPromptCache` | `InMemoryPromptCache` |
| `ports/workspace_repository.py` | `WorkspaceRepository` | `RedisWorkspaceRepository` | `InMemoryWorkspaceRepository` |
| `ports/project_repository.py` | `ProjectRepository` | `RedisProjectRepository` | `InMemoryProjectRepository` |
| `ports/rate_limiter.py` | `RateLimiter` | `RedisRateLimiter` | `InMemoryRateLimiter` |
| `ports/quota.py` | `QuotaService` | `RateLimitQuota` (wraps `RateLimiter`) | same |
| `ports/event_bus.py` | `EventBus` (`EventPublisher` + `EventSubscriber`) | `RedisEventBus` | `InMemoryEventBus` |
| `ports/llm_provider.py` | `EmbeddingProvider` | `OpenAIEmbedder` | `InMemoryEmbedder` |
| `ports/llm_provider.py` | `LLMProvider` (primary) | `OpenAIProvider`, or `NvidiaNimProvider` if `config.llm_provider` is `nvidia`/`nim` | same |
| `ports/llm_provider.py` | `LLMProvider` (background) | `OpenAIProvider` with its own base URL / model / key | same |
| `ports/llm_provider.py` | `StreamingLLMProvider` | capability of `OpenAIProvider`; not bound separately | — |
| `ports/speech.py` | `SpeechToText` | `OpenAISpeechToText` | same |
| `ports/speech.py` | `TextToSpeech` | `OpenAITextToSpeech` | same |
| `ports/sandbox.py` | `Sandbox` | `DockerSandbox` (default), `FastSandbox` if `config.sandbox_backend` is `fast`/`rust`/`native` (falls back to `SubprocessSandbox` when the native binary is missing), `SubprocessSandbox` if `config.sandbox_backend` is `subprocess` | same |
| `ports/memory_repository.py` | `MemoryRepository` | `QdrantMemoryRepository` | `InMemoryMemoryRepository` or `JsonMemoryRepository` |
| `ports/memory_repository.py` | `ConceptRepository` | `Neo4jConceptRepository` | `InMemoryConceptRepository` or `JsonConceptRepository` |
| `ports/memory_repository.py` | `ShortTermMemory` | `RedisShortTermMemory` | `InMemoryShortTermMemory` |
| `ports/tool_registry.py` | `ToolRegistry` | `BuiltinToolRegistry(default_builtin_tools())` | same |
| `ports/execution.py` | `ToolExecutor` | `RegistryBackedToolExecutor` (+ `PluginLoader` over `config.plugins_dir`) | same |
| `ports/deployment.py` | `DeploymentProvider` | `RailwayDeployer` / `VercelDeployer` by `config.deploy_platform`, else `LocalDeployer` | same |
| `ports/cognition.py` | `CorticalColumnRegistry` | `InMemoryCorticalColumnRegistry` | same |
| `ports/cognition.py` | `ActionPolicyStore` | `InMemoryActionPolicyStore` | same |
| `ports/goal_repository.py` | `GoalRepository` | `InMemoryGoalRepository` | same |
| `ports/autonomy.py` | `AutonomyPolicy` | `DefaultAutonomyPolicy` | same |
| `ports/swarm.py` | `AgentRepository` | `InMemoryAgentRepository` | same |
| `ports/swarm.py` | `SwarmRepository` | `InMemorySwarmRepository` | same |
| `ports/repo_search.py` | `RepoSearchPort` | `TfidfRepoSearch` | same |
| `ports/graph_index.py` | `GraphIndexPort` | `ConceptGraphIndex` | same |
| `ports/memory_scoring.py` | `MemoryScoringPort` | `TfidfMemoryScorer` | same |
| `ports/desktop_controller.py` | `DesktopController` | `WindowsDesktopController` | same |

### Sandbox wiring and socket profile

`ports/sandbox.py` binds `DockerSandbox` by default for secure, ephemeral container execution.
In containerized environments (Docker Compose), the hardened Docker sandbox requires
mounting `/var/run/docker.sock` via the explicit opt-in `docker-sandbox` profile
(e.g., `docker compose --profile docker-sandbox up`).
If `NEXUS_SANDBOX_BACKEND` is unset in a container without socket access, the DI composition root
logs a LOUD warning and deliberately falls back to `SubprocessSandbox`.
To silence the warning and explicitly select subprocess sandboxing, set `NEXUS_SANDBOX_BACKEND=subprocess`.

### Fast warm-worker sandbox (`NEXUS_SANDBOX_BACKEND=fast`)

`FastSandbox` sends each call over an authenticated loopback TCP protocol to
the Rust `nexus-fast-exec` daemon (`scripts/native/nexus_fast_exec`, std-only,
offline build), which owns a pool of persistent Python workers. A C helper
(`scripts/native/nexus_exec_native`) exposes monotonic timing, FNV-1a hashing
and parallelism through `ctypes` (pure-Python fallbacks when absent). Native
artifacts are gitignored; build them with `python scripts/build_native.py`.
When the daemon binary is missing or cannot start, the container or adapter
falls back to `SubprocessSandbox`. Unlimited execution is opt-in via
`NEXUS_TOOL_EXEC_UNLIMITED=1`; see
[fast-tool-execution.md](fast-tool-execution.md).

Ports with **no** external variant (`memory` column = `external` column): the
`memory` backend exists to remove Redis/Qdrant/Neo4j from local dev, CI, and
evals, so anything that was already in-process stays in-process.

### Port count by concern

| Concern | Ports |
|---|---|
| Reasoning | `LLMProvider`, `StreamingLLMProvider`, `EmbeddingProvider` |
| Memory | `MemoryRepository`, `ConceptRepository`, `ShortTermMemory` |
| Tools | `ToolRegistry`, `ToolExecutor`, `DeploymentProvider`, `Sandbox` |
| Messaging | `EventPublisher`, `EventSubscriber`, `EventBus` |
| Autonomy | `GoalRepository`, `AutonomyPolicy`, `CorticalColumnRegistry`, `ActionPolicyStore` |
| Multi-agent | `AgentRepository`, `SwarmRepository` |
| Security | `Authenticator`, `SecretStore`, `RateLimiter`, `QuotaService` |
| Ops | `Tracer`, `Metrics`, `ActivityFeed` |
| Multimodal | `SpeechToText`, `TextToSpeech` |

## Entities (9 modules)

`domain/entities/` — mutable, behaviour-carrying, no I/O.

| Module | Types |
|---|---|
| `agent.py` | `Agent`, `AgentStatus` |
| `concept.py` | `Concept`, `SynapticConnection` |
| `conversation.py` | `Conversation`, `Session`, `Message`, `MessageRole` |
| `cortex.py` | `CorticalColumn` |
| `goal.py` | `Goal`, `GoalStep`, `GoalEvent`, `GoalStatus`, `GoalPriority`, `StepStatus` |
| `memory.py` | `Memory`, `EmotionalWeight`, `MemoryType` |
| `swarm.py` | `Swarm`, `SwarmResult`, `SwarmStatus` |
| `thought.py` | `Thought`, `ThoughtType` |
| `tool.py` | `Tool`, `ToolStatus` |

## Value objects (15 modules)

`domain/value_objects/` — immutable, compared by value.

| Module | Types |
|---|---|
| `ai_feedback.py` | `AIFeedback`, `FeedbackCategory`, `summarize_feedback` |
| `ai_guardrails.py` | `GuardrailPolicy`, `GuardrailDecision`, `GuardrailFinding`, `GuardrailAction`, `combine_guardrail_decisions` |
| `clock.py` | `utc_now()` (the only sanctioned clock — avoids the `utcnow()` deprecation) |
| `context_pack.py` | `ContextCandidate`, `ContextItem`, `ContextPack`, `build_context_pack`, `estimate_tokens` |
| `emotion.py` | `EmotionalState` |
| `execution_quality.py` | `ExecutionProfile`, `ResponseQualityReport`, `build_execution_profile`, `build_execution_contract`, `assess_response_quality`, adaptive effort/evidence policy and bounded repair prompts |
| `hex_fourier.py` | `HexCoord`-space `AxisSpectrum`, `HexSpectrum` |
| `hex_grid.py` | `HexCoord`, `HexGrid` |
| `hex_index.py` | `HexIndex` |
| `identity.py` | `Identity`, `Role` |
| `schema.py` | `JSONSchema` |
| `solution_brief.py` | `SolutionBrief`, `RepositoryRequest`, `DeterministicToolCall`, multi-workstream request execution briefs and practical fallback rendering |
| `synapse.py` | `SynapseConfig`, `ConnectionType` |
| `upgrade_spaces.py` | `UpgradeSpace`, `upgrade_spaces_catalog` |
| `valence.py` | `ValenceTag` |

## Modern AI platform layer

The cortex wraps each run in four provider-independent platform features.
`GuardrailPolicy` evaluates input before sanitized text reaches session state,
subconscious dispatch, recall, prompts, tools, or episodic memory; evaluates
displayed reasoning, tool observations, rendered memories, and the final
answer on the way out; and returns safe allow/redact/flag/block metadata
without matched sensitive values. Blocked secret-exfiltration and tool-bypass
inputs never reach dispatch, recall, an LLM, a tool, or episodic encoding.

`build_context_pack` fuses up to 16 semantic and 8 graph candidates with
weighted reciprocal-rank fusion (`semantic=1.0`, `graph=0.85`, RRF `k=60`),
merges repeated IDs/normalized text, applies MMR diversity (`lambda=0.72`),
and renders at most 8 cited items inside a 1,200-token evidence budget.
`MessageResult` and the chat API expose the run `response_id`, combined
guardrail metadata, and each selected item's citation/source/rank/score/token
provenance.

The Elite Execution Engine keeps policy in
`domain/value_objects/execution_quality.py`: `build_execution_profile`
resolves Auto/Fast/Balanced/Deep/Max into sampling, token, repair, quality,
and evidence requirements, and `build_execution_contract` renders a compact
workstream/evidence contract from the solution brief. The cortex applies that
profile to its provider calls, canonicalizes provider-native tool calls into
the existing approval/audit path with textual ReAct fallback, assesses the
candidate final answer with `assess_response_quality`, and performs only the
profile/deployment-capped number of private repairs. `MessageResult` returns
API-safe `execution` and `quality` metadata, and metrics record reports,
scores, issues, and repairs by tenant/effort/status. The 25-case golden eval
set grades effective effort and minimum verified quality for its
`execution_quality` cases.

Response feedback is a deliberately thin persistence concern rather than a new
domain port in this slice: the DI container binds the `ai_feedback` routes to
`infrastructure/adapters/persistence/ai_feedback_store.py`
(`AIFeedbackStore`), an atomic JSON/in-memory store scoped by verified tenant
and user. It updates an existing vote for the same response, scrubs comments
through the output guardrail, and computes personal/admin-tenant quality
summaries from `domain/value_objects/ai_feedback.py`. See
[Modern AI Platform](ai-platform.md) for the API and operator contract.

## Trust boundary and computer use

Two boundaries decide what an actor may do: the **trust boundary** decides
what the host will still believe about a plugin, skill or peer, and the
**computer-use gate** decides what the agent may do to the operator's
screen. Both live in the application layer, not in the adapters, so a driver
bug cannot route around them.

### The trust boundary

`trust_gate` runs the V0 static cheat filter
(`domain/value_objects/cheat_filter.py`) over the before/after source — deleted
asserts, weakened guards, constant returns, skip markers and edits to
tests/conftest/workflows are refuted from the AST in microseconds — hands every
division to the V2 SMT stage (`application/analysis/smt.py`, z3), which either
proves the divisor nonzero under the guards on that path or returns a concrete
input that makes it zero, and, with
`run_tests=true`, attaches the V6 pytest-full oracle. V2 is deliberately
one-sided: an unprovable divisor is UNKNOWN with its counterexample rather than
REFUTED, because `sum(xs) / len(xs)` is correct code when the caller guarantees
a non-empty list, and a gate that cries wolf is a gate everyone learns to
ignore. The result is an
immutable `domain/value_objects/trust_certificate.py` certificate: canonical
bytes plus a digest, signable through the CertificateSigner protocol, and
committable only when the whole set is PROVED (a clean scan without test
evidence stays UNKNOWN, which is not a pass).

`TrustState` (`domain/value_objects/trust.py`) has two terminal rungs besides
the ladder — `REFUTED` (the host disproved the actor) and `UNKNOWN` (the host
could not prove it) — and both carry routing weight `0.0`. A pinned actor is
never advanced by evidence, never advanced by
`POST /v1/trust/actors/{id}/promote`, and never resurrected by a reload; only
an explicit operator `set_trust` changes it. `trust_gate` writes the verdict
when it is given `actor=<plugin id>`, and `GET /v1/trust/ledger` shows every
actor with its rung, its verdict and whether it is pinned. The learner is
behind the same line: `AutoLearner` only ingests sessions whose verdict is
PROVED (`POST /v1/coding/learn` takes `verdict=`), because a training example
is a claim that the solution is good.

### Computer use

Computer use (`application/computer_use/computer_use_service.py`) is the
agent's ability to drive a real desktop: move the pointer, click, scroll, type,
press keys and hotkeys, focus a window, list windows and capture the screen.
The driver is a port (`domain/ports/desktop_controller.py`) with one adapter
(`infrastructure/adapters/desktop/windows_desktop_controller.py`) that talks to
Win32 through `ctypes` alone — `SendInput` for mouse and keyboard, GDI
`BitBlt` for the screen, `zlib` for the PNG — so no new dependency is needed
and the whole surface is auditable in one file.

Two rules sit between the agent and the operator's screen, and both live in
the application layer, not in the driver:

* **Approval.** `ComputerUsePolicy` decides whether an action may run on its
  own. It is fail-closed (`NEXUS_COMPUTER_USE_ENABLED` defaults to `false`),
  and clicks, typing and key presses can *never* be auto-approved — the
  allow-list only ever covers harmless kinds such as `screenshot` and
  `list_windows`. Anything else becomes a pending `ApprovalRequest` that a
  human answers through `POST /v1/computer-use/approvals/{id}`.
* **The kill switch.** `KillSwitch` is one brake for every desktop action.
  It is checked *before* the approval gate (so a pending approval cannot
  survive it) and again immediately before dispatch (so pulling it stops the
  next action, not the one after it). Engaging it denies every pending
  approval too; only an explicit `POST /v1/computer-use/kill-switch` with
  `engaged=false` releases it.

`computer_use` is the single tool the agent uses for the desktop, and the
older `screenshot` / `mouse_click` / `keyboard_type` tools now route through
the same gate — a tool that could drive the screen without the gate would
make the gate a suggestion. `GET /v1/computer-use/state` shows the policy,
the brake and everything waiting for a decision; the chat surface renders
those pending actions as approval cards.

## Native-ready retrieval ports

Three capabilities are worth swapping out — the search that finds the
passage, the graph that says what is near what, and the scoring that decides
which remembered thing matters. Each one sits behind a port whose contract
is *data in, data out*: the caller hands over plain values and gets plain
values back, with a `contract_version` that says which shape it is speaking.

That is what makes them native-ready. A compiled core, a hosted service or a
different model can own any of the three as long as it honours the contract
— and the parity tests hold two implementations to the *same answers*, so a
replacement cannot quietly change what the agent sees.

| Port | Reference adapter | What it answers |
|---|---|---|
| `RepoSearchPort` | `TfidfRepoSearch` | which documents answer this question, and how strongly |
| `GraphIndexPort` | `ConceptGraphIndex` | what is near this label, and how far away |
| `MemoryScoringPort` | `TfidfMemoryScorer` | which of these memories matter for this question |

The application layer never sees an adapter. `application/retrieval/` holds
one thin service per port (`RepoSearchService`, `GraphIndexService`,
`MemoryScoringService`), and the DI container is the only place that picks
the implementation — `NEXUS_REPO_SEARCH_BACKEND`,
`NEXUS_GRAPH_INDEX_BACKEND` and `NEXUS_MEMORY_SCORING_BACKEND`.

**The contracts**

* *Search* (`domain/ports/repo_search.py`). The caller supplies the query
  **and** the documents: the port does no I/O, so which files are searched
  stays the caller's decision and the implementation stays testable without
  a filesystem. Hits come back ordered by descending score with ties broken
  by `document_id`, and `total_matches` counts every match rather than only
  the ones that fit in the limit.
* *Graph index* (`domain/ports/graph_index.py`). Documents go in, a report
  comes out: nodes for the terms a document is about, edges for the terms
  that appear together. The reference semantics are deliberately small — a
  document's **five** most frequent tokens become its key terms, a node's
  weight is the number of occurrences of that term, and an edge's weight is
  the number of documents that hold both terms. A query walks outwards from
  a label and returns hits ordered by distance, then weight, then label.
* *Memory scoring* (`domain/ports/memory_scoring.py`). The repository
  retrieves candidates; this port decides which of them are relevant. The
  answer is the same shape as search — a ranked list with 1-based ranks.

**The tools**

`repo_search`, `graph_index` and `memory_score` are the agent's way in. They
collect the data the agent is allowed to see (files inside the workspace
root, candidate texts it was given) and hand it to the services; the
ranking itself happens behind the port. `repo_search` returns the matching
file, the line, a snippet and the score. `graph_index` rebuilds the graph
from the files on every call, so it never goes stale. `memory_score` ranks
the candidates it is handed.

## Built-in tools (108)

Registered by `BuiltinToolRegistry(default_builtin_tools())`; handlers live in
`infrastructure/adapters/execution/extended_tools.py`.

`todo_write`, `todo_read`, `use_skill`, `web_search`, `web_fetch`, `web_markdown`, `deep_research`, `inspect_local_web`, `calculator`, `run_python`,
`run_tool_script`, `run_nexus_script`, `run_shell`, `read_file`,
`write_file`, `list_directory`, `edit_file`, `delete_file`, `create_directory`,
`create_repository`, `project_scan`, `find_files`, `directory_tree`,
`read_files`, `file_outline`, `find_symbol`, `code_diagnostics`, `git_diff`,
`project_checks`, `secret_scan`, `release_readiness`, `changelog_draft`,
`write_files`, `batch_edit_files`, `move_path`, `copy_path`,
`delete_directory`, `json_query`, `json_transform`,
`current_datetime`, `diff_text`, `hash_text`, `hash_file`, `base64_encode`, `git_info`,
`git_log`, `git_commit`, `git_push`, `git_pull`, `http_request`, `grep`, `system_info`,
`port_check`, `archive_list`, `env_inspect`,
`find_databases`, `query_database`, `process_multimodal_media`, `pytest_runner`,
`csv_query`, `memory_graph_query`, `code_search_semantic`, `dependency_audit`,
`repo_search`, `graph_index`, `memory_score`,
`regex_extract`, `screenshot`, `mouse_click`, `keyboard_type`, `computer_use`,
`blender_create_object`, `blender_set_transform`, `blender_set_material`,
`blender_physics_sim`, `blender_render_scene`, `blender_inspect_blend`,
# Math Engine
`math_symbolic`, `math_numeric`, `math_geometry`, `math_theorem`,
`math_autodiff`, `math_optimize`,
# Physics Engine
`physics_classical`, `physics_integrate`, `physics_rigid_body`, `physics_diff`,
# Reasoning Engine
`reasoning_logic`, `reasoning_probabilistic`, `reasoning_causal`, `reasoning_symbolic`,
# Process Supervisor
`supervisor_spawn`, `supervisor_list`, `supervisor_session_info`, `supervisor_get`,
`supervisor_logs`, `supervisor_health`, `supervisor_terminate`, `supervisor_reap_session`,
`supervisor_reap_all`, `rea`, `rea_mcp`, `blueprint_save`, `blueprint_query`,
# Reliability layer
`trust_gate`, `ledger_append`, `ledger_recall`, `repo_coupling`.

`rea` runs the vendored REA CLI under `vendor/rea/` for read-only evidence on
shipped artifacts — native binaries, Electron/JavaScript bundles, .NET
assemblies, APKs, firmware and SQLite — and rejects commands or arguments that
would write files. `blueprint_save` and `blueprint_query` persist and recall
structured recipes (goal, ordered steps, files, verification commands, tools)
in the shared `agent_memory.json` store, so a large quality-focused change is
replayed instead of rediscovered.

The reliability layer turns "done" into evidence rather than an assertion.
`trust_gate` runs the V0 static cheat filter
(`domain/value_objects/cheat_filter.py`) over the before/after source — deleted
asserts, weakened guards, constant returns, skip markers and edits to
tests/conftest/workflows are refuted from the AST in microseconds — hands every
division to the V2 SMT stage (`application/analysis/smt.py`, z3), which either
proves the divisor nonzero under the guards on that path or returns a concrete
input that makes it zero, and, with
`run_tests=true`, attaches the V6 pytest-full oracle. V2 is deliberately
one-sided: an unprovable divisor is UNKNOWN with its counterexample rather than
REFUTED, because `sum(xs) / len(xs)` is correct code when the caller guarantees
a non-empty list, and a gate that cries wolf is a gate everyone learns to
ignore. The result is an
immutable `domain/value_objects/trust_certificate.py` certificate: canonical
bytes plus a digest, signable through the CertificateSigner protocol, and
committable only when the whole set is PROVED (a clean scan without test
evidence stays UNKNOWN, which is not a pass). What that verdict is allowed to
change is decided by the trust boundary — see
[Trust boundary and computer use](#trust-boundary-and-computer-use).

`ledger_append` and `ledger_recall`
read and write the append-only, content-addressed ledger
(`infrastructure/adapters/persistence/sqlite_cold_sink.py` behind the
`domain/ports/ledger.py` port) so an agent recalls what it already tried instead
of re-deriving it, and `repo_coupling` measures how entangled a change is
(`application/analysis/spectral.py`): spectral entropy plus truncation error at a
bond dimension, where area law means a local patch is reasonable and volume law
means it is not.

`inspect_local_web` sees a loopback development server such as
http://127.0.0.1:5173 by fetching it and, when Chrome/Edge/Chromium is
installed, rendering it headlessly so client-side JavaScript runs; it returns
status, title, headings, text, controls, framework hints and an optional
screenshot, and refuses non-loopback hosts. `rea_mcp` calls any of REA's 207
MCP tools (browser/CDP observation, evidence bundles, comparisons and
reconstruction checks); tools with side effects require allow_mutation=true.

`deep_research` runs a whole research job in one call: it searches, opens the
top sources, drops duplicate URLs, reads the publication date each page states,
and returns a citable evidence pack (title, URL, date, excerpt, plus a
ready-to-cite Markdown block) with the count of undated sources.

The coding power tools are designed for existing projects larger than a
single file. `project_scan` maps languages, manifests, frameworks,
entrypoints, tests, and Git state in one pruned traversal. `find_files`,
`directory_tree`, `read_files`, `file_outline`, and `find_symbol` provide
fast project navigation with less context waste than repeated one-file reads.
`code_diagnostics`, `git_diff`, and `project_checks` find syntax problems,
show actual changes, and run bounded Python/npm/Git verification.
`write_files` and `batch_edit_files` prevalidate coordinated changes and
stage writes with rollback, while `move_path`, `copy_path`, and
`delete_directory` solve file/folder reorganization problems under the same
workspace confinement and approval rules as the one-file mutation tools.
`secret_scan` reports likely committed credentials with redacted previews,
`release_readiness` combines scan/diagnostics/secrets/dependencies/Git and
optional checks into a ship/no-ship gate, and `changelog_draft` turns real
Git history into categorized release notes while listing uncommitted files
separately.

Two of these support authorized project/database exploration:
`find_databases` scans a tree for `.sqlite`/`.db` files and
`docker-compose`/`.env` connection config; `query_database` speaks
sqlite/postgres/mysql/redis. The ReAct prompt treats database access as
read-only by default, forbids printing `.env` secrets or guessing external
targets, and requires an explicit instruction for mutations.

`create_repository` is the approval-gated local project builder. It writes a
runnable template, starter tests, README, license, and optional CI under a
confined workspace folder; initializes Git when requested; refuses unknown
non-empty targets unless overwrite is explicit; and returns the actual files,
Git status, and next commands. It can configure an existing GitHub remote but
never creates or pushes a remote repository by itself.

## API route modules (37)

`infrastructure/api/routes/`: `chat`, `memory`, `tools`, `coding`, `goals`,
`swarm`, `graph`, `system`, `telemetry`, `research`, `analyze`, `workflows`,
`mcp`, `multimodal`, `audio`, `nim`, `integrations`, `coding_assistant`,
`workspace`, `workspace_cockpit`, `history`, `dashboard`, `models`, `ai_feedback`, `costs`, `llm`,
`prompts`, `projects`, `rea`, `process_supervisor`, `openai_compat`, `a2a`,
`trust`, `computer_use`, `developer`, `artex`, `kernel_ws`.

### Kernel v3 Unified Surface

`kernel_ws` provides the multiplexed `/ws/kernel` bidirectional RPC socket and
`/api/kernel/*` control plane covering parallel DAG planning (`domain/cortex_v3`),
Artifact Arena paging, 4-tier VRAM-aware compute routing, and Capability Manifest +
Challenger Gate validation (`domain/evolution`).

### ARTEX Lab API

`artex` serves `/api/artex/*` backed by `domain/entities/exploration.py`,
`infrastructure/adapters/llm/llm_pool.py` (process-wide circuit breaker with
1m -> 5m -> 30m backoff ladder, soft-trip after 3 transient failures, hard-trip
on 401/402/410, and round-robin pre-first-event failover), and
`infrastructure/adapters/persistence/artex_store.py`. It exposes live LLM
breaker health and reset controls, dual-graph exploration lineage
(`goal`/`intent`/`fact`/`finding`/`hint`), evidence-gated RSI lessons
(admitted strictly as `candidate` with owner-attributed status transitions),
skill gaps merged live from `tool_executor.execution_stats()`, verbatim-quote
Dreamer candidate facts, live backend diagnostics (`/api/artex/diagnostics`),
and the non-interrupting `/api/artex/btw` side lane.

### Audio STT pipeline (`audio`)

`audio` (`/api/audio/status`, `/api/audio/stt`) uses a real multi-tier pipeline
configured via `NEXUS_STT_BACKEND` (`auto`, `faster_whisper`, `openai_whisper`,
or `disabled`), `NEXUS_STT_MODEL`, `NEXUS_STT_BASE_URL`, and `NEXUS_STT_API_KEY`
(falling back to `OPENAI_API_KEY`), returning `503` honestly when no server-side
engine is installed or configured rather than emitting placeholder transcripts.

### Developer workbench API

`developer` serves the workspace **Developer** view under `/v1/dev`: status
reports the active sandbox, fast-engine availability, native helper, and
unlimited-mode flag; read-only routes list/read/search workspace files under
an authenticated identity; admin-only mutations save/delete/move files and
create directories through the same approval-gated file handlers and workspace
confinement as the built-in tools; admin-only runners execute Python through
the configured sandbox and shell commands through the approval-gated registry
executor.

### Workspace dashboard live collections

`dashboard` exposes durable operator state (`/api/dashboard/state`),
`/api/dashboard/overview` (live platform counts), and `/api/dashboard/workspace`
which derives view-shaped collections for the workspace panels from runtime
artifacts via `WorkspaceViewStore`
(`infrastructure/adapters/persistence/workspace_view_store.py`): tasks from
`planning_state.json` + `nexus_state.json`, findings from agent memory reports,
open consensus reviews, and negative AI feedback, tool executions and LLM
recordings from chat history, logs from agent memory + activity feed, traffic
series from chat message timestamps, approvals from the autonomy policy/audit
log/proposed goals, and notifications from those findings/approvals/tasks.
History-derived collections stay scoped to the caller's `(tenant_id, user_id)`;
missing or corrupt artifacts yield empty collections so the frontend keeps its
local seed fallback. The frontend hydrates through
`web/src/services/workspaceLive.ts` (feature-detected, never persisted back as
operator state, and only replacing untouched seed/live collections).

The same module serves `GET /api/dashboard/autonomy`, the identity-authenticated
snapshot behind the **Dream & Self-Heal** workspace view
(`web/src/pages/workspace/AutonomyViews.tsx`): the dream schedule, last run and
durable history, the self-heal policy, last run and history, and a live tool
health snapshot scored against the self-heal failure threshold. Durable run
history lives in `AutonomyRunStore`
(`infrastructure/adapters/persistence/autonomy_run_store.py`), an atomic JSON
store shared by `POST /v1/system/dream`, `POST /v1/system/self-heal`,
`GET /v1/system/dreams`, and the Celery tasks. `GET /v1/system/dreams` prefers
the durable store and merges legacy activity-feed entries as a fallback.

### OpenAI-compatible surface

`openai_compat` exposes `POST /v1/chat/completions` and `GET /v1/models` so
any OpenAI client can drive the conscious loop. It calls the same
`container.process_message.execute` use case as `/v1/chat`, so the endpoint
inherits the same guardrails, rate limit and daily quota; the response adds a
non-standard `nexus` metadata block (session id, tools used, memories
recalled, thought count, provider model). See [NEXUS as an API](api.md).

### Chat history and model changer

The `history` routes expose owner-scoped conversation sessions under
`/api/history/sessions` for the web chat's history window. The DI container
binds them to the concrete persistence adapter
`infrastructure/adapters/persistence/chat_history_store.py` (`ChatHistoryStore`),
an atomic JSON-file store (tmp file + `os.replace`) with an in-memory mode for
tests and ephemeral deploys. It is deliberately not a domain port: chat
transcripts are a UI concern, kept separate from semantic/graph memory.

The `models` route (`GET /api/models`) is the model picker's catalog and also
publishes top-level `execution` discovery metadata (supported/default effort,
adaptive-routing availability, quality gate, native tool calling, and repair
cap). A chat request may carry `model: "auto"` or any NVIDIA NIM model id from
the catalog. An explicit NIM selection always wins; in Auto on a NIM-backed
cortex, the execution profile chooses fast, balanced, flagship/deep, or vision
catalog entries. Either way, the selected NIM model runs on a fresh
per-request `NvidiaNimProvider` passed through
`ProcessMessageUseCase.execute(llm=..., effort=...)`, so the shared container
provider is never mutated. The request's `effort` is validated against
Auto/Fast/Balanced/Deep/Max and falls back to `NEXUS_AI_DEFAULT_EFFORT` when
Auto is left to the operator default. Claude-style capability flags on the
same request (`extended_thinking`, `deep_research`, `artifacts`) become prompt
instructions plus a sanitized `thinking` trace in the response/SSE frames.
There is no Anthropic integration — "Claude-style" describes the UX, not a
provider.

### AI capabilities, feedback, and quality

The `ai_feedback` route exposes `GET /api/ai/capabilities`—including
`features.execution_quality` checks/settings and quality metric names—
owner-scoped `POST`/`GET /api/ai/feedback`, the caller's
`GET /api/ai/feedback/summary`, and admin-only aggregate `GET /api/ai/quality`.
`POST /v1/chat` returns `response_id`, `guardrail`, `context_sources`,
`execution`, and `quality`; the SSE endpoint includes resolved effort in its
start frame, may emit `quality_repair` while a draft is being improved, places
the response ID in its `answer` frame, and emits all settled metadata in a
`metadata` frame before `done`.

The main React app also has a full-screen hybrid chat workspace: Claude-like
warmth and composer ergonomics, Gemini-like gradient/sparkle suggestion cards,
and ChatGPT-like top model selection/message actions, over a reduced-motion
aware Nexus aurora/constellation background. Its searchable light model
changer is used in the header, composer, and Customize view; Projects includes
a direct Repository Builder form. The agent path is the same ReAct loop, which
injects every registered tool into the model context. The tools route
additionally exposes schemas/categories
on `GET /v1/tools`, tenant approval state on `GET /v1/tools/approvals`,
admin grants on `POST /v1/tools/approvals/grant`, and admin-only direct
execution on `POST /v1/tools/execute` for the workspace's Tools/Code panel.
Direct execution still passes through registry schema validation, sandboxing,
workspace path confinement, the sensitive-file denylist, and approval gates
for shell and mutating file tools.

Before the ReAct prompt, the cortex inserts a deterministic real-world
request-execution brief from `domain/value_objects/solution_brief.py`. The
brief keeps a dominant intent for compatibility but also preserves every
workstream in a compound Claude-style ask (for example research → inspect →
fix → test → summarize). It extracts explicit budget/deadline/location,
audience, technology, format, quantity, and must/avoid constraints from the
latest message plus recent human turns; identifies deliverables and referenced
paths; classifies the operation as answer-only, read-only, external research,
workspace mutation, or mixed; and emits ordered execution phases plus
acceptance criteria. Its readiness gate distinguishes ready work,
proceed-with-assumptions, proceed-with-caution, confirmation-required,
safety-first, and clarify-first requests. The ReAct prompt mirrors this with
an understand → inspect/gather evidence → act → verify → deliver contract.
The NVIDIA NIM simulation uses the same pure module for a structured
practical fallback and, inside ReAct, can emit a real `create_repository`
call plus narrow deterministic read-only calls (`calculator`,
`list_directory`, `read_file`, `grep`, `git_info`, `pytest_runner`,
`current_datetime`, `system_info`, and `hash_text`), summarizing only the
returned observation. The golden eval set includes a `real_life` category for
compound inspection, current research, data analysis, constrained planning,
and safe clarification before a destructive action.

## Website surfaces

Nexus has three website families that deliberately share contracts instead of
copying state:

- The main React app in `web/` hosts the hybrid chat, workspace cockpit,
  searchable Upgrade Spaces panel, tool approvals/results, voice controls, and
  the swarm dashboard. The swarm view connects to the same-origin `/bridge`
  WebSocket proxy, authenticates with a first message rather than a URL token,
  and labels data live only after a bridge snapshot or delta arrives.
- The buildless workspace in `frontend/workspace.html` is served by the sibling
  `backend/` app. Its `/api/workspace/spaces` endpoint imports the same
  `domain/value_objects/upgrade_spaces.py` catalog as the core API, with
  server-side search and priority filtering.
- The buildless Brain Chat and galaxy pages use `frontend/shared/voice.js` as
  the single Indian-English (`en-IN`) voice source. Their chat docks support
  browser-side cancellation, IME-safe Enter, session drafts, smart scrolling,
  and escaped/text-node rendering for model and graph output.
- The core API's static dashboard renders tools, dreams, swarm runs, graph
  labels, and Upgrade Spaces without interpolating API strings into HTML; its
  API key is kept only in session storage.

## Wiring summary by module

| Layer | Modules |
|---|---|
| `application/cortex/` | `process_message` (ReAct loop), `react_prompt`, `session_manager` |
| `application/subcortex/` | `synthesis`, `pattern_detection`, `thalamus`, `basal_ganglia`, `amygdala`, `dreaming/{dream_session,compress,prune,simulate,consolidate}`, `spatial/{fourier_router,grid_cells,hex_scaling}` |
| `application/autonomy/` | `goals` |
| `application/swarm/` | `swarm` |
| `application/tools/` | `generate_tool`, `self_heal`, `multimodal_perception` |
| `application/interfaces/` | `subconscious_coordinator` |
| `infrastructure/adapters/` | `auth`, `autonomy`, `cognition`, `eventbus`, `execution`, `inmemory`, `llm`, `observability`, `persistence`, `sandbox`, `security`, `speech`, `swarm`, `embedding` |
| `infrastructure/api/` | `main`, `dependencies`, `routes/` (22), `schemas` |
| `infrastructure/workers/` | Celery tasks + beat schedule (`dream`, `autonomy_loop`, `pattern_detection`, `entity_synthesis`) |
| `infrastructure/backup/` | `QdrantBackup`, `Neo4jBackup`, `BackupManager` |
| `infrastructure/di/` | `container.py` — the only place adapters are chosen |

## Ops configuration

Every knob below is read once at startup (default in brackets) — most by the
`Config` dataclass at the top of `container.py`, the rest by the adapter that
needs them (`NEXUS_OTEL_ENDPOINT` by the OTEL exporter, `NEXUS_WORKSPACE_ROOT`
by the file tools, `NEXUS_SECRET_BACKEND` by `_build_secret_store`).
`.env` is gitignored: copy `.env.example` to `.env`.

This table is not maintained by hand.
[`tests/eval/test_docs_env_vars.py`](../tests/eval/test_docs_env_vars.py) fails
if the code reads a variable this page does not mention, or if this page
mentions a variable the code never reads.

| Variable | Effect |
|---|---|
| `NEXUS_INFRA_BACKEND` | `external` (default): Redis / Qdrant / Neo4j / OpenAI embeddings. `memory`: fully in-process adapters, for offline dreaming, evals and CI. |
| `NEXUS_SECRET_BACKEND` | `env` (default), or `json:<path>` to chain a JSON-file secret store in front of the env store. |
| `NEXUS_QUOTA_CHAT_PER_DAY` | Per-tenant daily chat-message cap (`0` = unlimited), enforced by `RateLimitQuota` over `RateLimiter`. |
| `NEXUS_QUOTA_TOOL_GEN_PER_DAY` | Per-tenant daily generated-tool cap (`0` = unlimited). |
| `NEXUS_QUOTA_MEMORIES_PER_DAY` | Per-tenant daily memory-write cap (`0` = unlimited). |
| `NEXUS_GOALS_MAX_ACTIVE` | Ceiling on simultaneously active autonomous goals (`10`), enforced in `CreateGoalUseCase`. |
| `NEXUS_SANDBOX_BACKEND` | `docker` (default), `remote` (HTTP RPC worker via `RemoteSandbox` — no `/var/run/docker.sock` mount), `fast`/`rust`/`native` (warm-worker Rust daemon; falls back to `subprocess` when the native binary is missing), or `subprocess`. |
| `NEXUS_REMOTE_SANDBOX_URL` | Base URL for the remote sandbox runner when `NEXUS_SANDBOX_BACKEND=remote`. |
| `NEXUS_REMOTE_SANDBOX_TOKEN` | Optional bearer token sent by `RemoteSandbox` to authenticate against the remote sandbox runner. |
| `NEXUS_VAULT_SECRET_PATH` | Vault KV v2 secret path used by `VaultSecretStore` when `NEXUS_SECRET_BACKEND=vault` (default `secret/data/nexus`). |
| `VAULT_ADDR` | HashiCorp Vault base URL consumed by `VaultSecretStore`. |
| `VAULT_TOKEN` | Vault token consumed by `VaultSecretStore` (takes precedence over `VAULT_TOKEN_FILE`). |
| `VAULT_TOKEN_FILE` | Path to a file containing the Vault token for `VaultSecretStore`. |
| `NEXUS_FAST_EXEC_BIN` | Optional override path for the `nexus-fast-exec` daemon binary (default `scripts/native/bin/nexus-fast-exec(.exe)`). |
| `NEXUS_FAST_EXEC_NATIVE_LIB` | Optional override path for the C helper library (default `scripts/native/bin/nexus_exec_native.dll` or `libnexus_exec_native.so`). |
| `NEXUS_FAST_EXEC_WORKERS` | Worker pool size for the fast sandbox (default `min(8, max(2, available_parallelism))`). |
| `NEXUS_FAST_EXEC_TIMEOUT` | Default fast-sandbox timeout in seconds when the caller does not pass one (`30`). |
| `NEXUS_FAST_EXEC_START_TIMEOUT` | Seconds the fast sandbox waits for the daemon readiness line at startup (`10`). |
| `NEXUS_TOOL_EXEC_UNLIMITED` | Opt-in unlimited execution (`0`/unset keeps bounded defaults). Truthy values (`1`, `true`, `yes`, `on`, `unlimited`) remove tool timeouts, script timeout/sub-call/output/bridge caps, Docker memory/CPU/pids caps, and the fast-sandbox deadline. Isolation, allowlists, and approval gates remain enforced. |
| `NEXUS_OTEL_ENABLED` | `true` binds `OTELTracer` + `OTELMetrics`; otherwise the logging / in-memory pair. |
| `NEXUS_LLM_PROVIDER` | `openai` (default), or `nvidia`/`nim` for `NvidiaNimProvider`. |
| `NEXUS_LLM_BASE_URL` | Points the OpenAI-compatible adapters at a local server (LM Studio, Ollama). |
| `NEXUS_NIM_TIMEOUT` | Per-request timeout in seconds for the NVIDIA NIM client (`600`). Hard turns on the large hosted models need more than the default client timeout. |
| `NEXUS_API_KEYS` | JSON map of key to `{user_id, tenant_id, role}`. Empty means fail-closed: every request gets 401. |
| `NEXUS_ENV` | Deployment environment label (`prod` / `production` enforces fail-closed JWT secret configuration in `HS256TokenService`, requires `NEXUS_BACKEND_TOKEN` on mutating legacy `backend/` routes, and disables dev-mode write auto-approval). |
| `NEXUS_BACKEND_TOKEN` | Bearer token guarding mutating routes (`POST`/`PUT`/`PATCH`/`DELETE`) on the legacy Cosmos `backend/main.py` server; required when `NEXUS_ENV` is `prod`/`production`. |
| `NEXUS_AGENT_CARD_KEY` | Shared HMAC key (at least 32 bytes) for signing A2A agent-card JWS tokens; unset means the card is served unsigned. |
| `NEXUS_SKILLS_DIR` | Directory of `<skill-name>/SKILL.md` packages advertised to the ReAct loop and loaded through `use_skill` (default `.opencode/skills`). Empty, `none`, `off`, or `disabled` turns discovery off. |
| `NEXUS_MCP_SERVERS` | JSON map of external MCP servers to import tools from: `{name: {command, args, env, cwd, tool_prefix, allowed_tools, timeout}}`. Tools are namespaced `mcp_<server>_<tool>` and imported at startup; a server that fails to start is skipped, never fatal. |
| `NEXUS_COMPUTER_USE_ENABLED` | Turns desktop control on (`false` by default - fail closed). When it is off, every computer action is refused before it can reach the screen. |
| `NEXUS_COMPUTER_USE_AUTO_APPROVE` | Comma-separated action kinds that may run without a human decision (for example `screenshot,list_windows`). Clicks, typing and key presses can never be auto-approved. |
| `NEXUS_COMPUTER_USE_APPROVAL_TIMEOUT` | How long a pending desktop action waits for a human decision, in seconds (`120`). After that the request expires and the action never runs. |
| `NEXUS_COMPUTER_USE_BACKEND` | Desktop driver: `windows` (default - `ctypes` + `SendInput`/GDI) or `none` (no desktop at all; every action refuses). |
| `NEXUS_REPO_SEARCH_BACKEND` | Implementation behind the repo-search port: `tfidf` (default - the in-process reference) or `native`/`rust` (loads `nexus_native_core` cdylib via `NativeTfidfRepoSearch` with transparent Python fallback). An unknown value logs a warning and falls back to the reference. |
| `NEXUS_GRAPH_INDEX_BACKEND` | Implementation behind the graph-index port: `cooccurrence` (default - the in-process reference). An unknown value logs a warning and falls back to the reference. |
| `NEXUS_MEMORY_SCORING_BACKEND` | Implementation behind the memory-scoring port: `tfidf` (default - the in-process reference) or `native`/`rust` (loads `nexus_native_core` cdylib via `NativeTfidfMemoryScorer` with transparent Python fallback). An unknown value logs a warning and falls back to the reference. |
| `NEXUS_NATIVE_CORE_LIB` | Optional explicit path override to the compiled `nexus_native_core` shared library (`dll`/`so`/`dylib`). |
| `NEXUS_API_URL` | Base URL of the running NEXUS backend that the MCP server (`scripts/nexus_mcp.py`) proxies its backend tools to (`http://127.0.0.1:8000` by default). Used by `nexus_chat`, `nexus_web_search`, `nexus_memory_search` and `nexus_status`. |
| `NEXUS_API_KEY` | API key the MCP server sends to that backend (`sk-local-dev` by default - the local development key). It must match one of the keys in `NEXUS_API_KEYS`. |
| `NEXUS_TENANTS` | Comma-separated tenant ids; each one gets its memory collection pre-created at startup. |
| `NEXUS_HISTORY_PATH` | JSON file for the chat history window's server-side conversation sessions (`data/chat_history.json`). Empty or `memory` keeps history process-local and ephemeral. The file is gitignored — it contains transcripts. |
| `NEXUS_DASHBOARD_STATE_PATH` | Atomic JSON file for tenant/user-scoped workspace dashboard state (view, conversations, tasks, findings, tools, MCP, skills, theme, …) consumed by `GET/PUT/DELETE /api/dashboard/state` (`data/dashboard_state.json`). Empty, `memory`, `:memory:` or `none` keeps dashboard state process-local. The file is gitignored — it holds operator UI state. |
| `NEXUS_AUTONOMY_HISTORY_PATH` | Atomic JSON file for durable dream and tool self-heal run history (`data/autonomy_history.json`), read by `GET /v1/system/dreams` and `GET /api/dashboard/autonomy`. Empty, `memory`, `:memory:` or `none` keeps run history process-local. The file is gitignored. |
| `NEXUS_ROUTING_DB_PATH` | SQLite database for the basal-ganglia Q-table and outcome log (`.nexus/routing.db`). WAL mode: writes are durable without stalling the event loop, the hot table is a bounded LRU (4096 states), and the outcome log is pruned to 200k rows. Empty, `memory`, `:memory:` or `none` keeps routing state process-local. pytest always uses an in-memory database. |
| `NEXUS_WORKTREE_ROOT` | Directory that holds disposable `git worktree` checkouts used for isolated command runs (`<system temp>/nexus-worktrees` by default). Worktrees are created per lease and destroyed on release, so the directory stays empty between tasks. |
| `NEXUS_WORKSPACE_POOL_SIZE` | Maximum number of workspace leases the warm pool may own at once, idle plus in use (2 by default). Once the ceiling is reached, acquisition waits for a release instead of provisioning another checkout. |
| `NEXUS_AI_GUARDRAILS_ENABLED` | Enables the deterministic input/output guardrail (`true` by default; `false`, `0`, `no`, or `off` disables it for controlled debugging only). |
| `NEXUS_AI_GUARDRAIL_REDACT_PII` | Enables email/phone/SSN/payment-card redaction in the guardrail (`true` by default; `false`, `0`, `no`, or `off` disables only that category). |
| `NEXUS_AI_FEEDBACK_PATH` | Atomic JSON file for tenant/user-scoped response feedback (`data/ai_feedback.json`). Empty, `memory`, `:memory:`, or `none` keeps feedback process-local. Treat the file as user data. |
| `NEXUS_AI_QUALITY_GATE_ENABLED` | Enables deterministic final-answer assessment and bounded repair (`true` by default; `false`, `0`, `no`, or `off` disables it). |
| `NEXUS_AI_NATIVE_TOOL_CALLING_ENABLED` | Enables provider-native tool calls (`true` by default); textual ReAct remains the per-request fallback. |
| `NEXUS_AI_QUALITY_MAX_REPAIRS` | Deployment-wide quality-repair ceiling (`3`, clamped to 0–5), further capped by the effective effort profile. |
| `NEXUS_AI_DEFAULT_EFFORT` | Operator chat effort default (`auto`), normalized to Auto/Fast/Balanced/Deep/Max for requests that do not select a non-Auto effort. |
| `NEXUS_MAX_TOOLS_PER_TURN` | How many tool schemas the model sees in one turn (`48`). The ceiling, not a quota - a conversation still gets the four tools it needs, a work turn gets the core set plus the tools the request named. |
| `NEXUS_MAX_MATCHED_TOOLS` | How many tools may be added because the request named their capability (`16`), on top of the core set. |
| `NEXUS_MAX_TOOL_CALLS_PER_TURN` | How many tool calls one turn may make before it has to report what ran (`600`). A non-numeric or empty value falls back to the default; the effective values are published in `GET /v1/models`. |
| `NEXUS_MAX_REACT_ITERATIONS` | Ceiling on reasoning iterations in one turn (`200`). The tool-call budget is unreachable with a lower cap; a repeated tool still forces synthesis. |
| `NEXUS_TODO_FILE` | Durable todo list for multi-step turns (`data/todos.json`, relative to `NEXUS_WORKSPACE_ROOT`). One file per workspace; written atomically. |
| `NEXUS_KNOWLEDGE_SEED_DIR` | Directory of curated knowledge files re-loaded into the memory graph on every start (`config/knowledge`). Point it elsewhere, or at an empty directory, to seed a different set of facts. |
| `NEXUS_MEMORY_STORE_DIR` | Directory of the durable brain used by the `memory` backend (`data/memory_store`): `memories.json` and `concepts.json`. Without it a restart forgets everything the user said. Empty, `memory`, `:memory:` or `none` keeps the brain process-local; pytest always keeps it process-local so a test never writes into the operator's store. The files are gitignored — they contain user data. |

### Durable knowledge seed

What NEXUS learns lives in the memory repository. With
`NEXUS_INFRA_BACKEND=memory` that repository is now **file-backed**
(`NEXUS_MEMORY_STORE_DIR`, default `data/memory_store`): `memories.json` and
`concepts.json` are written atomically on every change and read back at
startup, so a restart keeps what the user said. Set the directory to
`memory`/`none` for a process-local brain, and note that pytest always uses
a process-local brain so a test never writes into the operator's store.

Curated knowledge files still matter - they are the source of truth for
*facts the operator wants NEXUS to know*, not merely to have heard once - and
`Container.start()` re-stores every fact in them on each start
(`src/nexus/infrastructure/adapters/persistence/knowledge_seed.py`):

- Each fact becomes a `SEMANTIC` memory with a deterministic UUID5 id, so
  re-seeding **replaces** the fact instead of duplicating it, and a corrected
  file wins over the stored copy.
- The subject, the role, the aliases and the concepts are stored alongside
  the statement, so a question phrased with a different spelling still finds
  the fact.
- A missing directory means "no curated knowledge"; a malformed file is
  logged and skipped. Neither stops the brain from starting.
- `config/knowledge/dav-school-jaddupur-teachers.json` holds the DAV School
  Jaddupur (Bhabua) teaching staff - nine teachers plus the principal and the
  chairman - so those facts are answerable on the very first question after a
  restart.

The shipped file is a starting point, not a fixed list: add a file, add a
fact, restart. The file is the record; the database is a cache of it.

### Models and providers

| Variable | Effect |
|---|---|
| `NEXUS_LLM_MAX_TOKENS` | Max tokens per completion (`8192`). |
| `NEXUS_NVIDIA_API_KEY` | Key for the `nvidia`/`nim` provider; falls back to `NVIDIA_API_KEY` then `NIM_API_KEY`. |
| `NEXUS_NIM_MAX_RETRIES` | Total attempts for HTTP 429 rate limits (`4`); SDK retries are disabled so this is the only ladder. |
| `NEXUS_JWT_SECRET` | Secret key for JWT token signing (`HS256`) or path to PEM file for `RS256`. Required for production. |
| `NEXUS_NIM_MAX_RETRY_DELAY` | Max delay per retry in seconds (`120`). |
| `NEXUS_NIM_FALLBACK_ON_RATE_LIMIT` | Fall back to a simulated response after retries are exhausted (`false`). |
| `NEXUS_NIM_AUTO_FALLBACK` | Fail over across same-tier free NIM models on 429/404/410/5xx (`true`). |
| `NEXUS_EMBEDDING_MODEL` | Embedding model name (`text-embedding-3-large`). |
| `NEXUS_EMBEDDING_BASE_URL` | Base URL for the embedding provider, for a local server. |
| `NEXUS_EMBEDDING_DIMENSION` | Embedding vector width (`1536`); must match what the model actually returns. |
| `NEXUS_OTEL_ENDPOINT` | OTLP endpoint for traces and metrics (`http://localhost:4317`). |
| `NEXUS_SEARXNG_API_KEY` | API key for the SearXNG web search instance, when required. |
| `NEXUS_SEARXNG_URL` | Base URL of the SearXNG web search instance, for live web search results. |

### Limits, tenancy and plumbing

| Variable | Effect |
|---|---|
| `NEXUS_TOOL_GEN_RATE_LIMIT` | Tool-generation requests allowed per window (`20`). |
| `NEXUS_RATE_LIMIT_FAIL_CLOSED` | `true` rejects on rate-limiter backend failure instead of allowing. |
| `NEXUS_PATTERN_INTERVAL_SECONDS` | Seconds between pattern-detection runs (`1800`). |
| `NEXUS_PLUGINS_DIR` | Directory scanned by `PluginLoader` (`plugins`). |
| `NEXUS_WORKSPACE_ROOT` | Root directory the file tools are confined to (`.`). |
| `NEXUS_TOOL_BRIDGE_HOST` | Set by `programmatic_tool_runner.py` for the `run_tool_script` child process: the loopback host of the host-side tool bridge (`127.0.0.1`). Not an operator knob. |
| `NEXUS_TOOL_BRIDGE_PORT` | Set alongside it: the ephemeral port the bridge bound for this one script run. |
| `NEXUS_TOOL_BRIDGE_TOKEN` | Set alongside it: the random per-run token the bridge requires on every sub-call. Never log it. |
| `NEXUS_TOOL_BRIDGE_TIMEOUT` | Set alongside it: the script's remaining wall-clock budget plus slack, used as the child's socket timeout. |
| `NEXUS_WEBHOOK_URL` | Resolved into `config.webhook_url`, consumed by `scripts/notify.py` webhook delivery (daemon-thread, 5s socket timeout, 10s hard join). |
| `NEXUS_LOG_BUFFER_LINES` | Per-process ring buffer of captured stdout/stderr lines (`1000`), served by `GET /api/v1/processes/{id}/logs`. |
| `NEXUS_REAP_ON_SHUTDOWN` | Terminate supervised children when the API process exits (`true`). `false` leaves long-running jobs alive across restarts. |
| `NEXUS_SUPERVISOR_HOST` | Bind address used only when `process_supervisor.py` is run as a standalone app (`127.0.0.1`). |
| `NEXUS_SUPERVISOR_PORT` | Bind port for that standalone app (`8765`). |

### Multi-agent upgrade layer

| Variable | Effect |
|---|---|
| `NEXUS_MODEL_ROUTING` | `1`/`true`/`yes` wraps the primary LLM in `RoutingProvider` + `TokenBudgetMiddleware` (complexity-based routing with local fallback). |
| `NEXUS_LOCAL_BACKEND` | Local tier for the router: `ollama` (default), `lmstudio`/`openai-compatible` for an OpenAI-compatible server, or `none` to disable. |
| `NEXUS_LMSTUDIO_URL` | Base URL of the LM Studio server when `NEXUS_LOCAL_BACKEND=lmstudio` (`http://127.0.0.1:1234/v1`). |
| `NEXUS_LMSTUDIO_MODEL_HIGH` | LM Studio model for HIGH-complexity fallbacks (`qwen/qwen3.5-9b`). |
| `NEXUS_LMSTUDIO_MODEL_LOW` | LM Studio model for LOW-complexity routine tasks (`deepseek-r1-distill-qwen-7b`). |
| `NEXUS_LOCAL_TIMEOUT` | Seconds the local tier allows per completion (`120`) - local inference needs far more than a socket check. |
| `NEXUS_OLLAMA_URL` | Base URL of the local Ollama server when `NEXUS_LOCAL_BACKEND=ollama` (`http://127.0.0.1:11434`). |
| `NEXUS_LOCAL_MODEL_HIGH` | Ollama model for HIGH-complexity fallbacks (`qwen3.5:9b`). |
| `NEXUS_LOCAL_MODEL_LOW` | Ollama model for LOW-complexity routine tasks (`qwen2.5-coder:7b-instruct`). |
| `NEXUS_DAILY_TOKEN_BUDGET` | Per-agent daily token cap for the budget middleware (`500000`); over-budget traffic routes down to the local tier. |
| `NEXUS_TOKEN_BUDGET_LEDGER` | Path of the per-day token spend ledger (`token_budget_ledger.json`), kept to the last 30 days. |
| `NEXUS_BRIDGE_TOKEN` | Shared secret required before a WebSocket client may speak on the headless IDE bridge. |
| `NEXUS_BRIDGE_ALLOWLIST` | Comma-separated op allowlist for the bridge; default is `ping,open`, with `run` and `edit` added only when the env explicitly includes them. |
| `NEXUS_BRIDGE_RATE_LIMIT` | Maximum allowed bridge commands per op within the rate window (`10`). |
| `NEXUS_BRIDGE_RATE_WINDOW_SECONDS` | Sliding window in seconds for bridge rate limiting (`60`). |

### Autonomous goals

The formation pipeline is off unless both `NEXUS_AUTONOMOUS_GOALS_ENABLED` and
a runnable goal source are set. Screened proposals land in `SCREENED`; shadow
mode holds them one gate earlier so an operator can inspect the plan before any
step executes.

| Variable | Effect |
|---|---|
| `NEXUS_AUTONOMOUS_GOALS_ENABLED` | Master switch for formation and the autonomous cycle endpoint (`false`). Without it the routes answer 503 rather than half-running. |
| `NEXUS_AUTONOMOUS_GOALS_SHADOW` | Keep screened goals in `SHADOWED` until approved (`true`). `false` lets a passing proposal go straight to `SCREENED` and become runnable. |
| `NEXUS_AUTONOMOUS_GOALS_BUDGET_SHARE` | Percent of the context/token budget autonomous work may consume (`10`). |
| `NEXUS_AUTONOMOUS_GOALS_MAX_PER_CYCLE` | Proposals generated per cycle (`3`). |
| `NEXUS_AUTONOMOUS_GOALS_CYCLE_INTERVAL` | Seconds between background cycles (`3600`). |
| `NEXUS_AUTONOMOUS_GOALS_SOURCE_PATTERNS` | Use recurring failure patterns as a goal source (`true`). |
| `NEXUS_AUTONOMOUS_GOALS_SOURCE_DREAMS` | Use dream-cycle recall gaps as a goal source (`false`). |
| `NEXUS_AUTONOMOUS_GOALS_SOURCE_SYNTHESIS` | Use LLM synthesis over recent activity as a goal source (`false`). |
| `NEXUS_AUTONOMOUS_GOALS_SIMILARITY_THRESHOLD` | Cosine similarity above which a proposal is rejected as a duplicate of an existing goal (`0.85`). |
| `NEXUS_AUTONOMOUS_GOALS_MIN_VOI` | Minimum value-of-information score a proposal must reach (`0.3`); below it the goal is screened out, not queued. |
| `NEXUS_AUTONOMOUS_GOALS_MAX_BLAST_RADIUS` | Largest acceptable blast radius (`reversible`): `reversible`, `contained`, or `irreversible`. Anything wider is rejected at screening. |

### Extended thinking

| Variable | Effect |
|---|---|
| `NEXUS_AI_THINKING_ENABLED` | Enables the thinking-mode capability advertised on `/v1/chat/capabilities` (`true`). |
| `NEXUS_AI_THINKING_EFFORT_LEVELS` | Comma-separated effort levels surfaced to the client (`low,medium,high`). |
| `NEXUS_AI_THINKING_MAX_TOKENS` | Ceiling on the visible answer after the thinking block (`4096`). |
| `NEXUS_AI_THINKING_BUDGET_TOKENS` | Ceiling on the reasoning block itself (`8192`). Providers that emit `reasoning_content` stream it separately. |
| `NEXUS_AI_THINKING_SEPARATE_BLOCK` | Return reasoning in its own block instead of inline with the answer (`true`). |

### Daemon and heal loop

These are read by the ops scripts (`scripts/`), not by the `src/` modules — the
[env-var guard](../tests/eval/test_docs_env_vars.py) scans both.

| Variable | Effect |
|---|---|
| `NEXUS_DAEMON_KILL_SWITCH` | `1` stops the overnight daemon, `0` disarms the switch; unset means the marker file `.nexus_overnight_stop` governs (create it to stop between items). |
| `NEXUS_DAEMON_BLACKOUTS` | Blackout windows for the daemon, e.g. `09:00-17:00,22:00-06:00` (default empty = run anytime). Wrap-around-midnight windows supported; invalid entries are skipped, not fatal. |
| `NEXUS_HEAL_PYTEST_TIMEOUT` | Seconds the heal loop allows per pytest run (`900`). |
| `NEXUS_API_KEY` | Key for the heal loop's primary LLM (falls back to `OPENAI_API_KEY`). Not the API server's auth map — that is `NEXUS_API_KEYS`. |

## See also

- [Dual-Loop Architecture](dual-loop.md)
- [Clean Architecture & Dependency Rule](clean-architecture.md)
- [Memory System](memory.md)
- [Modern AI Platform](ai-platform.md)
- [Backup & DR](backup-dr.md)
- [Upgrade Spaces](upgrade-spaces.md)
