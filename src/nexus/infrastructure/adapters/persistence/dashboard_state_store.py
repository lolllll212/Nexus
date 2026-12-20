"""Durable per-operator dashboard state store.

The ARTEX-style workspace dashboard keeps every panel's UI state (tasks,
findings, conversations, approvals, tools, MCP servers, skills, etc.) under
``nexus_aw_*`` keys. This store lets the backend own that state so it follows
the operator across browsers and survives a restart, while remaining scoped to
``(tenant_id, user_id)`` exactly like the chat history store.

Design notes:
- One compact JSON document on disk (``data/dashboard_state.json`` by default,
  path from ``NEXUS_DASHBOARD_STATE_PATH`` via container config). Writes are
  atomic (tmp file + ``os.replace``) so a crash mid-write never corrupts state.
- ``path=None`` gives a pure in-memory store (tests, ephemeral deploys).
- Only whitelisted sections are accepted; each section and the total document
  are size-capped so one client cannot fill the disk with arbitrary payloads.
- Invalid/corrupt files are ignored and replaced on the next write.
"""

from __future__ import annotations

import asyncio
import copy
import json
import logging
import os
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

logger = logging.getLogger("nexus.dashboard_state")

# Section names are the camelCase counterparts of the dashboard's storage keys.
# Keeping the whitelist explicit means a client can never persist arbitrary
# keys into the shared state document.
DASHBOARD_SECTIONS: tuple[str, ...] = (
    "view",
    "conversations",
    "model",
    "agents",
    "tasks",
    "findings",
    "toolExecutions",
    "assets",
    "syncTargets",
    "syncJobs",
    "syncAutoVerify",
    "syncInterval",
    "mcpServers",
    "skills",
    "tools",
    "notifications",
    "notificationPrefs",
    "rulesEnabled",
    "interceptionRules",
    "assetPolicies",
    "quarantine",
    "approvals",
    "llmProviders",
    "llmSettings",
    "systemSettings",
    "theme",
    "sidebarCollapsed",
    "selectedConversationId",
)

VALID_SECTIONS: frozenset[str] = frozenset(DASHBOARD_SECTIONS)

# Per-section caps. Conversations carry full transcripts, so they get more room;
# everything else stays small. The total cap bounds the whole document.
DEFAULT_MAX_SECTION_BYTES = 512 * 1024
CONVERSATIONS_MAX_SECTION_BYTES = 2 * 1024 * 1024
MAX_TOTAL_BYTES = 4 * 1024 * 1024
MAX_OWNERS = 500


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _owner_key(user_id: str, tenant_id: str) -> str:
    return f"{tenant_id}\x1f{user_id}"


def _section_max_bytes(section: str) -> int:
    if section == "conversations":
        return CONVERSATIONS_MAX_SECTION_BYTES
    return DEFAULT_MAX_SECTION_BYTES


def _serialized_size(value: Any) -> int:
    return len(json.dumps(value, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode("utf-8"))


class DashboardStateValidationError(ValueError):
    """Raised when a dashboard update violates the section/size contract."""


class DashboardStateStore:
    """Thread-safe dashboard state store with optional JSON-file persistence."""

    def __init__(self, path: str | Path | None = None) -> None:
        self._path = Path(path) if path else None
        self._lock = threading.Lock()
        self._owners: dict[str, dict[str, Any]] = {}
        self._loaded = False

    # ── validation ────────────────────────────────────────────────────── #

    @staticmethod
    def validate_update(updates: dict[str, Any]) -> dict[str, Any]:
        """Validate and normalize a partial section update.

        Returns a new dict containing only whitelisted, JSON-serializable
        values. A ``None`` value means "remove this section".
        """
        if not isinstance(updates, dict):
            raise DashboardStateValidationError("sections must be an object")
        unknown = sorted(section for section in updates if section not in VALID_SECTIONS)
        if unknown:
            raise DashboardStateValidationError(
                f"unknown dashboard section(s): {', '.join(str(name) for name in unknown[:8])}"
            )
        cleaned: dict[str, Any] = {}
        section_bytes: dict[str, int] = {}
        for section, value in updates.items():
            if value is None:
                cleaned[section] = None
                continue
            try:
                size = _serialized_size(value)
            except (TypeError, ValueError) as exc:
                raise DashboardStateValidationError(
                    f"section {section!r} is not JSON-serializable: {exc}"
                ) from exc
            limit = _section_max_bytes(section)
            if size > limit:
                raise DashboardStateValidationError(
                    f"section {section!r} is too large ({size} bytes > {limit})"
                )
            section_bytes[section] = size
            cleaned[section] = value
        # The total cap is enforced against the resulting stored sections in
        # update_sections; here we also reject single updates that could never
        # fit even with an empty stored state.
        if sum(section_bytes.values()) > MAX_TOTAL_BYTES:
            raise DashboardStateValidationError(f"dashboard state update exceeds {MAX_TOTAL_BYTES} bytes")
        return cleaned

    # ── persistence internals ─────────────────────────────────────────── #

    def _ensure_loaded(self) -> None:
        if self._loaded:
            return
        self._loaded = True
        if self._path is None or not self._path.exists():
            return
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
            owners = data.get("owners") if isinstance(data, dict) else None
            if not isinstance(owners, dict):
                return
            loaded: dict[str, dict[str, Any]] = {}
            for key, record in owners.items():
                if not isinstance(record, dict):
                    continue
                sections = record.get("sections")
                if not isinstance(sections, dict):
                    continue
                clean_sections: dict[str, Any] = {}
                for section, value in sections.items():
                    if section not in VALID_SECTIONS or value is None:
                        continue
                    try:
                        if _serialized_size(value) > _section_max_bytes(section):
                            continue
                    except (TypeError, ValueError):
                        continue
                    clean_sections[section] = value
                loaded[str(key)] = {
                    "tenant_id": str(record.get("tenant_id") or ""),
                    "user_id": str(record.get("user_id") or ""),
                    "updated_at": str(record.get("updated_at") or ""),
                    "sections": clean_sections,
                }
            self._owners = loaded
        except Exception as exc:  # a corrupt dashboard file must never break the API
            logger.warning("dashboard state file unreadable (%s); starting empty", exc)
            self._owners = {}

    def _flush_locked(self) -> None:
        if self._path is None:
            return
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self._path.with_suffix(self._path.suffix + ".tmp")
            tmp.write_text(
                json.dumps(
                    {"version": 1, "owners": self._owners},
                    separators=(",", ":"),
                    ensure_ascii=False,
                    allow_nan=False,
                ),
                encoding="utf-8",
            )
            os.replace(tmp, self._path)
        except Exception as exc:
            logger.warning("failed to persist dashboard state: %s", exc)

    def _prune_owners_locked(self) -> None:
        if len(self._owners) <= MAX_OWNERS:
            return
        ordered = sorted(
            self._owners.items(),
            key=lambda item: str(item[1].get("updated_at") or ""),
            reverse=True,
        )
        for key, _record in ordered[MAX_OWNERS:]:
            self._owners.pop(key, None)

    def _record_locked(self, user_id: str, tenant_id: str) -> dict[str, Any] | None:
        return self._owners.get(_owner_key(user_id, tenant_id))

    # ── public API ────────────────────────────────────────────────────── #

    def get_state(self, user_id: str, tenant_id: str = "default") -> dict[str, Any]:
        """Return ``{"sections": {...}, "updated_at": ...}`` for one owner."""
        with self._lock:
            self._ensure_loaded()
            record = self._record_locked(user_id, tenant_id)
            if record is None:
                return {"sections": {}, "updated_at": None}
            return {
                "sections": copy.deepcopy(record.get("sections") or {}),
                "updated_at": record.get("updated_at"),
            }

    def update_sections(self, user_id: str, tenant_id: str, updates: dict[str, Any]) -> dict[str, Any]:
        cleaned = self.validate_update(updates)
        with self._lock:
            self._ensure_loaded()
            key = _owner_key(user_id, tenant_id)
            record = self._owners.get(key)
            existing = record.get("sections") if record is not None else None
            candidate: dict[str, Any] = copy.deepcopy(existing) if isinstance(existing, dict) else {}
            for section, value in cleaned.items():
                if value is None:
                    candidate.pop(section, None)
                else:
                    candidate[section] = copy.deepcopy(value)
            try:
                total = _serialized_size(candidate)
            except (TypeError, ValueError) as exc:
                raise DashboardStateValidationError(f"invalid dashboard state: {exc}") from exc
            if total > MAX_TOTAL_BYTES:
                raise DashboardStateValidationError(f"dashboard state exceeds {MAX_TOTAL_BYTES} bytes")
            if record is None:
                record = {
                    "tenant_id": tenant_id,
                    "user_id": user_id,
                    "updated_at": _now_iso(),
                    "sections": candidate,
                }
                self._owners[key] = record
            else:
                record["sections"] = candidate
                record["updated_at"] = _now_iso()
            self._prune_owners_locked()
            self._flush_locked()
            return {
                "sections": copy.deepcopy(candidate),
                "updated_at": record["updated_at"],
            }

    def delete_section(self, user_id: str, tenant_id: str, section: str) -> dict[str, Any]:
        if section not in VALID_SECTIONS:
            raise DashboardStateValidationError(f"unknown dashboard section: {section}")
        with self._lock:
            self._ensure_loaded()
            record = self._record_locked(user_id, tenant_id)
            if record is None:
                return {"deleted": False, "updated_at": None}
            sections = record.get("sections") or {}
            existed = section in sections
            if existed:
                sections.pop(section, None)
                record["updated_at"] = _now_iso()
                self._flush_locked()
            return {
                "deleted": existed,
                "updated_at": record.get("updated_at"),
            }

    def clear(self, user_id: str, tenant_id: str = "default") -> bool:
        """Remove every section for one owner. Returns whether anything existed."""
        with self._lock:
            self._ensure_loaded()
            key = _owner_key(user_id, tenant_id)
            if key not in self._owners:
                return False
            self._owners.pop(key, None)
            self._flush_locked()
            return True

    # ── async wrappers (keep disk writes off the event loop) ──────────── #

    async def update_sections_async(
        self, user_id: str, tenant_id: str, updates: dict[str, Any]
    ) -> dict[str, Any]:
        return await asyncio.to_thread(self.update_sections, user_id, tenant_id, updates)

    async def delete_section_async(self, user_id: str, tenant_id: str, section: str) -> dict[str, Any]:
        return await asyncio.to_thread(self.delete_section, user_id, tenant_id, section)

    async def clear_async(self, user_id: str, tenant_id: str = "default") -> bool:
        return await asyncio.to_thread(self.clear, user_id, tenant_id)
