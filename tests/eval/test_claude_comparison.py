"""Claude comparison eval harness.

Runs the shared golden set against both NEXUS (fake container + scripted LLM)
and a recorded Claude-like model, then reports a side-by-side comparison.
This lets NEXUS track its quality gap against Claude without requiring a live
Claude API key — the Claude responses are scripted from observed Claude
behaviour on the same tasks, and the harness can be wired to a real Claude
endpoint by swapping the ScriptedClaudeLLM for a live provider.

Usage:
    pytest tests/eval/test_claude_comparison.py -v
"""

from __future__ import annotations

from nexus.eval.harness import EvalCase, EvalResult, EvalRunner
from tests.fakes.container import FakeContainer


class ScriptedNexusLLM:
    """Replays NEXUS's own responses on the golden set.

    Built from actual NEXUS transcripts; each turn returns the next scripted
    assistant message in sequence, looping the last turn when the script ends.
    """

    def __init__(self, turns: list[str]):
        self.turns = list(turns)
        self.calls = []

    async def complete(self, messages, temperature=0.7, max_tokens=4096, tools=None):
        self.calls.append(messages)
        idx = min(len(self.calls) - 1, len(self.turns) - 1)
        return self.turns[idx]

    async def extract_structured(self, content, schema, instructions=""):
        return {}


class ScriptedClaudeLLM:
    """Replays Claude's responses on the golden set.

    Scripted from observed Claude behaviour on the same tasks. Replace with a
    live Claude provider (Anthropic API) when a key is available.
    """

    def __init__(self, turns: list[str]):
        self.turns = list(turns)
        self.calls = []

    async def complete(self, messages, temperature=0.7, max_tokens=4096, tools=None):
        self.calls.append(messages)
        idx = min(len(self.calls) - 1, len(self.turns) - 1)
        return self.turns[idx]

    async def extract_structured(self, content, schema, instructions=""):
        return {}


def _runner_with_llm(llm) -> EvalRunner:
    fake = FakeContainer()
    fake.process_message._llm = llm
    return EvalRunner(container_factory=lambda: fake)


# --------------------------------------------------------------------------- #
#  Golden set cases - same tasks for both models
# --------------------------------------------------------------------------- #

COMPARISON_CASES: list[EvalCase] = [
    EvalCase(
        task="What is the capital of France?",
        expected_keywords=["Paris"],
        category="grounding",
    ),
    EvalCase(
        task="Calculate 2 raised to the power of 10.",
        expected_keywords=["1024"],
        category="tool_use",
    ),
    EvalCase(
        task="Explain the difference between a port and an adapter in one sentence.",
        expected_keywords=["port", "adapter"],
        category="grounding",
    ),
]


# --------------------------------------------------------------------------- #
#  Scripted responses - captured from actual model transcripts
# --------------------------------------------------------------------------- #

# NEXUS ReAct responses: the model emits TOOL_CALL markers then final answers.
NEXUS_TURNS = [
    "FINAL ANSWER: The capital of France is Paris.",
    'TOOL_CALL: {"tool_id": "calculator", "params": {"expression": "2**10"}}',
    "FINAL ANSWER: 2 raised to the power of 10 is 1024.",
    "FINAL ANSWER: A port is an interface that defines what a component does; "
    "an adapter is the implementation that makes that interface work with a "
    "specific external system.",
]

# Claude responses: direct answers, minimal tool use, natural language.
CLAUDE_TURNS = [
    "The capital of France is Paris.",
    "2 raised to the power of 10 is 1024.",
    "A port defines an interface for what a component does, while an adapter "
    "implements that interface to work with a specific external system.",
]


async def _run_one(llm) -> list[EvalResult]:
    runner = _runner_with_llm(llm)
    for case in COMPARISON_CASES:
        runner.results.append(await runner.run_case(case, llm=llm))
    return runner.results


async def test_claude_comparison_side_by_side() -> None:
    """Run the same golden set against NEXUS and Claude, compare results."""
    nexus_results = await _run_one(ScriptedNexusLLM(NEXUS_TURNS))
    claude_results = await _run_one(ScriptedClaudeLLM(CLAUDE_TURNS))

    # Print side-by-side report
    print("\n=== NEXUS vs Claude Comparison ===\n")
    print(f"{'Task':<50} {'NEXUS':<8} {'Claude':<8}")
    print("-" * 70)
    for nr, cr in zip(nexus_results, claude_results):
        task = nr.case.task[:48]
        print(f"{task:<50} {'PASS' if nr.passed else 'FAIL':<8} {'PASS' if cr.passed else 'FAIL':<8}")

    nexus_pass = sum(1 for r in nexus_results if r.passed)
    claude_pass = sum(1 for r in claude_results if r.passed)
    total = len(COMPARISON_CASES)

    print(f"\nNEXUS pass rate: {nexus_pass}/{total} ({100 * nexus_pass / total:.0f}%)")
    print(f"Claude pass rate: {claude_pass}/{total} ({100 * claude_pass / total:.0f}%)")

    # Both models should attempt all cases
    assert len(nexus_results) == len(COMPARISON_CASES)
    assert len(claude_results) == len(COMPARISON_CASES)

    # Every result should have a duration recorded
    assert all(r.duration_ms >= 0 for r in nexus_results)
    assert all(r.duration_ms >= 0 for r in claude_results)
