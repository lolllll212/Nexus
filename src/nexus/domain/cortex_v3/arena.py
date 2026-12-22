"""Ephemeral content-addressable Artifact Arena for context paging (pure domain)."""

from __future__ import annotations

import hashlib
import json
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass
from typing import Any
from xml.sax.saxutils import quoteattr


@dataclass(frozen=True)
class ArtifactRef:
    """Compact digest injected into prompts instead of raw multi-KB tool outputs."""

    ref_id: str
    content_bytes: int
    content_lines: int
    summary: str
    content_type: str = "text/plain"

    def to_xml_tag(self) -> str:
        return (
            f"<artifact_ref id={quoteattr(self.ref_id)} "
            f"bytes={quoteattr(str(self.content_bytes))} "
            f"lines={quoteattr(str(self.content_lines))} "
            f"type={quoteattr(self.content_type)} "
            f"summary={quoteattr(self.summary)} />"
        )

    def as_dict(self) -> dict[str, Any]:
        return {
            "ref_id": self.ref_id,
            "content_bytes": self.content_bytes,
            "content_lines": self.content_lines,
            "content_type": self.content_type,
            "summary": self.summary,
            "tag": self.to_xml_tag(),
        }


def _summarize_payload(text: str, content_type: str) -> str:
    stripped = text.strip()
    if not stripped:
        return "empty"
    if content_type == "application/json":
        try:
            parsed = json.loads(stripped)
            if isinstance(parsed, dict):
                keys = ", ".join(list(parsed.keys())[:6])
                return f"JSON object ({len(parsed)} keys: {keys})"
            if isinstance(parsed, list):
                return f"JSON array ({len(parsed)} items)"
        except Exception:
            pass
    first = " ".join(stripped.splitlines()[0].split())
    return first[:120] + ("..." if len(first) > 120 else "")


class ArtifactArena:
    """Bounded thread-safe arena mapping ``sha256:<hex>`` ids to raw tool outputs."""

    def __init__(
        self,
        *,
        max_total_bytes: int = 32 * 1024 * 1024,
        ttl_seconds: float = 1800.0,
    ) -> None:
        self._max_total_bytes = max(4096, int(max_total_bytes))
        self._ttl_seconds = max(1.0, float(ttl_seconds))
        self._lock = threading.Lock()
        self._entries: OrderedDict[str, tuple[str, ArtifactRef, float]] = OrderedDict()
        self._total_bytes = 0

    def put(self, payload: Any, *, content_type: str | None = None) -> ArtifactRef:
        if isinstance(payload, str):
            text = payload
            ctype = content_type or "text/plain"
        else:
            text = json.dumps(payload, indent=2, ensure_ascii=False, default=str)
            ctype = content_type or "application/json"

        raw_bytes = text.encode("utf-8", errors="replace")
        digest = hashlib.sha256(raw_bytes).hexdigest()[:24]
        ref_id = f"sha256:{digest}"
        now = time.monotonic()

        with self._lock:
            self._evict_locked(now)
            existing = self._entries.get(ref_id)
            if existing is not None:
                self._entries.move_to_end(ref_id)
                return existing[1]

            lines = text.count("\n") + (1 if text else 0)
            ref = ArtifactRef(
                ref_id=ref_id,
                content_bytes=len(raw_bytes),
                content_lines=lines,
                summary=_summarize_payload(text, ctype),
                content_type=ctype,
            )
            self._entries[ref_id] = (text, ref, now + self._ttl_seconds)
            self._total_bytes += len(raw_bytes)
            self._evict_locked(now)
            return ref

    def get(self, ref_id: str) -> str | None:
        now = time.monotonic()
        with self._lock:
            self._evict_locked(now)
            entry = self._entries.get(ref_id)
            if entry is None:
                return None
            self._entries.move_to_end(ref_id)
            return entry[0]

    def page(self, ref_id: str, *, offset: int = 0, limit: int = 80) -> dict[str, Any] | None:
        now = time.monotonic()
        with self._lock:
            self._evict_locked(now)
            entry = self._entries.get(ref_id)
            if entry is None:
                return None
            text, ref, _ = entry
            self._entries.move_to_end(ref_id)

        all_lines = text.splitlines()
        start = max(0, int(offset))
        count = max(1, min(int(limit), 500))
        chunk = all_lines[start : start + count]
        return {
            "ref_id": ref.ref_id,
            "offset": start,
            "limit": count,
            "total_lines": len(all_lines),
            "truncated": (start + count) < len(all_lines),
            "content": "\n".join(chunk),
        }

    def stats(self) -> dict[str, Any]:
        now = time.monotonic()
        with self._lock:
            self._evict_locked(now)
            return {
                "items": len(self._entries),
                "total_bytes": self._total_bytes,
                "max_total_bytes": self._max_total_bytes,
                "ttl_seconds": self._ttl_seconds,
            }

    def _evict_locked(self, now: float) -> None:
        expired = [rid for rid, (_txt, _ref, exp) in self._entries.items() if exp <= now]
        for rid in expired:
            _txt, ref, _exp = self._entries.pop(rid)
            self._total_bytes = max(0, self._total_bytes - ref.content_bytes)
        while self._total_bytes > self._max_total_bytes and self._entries:
            _rid, (_txt, ref, _exp) = self._entries.popitem(last=False)
            self._total_bytes = max(0, self._total_bytes - ref.content_bytes)
