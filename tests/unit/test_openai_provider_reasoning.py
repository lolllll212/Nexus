"""Tests for the OpenAI-compatible adapter's reasoning-content fallback.

The background LLM slot is an `OpenAIProvider` pointed at an
OpenAI-compatible endpoint - NVIDIA in the default configuration. Reasoning
models (nemotron, the Qwen family) can spend their whole token budget on the
chain of thought and answer with an empty ``content``, putting the reasoning
in ``reasoning_content``.

Returning that empty string silently is the bug this covers: the caller sees
no text and no error, and the background work it asked for quietly produces
nothing. The NVIDIA provider already guards against it; this adapter now
does the same.
"""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from nexus.domain.value_objects.schema import JSONSchema
from nexus.infrastructure.adapters.llm.openai_provider import OpenAIProvider


def _message(content: str | None, reasoning: str | None = None, tool_calls=None):
    return SimpleNamespace(
        content=content,
        reasoning_content=reasoning,
        tool_calls=tool_calls,
    )


class _StubCompletions:
    def __init__(self, message) -> None:
        self.message = message
        self.kwargs: list[dict] = []

    async def create(self, **kwargs):
        self.kwargs.append(kwargs)
        return SimpleNamespace(choices=[SimpleNamespace(message=self.message)])


class _StubClient:
    def __init__(self, message) -> None:
        self.completions = _StubCompletions(message)
        self.chat = SimpleNamespace(completions=self.completions)


def _provider(message) -> tuple[OpenAIProvider, _StubClient]:
    provider = OpenAIProvider(api_key="k", model="nvidia/nemotron-3.5-lightning-30b-a3b")
    client = _StubClient(message)
    provider._client = lambda: client  # type: ignore[method-assign]
    return provider, client


# --------------------------------------------------------------------------- #
# complete()
# --------------------------------------------------------------------------- #


async def test_the_answer_is_returned_when_the_model_answers_normally():
    provider, _ = _provider(_message("BACKGROUND_OK"))

    assert await provider.complete([{"role": "user", "content": "hi"}]) == "BACKGROUND_OK"


async def test_the_reasoning_content_is_used_when_the_answer_is_empty():
    """The reasoning model answered - in `reasoning_content`, not `content`."""
    provider, _ = _provider(_message("", "The answer is BACKGROUND_OK."))

    answer = await provider.complete([{"role": "user", "content": "hi"}])

    assert answer == "The answer is BACKGROUND_OK."


async def test_the_answer_wins_when_both_are_present():
    provider, _ = _provider(_message("BACKGROUND_OK", "internal reasoning"))

    assert await provider.complete([{"role": "user", "content": "hi"}]) == "BACKGROUND_OK"


async def test_a_model_with_neither_is_still_empty():
    """No text at all is still no text - but it is no longer an exception."""
    provider, _ = _provider(_message(None, None))

    assert await provider.complete([{"role": "user", "content": "hi"}]) == ""


# --------------------------------------------------------------------------- #
# complete_with_tools()
# --------------------------------------------------------------------------- #


async def test_the_text_branch_uses_the_reasoning_content():
    provider, _ = _provider(_message("", "The answer is 4."))

    result = await provider.complete_with_tools(
        [{"role": "user", "content": "hi"}],
        [{"type": "function", "function": {"name": "x", "parameters": {}}}],
    )

    assert result == {"type": "text", "content": "The answer is 4."}


# --------------------------------------------------------------------------- #
# extract_structured()
# --------------------------------------------------------------------------- #


async def test_the_structured_path_falls_back_to_the_reasoning_content():
    provider, _ = _provider(_message("", '{"answer": "4"}'))

    schema = JSONSchema(type="object")

    assert await provider.extract_structured("hi", schema) == {"answer": "4"}


@pytest.mark.parametrize("content", ["", None])
async def test_the_structured_path_falls_back_to_an_empty_object(content):
    """No text and no reasoning: the empty object, as before - not an error."""
    provider, _ = _provider(_message(content, None))

    schema = JSONSchema(type="object")

    assert await provider.extract_structured("hi", schema) == {}
