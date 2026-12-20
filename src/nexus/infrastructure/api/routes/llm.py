"""LLM model management endpoints for the chat UI.

Serves the model picker in frontend/chat.html:
- GET  /api/llm/models  → model catalog (active, local, nim)
- POST /api/llm/model   → switch model / save NVIDIA NIM API key

These are thin adapters over the existing nim.router and container state.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from nexus.infrastructure.adapters.llm.nvidia_nim_provider import (
    fetch_live_nim_models,
    get_cached_nim_model_ids,
    get_cached_nim_models,
)
from nexus.infrastructure.api.dependencies import get_container, require_identity
from nexus.infrastructure.di.container import Container

router = APIRouter(prefix="/api/llm", tags=["llm"], dependencies=[Depends(require_identity)])


class ModelSwitchRequest(BaseModel):
    provider: str
    model: str
    api_key: str | None = None


class ModelSwitchResponse(BaseModel):
    ok: bool
    needs_key: bool = False
    error: str | None = None
    active: dict[str, str] | None = None
    reachable: bool = False


@router.get("/models", response_model=dict[str, Any])
async def list_llm_models(container: Container = Depends(get_container)) -> dict[str, Any]:
    """Return the model catalog in the shape the chat UI expects.

    Shape:
      {
        "active": {"provider": "nim|local", "model": "..."},
        "local":  {"models": [...], "reachable": bool},
        "nim":    {"models": [...]}           # NVIDIA NIM catalog entries
      }
    """
    nim = getattr(container, "nim_provider", None)
    llm = getattr(container, "llm", None)

    active_model = getattr(nim, "model", None) if nim is not None else None
    active_provider = "nim" if nim is not None else "local"
    has_key = bool(getattr(nim, "has_api_key", False)) if nim is not None else False

    # Local models (from the cortex LLM if it's a local provider)
    local_models: list[str] = []
    local_reachable = False
    if llm is not None and llm is not nim:
        local_models = [getattr(llm, "model", "")] if getattr(llm, "model", None) else []
        local_reachable = (
            bool(getattr(llm, "has_api_key", False)) or True
        )  # local is always "reachable" in-process

    # Merged curated + live-discovered free NIM catalog
    if nim is not None and has_key:
        nim_models, _ = await fetch_live_nim_models(
            base_url=getattr(nim, "base_url", "https://integrate.api.nvidia.com/v1"),
            api_key=getattr(nim, "_api_key", ""),
        )
    else:
        nim_models = get_cached_nim_models()

    return {
        "active": {"provider": active_provider, "model": active_model or "auto"},
        "local": {"models": local_models, "reachable": local_reachable},
        "nim": {"models": nim_models, "has_api_key": has_key, "active_model": active_model},
    }


@router.post("/model", response_model=ModelSwitchResponse)
async def switch_llm_model(
    req: ModelSwitchRequest,
    container: Container = Depends(get_container),
) -> ModelSwitchResponse:
    """Switch the active model or save a NVIDIA NIM API key.

    Body:
      { "provider": "nim", "model": "nvidia/nemotron-...", "api_key": "nvapi-..." }
    """
    nim = getattr(container, "nim_provider", None)
    if nim is None:
        return ModelSwitchResponse(
            ok=False,
            error="NVIDIA NIM provider not configured",
            needs_key=True,
        )

    # Save API key if provided
    if req.api_key:
        try:
            nim.set_api_key(req.api_key)
            if hasattr(container, "config") and container.config is not None:
                container.config.nvidia_api_key = req.api_key
        except Exception as exc:  # pragma: no cover - defensive
            return ModelSwitchResponse(
                ok=False,
                error=f"Failed to save API key: {exc}",
                needs_key=True,
            )

    # If no key and provider has none, tell the frontend to show the key row
    if not nim.has_api_key:
        return ModelSwitchResponse(
            ok=False,
            needs_key=True,
            error="NVIDIA NIM API key required",
            active={"provider": "nim", "model": getattr(nim, "model", "")},
            reachable=False,
        )

    # Switch model if requested
    if req.model and req.model != getattr(nim, "model", None):
        supported_ids = get_cached_nim_model_ids()
        if req.model not in supported_ids and req.model != "auto":
            # Refresh live catalog once if key is configured before rejecting.
            if nim.has_api_key:
                merged, _ = await fetch_live_nim_models(
                    base_url=getattr(nim, "base_url", "https://integrate.api.nvidia.com/v1"),
                    api_key=getattr(nim, "_api_key", ""),
                )
                supported_ids = [m["id"] for m in merged]
        if req.model not in supported_ids and req.model != "auto":
            return ModelSwitchResponse(
                ok=False,
                error=f"Unknown model '{req.model}'. Supported: {', '.join(supported_ids[:20])}",
            )
        try:
            nim.model = req.model
            if hasattr(container, "config") and container.config is not None:
                container.config.nim_model = req.model
        except Exception as exc:  # pragma: no cover - defensive
            return ModelSwitchResponse(
                ok=False,
                error=f"Failed to switch model: {exc}",
            )

    return ModelSwitchResponse(
        ok=True,
        active={"provider": "nim", "model": getattr(nim, "model", "")},
        reachable=nim.has_api_key,
    )
