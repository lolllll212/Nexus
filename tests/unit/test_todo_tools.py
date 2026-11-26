"""The durable task list: store semantics and the two tool handlers."""

from __future__ import annotations

import json

import pytest

from nexus.infrastructure.adapters.execution import extended_tools as et
from nexus.infrastructure.adapters.execution.todo_store import (
    MAX_TODOS,
    TodoStore,
    normalize_todos,
    render_todos,
    summarize_todos,
)


def test_normalize_keeps_order_and_allows_one_in_progress():
    todos = normalize_todos(
        [
            {"content": "first", "status": "in_progress"},
            {"content": "second", "status": "in_progress"},
            "third",
        ]
    )
    assert [todo["content"] for todo in todos] == ["first", "second", "third"]
    assert [todo["status"] for todo in todos] == ["in_progress", "pending", "pending"]
    assert todos[0]["id"] == "1"


def test_normalize_maps_sloppy_statuses():
    todos = normalize_todos(
        [{"content": "a", "status": "doing"}, {"content": "b", "status": "DONE"}]
    )
    assert [todo["status"] for todo in todos] == ["in_progress", "completed"]


def test_normalize_rejects_a_non_list_and_too_many():
    with pytest.raises(ValueError):
        normalize_todos("not a list")
    with pytest.raises(ValueError):
        normalize_todos([{"content": f"item {index}"} for index in range(MAX_TODOS + 1)])


def test_normalize_skips_blank_content():
    todos = normalize_todos([{"content": "   "}, {"content": "real"}])
    assert [todo["content"] for todo in todos] == ["real"]


def test_summary_and_markdown_report_progress():
    todos = normalize_todos(
        [
            {"content": "done", "status": "completed"},
            {"content": "now", "status": "in_progress"},
            {"content": "later"},
        ]
    )
    summary = summarize_todos(todos)
    assert summary["completed"] == 1
    assert summary["remaining"] == 2
    assert summary["next"] == "now"

    markdown = render_todos(todos)
    assert "- [x] done" in markdown
    assert "**in progress**" in markdown


def test_store_round_trips_and_merges(tmp_path):
    store = TodoStore(tmp_path / "todos.json")
    assert store.read() == []

    store.write([{"content": "one", "status": "pending"}])
    merged = store.write(
        [{"id": "1", "content": "one", "status": "completed"}, {"content": "two"}],
        mode="merge",
    )

    assert [todo["status"] for todo in merged] == ["completed", "pending"]
    assert store.read()[-1]["content"] == "two"


def test_store_ignores_a_corrupt_file(tmp_path):
    path = tmp_path / "todos.json"
    path.write_text("{not json", encoding="utf-8")
    assert TodoStore(path).read() == []


async def test_todo_write_then_read(tmp_path, monkeypatch):
    target = tmp_path / "state" / "todos.json"
    monkeypatch.setenv("NEXUS_TODO_FILE", str(target))

    written = await et._todo_write(
        {
            "todos": [
                {"content": "read the parser", "status": "in_progress"},
                {"content": "run the tests"},
            ]
        }
    )
    assert written["summary"]["in_progress"] == 1
    assert written["next"] == "read the parser"
    assert target.exists()
    assert json.loads(target.read_text(encoding="utf-8"))["version"] == 1

    read = await et._todo_read({})
    assert [todo["content"] for todo in read["todos"]] == ["read the parser", "run the tests"]
    assert "- [ ] run the tests" in read["markdown"]


async def test_todo_write_merges_by_id(tmp_path, monkeypatch):
    monkeypatch.setenv("NEXUS_TODO_FILE", str(tmp_path / "todos.json"))
    await et._todo_write({"todos": [{"content": "step", "status": "pending"}]})

    merged = await et._todo_write(
        {"mode": "merge", "todos": [{"id": "1", "content": "step", "status": "completed"}]}
    )
    assert merged["summary"]["completed"] == 1
    assert merged["summary"]["all_done"] is True


async def test_todo_write_rejects_bad_input(tmp_path, monkeypatch):
    monkeypatch.setenv("NEXUS_TODO_FILE", str(tmp_path / "todos.json"))
    assert "error" in await et._todo_write({})
    assert "error" in await et._todo_write({"todos": "nope"})
    assert "error" in await et._todo_write({"mode": "sideways", "todos": [{"content": "x"}]})
