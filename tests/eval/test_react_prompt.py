"""The ReAct prompt is the single source of truth for agent behavior, so it must not lie.

`test_docs_env_vars.py` and `test_docs_cli_commands.py` hold the docs to the
code. This holds the **prompt** to the code, which is the same relationship one
level down: `REACT_SYSTEM_PROMPT` teaches the model a tool-call format, and
`process_message._parse_tool_call` enforces it. If the prompt's examples drift
from what the parser accepts, every local model that copies the example
faithfully produces a call the loop rejects - and the only symptom is the agent
losing a turn to a SYNTAX ERROR nudge.

Found on first run: the `git_info` example was `{"tool_id": "git_info",
{"repo_path": "."}}` - valid-looking JSON with the `"params":` key missing, the
only malformed example in the prompt. The parser's own error message documents
the correct format, so the example now matches it.

Two directions:
* Every `TOOL_CALL:` example in the prompt must parse and carry `tool_id` +
  `params`. Checked generically by extraction, not a hand-list of examples.
* Every tool the prompt advertises must resolve through the *real* registry -
  the same `BuiltinToolRegistry.get()` path the ReAct loop uses. A tool id that
  only exists in the prompt is the prompt advertising a capability the agent
  does not have.
"""

from __future__ import annotations

import json
import re

from nexus.application.cortex.react_prompt import REACT_SYSTEM_PROMPT, build_react_prompt

# Examples are one per line; the JSON payload runs to end of line.
TOOL_CALL_EXAMPLE = re.compile(r"TOOL_CALL:\s*(\{.*\})")


def _advertised_tool_ids() -> dict[str, int]:
    """tool_id -> prompt line number, for every example in the prompt."""
    found: dict[str, int] = {}
    for lineno, line in enumerate(REACT_SYSTEM_PROMPT.splitlines(), 1):
        match = TOOL_CALL_EXAMPLE.search(line)
        if not match:
            continue
        try:
            call = json.loads(match.group(1))
        except json.JSONDecodeError:
            continue  # reported by the JSON test, not here
        if isinstance(call, dict) and "tool_id" in call:
            tool_id = str(call["tool_id"])
            if tool_id == "tool_name":
                continue  # the TOOL CALL FORMAT template, not an advertised tool
            found.setdefault(tool_id, lineno)
    return found


def test_the_extraction_actually_finds_examples():
    """If the extraction rots, the two real checks below pass on nothing."""
    examples = len(_advertised_tool_ids())
    assert examples >= 8, f"only {examples} TOOL_CALL examples found - extraction is stale"


def test_every_tool_call_example_in_the_prompt_is_valid_json():
    """A model copies these examples faithfully; a broken one teaches a broken call."""
    broken = []
    for lineno, line in enumerate(REACT_SYSTEM_PROMPT.splitlines(), 1):
        match = TOOL_CALL_EXAMPLE.search(line)
        if not match:
            continue
        try:
            call = json.loads(match.group(1))
        except json.JSONDecodeError as err:
            broken.append(f"  line {lineno}: not valid JSON ({err}): {line.strip()}")
            continue
        missing = [key for key in ("tool_id", "params") if key not in call]
        if missing:
            broken.append(f"  line {lineno}: missing {missing}: {line.strip()}")
    assert not broken, (
        "TOOL_CALL examples the parser will reject - fix the prompt, the parser's"
        " SYNTAX ERROR message documents the expected shape:\n" + "\n".join(broken)
    )


def test_every_tool_advertised_in_the_prompt_resolves_in_the_real_registry():
    """The prompt must not advertise a capability the agent cannot call."""
    import asyncio

    from nexus.infrastructure.adapters.execution.builtin_tools import (
        BuiltinToolRegistry,
        default_builtin_tools,
    )

    registry = BuiltinToolRegistry(default_builtin_tools())

    async def _resolve(tool_id: str):
        return await registry.get(tool_id)

    missing = [
        f"  {tool_id} (prompt line {lineno})"
        for tool_id, lineno in sorted(_advertised_tool_ids().items(), key=lambda kv: kv[1])
        if asyncio.run(_resolve(tool_id)) is None
    ]
    assert not missing, (
        "tools advertised in REACT_SYSTEM_PROMPT that the runtime registry cannot"
        " resolve - add the tool or fix the prompt:\n" + "\n".join(missing)
    )


def test_build_react_prompt_orders_system_then_user():
    messages = build_react_prompt("what is this repo?")
    assert messages[0]["role"] == "system" and messages[0]["content"] is REACT_SYSTEM_PROMPT
    assert messages[-1] == {"role": "user", "content": "what is this repo?"}
    assert len(messages) == 2


def test_the_prompt_asks_for_an_example_a_visual_and_a_quick_check():
    """The answer shape is part of the prompt's contract with the model.

    An answer that only asserts leaves the reader to work out how to apply it.
    The prompt therefore asks for three things: a concrete example, a visual
    when the subject has a shape, and a self-check question when the answer
    teaches something.
    """
    assert "## ANSWER SHAPE" in REACT_SYSTEM_PROMPT
    assert "**Example**" in REACT_SYSTEM_PROMPT
    assert "**Visual**" in REACT_SYSTEM_PROMPT
    assert "**Quick check**" in REACT_SYSTEM_PROMPT
    # A visual has to be something a markdown client can render.
    assert "```mermaid" in REACT_SYSTEM_PROMPT
    assert "```text" in REACT_SYSTEM_PROMPT
    # The headings are given verbatim, because a model copies headings.
    for heading in ("### Example", "### Visual", "### Quick check"):
        assert heading in REACT_SYSTEM_PROMPT


def test_build_react_prompt_includes_optional_sections_in_order():
    messages = build_react_prompt(
        "hi", tool_catalog="- tool_a: does a thing", context_additions="extra context"
    )
    assert "- tool_a: does a thing" in messages[1]["content"]
    assert messages[2]["content"] == "extra context"
    assert messages[-1]["role"] == "user"
    assert [m["role"] for m in messages] == ["system", "system", "system", "user"]


REGISTRY_PATH = "src/nexus/infrastructure/adapters/execution/extended_tools.py"
LEGACY_DUPLICATE = "backend/services/tools.py"


def test_the_prompt_pins_the_registered_tool_implementation_over_legacy_duplicates():
    """Found in the live 15-question test: asked what `deep_research` returns, the
    model described the legacy backend/services/tools.py helper instead of the
    registered handler. The prompt must name the registered source of truth and
    call out the legacy same-named file as NOT the tool."""
    assert REGISTRY_PATH in REACT_SYSTEM_PROMPT
    assert "EXTENDED_HANDLERS" in REACT_SYSTEM_PROMPT
    assert LEGACY_DUPLICATE in REACT_SYSTEM_PROMPT
    rules = REACT_SYSTEM_PROMPT.split("## RULES", 1)[1].split("## ANSWER FORMAT", 1)[0]
    assert "several files define the same symbol" in rules
    assert REGISTRY_PATH in rules


def test_the_prompt_named_registry_file_actually_registers_deep_research():
    """The path the prompt tells the model to trust must resolve to the handler
    the ReAct loop really calls — otherwise the rule itself lies."""
    from nexus.infrastructure.adapters.execution.extended_tools import (
        EXTENDED_HANDLERS,
        TOOL_DEFS,
    )

    handler = EXTENDED_HANDLERS.get("deep_research")
    assert handler is not None, "deep_research must be registered in EXTENDED_HANDLERS"
    assert handler.__module__ == "nexus.infrastructure.adapters.execution.extended_tools"
    assert any(d.get("id") == "deep_research" for d in TOOL_DEFS)
    # and the legacy duplicate the prompt warns about must NOT be that handler
    from pathlib import Path

    legacy = Path(__file__).resolve().parents[2] / LEGACY_DUPLICATE
    assert legacy.is_file(), "if the legacy file moves, the prompt warning must move too"


TRUST_TOOLS = ("trust_gate", "ledger_append", "ledger_recall", "repo_coupling")


def test_the_trust_tools_are_advertised_and_actually_registered():
    """A prompt that teaches `trust_gate` while the executor has no such handler
    burns a turn on every verification attempt. Check both halves."""
    from nexus.infrastructure.adapters.execution.extended_tools import (
        EXTENDED_HANDLERS,
        TOOL_DEFS,
    )

    advertised = _advertised_tool_ids()
    defs = {str(entry.get("id")) for entry in TOOL_DEFS}
    missing = [tool for tool in TRUST_TOOLS if tool not in advertised]
    assert not missing, f"prompt does not advertise: {missing}"
    assert set(TRUST_TOOLS) <= defs, f"TOOL_DEFS is missing: {sorted(set(TRUST_TOOLS) - defs)}"
    assert set(TRUST_TOOLS) <= set(
        EXTENDED_HANDLERS
    ), f"EXTENDED_HANDLERS is missing: {sorted(set(TRUST_TOOLS) - set(EXTENDED_HANDLERS))}"


def test_the_prompt_states_the_monotone_trust_rule():
    """The gate is only useful if the model knows UNKNOWN is not a pass.

    Otherwise the cheapest way to satisfy the prompt is to skip the gate and
    call a clean static scan "verified".
    """
    section = REACT_SYSTEM_PROMPT.split("## TRUST, LEDGER AND COUPLING", 1)[1].split("## ", 1)[0]
    for verdict in ("PROVED", "UNKNOWN", "REFUTED"):
        assert verdict in section, f"the trust section never names {verdict}"
    assert "digest" in section
    assert "not a pass" in section
    # each tool has to be named where it belongs, not only in the example block
    for tool in TRUST_TOOLS:
        assert tool in section, f"the trust section does not mention {tool}"


def test_the_prompt_names_the_v2_smt_stage_and_the_stage_is_real():
    """The prompt teaches three stages, so all three must exist.

    ``TRUSTED_VALIDATORS`` advertised an ``smt`` validator long before anything
    implemented it, and a prompt that talks about a solver the agent does not
    have is the same lie one level up. Pin the sentence *and* the behaviour: the
    guarded division below must actually be proved by the shipped prover, and
    the tool must accept the ``prove`` switch the prompt tells the model to use.
    """

    from nexus.application.analysis.smt import prove_source
    from nexus.infrastructure.adapters.execution.extended_tools import TOOL_DEFS

    section = REACT_SYSTEM_PROMPT.split("## TRUST, LEDGER AND COUPLING", 1)[1].split("## ", 1)[0]
    assert "V2" in section, "the trust section never names the SMT stage"
    assert "SMT" in section, "the trust section never names the solver"
    assert "counterexample" in section, "the model is not told what a sat answer gives it"
    assert "prove=false" in section, "the model is not told how to skip the solver"

    report = prove_source(
        "prompt_contract.py",
        "def f(a, b):\n    if b == 0:\n        raise ValueError\n    return a / b\n",
    )
    assert len(report.proved) == 1, report.as_dict()

    trust_gate = next(item for item in TOOL_DEFS if item["id"] == "trust_gate")
    assert "prove" in trust_gate["input"], "the prompt offers prove=false but the tool has no such input"


def test_the_verification_standard_requires_a_certificate_digest():
    """Rule 10 is the enforcement half of the trust section: no digest, no claim."""
    standard = REACT_SYSTEM_PROMPT.split("## VERIFICATION STANDARD", 1)[1]
    standard = standard.split("## OPERATING STANDARD", 1)[0]
    assert "trust_gate" in standard
    assert "digest" in standard
    assert "UNKNOWN is not proof" in standard
