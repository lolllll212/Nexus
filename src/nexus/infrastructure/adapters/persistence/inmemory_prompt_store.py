"""In-memory PromptStore adapter.

Process-local, thread-safe, and version-monotonic per name. Suitable for a
single-process deployment (the default) and for tests; a shared deployment can
swap in a database adapter without touching the application layer.
"""

from __future__ import annotations

from dataclasses import replace
from threading import Lock
from typing import Any

from nexus.domain.ports.prompt_store import PromptStore
from nexus.domain.value_objects.system_prompt import SystemPrompt


class InMemoryPromptStore(PromptStore):
    """Versions live in a dict keyed by prompt name."""

    def __init__(self) -> None:
        self._lock = Lock()
        self._versions: dict[str, list[SystemPrompt]] = {}

    # -- internal (lock held by caller) ---------------------------------- #

    def _create_locked(
        self,
        name: str,
        content: str,
        metadata: dict[str, Any] | None,
        activate: bool,
    ) -> SystemPrompt:
        existing = self._versions.setdefault(name, [])
        version = (existing[-1].version + 1) if existing else 1
        prompt = SystemPrompt(
            name=name,
            content=content,
            version=version,
            active=activate,
            metadata=dict(metadata or {}),
        )
        if activate:
            existing[:] = [replace(p, active=False) for p in existing]
        existing.append(prompt)
        return prompt

    # -- PromptStore ------------------------------------------------------ #

    async def create(
        self,
        name: str,
        content: str,
        *,
        metadata: dict[str, Any] | None = None,
        activate: bool = False,
    ) -> SystemPrompt:
        with self._lock:
            return self._create_locked(name, content, metadata, activate)

    async def get_active(self, name: str) -> SystemPrompt | None:
        with self._lock:
            for prompt in reversed(self._versions.get(name, [])):
                if prompt.active:
                    return prompt
            return None

    async def get(self, name: str, version: int) -> SystemPrompt | None:
        with self._lock:
            for prompt in self._versions.get(name, []):
                if prompt.version == version:
                    return prompt
            return None

    async def list_active(self) -> list[SystemPrompt]:
        with self._lock:
            active = []
            for versions in self._versions.values():
                for prompt in reversed(versions):
                    if prompt.active:
                        active.append(prompt)
                        break
            return sorted(active, key=lambda p: p.name)

    async def list_versions(self, name: str) -> list[SystemPrompt]:
        with self._lock:
            return list(self._versions.get(name, []))

    async def activate(self, name: str, version: int) -> SystemPrompt | None:
        with self._lock:
            versions = self._versions.get(name, [])
            target = next((p for p in versions if p.version == version), None)
            if target is None:
                return None
            updated = [replace(p, active=(p.version == version)) for p in versions]
            self._versions[name] = updated
            return next(p for p in updated if p.version == version)

    # -- bootstrap -------------------------------------------------------- #

    def seed(
        self,
        name: str,
        content: str,
        *,
        metadata: dict[str, Any] | None = None,
    ) -> SystemPrompt:
        """Synchronously install version 1 of ``name`` and activate it.

        Used at composition time (the container bootstraps the built-in ReAct
        prompt this way) and by callers that would otherwise have to await
        ``create(..., activate=True)`` before anything can run.
        """
        with self._lock:
            return self._create_locked(name, content, metadata, True)
