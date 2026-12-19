"""Redis-backed WorkspaceRepository adapter for multi-replica deployments."""

from __future__ import annotations

import json
from typing import Any

from nexus.domain.entities.workspace import CurrentWorkspace, WorkspaceCandidate
from nexus.domain.ports.workspace_repository import WorkspaceRepository
from nexus.infrastructure.adapters.persistence.inmemory_workspace_repository import (
    InMemoryWorkspaceRepository,
)


class RedisWorkspaceRepository(WorkspaceRepository):
    """Stores active tenant workspace selection in a Redis hash."""

    HASH_KEY = "nexus:workspaces:current"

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

    async def get(self, tenant_id: str) -> CurrentWorkspace | None:
        client = await self._redis()
        raw = await client.hget(self.HASH_KEY, tenant_id)
        if not raw:
            return None
        try:
            return CurrentWorkspace.from_dict(json.loads(raw))
        except Exception:
            return None

    async def set(self, workspace: CurrentWorkspace) -> None:
        workspace.update_timestamp()
        client = await self._redis()
        await client.hset(self.HASH_KEY, workspace.tenant_id, json.dumps(workspace.to_dict()))

    async def clear(self, tenant_id: str) -> None:
        client = await self._redis()
        await client.hdel(self.HASH_KEY, tenant_id)

    async def list_candidates(self, tenant_id: str, root: str) -> list[WorkspaceCandidate]:
        # Candidate discovery inspects the local filesystem using the shared helper.
        scanner = InMemoryWorkspaceRepository.__new__(InMemoryWorkspaceRepository)
        return await scanner.list_candidates(tenant_id, root)
