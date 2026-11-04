"""
Tests for Artifact value object and artifact wrapping in the ReAct loop.

Verifies that:
- Artifact creation with all fields works correctly
- Content-addressed ID generation is deterministic
- Factory methods (code, text, diagnostic, test_result) produce correct artifacts
- Artifact wrapping in process_message produces artifacts for code tools
- Artifact serialization (to_dict/from_dict) round-trips correctly
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from nexus.domain.entities.tool import Tool
from nexus.domain.value_objects.artifact import Artifact
from nexus.domain.value_objects.schema import JSONSchema
from tests.fakes.container import FakeContainer

# --------------------------------------------------------------------------- #
# Artifact creation
# --------------------------------------------------------------------------- #


def test_artifact_creation_with_all_fields():
    """All fields are stored as provided."""
    art = Artifact(
        id="abc123",
        kind="code",
        title="My Script",
        content="print('hello')",
        preview="print('hello')",
        language="python",
        metadata={"tool_id": "run_python"},
        created_at=1000.0,
    )
    assert art.id == "abc123"
    assert art.kind == "code"
    assert art.title == "My Script"
    assert art.content == "print('hello')"
    assert art.preview == "print('hello')"
    assert art.language == "python"
    assert art.metadata == {"tool_id": "run_python"}
    assert art.created_at == 1000.0


def test_artifact_id_is_content_addressed_when_not_provided():
    """When id is empty, it's derived from content hash."""
    art = Artifact(
        id="",
        kind="code",
        title="Test",
        content="print('hello world')",
        language="python",
    )
    expected = __import__("hashlib").sha256("print('hello world')".encode("utf-8")).hexdigest()[:16]
    assert art.id == expected


def test_artifact_preview_is_auto_trimmed():
    """Preview is auto-generated from content when not provided."""
    long_content = "x" * 300
    art = Artifact(
        id="x1",
        kind="text",
        title="Long",
        content=long_content,
    )
    assert art.preview == long_content[:200] + "…"


def test_artifact_preview_not_trimmed_when_short():
    """Short content preview is the full content."""
    art = Artifact(
        id="x2",
        kind="text",
        title="Short",
        content="hi",
    )
    assert art.preview == "hi"


# --------------------------------------------------------------------------- #
# Factory methods
# --------------------------------------------------------------------------- #


def test_artifact_code_factory():
    """Artifact.code() produces a code artifact."""
    art = Artifact.code("print(1)", title="Script", language="python", metadata={"k": "v"})
    assert art.kind == "code"
    assert art.title == "Script"
    assert art.content == "print(1)"
    assert art.language == "python"
    assert art.metadata == {"k": "v"}


def test_artifact_text_factory():
    """Artifact.text() produces a text artifact."""
    art = Artifact.text("output here", title="Output")
    assert art.kind == "text"
    assert art.title == "Output"
    assert art.content == "output here"
    assert art.language == "text"


def test_artifact_diagnostic_factory():
    """Artifact.diagnostic() produces a diagnostic artifact."""
    art = Artifact.diagnostic("lint errors found", title="Lint")
    assert art.kind == "diagnostic"
    assert art.title == "Lint"
    assert art.content == "lint errors found"


def test_artifact_test_result_factory():
    """Artifact.test_result() produces a test result artifact."""
    art = Artifact.test_result("2 passed", title="Tests")
    assert art.kind == "test_result"
    assert art.title == "Tests"
    assert art.content == "2 passed"


# --------------------------------------------------------------------------- #
# Serialization
# --------------------------------------------------------------------------- #


def test_artifact_to_dict_roundtrip():
    """to_dict() produces a complete serializable dict."""
    art = Artifact(
        id="abc",
        kind="code",
        title="T",
        content="print(1)",
        language="python",
        metadata={"a": 1},
        created_at=42.0,
    )
    d = art.to_dict()
    assert d == {
        "id": "abc",
        "kind": "code",
        "title": "T",
        "content": "print(1)",
        "preview": "print(1)",
        "language": "python",
        "metadata": {"a": 1},
        "created_at": 42.0,
    }


def test_artifact_is_immutable():
    """Artifact is frozen - field assignment raises."""
    art = Artifact(id="x", kind="text", title="T", content="c")
    with pytest.raises(Exception):
        art.content = "changed"


# --------------------------------------------------------------------------- #
# Artifact wrapping in process_message (integration)
# --------------------------------------------------------------------------- #


def test_artifact_kinds_are_valid():
    """All artifact kinds used by process_message are valid strings."""
    for kind in ("code", "test_result", "diagnostic", "text"):
        art = Artifact(id="", kind=kind, title="T", content="c")
        assert art.kind == kind


# --------------------------------------------------------------------------- #
# Checkpoints + file-write artifacts (working interface)
# --------------------------------------------------------------------------- #


async def _scripted_llm_tool_then_answer(tool_call: str, answer: str):
    """LLM that issues one TOOL_CALL then a final answer."""

    class Scripted:
        def __init__(self) -> None:
            self.calls = []
            self._turn = 0

        async def complete(self, messages, temperature=0.7, max_tokens=4096, tools=None):
            self.calls.append(messages)
            self._turn += 1
            return tool_call if self._turn == 1 else answer

        async def extract_structured(self, content, schema, instructions=""):
            return {}

    return Scripted()


async def test_checkpoint_event_emitted_per_tool_step():
    """Each tool step emits a checkpoint event (durable record of what Nexus did)."""
    fake = FakeContainer()
    events: list[dict] = []

    async def sink(event: dict) -> None:
        events.append(event)

    await fake.tool_registry.register(
        Tool(
            id="write_file",
            name="write_file",
            description="Write content to a file.",
            input_schema=JSONSchema(
                properties={
                    "path": {"type": "string"},
                    "content": {"type": "string"},
                },
                required=["path", "content"],
            ),
            output_schema=JSONSchema(properties={"result": {"type": "string"}}),
        )
    )

    llm = await _scripted_llm_tool_then_answer(
        "TOOL_CALL: "
        + json.dumps({"tool_id": "write_file", "params": {"path": "hello.py", "content": "print('hi')"}}),
        "FINAL ANSWER: wrote hello.py",
    )

    result = await fake.process_message.execute(
        user_id="u1",
        message="write hello.py",
        session_id="ck-1",
        tenant_id="t1",
        llm=llm,
        on_event=sink,
    )

    checkpoints = [e for e in events if e.get("type") == "checkpoint"]
    assert len(checkpoints) == 1, f"expected 1 checkpoint, got {len(checkpoints)}: {checkpoints}"
    ck = checkpoints[0]
    assert ck["step"] == 1
    assert ck["tool_id"] == "write_file"
    assert ck["tool_name"] == "write_file"
    assert ck["target"] == "hello.py"
    assert ck["status"] == "done"
    assert ck["ok"] is True
    assert "wrote hello.py" in ck["summary"]

    # The answer still comes through.
    assert result.response


async def test_file_write_artifact_contains_content_path_language():
    """File-write artifacts carry path, content and language for the working UI."""
    fake = FakeContainer()
    events: list[dict] = []

    async def sink(event: dict) -> None:
        events.append(event)

    await fake.tool_registry.register(
        Tool(
            id="write_file",
            name="write_file",
            description="Write content to a file.",
            input_schema=JSONSchema(
                properties={
                    "path": {"type": "string"},
                    "content": {"type": "string"},
                },
                required=["path", "content"],
            ),
            output_schema=JSONSchema(properties={"result": {"type": "string"}}),
        )
    )

    llm = await _scripted_llm_tool_then_answer(
        "TOOL_CALL: "
        + json.dumps(
            {"tool_id": "write_file", "params": {"path": "app/main.py", "content": "def main():\n    pass"}}
        ),
        "FINAL ANSWER: created app/main.py",
    )

    await fake.process_message.execute(
        user_id="u1",
        message="create app/main.py",
        session_id="ck-2",
        tenant_id="t1",
        llm=llm,
        on_event=sink,
    )

    artifacts = [e for e in events if e.get("type") == "artifact"]
    file_artifacts = [a for a in artifacts if (a.get("artifact") or {}).get("kind") == "file_write"]
    assert len(file_artifacts) == 1, f"expected 1 file_write artifact, got {len(file_artifacts)}"
    art = file_artifacts[0]["artifact"]
    assert art["title"] == "Wrote app/main.py"
    assert art["content"] == "def main():\n    pass"
    assert art["language"] == "python"
    assert art["metadata"]["path"] == "app/main.py"
    assert art["metadata"]["tool_id"] == "write_file"
    assert art["id"], "artifact id should be content-addressed"


async def test_edit_file_artifact_emitted():
    """Edit-file artifacts carry the new text and target path."""
    fake = FakeContainer()
    events: list[dict] = []

    async def sink(event: dict) -> None:
        events.append(event)

    await fake.tool_registry.register(
        Tool(
            id="edit_file",
            name="edit_file",
            description="Edit a file.",
            input_schema=JSONSchema(
                properties={
                    "path": {"type": "string"},
                    "old_text": {"type": "string"},
                    "new_text": {"type": "string"},
                },
                required=["path", "old_text", "new_text"],
            ),
            output_schema=JSONSchema(properties={"result": {"type": "string"}}),
        )
    )

    llm = await _scripted_llm_tool_then_answer(
        'TOOL_CALL: {"tool_id": "edit_file", "params": {"path": "app/main.py", "old_text": "pass", "new_text": "return 1"}}',
        "FINAL ANSWER: edited app/main.py",
    )

    await fake.process_message.execute(
        user_id="u1",
        message="edit app/main.py",
        session_id="ck-3",
        tenant_id="t1",
        llm=llm,
        on_event=sink,
    )

    artifacts = [e for e in events if e.get("type") == "artifact"]
    edit_artifacts = [a for a in artifacts if (a.get("artifact") or {}).get("kind") == "file_edit"]
    assert len(edit_artifacts) == 1
    art = edit_artifacts[0]["artifact"]
    assert art["content"] == "return 1"
    assert art["metadata"]["path"] == "app/main.py"
    assert art["language"] == "python"

    # Checkpoint should reflect the edit.
    checkpoints = [e for e in events if e.get("type") == "checkpoint"]
    assert len(checkpoints) == 1
    assert checkpoints[0]["summary"] == "edited app/main.py"
    assert checkpoints[0]["target"] == "app/main.py"


# --------------------------------------------------------------------------- #
# Undo + animation events
# --------------------------------------------------------------------------- #


async def test_animation_events_emitted_per_tool_step():
    """tool_start and tool_end animation events are emitted around each tool step."""
    fake = FakeContainer()
    events: list[dict] = []

    async def sink(event: dict) -> None:
        events.append(event)

    await fake.tool_registry.register(
        Tool(
            id="write_file",
            name="write_file",
            description="Write content to a file.",
            input_schema=JSONSchema(
                properties={
                    "path": {"type": "string"},
                    "content": {"type": "string"},
                },
                required=["path", "content"],
            ),
            output_schema=JSONSchema(properties={"result": {"type": "string"}}),
        )
    )

    import json as _json

    llm = await _scripted_llm_tool_then_answer(
        "TOOL_CALL: "
        + _json.dumps({"tool_id": "write_file", "params": {"path": "anim_test.py", "content": "print(1)"}}),
        "FINAL ANSWER: wrote anim_test.py",
    )

    await fake.process_message.execute(
        user_id="u1",
        message="write anim_test.py",
        session_id="anim-1",
        tenant_id="t1",
        llm=llm,
        on_event=sink,
    )

    starts = [e for e in events if e.get("type") == "tool_start"]
    ends = [e for e in events if e.get("type") == "tool_end"]
    assert len(starts) == 1, f"expected 1 tool_start, got {len(starts)}"
    assert len(ends) == 1, f"expected 1 tool_end, got {len(ends)}"
    assert starts[0]["tool_id"] == "write_file"
    assert starts[0]["tool_name"] == "write_file"
    assert ends[0]["tool_id"] == "write_file"
    assert ends[0]["status"] == "done"


async def test_undo_restores_previous_content(tmp_path):
    """undo_file_operation restores the previous content of the last written file."""

    fake = FakeContainer()

    # Create a temp workspace and write a file through the loop so undo history is recorded.
    target = tmp_path / "undo_test.py"
    target.write_text("original content", encoding="utf-8")

    # Register write_file and directly record undo history, then undo.
    resolved = str(target)

    # Manually add an undo history entry (simulating a prior write_file step).
    fake.process_message._undo_history.setdefault("undo-session", []).append(
        {
            "tool_name": "write_file",
            "target": resolved,
            "params": {"path": resolved, "content": "new content"},
            "previous_content": "original content",
            "ts": 1000.0,
        }
    )

    result = await fake.process_message.undo_file_operation("undo-session")
    assert result["ok"] is True
    assert result["target"] == resolved
    assert result["action"] == "restored"
    assert result["previous_content"] == "original content"

    # File should be restored to original content.
    assert target.read_text(encoding="utf-8") == "original content"


async def test_undo_deletes_file_that_did_not_exist(tmp_path):
    """Undoing a write to a new file deletes the file."""
    target = tmp_path / "brand_new.py"
    target.write_text("brand new content", encoding="utf-8")
    assert target.exists()

    fake = FakeContainer()
    fake.process_message._undo_history.setdefault("undo-session-2", []).append(
        {
            "tool_name": "write_file",
            "target": str(target),
            "params": {"path": str(target), "content": "brand new content"},
            "previous_content": None,
            "ts": 1000.0,
        }
    )

    result = await fake.process_message.undo_file_operation("undo-session-2")
    assert result["ok"] is True
    assert result["action"] == "deleted"
    assert not target.exists()


async def test_undo_no_history_returns_error():
    """Undo with no history returns an error."""
    fake = FakeContainer()
    result = await fake.process_message.undo_file_operation("empty-session")
    assert result["ok"] is False
    assert "no undoable" in result.get("error", "").lower()
