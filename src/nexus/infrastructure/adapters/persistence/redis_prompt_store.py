"""Redis-backed PromptStore adapter for shared versioned system prompts."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import datetime
from typing import Any

from nexus.domain.ports.prompt_store import PromptStore
from nexus.domain.value_objects.system_prompt import SystemPrompt


def _prompt_to_dict(prompt: SystemPrompt) -> dict[str, Any]:
    return {
        "name": prompt.name,
        "content": prompt.content,
        "version": prompt.version,
        "id": prompt.id,
        "active": prompt.active,
        "created_at": prompt.created_at.isoformat(),
        "metadata": dict(prompt.metadata),
    }


def _prompt_from_dict(data: dict[str, Any]) -> SystemPrompt:
    return SystemPrompt(
        name=data["name"],
        content=data["content"],
        version=int(data["version"]),
        id=data.get("id", ""),
        active=bool(data.get("active", False)),
        created_at=datetime.fromisoformat(data["created_at"]),
        metadata=dict(data.get("metadata") or {}),
    )


class RedisPromptStore(PromptStore):
    """Stores monotonically versioned global system prompts in Redis."""

    NAMES_KEY = "nexus:prompts:names"
    VERSIONS_PREFIX = "nexus:prompts:versions:"

    def __init__(
        self,
        redis_url: str = "redis://localhost:6379",
        *,
        client: Any | None = None,
    ) -> None:
        self._redis_url = redis_url
        self._client = client
        self._pending_seeds: list[tuple[str, str, dict[str, Any]]] = []

    async def _redis(self) -> Any:
        if self._client is None:
            import redis.asyncio as aioredis

            self._client = aioredis.from_url(self._redis_url, decode_responses=True)
        return self._client

    def _key(self, name: str) -> str:
        return f"{self.VERSIONS_PREFIX}{name}"

    def seed(self, name: str, content: str, *, metadata: dict[str, Any] | None = None) -> None:
        """Queue a default prompt to seed lazily on first async access if absent."""
        self._pending_seeds.append((name, content, dict(metadata or {})))

    async def _load_versions(self, client: Any, name: str) -> list[SystemPrompt]:
        raw = await client.get(self._key(name))
        if not raw:
            return []
        try:
            items = json.loads(raw)
        except json.JSONDecodeError:
            return []
        return [_prompt_from_dict(item) for item in items]

    async def _save_versions(self, client: Any, name: str, versions: list[SystemPrompt]) -> None:
        await client.set(self._key(name), json.dumps([_prompt_to_dict(p) for p in versions]))
        await client.sadd(self.NAMES_KEY, name)

    async def _ensure_seeded(self, client: Any) -> None:
        if not self._pending_seeds:
            return
        pending = list(self._pending_seeds)
        self._pending_seeds.clear()
        for name, content, metadata in pending:
            if not await self._load_versions(client, name):
                prompt = SystemPrompt(name=name, content=content, version=1, active=True, metadata=metadata)
                await self._save_versions(client, name, [prompt])

    async def create(
        self,
        name: str,
        content: str,
        *,
        metadata: dict[str, Any] | None = None,
        activate: bool = False,
    ) -> SystemPrompt:
        client = await self._redis()
        await self._ensure_seeded(client)
        versions = await self._load_versions(client, name)
        version = (versions[-1].version + 1) if versions else 1
        prompt = SystemPrompt(
            name=name,
            content=content,
            version=version,
            active=activate,
            metadata=dict(metadata or {}),
        )
        if activate:
            versions = [replace(p, active=False) for p in versions]
        versions.append(prompt)
        await self._save_versions(client, name, versions)
        return prompt

    async def get_active(self, name: str) -> SystemPrompt | None:
        client = await self._redis()
        await self._ensure_seeded(client)
        for prompt in reversed(await self._load_versions(client, name)):
            if prompt.active:
                return prompt
        return None

    async def get(self, name: str, version: int) -> SystemPrompt | None:
        client = await self._redis()
        await self._ensure_seeded(client)
        for prompt in await self._load_versions(client, name):
            if prompt.version == version:
                return prompt
        return None

    async def list_active(self) -> list[SystemPrompt]:
        client = await self._redis()
        await self._ensure_seeded(client)
        names = await client.smembers(self.NAMES_KEY) or set()
        active: list[SystemPrompt] = []
        for name in sorted(names):
            for prompt in reversed(await self._load_versions(client, name)):
                if prompt.active:
                    active.append(prompt)
                    break
        return active

    async def list_versions(self, name: str) -> list[SystemPrompt]:
        client = await self._redis()
        await self._ensure_seeded(client)
        return await self._load_versions(client, name)

    async def activate(self, name: str, version: int) -> SystemPrompt | None:
        client = await self._redis()
        await self._ensure_seeded(client)
        versions = await self._load_versions(client, name)
        if not any(p.version == version for p in versions):
            return None
        updated = [replace(p, active=(p.version == version)) for p in versions]
        await self._save_versions(client, name, updated)
        return next(p for p in updated if p.version == version)
