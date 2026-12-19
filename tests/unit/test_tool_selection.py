"""The model must see the tools the turn needs - not all 88 of them.

Every call used to carry the whole catalogue: 88 tool schemas, ~42k
characters (~10.5k tokens). A turn that only needed to read a file paid for
all of it in prefill, and the model had to pick from 88 descriptions - which
is where the wrong-tool calls came from.
"""

from __future__ import annotations

import json

from nexus.application.cortex.process_message import ProcessMessageUseCase
from nexus.domain.value_objects.execution_quality import build_execution_profile


def _tools():
    """The production tool set, as the container registers it."""
    import asyncio

    from nexus.infrastructure.di.container import Container

    container = Container()
    return asyncio.run(container.tool_registry.list_all())


def _selected(request: str) -> list[str]:
    tools = _tools()
    profile = build_execution_profile(request)
    use_case = ProcessMessageUseCase.__new__(ProcessMessageUseCase)
    chosen = use_case._select_tools_for_turn(tools, profile, profile.request_text)
    return [str(tool.id) for tool in chosen]


def test_a_chat_turn_gets_a_handful_of_tools_not_the_whole_catalogue():
    chosen = _selected("Which editor does the user prefer, and which day do they deploy?")

    assert len(_tools()) > 50, "the catalogue has to be big for this test to mean anything"
    assert len(chosen) <= ProcessMessageUseCase.MAX_TOOLS_PER_TURN
    assert len(chosen) < 12, f"a chat turn should not carry the catalogue: {chosen}"


def test_the_tools_the_request_expects_are_still_offered():
    chosen = _selected("Fix the failing tests in projects/dav-school-fees and verify the fix")

    assert "write_file" in chosen
    assert "run_python" in chosen
    assert "grep" in chosen


def test_a_request_that_names_a_capability_gets_that_tool():
    chosen = _selected("Search the web for the latest FastAPI release notes")

    assert "web_search" in chosen or "web_fetch" in chosen


def test_the_prompt_pays_a_fraction_of_the_old_tool_bill():
    """The whole point: fewer tokens in every call."""
    tools = _tools()
    profile = build_execution_profile("Which editor does the user prefer?")

    def _payload(entities) -> str:
        return json.dumps(ProcessMessageUseCase._native_tool_definitions(entities, profile))

    full = _payload(tools)
    selected = _payload(
        ProcessMessageUseCase.__new__(ProcessMessageUseCase)._select_tools_for_turn(
            tools, profile, profile.request_text
        )
    )

    assert len(selected) < len(full) / 2


def test_the_tool_budget_is_wide_enough_for_a_turn_that_names_many_capabilities():
    """The caps were raised so a request that names several capabilities keeps them.

    A work turn carries the core set plus the tools the request named; the
    matched set used to be cut at 8 and the whole list at 24, so half of a
    multi-capability request never reached the model.
    """
    assert ProcessMessageUseCase.MAX_TOOLS_PER_TURN >= 48
    assert ProcessMessageUseCase.MAX_MATCHED_TOOLS >= 16
    assert ProcessMessageUseCase.MAX_TOOL_CALLS_PER_TURN >= 600
    assert ProcessMessageUseCase.MAX_REACT_ITERATIONS >= 200


def test_the_limits_can_be_set_per_instance():
    """An operator sets the budget without editing the class."""
    use_case = ProcessMessageUseCase.__new__(ProcessMessageUseCase)
    ProcessMessageUseCase.__init__(
        use_case,
        llm=None,  # type: ignore[arg-type]
        memory_repo=None,  # type: ignore[arg-type]
        concept_repo=None,  # type: ignore[arg-type]
        working_memory=None,  # type: ignore[arg-type]
        tools=None,  # type: ignore[arg-type]
        executor=None,  # type: ignore[arg-type]
        event_bus=None,  # type: ignore[arg-type]
        session_manager=None,  # type: ignore[arg-type]
        max_tools_per_turn=64,
        max_matched_tools=24,
        max_tool_calls_per_turn=40,
        max_react_iterations=50,
    )

    assert use_case._max_tools_per_turn == 64
    assert use_case._max_matched_tools == 24
    assert use_case._max_tool_calls_per_turn == 40
    assert use_case._max_react_iterations == 50
    assert use_case._iteration_budget() == 50


def test_a_nonsense_limit_falls_back_to_the_default():
    """A knob that arrives as a word must not take the agent's tools away."""
    assert ProcessMessageUseCase._tool_limit(None, 48) == 48
    assert ProcessMessageUseCase._tool_limit("none", 48) == 48
    assert ProcessMessageUseCase._tool_limit(0, 48) == 1
    assert ProcessMessageUseCase._tool_limit(-5, 48) == 1
    assert ProcessMessageUseCase._tool_limit(12, 48) == 12


def test_programmatic_tool_script_is_selected_on_a_coding_turn():
    chosen = _selected("Fix the failing tests in projects/dav-school-fees and verify the fix")

    assert "run_tool_script" in chosen


def test_programmatic_tool_script_is_omitted_on_a_factual_turn():
    chosen = _selected("Which editor does the user prefer, and which day do they deploy?")

    assert "run_tool_script" not in chosen
