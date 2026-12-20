"""Redis-backed, tenant-scoped ProjectRepository adapter."""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from nexus.domain.entities.project import Project
from nexus.domain.ports.project_repository import ProjectRepository


def _project_from_dict(data: dict[str, Any]) -> Project:
    return Project(
        project_id=data["project_id"],
        name=data.get("name", ""),
        tenant_id=data.get("tenant_id", "default"),
        file_index=dict(data.get("file_index") or {}),
        created_at=datetime.fromisoformat(data["created_at"]),
        updated_at=datetime.fromisoformat(data["updated_at"]),
        metadata=dict(data.get("metadata") or {}),
    )


class RedisProjectRepository(ProjectRepository):
    """Stores persistent project workspaces in Redis hashes partitioned by tenant."""

    KEY_PREFIX = "nexus:projects:"

    def __init__(
        self,
        redis_url: str = "redis://localhost:6379",
        *,
        client: Any | None = None,
    ) -> None:
        self._redis_url = redis_url
        self._client = client

    async def _redis(self) -> Any:
        if self._client is None:
            import redis.asyncio as aioredis

            self._client = aioredis.from_url(self._redis_url, decode_responses=True)
        return self._client

    def _key(self, tenant_id: str) -> str:
        return f"{self.KEY_PREFIX}{tenant_id}"

    async def create(self, project: Project) -> Project:
        client = await self._redis()
        await client.hset(self._key(project.tenant_id), project.project_id, json.dumps(project.as_dict()))
        return project

    async def get(self, project_id: str, tenant_id: str) -> Project | None:
        client = await self._redis()
        raw = await client.hget(self._key(tenant_id), project_id)
        if not raw:
            return None
        try:
            project = _project_from_dict(json.loads(raw))
        except Exception:
            return None
        return project if project.tenant_id == tenant_id else None

    async def list(self, tenant_id: str) -> list[Project]:
        client = await self._redis()
        raw_map = await client.hgetall(self._key(tenant_id)) or {}
        projects: list[Project] = []
        for raw in raw_map.values():
            try:
                projects.append(_project_from_dict(json.loads(raw)))
            except Exception:
                continue
        projects.sort(key=lambda p: p.updated_at, reverse=True)
        return projects

    async def update(self, project: Project) -> Project | None:
        client = await self._redis()
        key = self._key(project.tenant_id)
        if await client.hget(key, project.project_id) is None:
            return None
        await client.hset(key, project.project_id, json.dumps(project.as_dict()))
        return project

    async def delete(self, project_id: str, tenant_id: str) -> bool:
        client = await self._redis()
        removed = await client.hdel(self._key(tenant_id), project_id)
        return bool(removed)

    async def add_file(self, project_id: str, tenant_id: str, path: str, content: str) -> Project | None:
        project = await self.get(project_id, tenant_id)
        if project is None:
            return None
        project.add_file(path, content)
        return await self.update(project)

    async def remove_file(self, project_id: str, tenant_id: str, path: str) -> Project | None:
        project = await self.get(project_id, tenant_id)
        if project is None:
            return None
        project.remove_file(path)
        return await self.update(project)
