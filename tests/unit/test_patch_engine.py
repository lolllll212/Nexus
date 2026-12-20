"""Regression tests for the LLM-grade file editing path.

The patch engine exists because models do not reproduce source text
byte-for-byte. These tests pin the matcher cascade, the indentation repair, the
atomic write, the syntax gate, and the corrective payloads a failed edit
returns - the things that decide whether an edit lands on the first turn.
"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from nexus.application.cortex.process_message import ProcessMessageUseCase
from nexus.infrastructure.adapters.autonomy.policy import DefaultAutonomyPolicy
from nexus.infrastructure.adapters.execution import extended_tools
from nexus.infrastructure.adapters.execution.extended_tools import (
    EXTENDED_HANDLERS,
    set_autonomy_policy,
)
from nexus.infrastructure.adapters.execution.patch_engine import (
    STRATEGY_EXACT,
    STRATEGY_INDENTATION,
    STRATEGY_LINE_ENDINGS,
    STRATEGY_NONE,
    STRATEGY_TRAILING_WHITESPACE,
    STRATEGY_WHITESPACE_COLLAPSED,
    apply_text_edit,
    atomic_write_text,
    closest_regions,
    detect_newline,
    locate_snippet,
    prepare_replacement,
    read_text_exact,
    reindent_replacement,
    validate_syntax,
)
from nexus.infrastructure.adapters.security.in_memory_rate_limiter import InMemoryRateLimiter

SOURCE = """\
def compute(a, b):
    total = a + b
    if total > 10:
        return total * 2
    return total


class Engine:
    def run(self):
        result = compute(1, 2)
        return result


def unused():
    pass
"""


# --------------------------------------------------------------------------- #
# Matcher cascade
# --------------------------------------------------------------------------- #


def test_exact_match_is_preferred_and_reports_no_repair():
    match = locate_snippet(SOURCE, "        return total * 2")
    assert match.found
    assert match.strategy == STRATEGY_EXACT
    assert match.similarity == 1.0
    assert not match.indentation_repaired


def test_crlf_file_matches_lf_snippet_on_exact_byte_offsets():
    crlf = SOURCE.replace("\n", "\r\n")
    match = locate_snippet(crlf, "    total = a + b\n")
    assert match.found
    assert match.strategy == STRATEGY_LINE_ENDINGS
    assert crlf[match.start : match.end] == "    total = a + b\r\n"


def test_dedented_snippet_matches_by_indentation():
    match = locate_snippet(SOURCE, "if total > 10:\nreturn total * 2")
    assert match.found
    assert match.strategy == STRATEGY_INDENTATION
    assert match.start_line == 3


def test_trailing_whitespace_drift_is_tolerated():
    spaced = SOURCE.replace("    total = a + b", "    total = a + b   ")
    match = locate_snippet(spaced, "    total = a + b\n")
    assert match.found
    assert match.strategy == STRATEGY_TRAILING_WHITESPACE


def test_collapsed_inner_whitespace_is_tolerated():
    match = locate_snippet(SOURCE, "result = compute(1,   2)")
    assert match.found
    assert match.strategy == STRATEGY_WHITESPACE_COLLAPSED


def test_absent_snippet_fails_with_a_reason_and_low_similarity():
    match = locate_snippet(SOURCE, "def nothing_like_this_exists():\n    pass")
    assert not match.found
    assert match.strategy == STRATEGY_NONE
    assert "not found" in match.reason


def test_elision_marker_is_rejected_with_an_actionable_reason():
    match = locate_snippet(SOURCE, "def compute(a, b):\n    ...\n    return total")
    assert not match.found
    assert "elision" in match.reason


def test_lone_ellipsis_body_is_not_treated_as_elision():
    stub = "def marker():\n    ...\n"
    match = locate_snippet(stub, "def marker():\n    ...")
    assert match.found, match.reason


def test_empty_inputs_are_rejected():
    assert not locate_snippet("", "x").found
    assert not locate_snippet("x", "").found


def test_needle_longer_than_the_file_is_reported_clearly():
    match = locate_snippet("one\ntwo\n", "a\nb\nc\nd")
    assert not match.found
    assert "line(s)" in match.reason


def test_ambiguous_match_counts_every_occurrence():
    match = locate_snippet("alpha\nbeta\nalpha\nbeta\n", "alpha\nbeta\n")
    assert match.found
    assert match.candidates == 2


def test_closest_regions_returns_line_numbered_context():
    regions = closest_regions(SOURCE, "def nothing_like_this_exists():\n    pass")
    assert regions
    assert regions[0]["line"] >= 1
    assert "def " in regions[0]["text"]


# --------------------------------------------------------------------------- #
# Indentation repair
# --------------------------------------------------------------------------- #


def test_reindent_preserves_nested_depth_when_line_counts_match():
    matched = "    if total > 10:\n        return total * 2"
    replacement = "if total > 10:\nreturn total * 3"
    repaired, changed = reindent_replacement(matched, replacement)
    assert repaired == "    if total > 10:\n        return total * 3"
    assert changed == 2


def test_reindent_is_a_noop_when_indentation_already_agrees():
    repaired, changed = reindent_replacement("    foo\n", "    bar\n")
    assert repaired == "    bar\n"
    assert changed == 0


def test_reindent_leaves_a_deliberately_deeper_replacement_alone():
    repaired, changed = reindent_replacement("    foo\n", "        bar\n")
    assert repaired == "        bar\n"
    assert changed == 0


def test_reindent_rebases_when_the_line_count_changes():
    repaired, _ = reindent_replacement("    foo\n", "a\nb\n")
    assert repaired == "    a\n    b\n"


# --------------------------------------------------------------------------- #
# Applying edits
# --------------------------------------------------------------------------- #


def test_apply_text_edit_replaces_one_occurrence_exactly():
    updated, match, count = apply_text_edit(SOURCE, "    return total\n", "    return total + 1\n")
    assert count == 1
    assert match.strategy == STRATEGY_EXACT
    assert "    return total + 1\n" in updated
    assert updated.count("def compute") == 1


def test_apply_text_edit_replace_all_hits_every_occurrence():
    updated, _, count = apply_text_edit("a\nb\na\nb\n", "b\n", "c\n", replace_all=True)
    assert count == 2
    assert "b" not in updated


def test_apply_text_edit_reports_no_match_without_touching_content():
    updated, match, count = apply_text_edit(SOURCE, "absent()", "x")
    assert updated == SOURCE
    assert not match.found
    assert count == 0


# --------------------------------------------------------------------------- #
# Splice safety
# --------------------------------------------------------------------------- #


def test_replacement_inherits_the_matched_trailing_newline():
    """A model's new_text almost never ends with a newline; the region does."""
    updated, _, _ = apply_text_edit(
        SOURCE, "if total > 10:\nreturn total * 2", "if total > 10:\nreturn total * 3"
    )
    assert "        return total * 3\n    return total" in updated
    assert validate_syntax("x.py", updated) == []


def test_replacement_keeps_an_existing_trailing_newline():
    updated, _, _ = apply_text_edit(SOURCE, "    return total\n", "    return total + 1\n")
    assert "    return total + 1\n\n\nclass Engine" in updated


def test_lf_replacement_is_rebased_onto_a_crlf_file():
    crlf = SOURCE.replace("\n", "\r\n")
    updated, match, _ = apply_text_edit(crlf, "    return total\n", "    return total + 1\n")
    assert match.strategy == STRATEGY_LINE_ENDINGS
    assert b"\n" not in updated.encode("utf-8").replace(b"\r\n", b""), "no bare LF may be introduced"


def test_exact_edits_stay_byte_preserving():
    """An exact match means the snippet already agreed with the file."""
    updated, match, _ = apply_text_edit(SOURCE, "    total = a + b", "    total = a + b")
    assert match.strategy == STRATEGY_EXACT
    assert updated == SOURCE


def test_prepare_replacement_is_importable_from_the_engine():
    match = locate_snippet(SOURCE, "    return total\n")
    assert prepare_replacement(SOURCE, match, "    return total + 2") == "    return total + 2\n"


# --------------------------------------------------------------------------- #
# Byte-faithful reads and atomic writes
# --------------------------------------------------------------------------- #


def test_read_text_exact_preserves_crlf(tmp_path):
    target = tmp_path / "crlf.txt"
    target.write_bytes(b"one\r\ntwo\r\n")
    text, had_bom = read_text_exact(target)
    assert text == "one\r\ntwo\r\n"
    assert had_bom is False


def test_read_text_exact_strips_and_reports_bom(tmp_path):
    target = tmp_path / "bom.txt"
    target.write_bytes(b"\xef\xbb\xbfhello\n")
    text, had_bom = read_text_exact(target)
    assert text == "hello\n"
    assert had_bom is True


def test_atomic_write_preserves_a_bom(tmp_path):
    target = tmp_path / "bom.txt"
    atomic_write_text(target, "hello\n", had_bom=True)
    assert target.read_bytes() == b"\xef\xbb\xbfhello\n"


def test_atomic_write_replaces_content_and_leaves_no_temp_files(tmp_path):
    target = tmp_path / "out.txt"
    target.write_bytes(b"old")
    written = atomic_write_text(target, "new content")
    assert written == len(b"new content")
    assert target.read_bytes() == b"new content"
    assert not list(tmp_path.glob(".nexus-edit-*.tmp"))


def test_detect_newline_picks_the_dominant_ending():
    assert detect_newline("a\r\nb\r\n") == "\r\n"
    assert detect_newline("a\nb\n") == "\n"
    assert detect_newline("") == "\n"


# --------------------------------------------------------------------------- #
# Syntax validation
# --------------------------------------------------------------------------- #


def test_valid_sources_pass_validation():
    assert validate_syntax("x.py", "def f():\n    return 1\n") == []
    assert validate_syntax("x.json", '{"a": 1}') == []


def test_invalid_python_is_reported_with_a_line():
    issues = validate_syntax("x.py", "def f(:\n    return 1\n")
    assert len(issues) == 1
    assert issues[0].kind == "python"
    assert issues[0].line == 1


def test_invalid_json_is_reported_with_a_line():
    issues = validate_syntax("x.json", '{"a": 1,}')
    assert len(issues) == 1
    assert issues[0].kind == "json"


def test_languages_without_a_parser_are_not_claimed_as_validated():
    assert validate_syntax("x.js", "function ( {") == []


# --------------------------------------------------------------------------- #
# Tool-level behaviour
# --------------------------------------------------------------------------- #


async def _approve(policy: DefaultAutonomyPolicy, *tool_ids: str) -> None:
    for tool_id in tool_ids:
        await policy.grant_approval(f"tool:{tool_id}", approver="admin", tenant_id="default")


@pytest.mark.asyncio
async def test_edit_file_lands_a_dedented_snippet(tmp_path):
    policy = DefaultAutonomyPolicy(rate_limiter=InMemoryRateLimiter(), allowlist=[])
    set_autonomy_policy(policy)
    target = tmp_path / "engine.py"
    target.write_bytes(SOURCE.encode("utf-8"))
    try:
        await _approve(policy, "edit_file")
        result = await EXTENDED_HANDLERS["edit_file"](
            {
                "path": str(target),
                "old_text": "if total > 10:\nreturn total * 2",
                "new_text": "if total > 10:\nreturn total * 3",
            }
        )
        assert result.get("error") is None, result
        assert result["replacements"] == 1
        assert result["strategy"] == STRATEGY_INDENTATION
        assert result["indentation_repaired"] is True
        written = target.read_text(encoding="utf-8")
        assert "        return total * 3" in written
        assert written.startswith("def compute(a, b):")
    finally:
        set_autonomy_policy(None)


@pytest.mark.asyncio
async def test_edit_file_failure_returns_corrective_context(tmp_path):
    policy = DefaultAutonomyPolicy(rate_limiter=InMemoryRateLimiter(), allowlist=[])
    set_autonomy_policy(policy)
    target = tmp_path / "engine.py"
    target.write_bytes(SOURCE.encode("utf-8"))
    try:
        await _approve(policy, "edit_file")
        result = await EXTENDED_HANDLERS["edit_file"](
            {"path": str(target), "old_text": "def missing_function():\n    pass", "new_text": "x"}
        )
        assert result["replacements"] == 0
        assert result["close_matches"], "a failed edit must return the real nearby text"
        assert "start_line" in result["guidance"]
        assert target.read_text(encoding="utf-8") == SOURCE
    finally:
        set_autonomy_policy(None)


@pytest.mark.asyncio
async def test_edit_file_refuses_an_edit_that_would_not_parse(tmp_path):
    policy = DefaultAutonomyPolicy(rate_limiter=InMemoryRateLimiter(), allowlist=[])
    set_autonomy_policy(policy)
    target = tmp_path / "engine.py"
    target.write_bytes(SOURCE.encode("utf-8"))
    try:
        await _approve(policy, "edit_file")
        result = await EXTENDED_HANDLERS["edit_file"](
            {
                "path": str(target),
                "old_text": "def unused():\n    pass",
                "new_text": "def unused(:\n    pass",
            }
        )
        assert result["replacements"] == 0
        assert result["syntax"], "the syntax gate must report the offending line"
        assert result["syntax"][0]["kind"] == "python"
        assert target.read_text(encoding="utf-8") == SOURCE
    finally:
        set_autonomy_policy(None)


@pytest.mark.asyncio
async def test_edit_file_line_mode_replaces_a_whole_range(tmp_path):
    policy = DefaultAutonomyPolicy(rate_limiter=InMemoryRateLimiter(), allowlist=[])
    set_autonomy_policy(policy)
    target = tmp_path / "engine.py"
    target.write_bytes(SOURCE.encode("utf-8"))
    try:
        await _approve(policy, "edit_file")
        result = await EXTENDED_HANDLERS["edit_file"](
            {
                "path": str(target),
                "mode": "lines",
                "old_text": "",
                "start_line": 12,
                "end_line": 14,
                "new_text": "def replacement():\n    return 42\n",
            }
        )
        assert result.get("error") is None, result
        assert result["strategy"] == "lines"
        assert "def replacement():\n    return 42\n" in target.read_text(encoding="utf-8")
    finally:
        set_autonomy_policy(None)


@pytest.mark.asyncio
async def test_edit_file_preserves_crlf_line_endings(tmp_path):
    policy = DefaultAutonomyPolicy(rate_limiter=InMemoryRateLimiter(), allowlist=[])
    set_autonomy_policy(policy)
    target = tmp_path / "engine.py"
    target.write_bytes(SOURCE.replace("\n", "\r\n").encode("utf-8"))
    try:
        await _approve(policy, "edit_file")
        result = await EXTENDED_HANDLERS["edit_file"](
            {"path": str(target), "old_text": "    return total\n", "new_text": "    return total + 1\n"}
        )
        assert result.get("error") is None, result
        raw = target.read_bytes()
        assert b"\r\n" in raw
        assert raw.count(b"\n") == raw.count(b"\r\n"), "a CRLF file must not gain bare LF lines"
    finally:
        set_autonomy_policy(None)


@pytest.mark.asyncio
async def test_edit_file_reports_a_noop_edit(tmp_path):
    policy = DefaultAutonomyPolicy(rate_limiter=InMemoryRateLimiter(), allowlist=[])
    set_autonomy_policy(policy)
    target = tmp_path / "notes.txt"
    target.write_bytes(b"hello\n")
    try:
        await _approve(policy, "edit_file")
        result = await EXTENDED_HANDLERS["edit_file"](
            {"path": str(target), "old_text": "hello", "new_text": "hello"}
        )
        assert result["replacements"] == 0
        assert "no change" in result["error"]
    finally:
        set_autonomy_policy(None)


@pytest.mark.asyncio
async def test_write_file_dry_run_previews_without_touching_disk(tmp_path):
    policy = DefaultAutonomyPolicy(rate_limiter=InMemoryRateLimiter(), allowlist=[])
    set_autonomy_policy(policy)
    target = tmp_path / "new.py"
    try:
        await _approve(policy, "write_file")
        result = await EXTENDED_HANDLERS["write_file"](
            {"path": str(target), "content": "def f():\n    return 1\n", "dry_run": True}
        )
        assert result["dry_run"] is True
        assert result["bytes_written"] == 0
        assert not target.exists()
    finally:
        set_autonomy_policy(None)


@pytest.mark.asyncio
async def test_write_file_dry_run_shows_what_a_new_file_would_contain(tmp_path):
    """A preview that omits the body is useless for the case most worth previewing."""
    policy = DefaultAutonomyPolicy(rate_limiter=InMemoryRateLimiter(), allowlist=[])
    set_autonomy_policy(policy)
    target = tmp_path / "created.py"
    try:
        await _approve(policy, "write_file")
        result = await EXTENDED_HANDLERS["write_file"](
            {"path": str(target), "content": "def f():\n    return 1\n", "dry_run": True}
        )
        assert result["created"] is True
        assert "+def f():" in result["diff"]
        assert result["preview"]["diff"] == result["diff"]
        assert not target.exists()
    finally:
        set_autonomy_policy(None)


@pytest.mark.asyncio
async def test_write_file_dry_run_previews_an_overwrite(tmp_path):
    policy = DefaultAutonomyPolicy(rate_limiter=InMemoryRateLimiter(), allowlist=[])
    set_autonomy_policy(policy)
    target = tmp_path / "existing.py"
    target.write_bytes(b"def f():\n    return 1\n")
    try:
        await _approve(policy, "write_file")
        result = await EXTENDED_HANDLERS["write_file"](
            {"path": str(target), "content": "def f():\n    return 2\n", "dry_run": True}
        )
        assert result["created"] is False
        assert "-    return 1" in result["diff"]
        assert "+    return 2" in result["diff"]
        assert target.read_text(encoding="utf-8") == "def f():\n    return 1\n"
    finally:
        set_autonomy_policy(None)


@pytest.mark.asyncio
async def test_write_file_refuses_invalid_python(tmp_path):
    policy = DefaultAutonomyPolicy(rate_limiter=InMemoryRateLimiter(), allowlist=[])
    set_autonomy_policy(policy)
    target = tmp_path / "broken.py"
    try:
        await _approve(policy, "write_file")
        result = await EXTENDED_HANDLERS["write_file"](
            {"path": str(target), "content": "def f(:\n    return 1\n"}
        )
        assert result["bytes_written"] == 0
        assert result["syntax"]
        assert not target.exists()
    finally:
        set_autonomy_policy(None)


@pytest.mark.asyncio
async def test_write_file_appends_and_keeps_the_existing_body(tmp_path):
    policy = DefaultAutonomyPolicy(rate_limiter=InMemoryRateLimiter(), allowlist=[])
    set_autonomy_policy(policy)
    target = tmp_path / "log.txt"
    target.write_bytes(b"first\n")
    try:
        await _approve(policy, "write_file")
        result = await EXTENDED_HANDLERS["write_file"](
            {"path": str(target), "content": "second\n", "append": True}
        )
        assert result.get("error") is None, result
        assert target.read_text(encoding="utf-8") == "first\nsecond\n"
    finally:
        set_autonomy_policy(None)


@pytest.mark.asyncio
async def test_batch_edit_applies_a_dedented_snippet(tmp_path):
    policy = DefaultAutonomyPolicy(rate_limiter=InMemoryRateLimiter(), allowlist=[])
    set_autonomy_policy(policy)
    target = tmp_path / "engine.py"
    target.write_bytes(SOURCE.encode("utf-8"))
    try:
        await _approve(policy, "batch_edit_files")
        result = await EXTENDED_HANDLERS["batch_edit_files"](
            {
                "edits": [
                    {
                        "path": str(target),
                        "old_text": "if total > 10:\nreturn total * 2",
                        "new_text": "if total > 10:\nreturn total * 5",
                    }
                ]
            }
        )
        assert result.get("error") is None, result
        assert result["replacements"] == 1
        assert result["files"][0]["strategy"] == STRATEGY_INDENTATION
        assert "        return total * 5" in target.read_text(encoding="utf-8")
    finally:
        set_autonomy_policy(None)


@pytest.mark.asyncio
async def test_batch_edit_failure_names_the_offending_edit(tmp_path):
    policy = DefaultAutonomyPolicy(rate_limiter=InMemoryRateLimiter(), allowlist=[])
    set_autonomy_policy(policy)
    target = tmp_path / "engine.py"
    target.write_bytes(SOURCE.encode("utf-8"))
    try:
        await _approve(policy, "batch_edit_files")
        result = await EXTENDED_HANDLERS["batch_edit_files"](
            {"edits": [{"path": str(target), "old_text": "nowhere()", "new_text": "x"}]}
        )
        assert result["replacements"] == 0
        assert result["edit_index"] == 0
        assert result["close_matches"]
    finally:
        set_autonomy_policy(None)


@pytest.mark.asyncio
async def test_read_file_outline_is_much_smaller_than_the_source(tmp_path):
    target = tmp_path / "engine.py"
    target.write_bytes(SOURCE.encode("utf-8"))
    result = await EXTENDED_HANDLERS["read_file"]({"path": str(target), "mode": "outline"})
    assert result["mode"] == "outline"
    assert "class Engine" in result["content"]
    assert "async" not in result["content"]
    assert len(result["content"]) < len(SOURCE) * 0.8
    assert result["symbols"] >= 3


@pytest.mark.asyncio
async def test_read_file_cache_serves_repeats_and_invalidates_on_change(tmp_path):
    target = tmp_path / "data.txt"
    target.write_bytes(b"alpha\n" * 500)
    extended_tools._READ_CACHE.clear()
    first = await EXTENDED_HANDLERS["read_file"]({"path": str(target)})
    assert str(target.resolve()) in extended_tools._READ_CACHE
    second = await EXTENDED_HANDLERS["read_file"]({"path": str(target)})
    assert second["content"] == first["content"]

    target.write_bytes(b"beta\n" * 500)
    third = await EXTENDED_HANDLERS["read_file"]({"path": str(target)})
    assert "beta" in third["content"]


# --------------------------------------------------------------------------- #
# ReAct error recovery
# --------------------------------------------------------------------------- #


def _hint_case() -> ProcessMessageUseCase:
    case = object.__new__(ProcessMessageUseCase)
    case.MAX_OBSERVATION_CHARS = 6000
    return case


def test_error_hint_surfaces_structured_recovery_data():
    case = _hint_case()
    hint = case._tool_error_hint(
        "edit_file",
        {"error": "old_text was not found", "close_matches": [{"line": 42}]},
    )
    assert "line 42" in hint
    assert "mode='lines'" in hint


def test_error_hint_prefers_ambiguity_over_close_matches():
    case = _hint_case()
    hint = case._tool_error_hint(
        "edit_file",
        {"error": "occurs", "occurrences": 3, "close_matches": [{"line": 5}]},
    )
    assert "3 times" in hint
    assert "replace_all" in hint


def test_error_hint_lists_syntax_lines():
    case = _hint_case()
    hint = case._tool_error_hint("write_file", {"error": "bad", "syntax": [{"line": 7}, {"line": 9}]})
    assert "line 7, 9" in hint


def test_error_hint_falls_back_to_prose_for_plain_messages():
    case = _hint_case()
    assert "list_directory" in case._tool_error_hint("read_file", {"error": "Path does not exist: x"})
    assert case._tool_error_hint("mystery", {"error": "boom"}) == ""


def test_observation_truncation_cuts_on_a_line_boundary():
    case = _hint_case()
    payload = "\n".join(f'  "key_{i}": "{"v" * 60}",' for i in range(400))
    trimmed = case._truncate_observation(payload)
    assert len(trimmed) < len(payload)
    assert "narrower request" in trimmed
    assert trimmed.split("...[truncated")[0].rstrip("\n").endswith(",")


def test_short_observation_is_not_truncated():
    case = _hint_case()
    assert case._truncate_observation("tiny") == "tiny"


# --------------------------------------------------------------------------- #
# Prompt contract
# --------------------------------------------------------------------------- #


def test_react_prompt_teaches_the_tolerant_edit_contract():
    """The tools are only as good as what the prompt tells the model about them."""
    from nexus.application.cortex.react_prompt import REACT_SYSTEM_PROMPT

    assert 'mode="outline"' in REACT_SYSTEM_PROMPT
    assert "tolerates indentation" in REACT_SYSTEM_PROMPT
    assert 'mode="lines"' in REACT_SYSTEM_PROMPT
    assert "close_matches" in REACT_SYSTEM_PROMPT
    assert "occurrences" in REACT_SYSTEM_PROMPT
    assert "dry_run" in REACT_SYSTEM_PROMPT


def test_react_prompt_shows_a_call_example_for_every_file_tool():
    from nexus.application.cortex.react_prompt import REACT_SYSTEM_PROMPT

    for tool_id in ("read_file", "write_file", "edit_file", "batch_edit_files", "write_files"):
        assert f"### {tool_id}" in REACT_SYSTEM_PROMPT, tool_id
        assert f'{{"tool_id": "{tool_id}"' in REACT_SYSTEM_PROMPT, tool_id
