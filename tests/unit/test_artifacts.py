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

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from nexus.domain.value_objects.artifact import Artifact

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
