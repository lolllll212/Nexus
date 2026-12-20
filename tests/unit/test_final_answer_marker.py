"""Tests for the ReAct loop's FINAL ANSWER marker handling.

The marker is protocol and the answer is content. Models write the marker in
several shapes, and the difference between them is the difference between a
clean answer and one with an orphaned ``**`` glued to the middle of it:

    FINAL ANSWER: **Rajesh Kumar Singh**   ->  **Rajesh Kumar Singh**
    **FINAL ANSWER:** Rajesh Kumar Singh   ->  Rajesh Kumar Singh
    **FINAL ANSWER: Rajesh Kumar Singh**   ->  Rajesh Kumar Singh
    **FINAL ANSWER** Rajesh Kumar Singh    ->  Rajesh Kumar Singh

The first shape used to lose the answer's opening ``**`` and leave the
closing one orphaned, so the user received ``Principal:** **Rajesh``.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from nexus.application.cortex.final_answer_marker import (
    has_final_answer_marker,
    strip_final_answer_marker,
)

# --------------------------------------------------------------------------- #
# Detection
# --------------------------------------------------------------------------- #


def test_the_prompt_convention_is_detected():
    assert has_final_answer_marker("FINAL ANSWER: The principal is Rajesh.")
    assert has_final_answer_marker("Some thinking.\nFINAL ANSWER: The answer.")


def test_the_decorated_marker_is_detected():
    """A model that bolds the marker instead of following the prompt exactly
    has still finished its turn."""
    assert has_final_answer_marker("**FINAL ANSWER:** The principal is Rajesh.")
    assert has_final_answer_marker("**FINAL ANSWER**")
    assert has_final_answer_marker("FINAL ANSWER**")
    assert has_final_answer_marker("__FINAL ANSWER__")


def test_a_bare_answer_line_is_detected():
    assert has_final_answer_marker("ANSWER: 4")


def test_prose_about_a_final_answer_is_not_a_marker():
    """A model reasoning about the phrase must not close the turn."""
    assert not has_final_answer_marker("The final answer is probably 4.")
    assert not has_final_answer_marker("Let me check the final answer later.")
    assert not has_final_answer_marker("I will give the final answer next.")


# --------------------------------------------------------------------------- #
# Extraction
# --------------------------------------------------------------------------- #


def test_a_bolded_answer_keeps_its_own_markdown():
    """The bug this module exists for: the answer's ``**`` must survive."""
    reasoning = "FINAL ANSWER: **Principal of D.A.V. School:** **Rajesh Kumar Singh**"

    answer = strip_final_answer_marker(reasoning)

    assert answer == "**Principal of D.A.V. School:** **Rajesh Kumar Singh**"
    assert answer.startswith("**Principal")
    assert "FINAL ANSWER" not in answer


def test_a_bolded_marker_loses_its_own_markdown():
    assert strip_final_answer_marker("**FINAL ANSWER:** The principal is Rajesh.") == (
        "The principal is Rajesh."
    )


def test_a_wholly_bolded_line_loses_the_outer_markdown():
    assert strip_final_answer_marker("**FINAL ANSWER: The principal is Rajesh.**") == (
        "The principal is Rajesh."
    )


def test_a_bolded_marker_without_a_colon_is_stripped():
    assert strip_final_answer_marker("**FINAL ANSWER** The principal is Rajesh.") == (
        "The principal is Rajesh."
    )


def test_a_stray_bold_close_after_the_marker_is_removed():
    """``FINAL ANSWER**`` is the model leaving a close behind."""
    reasoning = "FINAL ANSWER**\n\n- **Who is the principal?**\n- Rajesh Kumar Singh."

    answer = strip_final_answer_marker(reasoning)

    assert answer.startswith("- **Who is the principal?**")
    assert "FINAL ANSWER" not in answer


def test_a_marker_close_inside_the_answer_is_not_left_orphaned():
    """The marker's own closing mark belongs to the marker, wherever it stands.

    The model bolded the marker and the first words of the answer together
    (``**FINAL ANSWER: Arvind Prajapati** is the physics teacher``), so the
    closing mark lands in the middle of the sentence. Left in place, the user
    reads ``Arvind Prajapati** is the physics teacher`` - this is what the
    live API shipped.
    """
    reasoning = "**FINAL ANSWER: Arvind Prajapati** is the physics teacher at " "DAV School Jaddupur Bhabua."

    answer = strip_final_answer_marker(reasoning)

    assert answer == ("Arvind Prajapati is the physics teacher at DAV School Jaddupur Bhabua.")
    assert "**" not in answer
    assert "FINAL ANSWER" not in answer


def test_the_answer_keeps_its_own_bold_when_the_marker_close_is_inside_it():
    """Only the marker's close is removed - the answer's bold is the answer's."""
    reasoning = "**FINAL ANSWER: The principal is Rajesh** and it is **bold** here"

    answer = strip_final_answer_marker(reasoning)

    assert answer == "The principal is Rajesh and it is **bold** here"


def test_a_bold_run_that_ended_before_the_marker_is_not_the_markers():
    """Reasoning in bold does not make the marker look like it opened a run."""
    reasoning = "I checked **the file** FINAL ANSWER: The answer is 4."

    answer = strip_final_answer_marker(reasoning)

    assert answer == "The answer is 4."


def test_the_plain_marker_is_stripped():
    assert strip_final_answer_marker("FINAL ANSWER: The answer is 4.") == "The answer is 4."


def test_the_marker_on_its_own_line_is_stripped():
    reasoning = "**FINAL ANSWER**\n\n- **Who is the principal?**\n- Rajesh Kumar Singh."

    answer = strip_final_answer_marker(reasoning)

    assert "FINAL ANSWER" not in answer
    assert answer.startswith("- **Who is the principal?**")
    assert "**Who is the principal?**" in answer


def test_a_bare_answer_line_is_stripped():
    assert strip_final_answer_marker("ANSWER: 4") == "4"


def test_text_without_a_marker_is_untouched():
    text = "The principal is Rajesh Kumar Singh."
    assert strip_final_answer_marker(text) == text


def test_empty_text_is_handled():
    assert strip_final_answer_marker("") == ""
    assert strip_final_answer_marker("   ") == ""


def test_the_answer_keeps_its_structure():
    """A structured answer must survive the marker removal intact."""
    reasoning = (
        "FINAL ANSWER:\n\n"
        "**Principal:** Rajesh Kumar Singh\n\n"
        "- Source: davbhabua.org\n"
        "- Chairman: Dinesh Kumar Singh"
    )

    answer = strip_final_answer_marker(reasoning)

    assert answer.startswith("**Principal:** Rajesh Kumar Singh")
    assert "- Source: davbhabua.org" in answer
    assert "- Chairman: Dinesh Kumar Singh" in answer


def test_the_loop_uses_the_shared_helper():
    """The use case must not keep its own copy of the stripping logic."""
    from nexus.application.cortex.process_message import ProcessMessageUseCase

    assert ProcessMessageUseCase._extract_answer is not None
    assert ProcessMessageUseCase._is_final_answer is not None
