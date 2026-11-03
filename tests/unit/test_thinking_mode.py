"""
Tests for Extended Thinking / Reasoning Mode (Phase 1.2).

Verifies that:
- ExecutionProfile.thinking_budget is set correctly per effort level
- extended_thinking=True guarantees thinking_budget >= 1000
- REACT_THINKING_PROMPT contains step-by-step reasoning instructions
- build_react_prompt_with_thinking injects thinking when budget > 0
- _build_context injects thinking prompt into system messages
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from nexus.application.cortex.react_prompt import (
    REACT_SYSTEM_PROMPT,
    REACT_THINKING_PROMPT,
    build_react_prompt_with_thinking,
)
from nexus.domain.value_objects.execution_quality import (
    build_execution_profile,
)
from nexus.domain.value_objects.solution_brief import build_solution_brief

# --------------------------------------------------------------------------- #
# ExecutionProfile.thinking_budget
# --------------------------------------------------------------------------- #


def _make_brief(message: str = "What is the capital of France?"):
    return build_solution_brief(message, history=[])


@pytest.mark.parametrize(
    "effort,expected_budget",
    [
        ("fast", 0),
        ("balanced", 0),
        ("deep", 1000),
        ("max", 2000),
    ],
)
def test_thinking_budget_by_effort(effort, expected_budget):
    """thinking_budget scales with effort level."""
    profile = build_execution_profile(
        message="Analyze this code for bugs.",
        requested_effort=effort,
        mode="general",
    )
    assert profile.thinking_budget == expected_budget
    assert profile.effective_effort == effort


def test_extended_thinking_guarantees_budget():
    """extended_thinking=True guarantees thinking_budget >= 1000 even for fast effort."""
    profile = build_execution_profile(
        message="Simple question.",
        requested_effort="fast",
        mode="general",
        extended_thinking=True,
    )
    assert profile.thinking_budget >= 1000
    assert profile.effective_effort in ("balanced", "deep", "max")


def test_extended_thinking_with_deep_stays_deep():
    """extended_thinking=True with deep effort keeps thinking_budget at 1000."""
    profile = build_execution_profile(
        message="Complex multi-step coding task with file changes.",
        requested_effort="deep",
        mode="coding",
        extended_thinking=True,
    )
    assert profile.thinking_budget == 1000


def test_extended_thinking_with_max_stays_max():
    """extended_thinking=True with max effort keeps thinking_budget at 2000."""
    profile = build_execution_profile(
        message="Research and implement a complex feature.",
        requested_effort="max",
        mode="coding",
        extended_thinking=True,
    )
    assert profile.thinking_budget == 2000


def test_execution_profile_as_dict_includes_thinking_budget():
    """as_dict() includes thinking_budget for API responses."""
    profile = build_execution_profile(
        message="Test message.",
        requested_effort="deep",
        mode="general",
    )
    d = profile.as_dict()
    assert "thinking_budget" in d
    assert d["thinking_budget"] == 1000


# --------------------------------------------------------------------------- #
# REACT_THINKING_PROMPT
# --------------------------------------------------------------------------- #


def test_thinking_prompt_contains_step_by_step():
    """The thinking prompt contains explicit step-by-step reasoning instructions."""
    assert "EXTENDED THINKING MODE" in REACT_THINKING_PROMPT
    assert "Parse the request" in REACT_THINKING_PROMPT
    assert "Identify what you know vs. need" in REACT_THINKING_PROMPT
    assert "Plan the minimal tool sequence" in REACT_THINKING_PROMPT
    assert "Anticipate failure modes" in REACT_THINKING_PROMPT
    assert "Verify before answering" in REACT_THINKING_PROMPT


def test_thinking_prompt_mentions_tool_call_and_final_answer():
    """The thinking prompt references both TOOL_CALL and FINAL ANSWER formats."""
    assert "TOOL_CALL:" in REACT_THINKING_PROMPT
    assert "FINAL ANSWER:" in REACT_THINKING_PROMPT


def test_thinking_prompt_warns_not_to_skip():
    """The thinking prompt explicitly tells the model not to skip thinking."""
    assert "Do not skip thinking" in REACT_THINKING_PROMPT


# --------------------------------------------------------------------------- #
# build_react_prompt_with_thinking
# --------------------------------------------------------------------------- #


def test_build_react_prompt_with_thinking_disabled():
    """thinking_budget=0 produces only REACT_SYSTEM_PROMPT (no thinking)."""
    msgs = build_react_prompt_with_thinking(
        user_message="Hello",
        tool_catalog="",
        context_additions="",
        thinking_budget=0,
    )
    system_contents = [m["content"] for m in msgs if m["role"] == "system"]
    assert REACT_SYSTEM_PROMPT in system_contents
    assert not any("EXTENDED THINKING MODE" in c for c in system_contents)


def test_build_react_prompt_with_thinking_enabled():
    """thinking_budget > 0 injects REACT_THINKING_PROMPT."""
    msgs = build_react_prompt_with_thinking(
        user_message="Hello",
        tool_catalog="",
        context_additions="",
        thinking_budget=1000,
    )
    system_contents = [m["content"] for m in msgs if m["role"] == "system"]
    assert REACT_SYSTEM_PROMPT in system_contents
    assert any("EXTENDED THINKING MODE" in c for c in system_contents)


# --------------------------------------------------------------------------- #
# _build_context integration
# --------------------------------------------------------------------------- #


@pytest.mark.asyncio
async def test_build_context_injects_thinking_prompt():
    """_build_context includes REACT_THINKING_PROMPT when thinking_budget > 0."""
    from nexus.application.cortex.process_message import ProcessMessageUseCase

    uc = ProcessMessageUseCase.__new__(ProcessMessageUseCase)
    uc._llm = None
    uc._memory_repo = None
    uc._concept_repo = None
    uc._working_memory = None
    uc._tools = None
    uc._executor = None
    uc._event_bus = None
    uc._sessions = None
    uc._tracer = None
    uc._metrics = None
    uc._memory_quota = None
    uc._guardrails = None
    uc._quality_gate_enabled = False
    uc._native_tool_calling_enabled = False
    uc._quality_max_repairs = 0
    uc._workspace_repo = None
    uc._background_tasks = set()

    from nexus.domain.entities.conversation import Conversation, MessageRole

    conv = Conversation(session_id="s1", user_id="u1", tenant_id="default")
    conv.add_message(MessageRole.USER, "Read the file and tell me what it contains.")

    # Profile with thinking_budget > 0
    profile = build_execution_profile(
        message="Read the file and tell me what it contains.",
        requested_effort="deep",
        mode="general",
    )
    assert profile.thinking_budget > 0

    # Build context
    context = await uc._build_context(
        conversation=conv,
        memories=[],
        image_urls=None,
        system_prompt=None,
        context_pack=None,
        execution_profile=profile,
    )

    system_contents = [m["content"] for m in context if m.get("role") == "system"]
    assert any(
        "EXTENDED THINKING MODE" in c for c in system_contents
    ), "Thinking prompt should be injected when thinking_budget > 0"


@pytest.mark.asyncio
async def test_build_context_no_thinking_when_budget_zero():
    """_build_context does NOT include REACT_THINKING_PROMPT when thinking_budget = 0."""
    from nexus.application.cortex.process_message import ProcessMessageUseCase

    uc = ProcessMessageUseCase.__new__(ProcessMessageUseCase)
    uc._llm = None
    uc._memory_repo = None
    uc._concept_repo = None
    uc._working_memory = None
    uc._tools = None
    uc._executor = None
    uc._event_bus = None
    uc._sessions = None
    uc._tracer = None
    uc._metrics = None
    uc._memory_quota = None
    uc._guardrails = None
    uc._quality_gate_enabled = False
    uc._native_tool_calling_enabled = False
    uc._quality_max_repairs = 0
    uc._workspace_repo = None
    uc._background_tasks = set()

    from nexus.domain.entities.conversation import Conversation, MessageRole

    conv = Conversation(session_id="s1", user_id="u1", tenant_id="default")
    conv.add_message(MessageRole.USER, "Hello.")

    # Profile with thinking_budget = 0
    profile = build_execution_profile(
        message="Hello.",
        requested_effort="fast",
        mode="general",
    )
    assert profile.thinking_budget == 0

    context = await uc._build_context(
        conversation=conv,
        memories=[],
        image_urls=None,
        system_prompt=None,
        context_pack=None,
        execution_profile=profile,
    )

    system_contents = [m["content"] for m in context if m.get("role") == "system"]
    assert not any(
        "EXTENDED THINKING MODE" in c for c in system_contents
    ), "Thinking prompt should NOT be injected when thinking_budget = 0"
