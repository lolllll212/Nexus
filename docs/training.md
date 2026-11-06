# How to Train the NEXUS Framework (RL Loop)

NEXUS improves through a **reinforcement-lite loop**: it answers hard
questions, an LLM judge grades each answer 0–10 against a rubric, scored
pairs land in a reward store, and the highest-rated answers become few-shot
exemplars that are injected into future prompts. Training runs in three
modes: manual rounds, the daily background loop, and **tool-grounded rounds**
where answers must be backed by live tool output.

## The loop, in one picture

```
question ──▶ cortex (+ tools ──▶ shared blackboard) ──▶ answer
                                                           │
        exemplars ◀── reward store ◀── judge (0-10 + critique)
             └──────────────▶ next answers improve
```

## 1. Run a training round

```powershell
# answer + judge 3 fresh questions (skips already-scored ones)
Invoke-RestMethod "http://127.0.0.1:8001/api/training/run?n=3" -Method Post
```

- `n` caps how many *new* questions are trained per call.
- Two corpora are pooled: the 30-question hard-question corpus (23 domains —
  Python internals, distributed systems, security, crypto, ML, databases,
  async, API design…) and the 6 **tool-grounded** questions that exercise
  live tools (git status, task queue, agent telemetry, memory query, repo
  reads, graph diagnostics).
- Each round: answer → judge → store → next run picks up new questions.

## 2. Tool-grounded rounds (the tools get trained too)

Corpus items with a `"tool"` field make the round **call the real tool**
(`run_tool_by_name`), publish the result on the **shared tool blackboard**,
and require the answer to be grounded in those actual values — the judge has
an extra rubric point for grounding. This trains tool-calling behavior, not
just prose. Add a new tool-grounded question by appending to
`TOOL_GROUND_CORPUS` in `backend/services/training.py`:

```python
{"id": "tg-my-tool", "tool": "git", "category": "tool-grounded",
 "q": "…", "rubric": ["answer uses live tool output", …]}
```

## 2b. Real-task rounds (objective verification)

Real-task rounds are different from the question corpus: instead of asking a
question and judging the answer with an LLM rubric, the brain is given real
engineering work (write a module, fix a bug) inside a fresh throwaway
workspace, and the reward is OBJECTIVE - the task ships its own verification
script, and the score is whether the generated code actually passes it.

| Outcome | Score |
| --- | --- |
| Passes verification first try | 10.0 |
| Passes after one repair round (with the traceback fed back) | 7.5 |
| Never passes | 3.0 |

Passing transcripts are stored as coding exemplars in
`data/coding_examples.json`, so the brain trains on its own successful work.

```powershell
Invoke-RestMethod -Uri http://127.0.0.1:8001/api/training/run-tasks `
  -Method Post -ContentType application/json -Body '{"n": 2, "repair": true}'
```

The request body: `n` = how many not-yet-attempted tasks to run (tasks already
in the reward store are skipped), `repair` = give the model one repair round
with its own traceback when verification fails. Each response item carries the
task id, score, pass flag, attempt count and the tail of the verifier output.

## 3. Add hard questions

Append to `TRAINING_CORPUS` in `backend/services/training.py`:

```python
{"id": "unique-id", "category": "databases",
 "q": "the hard question",
 "rubric": ["key point 1", "key point 2", "key point 3"]}
```

Rules: unique `id`, ≥3 rubric key points (the judge scores against them),
prefer questions the current model gets *partially* wrong — that's where the
reward signal is. The corpus now spans 23 non-NEXUS domains; keep it broad.

## 4. Judge custom answers

```powershell
Invoke-RestMethod "http://127.0.0.1:8001/api/training/judge" -Method Post `
  -ContentType "application/json" `
  -Body '{"q": "…", "a": "…", "category": "…"}'
```

## 5. Read the progress

- `GET /api/training/stats` — total pairs, average score, **day-by-day
  averages**, per-category averages, top exemplars.
- Reward store: `backend/rl_training_state.json` (git-ignored).
- Exemplars: pairs scoring ≥ 8 are injected into future prompts when a
  similar question appears (token-overlap matching via `bb_get`-backed
  `_pick_exemplars`).

## 6. The daily loop

On backend startup a background task trains 3 questions every 24 hours —
no action needed. `POST /api/training/run` adds extra rounds on demand.

## 7. Cross-tool data sharing (the blackboard)

Every dispatched tool publishes its structured output to
`TOOL_BLACKBOARD` (`bb_put`); later tools and the synthesis pass read it
(`bb_get`/`bb_compact`). A multi-part question ("check git status and the
task queue") runs **both** tools and merges their data into one grounded
answer; deep research consumes the blackboard as shared context. Tools that
need what another tool knows get it through `bb_get(key)` or
`run_tool_by_name(name, query)`.

## 8. Autonomous discovery, curriculum and the phase gate

The pre-board build is **passive by design**: it indexes data, seeds concept
graphs and runs nightly evaluations. It does not train models, roll out
simulations or synthesise theorems. `scripts/phase_gate.py` is the single
source of truth for what is allowed:

```bash
python scripts/phase_gate.py --status                 # JSON phase + capabilities
python scripts/phase_gate.py --require full_training # exit 2 while gated
python scripts/phase_gate.py --unlock-training \
    --pass-rate 0.9 --min-pass-rate 0.5              # post-board + eval gate
```

`NEXUS_BOARD_EXAM_END`, `NEXUS_PHASE_OVERRIDE` and
`NEXUS_EVAL_MIN_PASS_RATE` configure it; see `docs/architecture-map.md` for the
full ops table. The nightly workflow remains `.github/workflows/eval-nightly.yml`
and the golden set remains `tests/eval/test_eval_gate.py`.

### 110-repository curriculum

`data/curriculum/repositories.json` holds exactly 110 real GitHub repositories:
30 coding plus ten each in biology, cyber/OSINT, physics, chemistry, new-life
problems, AI/ML, radio-frequency and math synthesis. Every entry is
`mode="passive-indexing"` and `phase="pre_board"`. Rebuild or verify it with:

```bash
python scripts/build_curriculum.py --curate-only   # deterministic, no network
python scripts/build_curriculum.py                 # refresh metadata via GitHub
```

`CurriculumIndex.validate()` checks the count, duplicate ids, GitHub URLs,
ingest patterns and passive mode. `CurriculumIngester` only reads already
checked-out repositories under `data/curriculum/checkouts`; it never clones or
fetches.

### Cross-epoch discovery corpus

`data/discovery/corpus.json` contains 109 citable records and 102 typed links
across ancient, classical, medieval, early-modern, modern and contemporary
eras, including rejected and superseded frameworks. `scripts/build_corpus.py`
regenerates it; `NEXUS_DISCOVERY_CORPUS` overrides the path. `CorpusIndex`
provides term clusters, cross-epoch pairs and rejected-framework bridges, and
`seed_corpus()` on the Neo4j / Qdrant adapters seeds them as UUIDv5 concepts and
semantic memories without any training call.

Historical identities (Brahmagupta-Fibonacci, Euler four-square, Degen's 1818
eight-square, Sophie Germain, Lagrange/Binet-Cauchy, Hurwitz's 1-2-4-8 bound)
are verified with exact integer arithmetic. The complexity firewall keeps
`P vs NP`, ETH and SETH explicitly open: a generated candidate is always
`unverified` unless a trusted checker, a hash-matched proof and at least two
replications all agree. `plugins/math_tools` exposes these checks as plugin
tools, plus tropical, Kleene/Lukasiewicz ternary, balanced-ternary,
quaternion, modular and Boolean paradigm solvers.

### Non-stop passive learning

`ContinuousLearner` re-reads a reviewed 12-topic internet syllabus and the
110-repo manifest every cycle, stores idempotent, verifiable
`CodingExample` index records through `AutoLearner.learn_reference()`, and
checks beyond-binary perception (trinary entropy and IQ/lab traces). No HTTP
request is made. The overnight daemon runs one cycle per iteration after all
kill-switch, blackout and budget gates; `DreamSessionUseCase` runs the same
callable as optional Phase 0 and records the result as `passive_learning`.

Dreaming also merges and prunes the subcortical neural mini-architecture's
fast-weight `AdapterDelta`s (Phase 4b) and `LoRAPipeline` reports that
consolidation on every result path. Full training still requires a passing
golden-set eval and the post-board phase.

### Simulation, robotics and defensive auditing

`WorldSimulation` runs deterministic, invariant-checked models for physics
(energy), chemistry (mass conservation), biology (SIR conservation), quantum
(unit norm and Bell probabilities), exact math identities, coding scaffolds
and 2D differential-drive robotics. `WorldSimulationUseCase` gates these
rollouts, can hand coding scaffolds to `DockerSandbox.run_simulation_bundle()`
for isolated execution, and stores verified reports as procedural memory.
`GET /api/holo/robotics/scenarios` lists the virtual robotics curriculum;
`POST /api/holo/robotics/simulate` runs a gated episode. `frontend/holo.html`
and `frontend/workspace/robot.js` provide an offline browser preview.

`POST /api/rea/deep-audit` composes a defensive REA MCP plan
(`python scripts/rea_mcp.py --audit-plan <target>`), a bounded static scan,
the passive security/OSINT posture and the shared execution-quality contract.
`POST /api/rea/deep-audit` never executes an exploit and never applies a patch.
The FastAPI app installs `TopLevelErrorHandler` globally: it redacts
credentials, classifies the failure, grades the explanation, runs a defensive
audit and only then invokes the policy-gated `SelfHealUseCase` when a DI
container is attached. `python scripts/heal_loop.py --dry-run --deep-audit`
adds the same read-only findings to patch proposals, which still require
consensus review.

---

## 9. Using the knowledge nexus (human-like, verifiable, offline)

Sections 1-8 describe how NEXUS *builds* knowledge. This section describes how
a person, the cortex ReAct loop, MCP or a swarm actually *uses* it. The entry
point is `KnowledgeNexus` in `src/nexus/application/knowledge/nexus.py`: one
natural-language question in, one `KnowledgeAnswer` out.

### What "better than a human" means here

A human recalls a handful of facts and often cannot show their work. The nexus
searches all 109 corpus records and all 110 curriculum entries, follows typed
cross-epoch links (including rejected and superseded frameworks), re-derives
historical identities with exact integer arithmetic, solves invented paradigms
against an independent reference, grades its own answer with the shared
execution-quality contract and cites every claim. It returns a reasoning trace,
a confidence value, explicit limitations and a checksum so the same question
reproduces the same answer. It never declares P vs NP, ETH or SETH resolved:
generated candidates stay `unverified` and the ETH timing probe stays
`suggestive_only`. No LLM, network call, crawl, training run or theorem proof
is involved.

### Ten new tools

The `plugins/knowledge_nexus` plugin registers ten `nexus_*` tools into the
live DI tool registry. `PluginLoader` now registers plugin `Tool` definitions
via `BuiltinToolRegistry.register_sync`, so `RegistryBackedToolExecutor` can
find them, `ProcessMessageUseCase` lists them in the ReAct tool catalog and MCP
can expose them. Previously the loader only merged handlers, which left plugin
tool IDs unknown to the registry.

| Tool | Purpose |
| --- | --- |
| `nexus_ask` | Natural-language question to cited answer with trace and limitations. |
| `nexus_search` | Exhaustive corpus + curriculum search with cross-epoch links. |
| `nexus_cross_epoch` | Term genealogy and typed bridges between eras. |
| `nexus_verify_identity` | Exact integer re-derivation of one or all six identities. |
| `nexus_solve_paradigm` | Verified demonstrations of invented algebra families. |
| `nexus_curriculum` | Look up passively indexed repositories by track or query. |
| `nexus_simulate` | Invariant-checked simulations, refused while the phase gate is closed. |
| `nexus_phase_status` | Live board-exam phase, allowed/gated capabilities, eval threshold. |
| `nexus_agents` | The eight specialist agents and their allowlists. |
| `nexus_audit` | Bounded, read-only defensive audit with a quality verdict. |

All ten are offline. Rollouts remain gated by `PhaseGate` and post-board
capabilities additionally require a passing golden-set eval gate.

### Eight new agents

`src/nexus/application/knowledge/agents.py` defines eight real
`nexus.domain.entities.agent.Agent` personas: `Nexus Oracle` (leader),
`Cross-Epoch Curator`, `Identity Verifier`, `Paradigm Synthesizer`,
`Curriculum Navigator`, `World Simulator`, `Defensive Auditor` and
`Continuous Learner`. Each has a system prompt and an allowlist of the new
`nexus_*` tools.

`KnowledgeAgentRunner` implements the existing `AgentRunner` protocol by asking
the shared nexus with that persona's specialty as the intent hint, so the
agents work without an LLM. `KnowledgeAgentFactory.bootstrap` idempotently
persists them into the existing `AgentRepository`; the container also exposes
`knowledge_swarm_coordinator`, which uses the deterministic runner with
`SwarmCoordinatorUseCase`. `KnowledgeCouncil.deliberate` fans a question out to
all specialists and has the leader synthesise a grounded final answer.

### HTTP surface

These read-only endpoints live in the existing `backend/routers/holo.py`
module, so no new route module is needed:

- `GET /api/nexus/status` - corpus/curriculum counts, validation problems,
  tool and agent counts, supported intents.
- `GET /api/nexus/capabilities` - intents, tools, agents and the verifiable
  checks.
- `GET /api/nexus/tools` - the ten tool IDs and whether they reached the live
  DI registry.
- `POST /api/nexus/ask` - body `{"question": "...", "depth": 5}`; returns the
  full `KnowledgeAnswer` including citations and `checksum`.
- `GET /api/nexus/agents` - the agent catalogue.
- `POST /api/nexus/council` - body `{"question": "..."}`; returns every
  specialist report plus the leader synthesis.
- `POST /api/nexus/agents/bootstrap` - identity-gated, idempotent persistence
  of the eight agents into the tenant's swarm repository.

Example:

```bash
curl -s -X POST http://localhost:8000/api/nexus/ask \
  -H 'Content-Type: application/json' \
  -d '{"question": "How did the eight-square identity reach modern algebra?"}'
```

The response names the records it used, the eras it bridged, the exact checks
that passed and anything it refused to claim.
