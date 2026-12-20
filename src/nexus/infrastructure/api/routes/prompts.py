"""Prompt CRUD and activation endpoints.

These endpoints let operators manage system prompt versions at runtime:
- POST /api/prompts  → create a new version (optionally activate)
- GET  /api/prompts  → list all versions of a name
- GET  /api/prompts/active  → return the active version
- POST /api/prompts/{name}/activate  → activate a specific version
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from nexus.domain.ports.prompt_store import PromptStore
from nexus.domain.value_objects.identity import Identity, Role
from nexus.domain.value_objects.system_prompt import SystemPrompt
from nexus.infrastructure.api.dependencies import get_container, require_identity

router = APIRouter(prefix="/api/prompts", tags=["prompts"])


def _require_admin(identity: Identity = Depends(require_identity)) -> Identity:
    """Only admins may change prompt versions."""
    if identity.role != Role.ADMIN:
        raise HTTPException(status_code=403, detail="Admin privileges required")
    return identity


@router.post("", response_model=SystemPrompt, summary="Create a new prompt version")
async def create_prompt(
    prompt: SystemPrompt,
    admin: Identity = Depends(_require_admin),
    store: PromptStore = Depends(lambda request: get_container(request).prompt_store),  # type: ignore[attr-defined]
) -> SystemPrompt:
    """Create the next version of ``prompt.name``.  If ``activate=True`` the new
    version becomes active immediately; otherwise the previously active version
    stays active."""
    created = await store.create(
        name=prompt.name,
        content=prompt.content,
        metadata=dict(prompt.metadata or {}),
        activate=prompt.active,
    )
    return created


@router.get("", response_model=list[SystemPrompt], summary="List all versions of a prompt name")
async def list_versions(
    name: str,
    admin: Identity = Depends(_require_admin),
    store: PromptStore = Depends(lambda request: get_container(request).prompt_store),  # type: ignore[attr-defined]
) -> list[SystemPrompt]:
    """Return every version of ``name`` in ascending version order."""
    return await store.list_versions(name)


@router.get("/active", response_model=SystemPrompt | None, summary="Return the active version")
async def get_active(
    name: str,
    admin: Identity = Depends(_require_admin),
    store: PromptStore = Depends(lambda request: get_container(request).prompt_store),  # type: ignore[attr-defined]
) -> SystemPrompt | None:
    """Return the currently active version of ``name``, or ``None`` if unknown."""
    return await store.get_active(name)


@router.post("/{name}/activate/{version}", response_model=SystemPrompt, summary="Activate a specific version")
async def activate_version(
    name: str,
    version: int,
    admin: Identity = Depends(_require_admin),
    store: PromptStore = Depends(lambda request: get_container(request).prompt_store),  # type: ignore[attr-defined]
) -> SystemPrompt:
    """Activate ``version`` of ``name``.  Returns the activated prompt."""
    activated = await store.activate(name, version)
    if activated is None:
        raise HTTPException(status_code=404, detail=f"Prompt {name} version {version} not found")
    return activated
