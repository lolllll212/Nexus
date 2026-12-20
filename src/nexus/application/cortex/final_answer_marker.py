"""Recognising and stripping the ReAct loop's ``FINAL ANSWER`` marker.

The prompt tells a model to close its turn with ``FINAL ANSWER: <response>``.
Models write that marker in several shapes, and the difference between them
matters - the marker is protocol, the answer is content:

    FINAL ANSWER: **Rajesh Kumar Singh**     the answer is bold, the marker is not
    **FINAL ANSWER:** Rajesh Kumar Singh     the marker is bold, the answer is not
    **FINAL ANSWER: Rajesh Kumar Singh**     the whole line is bold
    **FINAL ANSWER** Rajesh Kumar Singh      bold, and the colon was dropped

Cutting the text at the colon leaves the marker's own markdown glued to the
answer. Stripping that markdown unconditionally is what this module exists to
stop: in the first shape above the answer loses its opening ``**`` and the
closing one is left orphaned mid-text, so the user receives

    Principal of D.A.V. School:** **Rajesh Kumar Singh

instead of

    **Principal of D.A.V. School:** **Rajesh Kumar Singh

The marker is also a control-flow token, so it must be recognised in the
decorated shapes too: a model that writes ``**FINAL ANSWER**`` instead of
following the prompt exactly has still finished its turn, and the loop has to
end there rather than nudging it forever.
"""

from __future__ import annotations

import re

# The prompt's own convention. The colon is what makes this unambiguous: it
# may appear anywhere in the text, and "the final answer is 4" (no colon) is
# prose, not protocol.
COLON_MARKER = re.compile(r"FINAL\s+ANSWER\s*[:：]", re.IGNORECASE)

# The marker alone on its line, with the markdown decoration the model
# chose and the colon optionally left out.
LINE_MARKER = re.compile(
    r"^[ \t]*(?:[*_#>\-]+[ \t]*)*FINAL\s+ANSWER[ \t]*(?:\*\*|__|\*|_)?[ \t]*$",
    re.IGNORECASE | re.MULTILINE,
)

# The marker at the start of a line, decorated, with the answer following on
# the same line (`**FINAL ANSWER** The principal is ...`). The decoration is
# what makes this unambiguous - a bare `FINAL ANSWER` followed by prose is
# not treated as a marker, because a model may still be reasoning about it.
DECORATED_LINE_MARKER = re.compile(
    r"^[ \t]*(?:[*_#>\-]+[ \t]*)*FINAL\s+ANSWER(?:\*\*|__|\*|_)[ \t]*",
    re.IGNORECASE | re.MULTILINE,
)

# A bare ``ANSWER:`` line is the other convention some models fall back to.
BARE_ANSWER_LINE = re.compile(r"^[ \t]*ANSWER\s*:", re.IGNORECASE | re.MULTILINE)

# Markdown emphasis marks, longest first so that ``**`` is matched before ``*``.
_EMPHASIS_MARKS = ("**", "__", "*", "_")


def has_final_answer_marker(text: str) -> bool:
    """True when ``text`` carries a final-answer marker in any known shape."""
    if COLON_MARKER.search(text):
        return True
    if LINE_MARKER.search(text):
        return True
    if DECORATED_LINE_MARKER.search(text):
        return True
    return bool(BARE_ANSWER_LINE.search(text))


def _marker_emphasis(before: str) -> str | None:
    """The emphasis mark the marker itself opened, if it opened one.

    Only the marker's own line counts: a bold run that ended in an earlier
    paragraph says nothing about the marker. The mark is an *opening* one
    only when it is unbalanced on that line, so ``**FINAL ANSWER:`` opens a
    run while ``I checked **the file** FINAL ANSWER:`` does not.
    """
    line = before.rsplit("\n", 1)[-1].rstrip()
    for mark in _EMPHASIS_MARKS:  # longest first: "**" before "*"
        if line.endswith(mark) and line.count(mark) % 2 == 1:
            return mark
    return None


def _strip_marker_emphasis(before: str, after: str) -> str:
    """Remove the emphasis that belongs to the marker, not to the answer.

    ``before`` is the text in front of the marker word and ``after`` the text
    behind it (the colon already removed).
    """
    body = after.lstrip()

    # Did the marker itself open an emphasis run? (`**FINAL ANSWER:**`)
    # If it did, the mark that closes that run belongs to the marker.
    marker_mark = _marker_emphasis(before)
    if marker_mark is not None:
        if body.startswith(marker_mark):
            return body[len(marker_mark) :].lstrip()
        if body.endswith(marker_mark):
            return body[: -len(marker_mark)].rstrip()
        # The marker closed its own emphasis in the middle of the answer:
        #
        #     **FINAL ANSWER: Arvind Prajapati** is the physics teacher
        #
        # The closing mark belongs to the marker, so it must not be left
        # orphaned in the middle of the sentence. An even number of the mark
        # in the body means the answer's own emphasis is balanced - the
        # answer keeps it.
        if body.count(marker_mark) % 2 == 1:
            first = body.find(marker_mark)
            return (body[:first] + body[first + len(marker_mark) :]).strip()
        return body

    # The marker was plain, so any emphasis now belongs to the answer - unless
    # it is unbalanced on the marker's own line, which is the model leaving a
    # stray close behind (`FINAL ANSWER**`). A balanced pair (`**Rajesh**`)
    # is the answer's own bold and must survive.
    first_line = body.split("\n", 1)[0]
    if first_line.startswith(("**", "__")) and first_line.count("**") % 2 == 1:
        return body[2:].lstrip()
    return body


def strip_final_answer_marker(text: str) -> str:
    """Return ``text`` without its final-answer marker.

    The content is returned untouched - including its own markdown - so that
    only the protocol is removed. Text without a marker comes back unchanged.
    """
    stripped = text.strip()
    if not stripped:
        return stripped

    colon = COLON_MARKER.search(stripped)
    line = LINE_MARKER.search(stripped)
    decorated = DECORATED_LINE_MARKER.search(stripped)
    bare = BARE_ANSWER_LINE.search(stripped)

    # The earliest marker wins; on a tie the strict line form does, because
    # it ends the line with the marker rather than continuing past it.
    candidates = [m for m in (colon, line, decorated) if m is not None]
    if candidates:
        chosen = min(candidates, key=lambda m: (m.start(), 0 if m is line else 1))
        if chosen is colon:
            before = stripped[: colon.start()]
            after = stripped[colon.end() :]
        else:
            before = stripped[: chosen.start()]
            after = stripped[chosen.end() :]
    elif bare:
        # The fallback convention some models use: a bare ``ANSWER:`` line.
        # Only the rest of that line is the answer.
        line_text = stripped[bare.start() :].split("\n", 1)[0]
        colon_at = line_text.index(":")
        return line_text[colon_at + 1 :].strip()
    else:
        return stripped

    return _strip_marker_emphasis(before, after).strip()
