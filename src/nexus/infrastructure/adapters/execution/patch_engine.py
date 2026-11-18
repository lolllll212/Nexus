"""Snippet location, atomic writing, and syntax validation for file-editing tools.

Large language models rarely reproduce source text byte-for-byte. They drop
trailing whitespace, re-indent a block, normalise CRLF to LF, or copy a snippet
out of a fenced code block without the file's leading indentation. An
exact-match editor turns every one of those near-misses into a wasted turn: the
tool fails, the model re-reads the file, and the same edit is retried.

This module makes the first attempt land. :func:`locate_snippet` walks a cascade
of progressively looser matchers - exact, line-ending normalised, trailing
whitespace, indentation, whitespace collapsed, and finally a difflib window scan
- and reports which strategy fired. When nothing matches it returns the closest
real text so the model can correct in one turn instead of guessing.

The rest of the module exists because a reliable editor needs more than a
matcher: :func:`atomic_write_text` never leaves a half-written file behind,
:func:`read_text_exact` preserves BOM and CRLF instead of silently rewriting the
file's line endings, and :func:`validate_syntax` refuses to commit a Python or
JSON edit that would have produced an unparseable file.

Everything here is pure and synchronous, so it can be unit-tested without a
workspace, a sandbox, or an event loop.
"""

from __future__ import annotations

import ast
import codecs
import json
import os
import re
import tempfile
from collections import Counter
from dataclasses import dataclass
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any, Callable, Sequence

__all__ = [
    "EditMatch",
    "SyntaxIssue",
    "STRATEGY_EXACT",
    "STRATEGY_FUZZY",
    "STRATEGY_INDENTATION",
    "STRATEGY_LINE_ENDINGS",
    "STRATEGY_NONE",
    "STRATEGY_TRAILING_WHITESPACE",
    "STRATEGY_WHITESPACE_COLLAPSED",
    "apply_text_edit",
    "atomic_write_text",
    "closest_regions",
    "detect_newline",
    "locate_snippet",
    "prepare_replacement",
    "read_text_exact",
    "reindent_replacement",
    "validate_syntax",
]

# Strategy identifiers are plain strings because they travel back to the model
# inside a JSON tool result.
STRATEGY_EXACT = "exact"
STRATEGY_LINE_ENDINGS = "line_endings"
STRATEGY_TRAILING_WHITESPACE = "trailing_whitespace"
STRATEGY_INDENTATION = "indentation"
STRATEGY_WHITESPACE_COLLAPSED = "whitespace_collapsed"
STRATEGY_FUZZY = "fuzzy"
STRATEGY_NONE = "none"

#: Strategies that matched on normalised text rather than the raw bytes. Their
#: replacement needs the file's indentation re-applied.
_FUZZY_STRATEGIES = frozenset(
    {
        STRATEGY_TRAILING_WHITESPACE,
        STRATEGY_INDENTATION,
        STRATEGY_WHITESPACE_COLLAPSED,
        STRATEGY_FUZZY,
    }
)

#: Markers a model leaves behind when it elides the middle of a snippet. An
#: edit carrying one of these can never match and should say so explicitly.
_ELISION_MARKERS = ("\n...\n", "\n…\n", "\n// ...", "\n# ...", "\n/* ...")

#: A whole line that is nothing but an ellipsis - as code (`...`), a line
#: comment, or a block comment.
_ELISION_LINE = re.compile(r"^(?:\.{2,}|…|#\s*\.{2,}|//\s*\.{2,}|/\*\s*\.{2,}\s*\*/|<!--\s*\.{2,}\s*-->)$")

_DEFAULT_THRESHOLD = 0.80
_MAX_DIFFLIB_WINDOWS = 24


@dataclass(slots=True)
class EditMatch:
    """Result of trying to locate a snippet inside a file."""

    found: bool
    strategy: str
    start: int = -1
    end: int = -1
    text: str = ""
    start_line: int = 0
    end_line: int = 0
    similarity: float = 0.0
    candidates: int = 0
    reason: str = ""

    @property
    def indentation_repaired(self) -> bool:
        return self.strategy in _FUZZY_STRATEGIES

    def to_dict(self) -> dict[str, Any]:
        return {
            "found": self.found,
            "strategy": self.strategy,
            "start_line": self.start_line,
            "end_line": self.end_line,
            "similarity": round(self.similarity, 4),
            "candidates": self.candidates,
            "reason": self.reason,
        }


@dataclass(slots=True)
class SyntaxIssue:
    """One parse error found in the text an edit is about to commit."""

    line: int
    column: int
    message: str
    kind: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "line": self.line,
            "column": self.column,
            "message": self.message,
            "kind": self.kind,
        }


# --------------------------------------------------------------------------- #
# Text helpers
# --------------------------------------------------------------------------- #


def detect_newline(text: str) -> str:
    """Return the dominant line ending in ``text`` (``"\\r\\n"`` or ``"\\n"``)."""
    if not text:
        return "\n"
    crlf = text.count("\r\n")
    bare_lf = text.count("\n") - crlf
    return "\r\n" if crlf > bare_lf else "\n"


def _leading_ws(line: str) -> str:
    return line[: len(line) - len(line.lstrip())]


def _collapse_ws(line: str) -> str:
    return " ".join(line.split())


def _line_bounds(text: str) -> list[tuple[int, int]]:
    """Character span of every line, keeping line endings in the span."""
    bounds: list[tuple[int, int]] = []
    pos = 0
    for line in text.splitlines(keepends=True):
        bounds.append((pos, pos + len(line)))
        pos += len(line)
    if not bounds:
        bounds.append((0, 0))
    return bounds


def _line_of(text: str, offset: int) -> int:
    """1-based line number containing ``offset``."""
    if offset <= 0:
        return 1
    return text.count("\n", 0, min(offset, len(text))) + 1


def _normalize_newlines(text: str) -> tuple[str, list[int]]:
    """Collapse CRLF/CR to LF, returning the text plus an offset map.

    ``offsets[i]`` is the index in ``text`` of normalized character ``i``, and
    ``offsets[len(normalized)]`` is ``len(text)`` - enough to map a match in the
    normalised haystack back onto the original bytes.
    """
    out: list[str] = []
    offsets: list[int] = []
    index = 0
    length = len(text)
    while index < length:
        char = text[index]
        if char == "\r":
            offsets.append(index)
            out.append("\n")
            if index + 1 < length and text[index + 1] == "\n":
                index += 2
            else:
                index += 1
        else:
            offsets.append(index)
            out.append(char)
            index += 1
    offsets.append(length)
    return "".join(out), offsets


def _bigrams(text: str) -> frozenset[str]:
    return frozenset(text[index : index + 2] for index in range(len(text) - 1))


def _rank_lines(
    hay_lines: Sequence[str],
    probe: str,
    *,
    prefilter: int = 400,
) -> list[tuple[float, int]]:
    """Rank hay lines by similarity to ``probe``, best first.

    ``SequenceMatcher`` costs tens of microseconds per call, so running it over
    every line of a large file takes hundreds of milliseconds. A bigram Jaccard
    prefilter is two orders of magnitude cheaper and keeps only plausible
    candidates for the real comparison.
    """
    if not probe.strip() or not hay_lines:
        return []
    probe_grams = _bigrams(probe)
    if not probe_grams:
        return []
    probe_len = len(probe)

    pool: list[tuple[float, float, int]] = []
    for index, line in enumerate(hay_lines):
        if not line.strip():
            continue
        line_len = len(line)
        length_ratio = min(line_len, probe_len) / max(line_len, probe_len)
        if length_ratio < 0.45:
            continue
        grams = _bigrams(line)
        if not grams:
            continue
        overlap = len(grams & probe_grams) / len(grams | probe_grams)
        if overlap < 0.25:
            continue
        pool.append((overlap, length_ratio, index))
    pool.sort(key=lambda item: (-item[0], -item[1], item[2]))

    ranked = [
        (SequenceMatcher(None, hay_lines[index], probe).ratio(), index) for _, _, index in pool[:prefilter]
    ]
    ranked.sort(key=lambda item: (-item[0], item[1]))
    return ranked


def _probe_candidates(
    hay_lines: Sequence[str],
    needle_lines: Sequence[str],
    *,
    limit: int = _MAX_DIFFLIB_WINDOWS,
) -> list[tuple[int, int]]:
    """Pick the hay lines most likely to anchor the snippet.

    Returns ``(hay_index, needle_index)`` pairs for the bounded window
    comparison that follows.
    """
    if not hay_lines or not needle_lines:
        return []
    probe_index = max(range(len(needle_lines)), key=lambda index: len(needle_lines[index]))
    ranked = _rank_lines(hay_lines, needle_lines[probe_index])
    return [(index, probe_index) for ratio, index in ranked if ratio >= 0.5][:limit]


def _cheap_windows(
    hay_lines: Sequence[str],
    needle_lines: Sequence[str],
    normalise: Callable[[str], str],
) -> list[tuple[float, int]]:
    """Fraction of lines equal after ``normalise`` - no difflib, so it is cheap.

    Scoring every window is ``O(lines x width)``, which costs most of a second
    on a large file. Instead the rarest needle line anchors the search via
    ``list.index`` (C speed) and only windows where it lines up are scored. An
    empty anchor set means no line of the snippet exists in the file, so the
    caller can move on to the next strategy instead of grinding.
    """
    width = len(needle_lines)
    total_windows = len(hay_lines) - width + 1
    if width == 0 or total_windows <= 0:
        return []

    hay_norm = [normalise(line) for line in hay_lines]
    needle_norm = [normalise(line) for line in needle_lines]

    counts = Counter(hay_norm)
    anchor = min(
        range(width),
        key=lambda index: (counts.get(needle_norm[index], 0), -len(needle_norm[index])),
    )
    target = needle_norm[anchor]
    starts: list[int] = []
    position = 0
    while True:
        try:
            position = hay_norm.index(target, position)
        except ValueError:
            break
        start = position - anchor
        if 0 <= start < total_windows:
            starts.append(start)
        position += 1
    if not starts:
        return []

    scored: list[tuple[float, int]] = []
    for start in starts:
        matched = 0
        for offset in range(width):
            if hay_norm[start + offset] == needle_norm[offset]:
                matched += 1
        scored.append((matched / width, start))
    scored.sort(key=lambda item: (-item[0], item[1]))
    return scored


def _match_from_window(
    content: str,
    bounds: Sequence[tuple[int, int]],
    start_index: int,
    width: int,
    strategy: str,
    similarity: float,
    candidates: int,
) -> EditMatch:
    start = bounds[start_index][0]
    end = bounds[min(start_index + width - 1, len(bounds) - 1)][1]
    return EditMatch(
        found=True,
        strategy=strategy,
        start=start,
        end=end,
        text=content[start:end],
        start_line=start_index + 1,
        end_line=start_index + width,
        similarity=similarity,
        candidates=candidates,
    )


def _common_indent(lines: Sequence[str]) -> str:
    """Longest whitespace prefix shared by every non-blank line."""
    indents = [_leading_ws(line) for line in lines if line.strip()]
    if not indents:
        return ""
    prefix = indents[0]
    for indent in indents[1:]:
        while prefix and not indent.startswith(prefix):
            prefix = prefix[:-1]
        if not prefix:
            break
    return prefix


def reindent_replacement(matched: str, replacement: str) -> tuple[str, int]:
    """Re-apply the file's indentation to a replacement written at another base.

    A model that copies a snippet out of a fenced code block usually drops the
    leading indentation. Matching tolerantly and then writing the dedented text
    back would break every block it touched, so the file's own structure is
    restored instead of the model's flattened whitespace.

    Two rules, in order:

    * **Same line count** - align each replacement line to the indentation of
      the line it replaces. This keeps nested blocks nested.
    * **Different line count** - strip the replacement's common indent and
      re-apply the matched region's leading indent, preserving the relative
      depth the model intended.

    Returns ``(replacement, lines_adjusted)``.
    """
    if not matched or not replacement:
        return replacement, 0
    matched_lines = matched.splitlines(keepends=True)
    repl_lines = replacement.splitlines(keepends=True)
    if not matched_lines or not repl_lines:
        return replacement, 0

    if len(matched_lines) == len(repl_lines):
        file_base = _leading_ws(matched_lines[0])
        repl_base = _leading_ws(repl_lines[0])
        # Only repair the fenced-block direction: the snippet lost indentation.
        # A replacement that is deliberately deeper is left alone.
        if len(repl_base) >= len(file_base):
            return replacement, 0
        aligned: list[str] = []
        adjusted = 0
        for file_line, repl_line in zip(matched_lines, repl_lines):
            if not repl_line.strip():
                aligned.append(repl_line)
                continue
            file_indent = _leading_ws(file_line)
            body = repl_line[len(_leading_ws(repl_line)) :]
            aligned.append(file_indent + body)
            if file_indent != _leading_ws(repl_line):
                adjusted += 1
        return "".join(aligned), adjusted

    file_base = _leading_ws(matched_lines[0])
    repl_base = _common_indent(repl_lines)
    if file_base == repl_base:
        return replacement, 0
    rebased: list[str] = []
    adjusted = 0
    for line in repl_lines:
        if not line.strip():
            rebased.append(line)
            continue
        body = line[len(repl_base) :] if repl_base and line.startswith(repl_base) else line
        rebased.append(file_base + body)
        adjusted += 1
    return "".join(rebased), adjusted


# --------------------------------------------------------------------------- #
# Locating a snippet
# --------------------------------------------------------------------------- #


def _has_elision(needle: str) -> bool:
    """Detect a snippet the model shortened instead of quoting.

    A lone ``...`` as the *final* statement is legitimate code (a Python stub
    body) or a legitimate placeholder, so only an ellipsis line followed by
    more content counts as elision.
    """
    lines = needle.splitlines()
    non_blank = [index for index, line in enumerate(lines) if line.strip()]
    if not non_blank:
        return False
    last_content = non_blank[-1]
    for index in non_blank:
        if index == last_content:
            continue
        if _ELISION_LINE.match(lines[index].strip()):
            return True
    stripped = needle.strip()
    return stripped in {"...", "…"} or any(marker in needle for marker in _ELISION_MARKERS)


def locate_snippet(
    content: str,
    needle: str,
    *,
    threshold: float = _DEFAULT_THRESHOLD,
) -> EditMatch:
    """Find ``needle`` in ``content``, tolerating the mistakes models make.

    Strategies are tried strictest-first and the first acceptable hit wins, so
    an exact match is never silently replaced by a fuzzy one. A match reports
    ``strategy`` so callers can tell the model what was repaired.
    """
    if not needle:
        return EditMatch(found=False, strategy=STRATEGY_NONE, reason="old_text is empty")
    if not content:
        return EditMatch(found=False, strategy=STRATEGY_NONE, reason="file is empty")
    if _has_elision(needle):
        return EditMatch(
            found=False,
            strategy=STRATEGY_NONE,
            reason=(
                "old_text contains an elision marker (...) so it cannot match real file text; "
                "supply the complete snippet without ellipses"
            ),
        )

    # 1. Byte-exact.
    index = content.find(needle)
    if index >= 0:
        return EditMatch(
            found=True,
            strategy=STRATEGY_EXACT,
            start=index,
            end=index + len(needle),
            text=content[index : index + len(needle)],
            start_line=_line_of(content, index),
            end_line=_line_of(content, index + max(len(needle) - 1, 0)),
            similarity=1.0,
            candidates=content.count(needle),
        )

    # 2. Line endings only: the snippet was written on the other platform.
    if "\r" in content or "\r" in needle:
        normalized_content, offsets = _normalize_newlines(content)
        normalized_needle = needle.replace("\r\n", "\n").replace("\r", "\n")
        index = normalized_content.find(normalized_needle)
        if index >= 0:
            start = offsets[index]
            end = offsets[min(index + len(normalized_needle), len(offsets) - 1)]
            return EditMatch(
                found=True,
                strategy=STRATEGY_LINE_ENDINGS,
                start=start,
                end=end,
                text=content[start:end],
                start_line=_line_of(content, start),
                end_line=_line_of(content, end),
                similarity=1.0,
                candidates=normalized_content.count(normalized_needle),
            )

    # 3+ Line-window strategies. Each compares whole lines, so the replacement
    # always lands on exact original offsets.
    hay_lines = content.splitlines()
    needle_lines = needle.splitlines()
    if not needle_lines or len(needle_lines) > len(hay_lines):
        return EditMatch(
            found=False,
            strategy=STRATEGY_NONE,
            reason=(f"old_text has {len(needle_lines)} line(s) but the file only has {len(hay_lines)}"),
        )
    bounds = _line_bounds(content)
    width = len(needle_lines)

    line_strategies: list[tuple[str, Callable[[str], str]]] = [
        (STRATEGY_TRAILING_WHITESPACE, str.rstrip),
        (STRATEGY_INDENTATION, str.strip),
        (STRATEGY_WHITESPACE_COLLAPSED, _collapse_ws),
    ]
    for strategy, normalise in line_strategies:
        cheap = _cheap_windows(hay_lines, needle_lines, normalise)
        if not cheap:
            continue
        score, start_index = cheap[0]
        if score < threshold:
            continue
        runners_up = sum(1 for value, _ in cheap if value >= score - 1e-9)
        return _match_from_window(content, bounds, start_index, width, strategy, score, runners_up)

    # 4. Last resort: difflib similarity over the windows most likely to hold
    # the snippet. A single C-speed pass ranks candidates, so the expensive
    # window comparison runs a bounded number of times even on a huge file.
    best: tuple[float, int] | None = None
    best_candidates = 0
    for hay_index, probe_index in _probe_candidates(hay_lines, needle_lines):
        start_index = hay_index - probe_index
        if start_index < 0 or start_index + width > len(hay_lines):
            continue
        window = hay_lines[start_index : start_index + width]
        ratio = SequenceMatcher(None, window, needle_lines).ratio()
        if best is None or ratio > best[0]:
            best = (ratio, start_index)
            best_candidates = 1
        elif abs(ratio - best[0]) < 1e-9:
            best_candidates += 1
    if best is not None and best[0] >= threshold:
        return _match_from_window(
            content,
            bounds,
            best[1],
            width,
            STRATEGY_FUZZY,
            best[0],
            max(best_candidates, 1),
        )

    closest = best[0] if best is not None else 0.0
    return EditMatch(
        found=False,
        strategy=STRATEGY_NONE,
        similarity=closest,
        reason=(
            "old_text was not found; the closest region is only "
            f"{closest:.0%} similar (threshold {threshold:.0%}). Re-read the file and copy the "
            "exact text, including indentation and surrounding lines."
        ),
    )


def closest_regions(
    content: str,
    needle: str,
    *,
    limit: int = 3,
    context: int = 2,
    max_chars: int = 900,
) -> list[dict[str, Any]]:
    """Return the best-guess regions of ``content`` for a failed match.

    This is the corrective payload: the model sees the real text with line
    numbers, so it can rewrite the snippet without another full file read.
    """
    needle_lines = [line for line in needle.splitlines() if line.strip()]
    hay_lines = content.splitlines()
    if not needle_lines or not hay_lines:
        return []

    probe = max(needle_lines, key=len)
    ranked = _rank_lines(hay_lines, probe)
    if not ranked:
        # Nothing cleared the prefilter; fall back to a full comparison so a
        # failed edit always gets *some* context back.
        ranked = [(SequenceMatcher(None, line, probe).ratio(), index) for index, line in enumerate(hay_lines)]
        ranked.sort(key=lambda item: (-item[0], item[1]))

    regions: list[dict[str, Any]] = []
    used: list[int] = []
    for ratio, index in ranked:
        if len(regions) >= limit:
            break
        if any(abs(index - taken) <= context for taken in used):
            continue
        # Below this the line is not a plausible anchor, but the first region is
        # always returned so a failed edit is never a dead end.
        if ratio < 0.35 and regions:
            continue
        used.append(index)
        low = max(0, index - context)
        high = min(len(hay_lines), index + context + 1)
        snippet = "\n".join(f"{line_no:>5}: {hay_lines[line_no - 1]}" for line_no in range(low + 1, high + 1))
        regions.append(
            {
                "line": index + 1,
                "similarity": round(ratio, 4),
                "text": snippet[:max_chars],
            }
        )
    return regions


def prepare_replacement(content: str, match: EditMatch, new_text: str) -> str:
    """Turn the model's ``new_text`` into text that is safe to splice in.

    Two corruptions happen if this is skipped, and both are silent:

    * **Glued lines.** The matched region carries its trailing newline (it is
      line-aligned), but a model almost never ends ``new_text`` with one. A raw
      ``content[:start] + new_text + content[end:]`` therefore welds the line
      after the region onto the last new line. The matched newline is restored
      instead.
    * **Mixed line endings.** A CRLF file edited with an LF snippet gains bare
      LF lines, so every later diff shows the whole region as changed. For any
      tolerant strategy the replacement is rebased onto the file's own newline.
      ``exact`` is exempt: a byte-identical match means the snippet already
      agreed with the file, so its bytes are left untouched.
    """
    replacement = new_text
    if match.indentation_repaired:
        replacement, _ = reindent_replacement(match.text, new_text)

    matched_newline = ""
    for candidate in ("\r\n", "\n"):
        if match.text.endswith(candidate):
            matched_newline = candidate
            break

    if match.strategy != STRATEGY_EXACT:
        newline = matched_newline or detect_newline(content)
        if newline == "\r\n":
            replacement = replacement.replace("\r\n", "\n").replace("\n", "\r\n")
        elif "\r" in replacement:
            replacement = replacement.replace("\r\n", "\n").replace("\r", "\n")

    if matched_newline and not replacement.endswith(("\n", "\r")):
        replacement += matched_newline
    return replacement


def apply_text_edit(
    content: str,
    old_text: str,
    new_text: str,
    *,
    replace_all: bool = False,
    threshold: float = _DEFAULT_THRESHOLD,
    match: EditMatch | None = None,
) -> tuple[str, EditMatch, int]:
    """Apply one snippet edit, returning ``(updated_content, match, replacements)``.

    ``match.found`` is false when nothing could be located; the caller decides
    whether that is an error. Indentation is repaired only for tolerant
    strategies, so an exact edit is byte-preserving. Pass ``match`` to reuse a
    result the caller already inspected (for ambiguity checks) and skip a
    second scan.
    """
    if match is None:
        match = locate_snippet(content, old_text, threshold=threshold)
    if not match.found:
        return content, match, 0

    replacement = prepare_replacement(content, match, new_text)

    if not replace_all or match.candidates <= 1:
        updated = content[: match.start] + replacement + content[match.end :]
        return updated, match, 1

    occurrences = content.count(match.text) if match.text else 0
    if match.strategy == STRATEGY_EXACT and occurrences > 1:
        return content.replace(match.text, replacement), match, occurrences
    updated = content[: match.start] + replacement + content[match.end :]
    return updated, match, 1


# --------------------------------------------------------------------------- #
# Reading and writing without corrupting the file
# --------------------------------------------------------------------------- #


def read_text_exact(
    path: Path,
    *,
    encoding: str = "utf-8",
    max_bytes: int = 8_000_000,
) -> tuple[str, bool]:
    """Read ``path`` byte-for-byte, returning ``(text, had_bom)``.

    Unlike ``Path.read_text`` this does not translate line endings, so a CRLF
    file stays CRLF and editing one line does not rewrite the whole file.
    """
    raw = path.read_bytes()
    if len(raw) > max_bytes:
        raise ValueError(f"file is {len(raw)} bytes, above the {max_bytes} byte edit limit")
    had_bom = raw.startswith(codecs.BOM_UTF8)
    if had_bom:
        raw = raw[len(codecs.BOM_UTF8) :]
    return raw.decode(encoding), had_bom


def atomic_write_text(
    path: Path,
    text: str,
    *,
    encoding: str = "utf-8",
    had_bom: bool = False,
) -> int:
    """Write ``text`` to ``path`` atomically, preserving an existing UTF-8 BOM.

    A crash or a full disk mid-write leaves the original file untouched instead
    of a truncated one. Returns the number of bytes written.
    """
    data = text.encode(encoding)
    if had_bom and not data.startswith(codecs.BOM_UTF8):
        data = codecs.BOM_UTF8 + data
    path.parent.mkdir(parents=True, exist_ok=True)

    handle_fd: int | None = None
    temp_path: str | None = None
    try:
        handle_fd, temp_path = tempfile.mkstemp(prefix=".nexus-edit-", suffix=".tmp", dir=str(path.parent))
        with os.fdopen(handle_fd, "wb") as handle:
            handle_fd = None
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_path, path)
        temp_path = None
    finally:
        if handle_fd is not None:
            try:
                os.close(handle_fd)
            except OSError:
                pass
        if temp_path is not None:
            try:
                os.unlink(temp_path)
            except OSError:
                pass
    return len(data)


# --------------------------------------------------------------------------- #
# Syntax validation
# --------------------------------------------------------------------------- #

_PYTHON_SUFFIXES = frozenset({".py", ".pyi", ".pyw"})
_JSON_SUFFIXES = frozenset({".json"})
_TOML_SUFFIXES = frozenset({".toml"})


def validate_syntax(path: Path | str, text: str) -> list[SyntaxIssue]:
    """Parse ``text`` as the language implied by ``path``'s suffix.

    Only languages with a reliable stdlib parser are checked. JavaScript, CSS
    and friends return an empty list rather than pretending to validate.
    """
    suffix = Path(path).suffix.lower()
    if suffix in _PYTHON_SUFFIXES:
        try:
            ast.parse(text)
        except SyntaxError as exc:
            return [
                SyntaxIssue(
                    line=int(exc.lineno or 0),
                    column=int(exc.offset or 0),
                    message=str(exc.msg or "invalid syntax"),
                    kind="python",
                )
            ]
        return []
    if suffix in _JSON_SUFFIXES:
        try:
            json.loads(text)
        except json.JSONDecodeError as exc:
            return [
                SyntaxIssue(
                    line=int(exc.lineno or 0),
                    column=int(exc.colno or 0),
                    message=str(exc.msg or "invalid JSON"),
                    kind="json",
                )
            ]
        return []
    if suffix in _TOML_SUFFIXES:
        try:
            import tomllib
        except ImportError:  # pragma: no cover - py311 always has tomllib
            return []
        try:
            tomllib.loads(text)
        except Exception as exc:  # tomllib.TOMLDecodeError subclasses ValueError
            return [
                SyntaxIssue(
                    line=0,
                    column=0,
                    message=str(exc) or "invalid TOML",
                    kind="toml",
                )
            ]
        return []
    return []
