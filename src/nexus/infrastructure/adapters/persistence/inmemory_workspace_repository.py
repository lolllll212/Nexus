"""
In-memory WorkspaceRepository implementation for development/testing.

Uses a simple JSON file for persistence across restarts.
"""

from __future__ import annotations

import json
from pathlib import Path

from nexus.domain.entities.workspace import CurrentWorkspace, WorkspaceCandidate
from nexus.domain.ports.workspace_repository import WorkspaceRepository


class InMemoryWorkspaceRepository(WorkspaceRepository):
    """File-backed in-memory workspace repository."""

    def __init__(self, storage_path: Path | str = "data/current_workspace.json"):
        self._storage_path = Path(storage_path)
        self._storage_path.parent.mkdir(parents=True, exist_ok=True)
        self._cache: dict[str, CurrentWorkspace] = {}
        self._load()

    def _load(self) -> None:
        if self._storage_path.exists():
            try:
                data = json.loads(self._storage_path.read_text(encoding="utf-8"))
                for tenant_id, ws_data in data.items():
                    self._cache[tenant_id] = CurrentWorkspace.from_dict(ws_data)
            except Exception:
                self._cache = {}

    def _save(self) -> None:
        data = {tid: ws.to_dict() for tid, ws in self._cache.items()}
        self._storage_path.write_text(json.dumps(data, indent=2), encoding="utf-8")

    async def get(self, tenant_id: str) -> CurrentWorkspace | None:
        return self._cache.get(tenant_id)

    async def set(self, workspace: CurrentWorkspace) -> None:
        workspace.update_timestamp()
        self._cache[workspace.tenant_id] = workspace
        self._save()

    async def clear(self, tenant_id: str) -> None:
        if tenant_id in self._cache:
            del self._cache[tenant_id]
            self._save()

    async def list_candidates(self, tenant_id: str, root: str) -> list[WorkspaceCandidate]:
        candidates = []
        root_path = Path(root)
        if not root_path.exists():
            return candidates

        for entry in root_path.iterdir():
            if not entry.is_dir():
                continue
            name = entry.name
            # Skip hidden and system dirs
            if name.startswith(".") or name in {
                "__pycache__",
                "node_modules",
                "venv",
                ".venv",
                "dist",
                "build",
            }:
                continue

            is_git = (entry / ".git").exists()
            has_pyproject = (entry / "pyproject.toml").exists() or (entry / "setup.py").exists()
            try:
                stat = entry.stat()
                last_modified = stat.st_mtime
            except Exception:
                last_modified = 0.0

            candidates.append(
                WorkspaceCandidate(
                    path=str(entry.resolve()),
                    name=name,
                    is_git_repo=is_git,
                    has_pyproject=has_pyproject,
                    last_modified=last_modified,
                )
            )

        # Sort: git repos with pyproject first, then by last modified
        candidates.sort(key=lambda c: (not c.is_git_repo, not c.has_pyproject, -c.last_modified))
        return candidates
