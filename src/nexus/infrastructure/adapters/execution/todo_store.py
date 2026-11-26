"""A durable task list the agent keeps between tool calls.

A long turn has a shape: find the files, change them, run the tests, fix what
broke, write the summary. The model loses that shape after a few observations -
it re-derives the plan from the last tool result and drifts. A written list is
the cheapest fix: the model writes the steps down once, reads them back when it
needs to know where it is, and the user can see the progress.

The store is a plain JSON file so it survives a restart, a crash and a
different process. It is deliberately free of nexus imports and of any I/O
policy: the handler passes the path, the store reads and writes it atomically.

Statuses:

* ``pending`` - not started;
* ``in_progress`` - the one thing being worked on (at most one);
* ``completed`` - done and verified;
* ``cancelled`` - deliberately dropped.
"""

from __future__ import annotations

import json
import os
import tempfile
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

__all__ = [
    "MAX_CONTENT",
    "MAX_TODOS",
    "STATUSES",
    "TodoStore",
    "normalize_todos",
    "render_todos",
    "summarize_todos",
]

STATUSES = ("pending", "in_progress", "completed", "cancelled")
MAX_TODOS = 50
MAX_CONTENT = 500

# One writer at a time across the whole process: two concurrent tool calls can
# both read-modify-write the file, and the last one would silently win.
_WRITE_LOCK = threading.Lock()


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _clean_content(value: Any) -> str:
    text = " ".join(str(value or "").split())
    if len(text) > MAX_CONTENT:
        text = text[: MAX_CONTENT - 1].rstrip() + "\u2026"
    return text


def normalize_todos(raw: Any) -> list[dict[str, Any]]:
    """Validate and normalize a list of todos.

    Raises ``ValueError`` for a shape the caller cannot have meant: a non-list,
    too many items, or no usable content. A bad *status* is not an error - it
    is normalized to ``pending`` - because a model that writes "doing" meant a
    task, not a malformed request.
    """
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise ValueError("todos must be a list of {content, status} objects")
    if len(raw) > MAX_TODOS:
        raise ValueError(f"too many todos: {len(raw)} (max {MAX_TODOS})")

    now = _now()
    todos: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    in_progress_seen = False
    for index, item in enumerate(raw, 1):
        if isinstance(item, str):
            item = {"content": item}
        if not isinstance(item, dict):
            raise ValueError(f"todo {index} must be an object or a string")
        content = _clean_content(item.get("content") or item.get("text") or "")
        if not content:
            continue
        todo_id = str(item.get("id") or index).strip() or str(index)
        if todo_id in seen_ids:
            todo_id = f"{todo_id}-{index}"
        seen_ids.add(todo_id)
        status = str(item.get("status") or "pending").strip().lower().replace("-", "_").replace(" ", "_")
        if status in {"done", "complete", "finished"}:
            status = "completed"
        elif status in {"doing", "active", "started", "inprogress"}:
            status = "in_progress"
        elif status not in STATUSES:
            status = "pending"
        if status == "in_progress":
            if in_progress_seen:
                # One thing at a time: a second in-progress item is really a
                # pending one, and the list would otherwise report two focuses.
                status = "pending"
            else:
                in_progress_seen = True
        todos.append(
            {
                "id": todo_id,
                "content": content,
                "status": status,
                "created_at": str(item.get("created_at") or now),
                "updated_at": now,
            }
        )
    return todos


def summarize_todos(todos: list[dict[str, Any]]) -> dict[str, Any]:
    counts = {status: 0 for status in STATUSES}
    for todo in todos:
        status = str(todo.get("status") or "pending")
        counts[status if status in counts else "pending"] += 1
    active = [todo for todo in todos if todo.get("status") in {"pending", "in_progress"}]
    return {
        "total": len(todos),
        "pending": counts["pending"],
        "in_progress": counts["in_progress"],
        "completed": counts["completed"],
        "cancelled": counts["cancelled"],
        "remaining": len(active),
        "all_done": bool(todos) and not active,
        "next": next(
            (str(todo["content"]) for todo in todos if todo.get("status") == "in_progress"),
            next((str(todo["content"]) for todo in todos if todo.get("status") == "pending"), None),
        ),
    }


def render_todos(todos: list[dict[str, Any]]) -> str:
    """Render the list as a Markdown checklist a model and a human can read."""
    if not todos:
        return "_No todos._"
    lines: list[str] = []
    for todo in todos:
        content = str(todo.get("content") or "").strip()
        status = str(todo.get("status") or "pending")
        if status == "completed":
            lines.append(f"- [x] {content}")
        elif status == "in_progress":
            lines.append(f"- [ ] {content} \u2014 **in progress**")
        elif status == "cancelled":
            lines.append(f"- [-] ~~{content}~~ _(cancelled)_")
        else:
            lines.append(f"- [ ] {content}")
    summary = summarize_todos(todos)
    lines.append("")
    lines.append(f"_{summary['completed']}/{summary['total']} done, " f"{summary['remaining']} remaining._")
    return "\n".join(lines)


class TodoStore:
    """Read and write one JSON todo file, atomically."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)

    def read(self) -> list[dict[str, Any]]:
        if not self.path.exists():
            return []
        try:
            payload = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return []
        raw = payload.get("todos") if isinstance(payload, dict) else payload
        try:
            return normalize_todos(raw)
        except ValueError:
            return []

    def write(self, raw: Any, *, mode: str = "replace") -> list[dict[str, Any]]:
        """Write the list and return the stored result.

        ``replace`` is the normal call: the model sends the whole list, which
        is what a checklist is. ``merge`` updates items by id and appends new
        ones, for a model that only wants to change one line.
        """
        todos = normalize_todos(raw)
        mode = str(mode or "replace").strip().lower()
        if mode == "merge":
            merged: dict[str, dict[str, Any]] = {str(item["id"]): item for item in self.read()}
            for todo in todos:
                key = str(todo["id"])
                if key in merged:
                    merged[key].update(
                        {
                            "content": todo["content"],
                            "status": todo["status"],
                            "updated_at": todo["updated_at"],
                        }
                    )
                else:
                    merged[key] = todo
            todos = list(merged.values())
        elif mode != "replace":
            raise ValueError("mode must be 'replace' or 'merge'")

        payload = {"version": 1, "updated_at": _now(), "todos": todos}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with _WRITE_LOCK:
            handle = tempfile.NamedTemporaryFile(
                "w",
                encoding="utf-8",
                dir=str(self.path.parent),
                prefix=f".{self.path.name}.",
                suffix=".tmp",
                delete=False,
            )
            try:
                json.dump(payload, handle, ensure_ascii=False, indent=2)
                handle.flush()
                os.fsync(handle.fileno())
                handle.close()
                os.replace(handle.name, self.path)
            finally:
                if not handle.closed:
                    handle.close()
                if os.path.exists(handle.name):
                    try:
                        os.unlink(handle.name)
                    except OSError:
                        pass
        return todos
