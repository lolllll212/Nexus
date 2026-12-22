"""
Model Catalog API — the model changer's source of truth.

Serves the Claude-style model picker in the web chat: every NVIDIA NIM model
the operator can switch to, enriched with the capability metadata the
capabilities panel renders (extended thinking / tool use / vision / code /
long context / research / streaming), plus which model is active by default
and whether a live NVIDIA key is configured (live vs simulation).

Selecting a model is a per-request affair: the chat endpoints accept a
`model` field and run that single request on the chosen NIM model without
mutating the shared provider, so this catalog never needs a write endpoint.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends

from nexus.domain.value_objects.coding_excellence import coding_capability_catalog
from nexus.infrastructure.adapters.llm.llm_pool import get_global_nim_breaker_registry
from nexus.infrastructure.adapters.llm.nvidia_nim_provider import (
    NIM_FALLBACK_CHAINS,
    SUPPORTED_NIM_MODELS,
    fetch_live_nim_models,
    get_cached_nim_models,
)
from nexus.infrastructure.api.dependencies import get_container, require_identity
from nexus.infrastructure.di.container import Container

router = APIRouter(
    prefix="/api/models",
    tags=["models"],
    dependencies=[Depends(require_identity)],
)

# Human labels for the capability keys carried by SUPPORTED_NIM_MODELS and
# rendered by the capabilities panel.
CAPABILITY_LABELS = {
    "reasoning": "Extended thinking",
    "tool_use": "Tool use",
    "code": "Code & artifacts",
    "vision": "Vision (images)",
    "long_context": "Long context",
    "research": "Deep research",
    "streaming": "Streaming replies",
}

AUTO_MODEL = {
    "id": "auto",
    "name": "NEXUS Auto",
    "provider": "NEXUS Cortex",
    "description": "Adaptive execution on the configured cortex: Nexus profiles task complexity and coding focus, then on NVIDIA NIM routes simple work to a fast model, hard work to a deep/flagship model, coding to a code-capable model, and images to a vision model—before quality-checking the result.",
    "tags": ["auto", "cortex", "adaptive"],
    "context_window": None,
    "speed": "balanced",
    "best_for": "Best default: effort- and coding-aware routing for clean UI, C, C++, Rust, Python, PHP, HTML5, XML, and Ruby with tools, verification, and repair",
    "capabilities": ["reasoning", "tool_use", "code", "vision", "long_context", "research", "streaming"],
}


@router.get("")
async def list_models(
    refresh: bool = False,
    container: Container = Depends(get_container),
) -> dict[str, Any]:
    """List selectable chat models (curated + live free NIM discovery) with capabilities."""
    provider = getattr(container, "nim_provider", None)
    active_model = getattr(provider, "model", None) if provider is not None else None
    has_key = bool(getattr(provider, "has_api_key", False)) if provider is not None else False
    execution_config = getattr(container, "ai_execution_config", None)
    execution_config = dict(execution_config) if isinstance(execution_config, dict) else {}
    adaptive_routing = bool(provider is not None and getattr(container, "llm", None) is provider)

    if provider is not None and (has_key or refresh):
        nim_entries, catalog_source = await fetch_live_nim_models(
            base_url=getattr(provider, "base_url", "https://integrate.api.nvidia.com/v1"),
            api_key=getattr(provider, "_api_key", ""),
            force_refresh=refresh,
        )
    else:
        nim_entries, catalog_source = get_cached_nim_models(), "curated"

    curated_ids = {m["id"] for m in SUPPORTED_NIM_MODELS}
    breaker_snapshot = get_global_nim_breaker_registry().snapshot(
        known_models=[str(m["id"]) for m in nim_entries if m.get("id")]
    )
    breaker_by_model = {str(item["model_id"]): item for item in breaker_snapshot.get("models", [])}

    auto_status = "healthy"
    if (
        breaker_snapshot["total_models"] > 0
        and breaker_snapshot["open_count"] >= breaker_snapshot["total_models"]
    ):
        auto_status = "open"
    elif breaker_snapshot["open_count"] > 0 or breaker_snapshot["degraded_count"] > 0:
        auto_status = "degraded"

    models: list[dict[str, Any]] = [
        dict(
            AUTO_MODEL,
            is_active=False,
            source="nexus-default",
            health={
                "status": auto_status,
                "is_open": auto_status == "open",
                "remaining_cooldown_s": 0.0,
                "consecutive_failures": 0,
                "last_error": "",
            },
        )
    ]
    default_model = active_model
    for entry in nim_entries:
        model: dict[str, Any] = dict(entry)
        model.setdefault("capabilities", ["tool_use", "streaming"])
        model.setdefault("context_window", None)
        model.setdefault("speed", "balanced")
        model.setdefault("best_for", "")
        model.setdefault("free", True)
        model["source"] = model.get("source") or "nvidia-nim"
        if model["id"] in curated_ids:
            model["source"] = "nvidia-nim"
        model["is_active"] = model["id"] == active_model
        b = breaker_by_model.get(str(model["id"]))
        model["health"] = {
            "status": b["status"] if b else "idle",
            "is_open": bool(b["is_open"]) if b else False,
            "remaining_cooldown_s": float(b["remaining_cooldown_s"]) if b else 0.0,
            "consecutive_failures": int(b["consecutive_failures"]) if b else 0,
            "last_error": str(b["last_error"]) if b else "",
        }
        if "default" in (model.get("tags") or []) and default_model is None:
            default_model = model["id"]
        models.append(model)

    return {
        "models": models,
        "active_model": active_model,
        "default_model": default_model or "auto",
        "provider_status": "live" if has_key else "simulation",
        "has_api_key": has_key,
        "catalog_source": catalog_source,
        "live_count": sum(1 for m in nim_entries if m["id"] not in curated_ids),
        "health_summary": {
            "total_models": breaker_snapshot["total_models"],
            "open_count": breaker_snapshot["open_count"],
            "degraded_count": breaker_snapshot["degraded_count"],
            "healthy_count": breaker_snapshot["healthy_count"],
        },
        "routing_tiers": {k: list(v) for k, v in NIM_FALLBACK_CHAINS.items()},
        "capability_labels": CAPABILITY_LABELS,
        "coding": coding_capability_catalog(),
        "execution": {
            "efforts": ["auto", "fast", "balanced", "deep", "max"],
            "default_effort": execution_config.get("default_effort", "auto"),
            "adaptive_model_routing": adaptive_routing,
            "quality_gate_enabled": bool(execution_config.get("quality_gate_enabled", True)),
            "native_tool_calling_enabled": bool(execution_config.get("native_tool_calling_enabled", True)),
            "quality_max_repairs": int(execution_config.get("quality_max_repairs", 3)),
            "max_tools_per_turn": int(execution_config.get("max_tools_per_turn", 48)),
            "max_matched_tools": int(execution_config.get("max_matched_tools", 16)),
            "max_tool_calls_per_turn": int(execution_config.get("max_tool_calls_per_turn", 600)),
            "max_react_iterations": int(execution_config.get("max_react_iterations", 200)),
        },
    }
