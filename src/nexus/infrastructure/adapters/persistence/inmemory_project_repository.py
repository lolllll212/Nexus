"""In-memory ProjectRepository - process-local project workspaces."""

from __future__ import annotations

import threading

from nexus.domain.entities.project import Project
from nexus.domain.ports.project_repository import ProjectRepository


class InMemoryProjectRepository(ProjectRepository):
    """Process-local project store with tenant-scoped access."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._projects: dict[str, Project] = {}

    async def create(self, project: Project) -> Project:
        with self._lock:
            self._projects[project.project_id] = project
        return project

    async def get(self, project_id: str, tenant_id: str) -> Project | None:
        with self._lock:
            project = self._projects.get(project_id)
        if project is None or project.tenant_id != tenant_id:
            return None
        return project

    async def list(self, tenant_id: str) -> list[Project]:
        with self._lock:
            projects = [p for p in self._projects.values() if p.tenant_id == tenant_id]
        projects.sort(key=lambda p: p.updated_at, reverse=True)
        return projects

    async def update(self, project: Project) -> Project | None:
        with self._lock:
            if project.project_id not in self._projects:
                return None
            self._projects[project.project_id] = project
        return project

    async def delete(self, project_id: str, tenant_id: str) -> bool:
        with self._lock:
            project = self._projects.get(project_id)
            if project is None or project.tenant_id != tenant_id:
                return False
            del self._projects[project_id]
        return True

    async def add_file(self, project_id: str, tenant_id: str, path: str, content: str) -> Project | None:
        with self._lock:
            project = self._projects.get(project_id)
            if project is None or project.tenant_id != tenant_id:
                return None
            project.add_file(path, content)
            self._projects[project_id] = project
        return project

    async def remove_file(self, project_id: str, tenant_id: str, path: str) -> Project | None:
        with self._lock:
            project = self._projects.get(project_id)
            if project is None or project.tenant_id != tenant_id:
                return None
            project.remove_file(path)
            self._projects[project_id] = project
        return project
