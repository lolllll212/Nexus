"""Fast-effort turns get a tighter loop budget - without shrinking anyone else's.

A fast turn used to inherit the long-horizon ceilings (200 iterations, 600
tool calls, 48 tool schemas), so a small direct job could wander for as long
as a deep multi-file task. The fast caps are derived per request from the
profile (min of configured knob and fast ceiling) and never written back to
the shared use-case instance, so a fast turn cannot starve the next one.
"""

from __future__ import annotations

from types import SimpleNamespace

from nexus.application.cortex.process_message import ProcessMessageUseCase
from nexus.domain.value_objects.execution_quality import build_execution_profile

REQUEST = "Fix the failing tests in projects/demo and verify the fix"


def _use_case() -> ProcessMessageUseCase:
    use_case = ProcessMessageUseCase.__new__(ProcessMessageUseCase)
    use_case._max_react_iterations = ProcessMessageUseCase.MAX_REACT_ITERATIONS
    use_case._max_tools_per_turn = ProcessMessageUseCase.MAX_TOOLS_PER_TURN
    use_case._max_tool_calls_per_turn = ProcessMessageUseCase.MAX_TOOL_CALLS_PER_TURN
    return use_case


def _profile(effort: str):
    return build_execution_profile(REQUEST, requested_effort=effort)


def test_fast_effort_caps_the_iteration_budget():
    use_case = _use_case()
    fast = _profile("fast")
    balanced = _profile("balanced")

    assert fast.effective_effort == "fast"
    assert use_case._iteration_budget(fast) == ProcessMessageUseCase.FAST_MAX_REACT_ITERATIONS
    assert use_case._iteration_budget(balanced) == ProcessMessageUseCase.MAX_REACT_ITERATIONS
    # Backwards compatible: no profile means the configured budget.
    assert use_case._iteration_budget() == ProcessMessageUseCase.MAX_REACT_ITERATIONS
    assert use_case._iteration_budget(None) == ProcessMessageUseCase.MAX_REACT_ITERATIONS


def test_fast_effort_caps_tools_seen_and_calls_made():
    use_case = _use_case()
    fast = _profile("fast")
    balanced = _profile("balanced")

    assert use_case._tools_per_turn_cap(fast) == ProcessMessageUseCase.FAST_MAX_TOOLS_PER_TURN
    assert use_case._tools_per_turn_cap(balanced) == ProcessMessageUseCase.MAX_TOOLS_PER_TURN
    assert use_case._tool_calls_per_turn_cap(fast) == ProcessMessageUseCase.FAST_MAX_TOOL_CALLS_PER_TURN
    assert use_case._tool_calls_per_turn_cap(balanced) == ProcessMessageUseCase.MAX_TOOL_CALLS_PER_TURN


def test_fast_caps_do_not_mutate_the_shared_instance():
    use_case = _use_case()
    fast = _profile("fast")

    _ = use_case._iteration_budget(fast)
    _ = use_case._tools_per_turn_cap(fast)
    _ = use_case._tool_calls_per_turn_cap(fast)

    assert use_case._max_react_iterations == ProcessMessageUseCase.MAX_REACT_ITERATIONS
    assert use_case._max_tools_per_turn == ProcessMessageUseCase.MAX_TOOLS_PER_TURN
    assert use_case._max_tool_calls_per_turn == ProcessMessageUseCase.MAX_TOOL_CALLS_PER_TURN


def test_a_lower_configured_knob_still_wins_over_the_fast_cap():
    use_case = _use_case()
    use_case._max_react_iterations = 10
    use_case._max_tools_per_turn = 8
    use_case._max_tool_calls_per_turn = 40
    fast = _profile("fast")

    assert use_case._iteration_budget(fast) == 10
    assert use_case._tools_per_turn_cap(fast) == 8
    assert use_case._tool_calls_per_turn_cap(fast) == 40


def test_an_explicit_instance_pin_still_wins():
    """Tests pin ``MAX_REACT_ITERATIONS`` to prove the loop guard; keep that."""
    use_case = _use_case()
    use_case.MAX_REACT_ITERATIONS = 7  # type: ignore[attr-defined]

    assert use_case._iteration_budget(_profile("fast")) == 7


def test_tool_selection_respects_the_fast_tools_cap():
    use_case = _use_case()
    tool_ids = list(ProcessMessageUseCase.WORK_TOOL_IDS) + ["web_search", "web_fetch"]
    entities = [SimpleNamespace(id=tool_id, description=tool_id) for tool_id in tool_ids]

    fast = _profile("fast")
    balanced = _profile("balanced")

    fast_chosen = use_case._select_tools_for_turn(entities, fast, fast.request_text)
    balanced_chosen = use_case._select_tools_for_turn(entities, balanced, balanced.request_text)

    assert len(fast_chosen) == ProcessMessageUseCase.FAST_MAX_TOOLS_PER_TURN
    assert len(balanced_chosen) > ProcessMessageUseCase.FAST_MAX_TOOLS_PER_TURN
    assert len(balanced_chosen) <= ProcessMessageUseCase.MAX_TOOLS_PER_TURN
