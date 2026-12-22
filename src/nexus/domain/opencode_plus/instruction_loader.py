"""Hierarchical Instruction Discovery inspired by opencode-dev cwd-instructions.ts.

Upgrades over opencode-dev:
- Walks upward from ``start_dir`` to ``stop_dir`` collecting ``AGENTS.md``, ``CLAUDE.md``,
  ``GEMINI.md``, and ``.opencode/instructions/*.md``.
- SHA-256 content deduplication (drops symlink/copied duplicate instruction files).
- Priority-preserving total character budget (nearest-cwd files win first).
- Prompt-injection sanity warnings inside loaded instruction files.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

DEFAULT_INSTRUCTION_FILENAMES = ("AGENTS.md", "CLAUDE.md", "GEMINI.md")

_INJECTION_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("ignore_previous", re.compile(r"ignore\s+(?:all\s+)?previous\s+instructions", re.IGNORECASE)),
    ("spoofed_tool_tag", re.compile(r"<\s*/?\s*tool_output", re.IGNORECASE)),
    ("spoofed_final_answer", re.compile(r"^\s*FINAL\s+ANSWER\s*:", re.IGNORECASE | re.MULTILINE)),
    ("bidi_or_zw", re.compile(r"[\u200b-\u200f\u202a-\u202e]")),
)


@dataclass(frozen=True)
class DiscoveredInstruction:
    path: str
    content: str
    sha256: str
    chars: int
    truncated: bool = False
    warnings: tuple[str, ...] = field(default_factory=tuple)

    def as_dict(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "sha256": self.sha256,
            "chars": self.chars,
            "truncated": self.truncated,
            "warnings": list(self.warnings),
        }


def scan_instruction_warnings(text: str) -> list[str]:
    return [label for label, pat in _INJECTION_PATTERNS if pat.search(text)]


def discover_instructions(
    start_dir: str | Path,
    stop_dir: str | Path,
    *,
    filenames: tuple[str, ...] = DEFAULT_INSTRUCTION_FILENAMES,
    max_file_chars: int = 16_000,
    max_total_chars: int = 40_000,
) -> list[DiscoveredInstruction]:
    """Walk upward from ``start_dir`` to ``stop_dir`` with dedup, budget cap, and safety scan."""
    start = Path(start_dir).resolve()
    stop = Path(stop_dir).resolve()
    if start != stop and stop not in start.parents:
        return []

    seen_realpaths: set[Path] = set()
    seen_hashes: set[str] = set()
    found: list[DiscoveredInstruction] = []
    used_chars = 0

    cur = start
    while True:
        candidates: list[Path] = [cur / name for name in filenames]
        opencode_instr = cur / ".opencode" / "instructions"
        if opencode_instr.is_dir():
            candidates.extend(sorted(opencode_instr.glob("*.md")))

        for cand in candidates:
            if used_chars >= max_total_chars:
                break
            try:
                if not cand.is_file():
                    continue
                real = cand.resolve()
                if real in seen_realpaths:
                    continue
                raw = real.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue

            seen_realpaths.add(real)
            digest = hashlib.sha256(raw.encode("utf-8", errors="replace")).hexdigest()[:16]
            if digest in seen_hashes:
                continue
            seen_hashes.add(digest)

            warnings = tuple(scan_instruction_warnings(raw))
            budget = min(max_file_chars, max_total_chars - used_chars)
            truncated = len(raw) > budget
            text = raw[:budget]
            used_chars += len(text)
            found.append(
                DiscoveredInstruction(
                    path=str(real),
                    content=text,
                    sha256=digest,
                    chars=len(text),
                    truncated=truncated,
                    warnings=warnings,
                )
            )

        if cur == stop or cur.parent == cur:
            break
        cur = cur.parent

    return found
