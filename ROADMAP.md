# NEXUS Roadmap

## Vision

NEXUS is an autonomous AI cognitive operating system that merges conscious reasoning (The Cortex) with subconscious synthesis (The Subcortex) into a unified cognitive architecture. The roadmap tracks milestones toward a production-grade, self-evolving agent framework.

---

## Milestones

### v0.1 - Core Cortex (Completed ✅)
**Target**: Q4 2025
- [x] Hexagonal architecture (ports & adapters) with CI-enforced domain isolation
- [x] ReAct loop with tool chaining, loop guards, and repair passes
- [x] NVIDIA NIM provider (Nemotron 3.5/Ultra, Llama 3.3 70B)
- [x] 20+ built-in tools (execution, workspace, research, git, database, perception)
- [x] Memory layer: Qdrant vectors + Neo4j graph + Redis streams
- [x] Modern AI Platform: guardrails, hybrid context, quality gate, feedback
- [x] SSRF guard with IP pinning + DNS rebinding protection
- [x] Fail-closed autonomy with cryptographic action hashes

### v0.2 - Subcortex & Self-Evolution (Completed ✅)
**Target**: Q1 2026
- [x] Entity synthesis from conversation events
- [x] Pattern detection & concept clustering
- [x] Dreaming engine (nightly cron, Fourier grid consolidation)
- [x] GenerateToolUseCase: synthesize, compile, register tools at runtime
- [x] SelfHealUseCase: pytest-driven patch generation + consensus review
- [x] SwarmCoordinator: multi-agent task fan-out
- [x] Recursive self-evolution: "How can I upgrade myself?" research loop

### v0.3 - Production Hardening (Completed ✅)
**Target**: Q2 2026
- [x] Prometheus metrics + `/healthz` `/readyz` probes
- [x] WebSocket telemetry stream (`/ws/telemetry`)
- [x] Docker Compose production stack (Redis, Neo4j, Qdrant, Celery)
- [x] Role-based access control (Admin/User)
- [x] Comprehensive test suite (735+ tests)
- [x] CI pipeline: lint, type-check, tests, architecture, security scan

### v0.4 - Multi-Modal & Enterprise Integration (In Progress 🚧)
**Target**: Q3 2026
- [x] Multimodal perception fallback (OCR, video frame sampling, audio transcription)
- [x] Voice input (Web Speech + MediaRecorder → Whisper)
- [x] Image/video/document upload + perception bridge
- [x] 16 enterprise integrations (GitHub, Google Drive, Slack, Notion, Jira, Linear, Gmail, PostgreSQL, REST, Webhooks, Ollama, OpenAI, Anthropic, Groq, NVIDIA NIM)
- [ ] OAuth 2.0 / OIDC for enterprise SSO
- [ ] Webhook delivery with retry + dead-letter queue
- [ ] Integration health monitoring dashboard

### v0.5 - Distributed Orchestration (Planned 📋)
**Target**: Q4 2026
- [ ] CRDT-based decentralized state sync across NEXUS nodes
- [ ] Multi-tenant isolation with resource quotas
- [ ] Cross-node swarm coordination (leader election, work stealing)
- [ ] Edge execution: WASM sandbox for sub-second cold starts
- [ ] Kubernetes operator for NEXUS deployment

### v1.0 - General Availability (Planned 📋)
**Target**: Q1 2027
- [ ] Stable API (v1) with semantic versioning
- [ ] SLA-backed enterprise support tier
- [ ] Audit logging & compliance reports (SOC 2, ISO 27001 aligned)
- [ ] Marketplace for community tools & blueprints
- [ ] Comprehensive documentation portal

---

## Active Workstreams

### 🔬 Research & Development
| ID | Title | Status | Owner | Target |
|----|-------|--------|-------|--------|
| RD-01 | Sub-second edge execution (WASM sandbox) | Research | tron | Q4 2026 |
| RD-02 | CRDT sync protocol for distributed NEXUS | Design | xenom | Q4 2026 |
| RD-03 | Neural-symbolic reasoning hybrid | Prototype | astra | Q1 2027 |
| RD-04 | Automated capability discovery | Active | astra | Q3 2026 |

### 🏗️ Engineering
| ID | Title | Status | Owner | Target |
|----|-------|--------|-------|--------|
| ENG-01 | OAuth/OIDC enterprise SSO | Backlog | xenom | Q3 2026 |
| ENG-02 | Webhook delivery with DLQ | In Progress | xenom | Q3 2026 |
| ENG-03 | Kubernetes operator | Planned | xenom | Q4 2026 |
| ENG-04 | Structured logging migration (JSON) | Active | opencode | Q3 2026 |
| ENG-05 | OpenTelemetry distributed tracing | Planned | xenom | Q4 2026 |

### 🎨 UX / Frontend
| ID | Title | Status | Owner | Target |
|----|-------|--------|-------|--------|
| UX-01 | Knowledge Graph 3D WebGPU renderer | Prototype | antigravity | Q3 2026 |
| UX-02 | Mobile compact cockpit PWA | Active | antigravity | Q3 2026 |
| UX-03 | Collaborative multi-user workspace | Planned | antigravity | Q1 2027 |

### 📚 Documentation & Community
| ID | Title | Status | Owner | Target |
|----|-------|--------|-------|--------|
| DOC-01 | Architecture decision records (ADRs) | Active | astra | Q3 2026 |
| DOC-02 | Plugin development guide | Planned | astra | Q4 2026 |
| DOC-03 | Video tutorial series | Planned | astra | Q4 2026 |

---

## Good First Issues

Looking to contribute? Start here:

- `good first issue` #123: Add OpenAPI examples for `/api/workspace/*` endpoints
- `good first issue` #124: Document `project_scan` tool output schema
- `good first issue` #125: Add unit tests for `hash_text` edge cases
- `good first issue` #126: Improve `preflight.py` error messages
- `good first issue` #127: Add Mermaid diagram for Subcortex flow
- `good first issue` #128: Type-hint `FakeContainer` fully

See [GitHub Issues](https://github.com/lolllll212/Nexus/issues?q=is%3Aissue+is%3Aopen+label%3A%22good+first+issue%22) for full list.

---

## Release Cadence

- **Patch** (v0.x.y): Weekly - bug fixes, security patches
- **Minor** (v0.y.0): Monthly - new features, tools, integrations
- **Major** (v1.0.0): Quarterly - breaking changes, architecture shifts

---

## Tracking

- **GitHub Milestones**: [v1.0-alpha Release](https://github.com/lolllll212/Nexus/milestones)
- **Project Board**: [Engineering Board](https://github.com/users/lolllll212/projects)
- **Discussions**: [Roadmap Discussion](https://github.com/lolllll212/Nexus/discussions/categories/roadmap)

---

*Roadmap is a living document. Dates are targets, not commitments. Contributions welcome.*