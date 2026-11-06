"""Mathematical utilities plugin for NEXUS.

Exposes tools for descriptive statistics, number-theoretic factorization,
exact historical identity verification, cross-epoch term mapping and the
generation of checkable "alien" problem-solving paradigms (tropical, ternary,
non-commutative, modular and idempotent algebras).

Every generative tool returns an independently verified result - invented
paradigms are research directions, never claims of a mathematical discovery.
Conforms to the NEXUS plugin contract:
    TOOLS: list[Tool]
    HANDLERS: dict[str, Callable]
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Dict, List

from nexus.domain.discovery.corpus import CorpusIndex
from nexus.domain.discovery.identities import identity_catalog, verify_identity
from nexus.domain.discovery.paradigms import (
    FAMILIES,
    demonstrate,
    generate_paradigm,
    invent_subject,
    paradigm_catalog,
)
from nexus.domain.entities.tool import Tool, ToolStatus
from nexus.domain.value_objects.schema import JSONSchema

TOOLS: List[Tool] = [
    Tool(
        id="math_statistics",
        name="math_statistics",
        description="Calculate descriptive statistics (count, mean, median, min, max, variance) for a list of numbers.",
        input_schema=JSONSchema(
            type="object",
            properties={
                "numbers": {
                    "type": "array",
                    "items": {"type": "number"},
                    "description": "List of numeric values",
                }
            },
            required=["numbers"],
        ),
        output_schema=JSONSchema(
            type="object",
            properties={
                "count": {"type": "integer"},
                "mean": {"type": "number"},
                "median": {"type": "number"},
                "min": {"type": "number"},
                "max": {"type": "number"},
                "variance": {"type": "number"},
            },
        ),
        status=ToolStatus.READY,
    ),
    Tool(
        id="prime_factors",
        name="prime_factors",
        description="Compute the prime factorization of a positive integer.",
        input_schema=JSONSchema(
            type="object",
            properties={
                "n": {
                    "type": "integer",
                    "description": "Integer to factorize (must be >= 2)",
                }
            },
            required=["n"],
        ),
        output_schema=JSONSchema(
            type="object",
            properties={
                "factors": {
                    "type": "array",
                    "items": {"type": "integer"},
                }
            },
        ),
        status=ToolStatus.READY,
    ),
]


async def _math_statistics(params: Dict[str, Any]) -> Dict[str, Any]:
    numbers = params.get("numbers", [])
    if not numbers:
        return {"error": "numbers list must not be empty"}

    n = len(numbers)
    mean_val = sum(numbers) / n
    sorted_nums = sorted(numbers)
    if n % 2 == 1:
        median_val = float(sorted_nums[n // 2])
    else:
        median_val = float((sorted_nums[n // 2 - 1] + sorted_nums[n // 2]) / 2.0)

    variance_val = sum((x - mean_val) ** 2 for x in numbers) / n if n > 1 else 0.0

    return {
        "count": n,
        "mean": round(mean_val, 4),
        "median": round(median_val, 4),
        "min": float(min(numbers)),
        "max": float(max(numbers)),
        "variance": round(variance_val, 4),
    }


async def _prime_factors(params: Dict[str, Any]) -> Dict[str, Any]:
    n = params.get("n")
    if not isinstance(n, int) or n < 2:
        return {"error": "n must be an integer >= 2"}

    factors: List[int] = []
    d = 2
    temp = n
    while d * d <= temp:
        while temp % d == 0:
            factors.append(d)
            temp //= d
        d += 1
    if temp > 1:
        factors.append(temp)

    return {"factors": factors}


HANDLERS: Dict[str, Any] = {
    "math_statistics": _math_statistics,
    "prime_factors": _prime_factors,
}


# ── Scientific synthesis tools (ancient theorems + alien paradigms) ─────────


def _schema_tool(tool_id: str, description: str, properties: dict, required: list[str], output: dict) -> Tool:
    return Tool(
        id=tool_id,
        name=tool_id,
        description=description,
        input_schema=JSONSchema(type="object", properties=properties, required=required),
        output_schema=JSONSchema(type="object", properties=output),
        status=ToolStatus.READY,
    )


TOOLS.extend(
    [
        _schema_tool(
            "math_identity_catalog",
            "List machine-checkable historical and algebraic identities (Brahmagupta, Euler, Degen 1818, Sophie Germain, Lagrange, Hurwitz).",
            {},
            [],
            {"identities": {"type": "array"}, "count": {"type": "integer"}},
        ),
        _schema_tool(
            "math_identity_check",
            "Verify one historical algebraic identity with exact integer arithmetic; never uses an LLM or floating-point proof.",
            {
                "identity": {"type": "string", "description": "Identity id from math_identity_catalog"},
                "samples": {"type": "integer", "description": "Number of random exact samples (1-200)"},
            },
            ["identity"],
            {
                "identity_id": {"type": "string"},
                "passed": {"type": "boolean"},
                "samples": {"type": "integer"},
                "dimension": {"type": "integer"},
                "details": {"type": "string"},
            },
        ),
        _schema_tool(
            "math_cross_epoch_map",
            "Map a mathematical term to related concepts across eras, including rejected and superseded frameworks.",
            {
                "term": {"type": "string", "description": "Term to map, e.g. 'zero', 'algebra', 'atom'"},
                "limit": {"type": "integer", "description": "Max related records (1-20)"},
            },
            ["term"],
            {"term": {"type": "string"}, "matches": {"type": "array"}, "verified": {"type": "boolean"}},
        ),
        _schema_tool(
            "math_paradigm_invent",
            "Invent a new formal problem-solving paradigm (alien mathematics) and verify a canonical problem inside it.",
            {
                "seed": {"type": "integer", "description": "Deterministic seed"},
                "family": {"type": "string", "description": "Optional family, e.g. tropical_min_plus"},
                "domains": {"type": "array", "items": {"type": "string"}},
            },
            [],
            {
                "paradigm": {"type": "object"},
                "subject": {"type": "object"},
                "solution": {"type": "object"},
                "verified": {"type": "boolean"},
            },
        ),
        _schema_tool(
            "math_paradigm_catalog",
            "List one representative paradigm per supported algebra family with a verified demonstration.",
            {"seed": {"type": "integer"}},
            [],
            {
                "families": {"type": "array"},
                "paradigms": {"type": "array"},
                "all_verified": {"type": "boolean"},
            },
        ),
    ]
)


def _discovery_corpus() -> CorpusIndex:
    """Load the committed cross-epoch corpus (or an env-overridden copy)."""
    default = Path(__file__).resolve().parents[2] / "data" / "discovery" / "corpus.json"
    target = Path(os.environ.get("NEXUS_DISCOVERY_CORPUS") or default)
    return CorpusIndex.from_manifest(json.loads(target.read_text(encoding="utf-8")))


async def _math_identity_catalog(params: Dict[str, Any]) -> Dict[str, Any]:
    items = [
        {
            "id": s.id,
            "name": s.name,
            "kind": s.kind,
            "dimension": s.dimension,
            "corpus_id": s.corpus_id,
            "note": s.note,
        }
        for s in identity_catalog()
    ]
    return {"identities": items, "count": len(items)}


async def _math_identity_check(params: Dict[str, Any]) -> Dict[str, Any]:
    identity = str(params.get("identity", "degen_eight_square"))
    samples = max(1, min(int(params.get("samples", 24)), 200))
    try:
        return verify_identity(identity, samples=samples).to_dict()
    except KeyError as exc:
        return {"error": str(exc), "available": [s.id for s in identity_catalog()]}


async def _math_cross_epoch_map(params: Dict[str, Any]) -> Dict[str, Any]:
    term = str(params.get("term", "")).strip()
    if not term:
        return {"error": "term must not be empty"}
    limit = max(1, min(int(params.get("limit", 8)), 20))
    index = _discovery_corpus()
    matches: List[Dict[str, Any]] = []
    for record in index.by_term(term)[:limit]:
        related = [
            {
                "id": other.id,
                "label": other.label,
                "era": other.era,
                "domain": other.domain,
                "status": other.status,
                "relation": link.relation,
                "confidence": link.confidence,
            }
            for other, link in index.related(record.id)[:6]
        ]
        matches.append(
            {
                "id": record.id,
                "label": record.label,
                "era": record.era,
                "status": record.status,
                "terms": list(record.terms),
                "related": related,
            }
        )
    return {
        "term": term,
        "matches": matches,
        "verified": bool(matches),
        "note": "Cross-epoch mapping is a curated corpus relation, not a proof.",
    }


async def _math_paradigm_invent(params: Dict[str, Any]) -> Dict[str, Any]:
    seed = int(params.get("seed", 1818))
    family = params.get("family")
    if family and family not in FAMILIES:
        return {"error": "unknown family", "available": list(FAMILIES)}
    domains = tuple(str(d) for d in params.get("domains", [])) or None
    spec = generate_paradigm(seed, family=family)
    solution = demonstrate(spec)
    return {
        "paradigm": spec.to_dict(),
        "subject": invent_subject(seed, domains),
        "solution": solution.to_dict(),
        "verified": solution.verified,
        "note": "An invented paradigm is a research direction, not a theorem.",
    }


async def _math_paradigm_catalog(params: Dict[str, Any]) -> Dict[str, Any]:
    seed = int(params.get("seed", 1818))
    specs = paradigm_catalog(seed)
    results = []
    for spec in specs:
        solution = demonstrate(spec)
        results.append({"paradigm": spec.to_dict(), "verified": solution.verified, "kind": solution.kind})
    return {
        "families": list(FAMILIES),
        "paradigms": results,
        "all_verified": all(r["verified"] for r in results),
    }


HANDLERS.update(
    {
        "math_identity_catalog": _math_identity_catalog,
        "math_identity_check": _math_identity_check,
        "math_cross_epoch_map": _math_cross_epoch_map,
        "math_paradigm_invent": _math_paradigm_invent,
        "math_paradigm_catalog": _math_paradigm_catalog,
    }
)
