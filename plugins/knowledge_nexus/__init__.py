"""knowledge_nexus - the human-facing tool surface of the Nexus knowledge layer.

Ten ``nexus_*`` tools make the committed corpus, curriculum, exact identities,
invented paradigms, phase gate, simulators, defensive audit and specialist
agents callable from the cortex ReAct loop, the swarm, MCP and the HTTP API.
All handlers are offline, read-only and deterministic; simulation and training
remain phase-gated. No LLM, network call or model training is involved.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Any

from nexus.domain.entities.tool import Tool, ToolStatus
from nexus.domain.value_objects.schema import JSONSchema


def _schema(properties: dict[str, dict[str, Any]], required: list[str] | None = None) -> JSONSchema:
    return JSONSchema(properties=properties, required=required or [])


STRING = {"type": "string"}
INTEGER = {"type": "integer"}
NUMBER = {"type": "number"}


TOOLS: list[Tool] = [
    Tool(
        id="nexus_ask",
        name="nexus_ask",
        description="Ask the knowledge nexus a natural-language question; returns a cited answer with reasoning trace, verified checks and limitations.",
        input_schema=_schema({"question": STRING, "depth": INTEGER, "tenant_id": STRING}, ["question"]),
        output_schema=_schema({"answer": STRING, "verified": {"type": "boolean"}, "checksum": STRING}),
        status=ToolStatus.READY,
    ),
    Tool(
        id="nexus_search",
        name="nexus_search",
        description="Search every committed corpus record and curriculum repository for a query, with typed cross-epoch links.",
        input_schema=_schema({"query": STRING, "limit": INTEGER}, ["query"]),
        output_schema=_schema({"corpus": {"type": "array"}, "curriculum": {"type": "array"}}),
        status=ToolStatus.READY,
    ),
    Tool(
        id="nexus_cross_epoch",
        name="nexus_cross_epoch",
        description="Trace one term across eras: matching concepts plus the cross-epoch bridges that join them.",
        input_schema=_schema({"term": STRING, "limit": INTEGER}, ["term"]),
        output_schema=_schema({"records": {"type": "array"}, "bridges": {"type": "array"}}),
        status=ToolStatus.READY,
    ),
    Tool(
        id="nexus_verify_identity",
        name="nexus_verify_identity",
        description="Re-derive one or all historical composition identities with exact integer arithmetic; reports pass/fail never a proof of P vs NP.",
        input_schema=_schema({"identity": STRING, "samples": INTEGER}),
        output_schema=_schema({"checks": {"type": "object"}, "all_passed": {"type": "boolean"}}),
        status=ToolStatus.READY,
    ),
    Tool(
        id="nexus_solve_paradigm",
        name="nexus_solve_paradigm",
        description="Invent formal algebra paradigms and solve a canonical problem in each with an independent reference check.",
        input_schema=_schema({"seed": INTEGER, "family": STRING}),
        output_schema=_schema({"solutions": {"type": "array"}, "all_verified": {"type": "boolean"}}),
        status=ToolStatus.READY,
    ),
    Tool(
        id="nexus_curriculum",
        name="nexus_curriculum",
        description="Look up passively indexed repositories by track or free-text query across the 110-repository curriculum.",
        input_schema=_schema({"track": STRING, "query": STRING, "limit": INTEGER}),
        output_schema=_schema({"matches": {"type": "array"}, "counts": {"type": "object"}}),
        status=ToolStatus.READY,
    ),
    Tool(
        id="nexus_simulate",
        name="nexus_simulate",
        description="Run invariant-checked multi-domain simulations; refuses rollouts while the pre-board phase gate is closed.",
        input_schema=_schema({"domain": STRING, "steps": INTEGER}),
        output_schema=_schema({"gated": {"type": "boolean"}, "reports": {"type": "array"}}),
        status=ToolStatus.READY,
    ),
    Tool(
        id="nexus_phase_status",
        name="nexus_phase_status",
        description="Report the live board-exam phase gate status, allowed and gated capabilities and eval threshold.",
        input_schema=_schema({}),
        output_schema=_schema({"phase": STRING, "allowed": {"type": "array"}}),
        status=ToolStatus.READY,
    ),
    Tool(
        id="nexus_agents",
        name="nexus_agents",
        description="List the specialist knowledge agents, their missions and allowlisted tools, or detail one by name.",
        input_schema=_schema({"name": STRING}),
        output_schema=_schema({"agents": {"type": "array"}}),
        status=ToolStatus.READY,
    ),
    Tool(
        id="nexus_audit",
        name="nexus_audit",
        description="Run a bounded, read-only defensive audit of a repository path and grade the audit summary.",
        input_schema=_schema({"target": STRING, "max_files": INTEGER}),
        output_schema=_schema({"verified": {"type": "boolean"}, "findings": {"type": "array"}}),
        status=ToolStatus.READY,
    ),
]


@lru_cache(maxsize=1)
def _nexus() -> Any:
    from nexus.application.knowledge.nexus import KnowledgeNexus

    return KnowledgeNexus()


def _limit(params: dict[str, Any], key: str, default: int, maximum: int = 20) -> int:
    try:
        return max(1, min(int(params.get(key, default)), maximum))
    except (TypeError, ValueError):
        return default


def _record_brief(record: Any) -> dict[str, Any]:
    return {
        "id": record.id,
        "label": record.label,
        "era": record.era,
        "domain": record.domain,
        "status": record.status,
        "thinker": record.thinker,
        "year": record.year,
        "source": record.source,
    }


async def _ask(params: dict[str, Any]) -> dict[str, Any]:
    answer = await _nexus().ask(
        str(params["question"]),
        tenant_id=str(params.get("tenant_id", "default")),
        max_evidence=_limit(params, "depth", 5),
    )
    return answer.to_dict()


async def _search(params: dict[str, Any]) -> dict[str, Any]:
    from nexus.application.knowledge.nexus import default_curriculum

    query = str(params["query"])
    limit = _limit(params, "limit", 5)
    corpus = _nexus()._corpus.search(query, limit=limit)
    records = []
    for record in corpus:
        brief = _record_brief(record)
        brief["related"] = [
            {"id": other.id, "relation": link.relation, "era": other.era}
            for other, link in _nexus()._corpus.related(record.id)[:3]
        ]
        records.append(brief)
    index = default_curriculum()
    tokens = [word for word in query.lower().replace("-", " ").split() if len(word) > 2]
    matches = []
    for entry in index.entries:
        haystack = f"{entry.repo} {entry.track} {entry.description} {' '.join(entry.topics)}".lower()
        if not tokens or any(token in haystack for token in tokens):
            matches.append({"id": entry.id, "repo": entry.repo, "track": entry.track, "url": entry.url})
        if len(matches) >= limit:
            break
    return {"query": query, "corpus": records, "curriculum": matches}


async def _cross_epoch(params: dict[str, Any]) -> dict[str, Any]:
    index = _nexus()._corpus
    term = str(params["term"])
    limit = _limit(params, "limit", 8)
    records = [_record_brief(record) for record in index.by_term(term)[:limit]]
    bridges = []
    for source, target, link in index.cross_epoch_pairs():
        if (
            term.lower() in (source.label + " " + target.label).lower()
            or term.lower() in link.rationale.lower()
        ):
            bridges.append(
                {
                    "source": source.id,
                    "target": target.id,
                    "relation": link.relation,
                    "confidence": link.confidence,
                    "rationale": link.rationale[:160],
                }
            )
        if len(bridges) >= limit:
            break
    return {"term": term, "records": records, "bridges": bridges}


async def _verify_identity(params: dict[str, Any]) -> dict[str, Any]:
    from nexus.domain.discovery.identities import identity_catalog, verify_identity

    samples = _limit(params, "samples", 16, 64)
    requested = str(params.get("identity", "")).strip()
    specs = [spec for spec in identity_catalog() if not requested or spec.id == requested]
    if requested and not specs:
        return {"error": f"unknown identity {requested!r}", "known": [spec.id for spec in identity_catalog()]}
    checks = {spec.id: verify_identity(spec.id, samples=samples).to_dict() for spec in specs}
    return {
        "checks": checks,
        "all_passed": all(item["passed"] for item in checks.values()),
        "exact_integer_arithmetic": True,
        "open_conjectures": "P vs NP / ETH / SETH remain open",
    }


async def _solve_paradigm(params: dict[str, Any]) -> dict[str, Any]:
    from nexus.domain.discovery.paradigms import demonstrate, paradigm_catalog

    seed = int(params.get("seed", 1818))
    family = str(params.get("family", "")).strip()
    specs = [spec for spec in paradigm_catalog(seed) if not family or spec.family == family]
    solutions = []
    for spec in specs:
        solution = demonstrate(spec)
        solutions.append(
            {
                "paradigm": spec.id,
                "family": spec.family,
                "kind": solution.kind,
                "verified": solution.verified,
                "notes": solution.notes[:160],
            }
        )
    return {"seed": seed, "solutions": solutions, "all_verified": all(s["verified"] for s in solutions)}


async def _curriculum(params: dict[str, Any]) -> dict[str, Any]:
    from nexus.application.knowledge.nexus import default_curriculum

    index = default_curriculum()
    track = str(params.get("track", "")).strip()
    query = str(params.get("query", "")).strip().lower()
    limit = _limit(params, "limit", 10)
    if track:
        entries = index.by_track(track)
    else:
        entries = list(index.entries)
    matches = []
    for entry in entries:
        if query and query not in f"{entry.repo} {entry.description} {' '.join(entry.topics)}".lower():
            continue
        matches.append(
            {
                "id": entry.id,
                "repo": entry.repo,
                "track": entry.track,
                "url": entry.url,
                "mode": entry.mode,
                "topics": list(entry.topics)[:5],
            }
        )
        if len(matches) >= limit:
            break
    return {"matches": matches, "counts": index.counts(), "total": len(index), "problems": index.validate()}


async def _simulate(params: dict[str, Any]) -> dict[str, Any]:
    from nexus.application.autonomy.phase_gate import PhaseGate
    from nexus.application.subcortex.dreaming.multi_physics import WorldSimulation

    decision = PhaseGate().allow("simulation_rollout")
    if not decision.allowed:
        return {
            "gated": True,
            "phase": decision.phase.value,
            "reason": decision.reason,
            "reports": [],
            "network_calls": 0,
        }
    simulator = WorldSimulation()
    domain = str(params.get("domain", "")).strip()
    steps = _limit(params, "steps", 60, 500)
    specs = [spec for spec in simulator.default_suite(steps) if not domain or spec.domain_value == domain]
    result = simulator.run_many(specs)
    return {
        "gated": False,
        "all_verified": result.all_verified,
        "reports": [report.to_dict() for report in result.reports],
    }


async def _phase_status(params: dict[str, Any]) -> dict[str, Any]:
    from nexus.application.autonomy.phase_gate import PhaseGate

    gate = PhaseGate()
    return {
        "live": gate.status().to_dict(),
        "eval_threshold": gate.eval_threshold(),
        "simulation_rollout_allowed": gate.allow("simulation_rollout").allowed,
        "full_training_allowed": gate.allow("full_training").allowed,
    }


async def _agents(params: dict[str, Any]) -> dict[str, Any]:
    from nexus.application.knowledge.agents import AGENT_BY_NAME, KNOWLEDGE_AGENTS

    name = str(params.get("name", "")).strip()
    specs = [AGENT_BY_NAME[name]] if name in AGENT_BY_NAME else list(KNOWLEDGE_AGENTS)
    return {"agents": [spec.to_dict() for spec in specs], "count": len(KNOWLEDGE_AGENTS)}


async def _audit(params: dict[str, Any]) -> dict[str, Any]:
    from nexus.application.tools.deep_audit import DeepAuditUseCase

    target = str(params.get("target", "src/nexus/application/knowledge/nexus.py"))
    report = await DeepAuditUseCase().run(target, max_files=_limit(params, "max_files", 8, 60))
    return report.to_dict()


HANDLERS = {
    "nexus_ask": _ask,
    "nexus_search": _search,
    "nexus_cross_epoch": _cross_epoch,
    "nexus_verify_identity": _verify_identity,
    "nexus_solve_paradigm": _solve_paradigm,
    "nexus_curriculum": _curriculum,
    "nexus_simulate": _simulate,
    "nexus_phase_status": _phase_status,
    "nexus_agents": _agents,
    "nexus_audit": _audit,
}
