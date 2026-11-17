"""Project CRUD endpoints for persistent project workspaces.

Projects let users upload files once and reference them across chat sessions.
Endpoints are tenant-scoped: a user can only manage their own projects.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from nexus.domain.entities.project import Project
from nexus.domain.value_objects.identity import Identity
from nexus.infrastructure.api.dependencies import get_container, require_identity

router = APIRouter(prefix="/api/projects", tags=["projects"])


class ProjectCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    metadata: dict[str, str] = Field(default_factory=dict)


class ProjectUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    metadata: dict[str, str] | None = None


class ProjectFile(BaseModel):
    path: str
    content: str


class ProjectResponse(BaseModel):
    project_id: str
    name: str
    tenant_id: str
    file_index: dict[str, str]
    created_at: str
    updated_at: str
    metadata: dict[str, str]


def _to_response(project: Project) -> ProjectResponse:
    return ProjectResponse(**project.as_dict())


def _get_project_repo(request: Request) -> Any:
    return get_container(request).project_repository


@router.post("", response_model=ProjectResponse, summary="Create a new project")
async def create_project(
    body: ProjectCreate,
    identity: Identity = Depends(require_identity),
    repo: Any = Depends(_get_project_repo),
) -> ProjectResponse:
    project = Project(name=body.name, tenant_id=identity.tenant_id, metadata=body.metadata)
    created = await repo.create(project)
    return _to_response(created)


@router.get("", response_model=list[ProjectResponse], summary="List all projects for the tenant")
async def list_projects(
    identity: Identity = Depends(require_identity),
    repo: Any = Depends(_get_project_repo),
) -> list[ProjectResponse]:
    projects = await repo.list(identity.tenant_id)
    return [_to_response(p) for p in projects]


@router.get("/{project_id}", response_model=ProjectResponse, summary="Get a project by ID")
async def get_project(
    project_id: str,
    identity: Identity = Depends(require_identity),
    repo: Any = Depends(_get_project_repo),
) -> ProjectResponse:
    project = await repo.get(project_id, identity.tenant_id)
    if project is None:
        raise HTTPException(status_code=404, detail="Project not found")
    return _to_response(project)


@router.patch("/{project_id}", response_model=ProjectResponse, summary="Update a project")
async def update_project(
    project_id: str,
    body: ProjectUpdate,
    identity: Identity = Depends(require_identity),
    repo: Any = Depends(_get_project_repo),
) -> ProjectResponse:
    project = await repo.get(project_id, identity.tenant_id)
    if project is None:
        raise HTTPException(status_code=404, detail="Project not found")
    if body.name is not None:
        project.name = body.name
    if body.metadata is not None:
        project.metadata = body.metadata
    updated = await repo.update(project)
    if updated is None:
        raise HTTPException(status_code=404, detail="Project not found")
    return _to_response(updated)


@router.delete("/{project_id}", summary="Delete a project")
async def delete_project(
    project_id: str,
    identity: Identity = Depends(require_identity),
    repo: Any = Depends(_get_project_repo),
) -> dict[str, str]:
    deleted = await repo.delete(project_id, identity.tenant_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Project not found")
    return {"status": "deleted"}


@router.post(
    "/{project_id}/files", response_model=ProjectResponse, summary="Add or update a file in a project"
)
async def add_project_file(
    project_id: str,
    body: ProjectFile,
    identity: Identity = Depends(require_identity),
    repo: Any = Depends(_get_project_repo),
) -> ProjectResponse:
    updated = await repo.add_file(project_id, identity.tenant_id, body.path, body.content)
    if updated is None:
        raise HTTPException(status_code=404, detail="Project not found")
    return _to_response(updated)


@router.delete(
    "/{project_id}/files/{path:path}", response_model=ProjectResponse, summary="Remove a file from a project"
)
async def remove_project_file(
    project_id: str,
    path: str,
    identity: Identity = Depends(require_identity),
    repo: Any = Depends(_get_project_repo),
) -> ProjectResponse:
    updated = await repo.remove_file(project_id, identity.tenant_id, path)
    if updated is None:
        raise HTTPException(status_code=404, detail="Project not found or file not in project")
    return _to_response(updated)
