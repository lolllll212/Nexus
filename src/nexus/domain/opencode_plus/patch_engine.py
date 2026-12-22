"""Unified Diff & Patch Risk Engine inspired by opencode-dev vcs/patch.ts.

Upgrades over opencode-dev:
- Zero-dependency ``difflib`` unified diff generator from ``(before, after, path)``.
- Per-file risk flags (sensitive paths, CI workflows, Dockerfiles, mass deletions).
- Quoted-path unescaping and safe truncation handling mirroring ``vcs/patch.ts``.
"""

from __future__ import annotations

import difflib
import re
from dataclasses import dataclass, field
from typing import Any

# Stay well below 2^30 to avoid Windows C `long` overflow in git diff context doubling.
PATCH_CONTEXT_LINES = 1_000_000
_SENSITIVE_FILE_TOKENS = (".env", "secrets/", "id_rsa", ".pem", ".key", "dockerfile", ".github/workflows/")
_DIFF_SPLIT_RE = re.compile(r"(?:^|\n)diff --git ")


def count_patch(patch_text: str) -> dict[str, int]:
    """Count additions and deletions ignoring ``+++``/``---`` headers."""
    additions = 0
    deletions = 0
    for line in patch_text.splitlines():
        if line.startswith("+") and not line.startswith("+++"):
            additions += 1
        elif line.startswith("-") and not line.startswith("---"):
            deletions += 1
    return {"additions": additions, "deletions": deletions}


def _unescape_quoted_path(token: str) -> str:
    if not (token.startswith('"') and token.endswith('"')):
        return token
    body = token[1:-1]
    out: list[str] = []
    idx = 0
    while idx < len(body):
        ch = body[idx]
        if ch != "\\":
            out.append(ch)
            idx += 1
            continue
        idx += 1
        if idx >= len(body):
            break
        nxt = body[idx]
        out.append({"t": "\t", "n": "\n", "r": "\r", '"': '"', "\\": "\\"}.get(nxt, nxt))
        idx += 1
    return "".join(out)


def _clean_diff_path(raw: str | None) -> str | None:
    if not raw or raw.strip() == "/dev/null":
        return None
    token = raw.split("\t", 1)[0].strip()
    token = _unescape_quoted_path(token)
    if token.startswith(("a/", "b/")):
        return token[2:]
    return token


def _file_from_chunk(chunk: str) -> str | None:
    m_plus = re.search(r"^\+\+\+ (.+)$", chunk, re.MULTILINE)
    m_minus = re.search(r"^--- (.+)$", chunk, re.MULTILINE)
    found = _clean_diff_path(m_plus.group(1) if m_plus else None) or _clean_diff_path(
        m_minus.group(1) if m_minus else None
    )
    if found:
        return found
    m_hdr = re.search(r"^diff --git (.+)$", chunk, re.MULTILINE)
    if m_hdr:
        header = m_hdr.group(1)
        sep = header.rfind(" b/")
        if sep != -1:
            return _clean_diff_path(header[sep + 1 :])
    return None


def split_git_patch(patch_text: str, *, truncated: bool = False) -> list[str]:
    """Split git-style unified diff output into per-file chunks."""
    starts = [
        m.start() + (1 if m.group(0).startswith("\n") else 0) for m in _DIFF_SPLIT_RE.finditer(patch_text)
    ]
    if not starts:
        return [patch_text] if patch_text.strip() else []
    chunks = [
        patch_text[start : starts[idx + 1] if idx + 1 < len(starts) else len(patch_text)]
        for idx, start in enumerate(starts)
    ]
    if truncated and len(chunks) > 1:
        return chunks[:-1]
    return chunks


def generate_unified_diff(file_path: str, before: str, after: str, *, context: int = 3) -> str:
    ctx = max(0, min(int(context), PATCH_CONTEXT_LINES))
    lines = difflib.unified_diff(
        before.splitlines(keepends=True),
        after.splitlines(keepends=True),
        fromfile=f"a/{file_path}",
        tofile=f"b/{file_path}",
        n=ctx,
    )
    return "".join(lines)


@dataclass(frozen=True)
class PatchAnalysis:
    file_count: int
    total_additions: int
    total_deletions: int
    files: tuple[dict[str, Any], ...]
    risk_warnings: tuple[str, ...] = field(default_factory=tuple)

    def as_dict(self) -> dict[str, Any]:
        return {
            "file_count": self.file_count,
            "total_additions": self.total_additions,
            "total_deletions": self.total_deletions,
            "files": list(self.files),
            "risk_warnings": list(self.risk_warnings),
        }


def analyze_patch(patch_text: str, *, truncated: bool = False) -> PatchAnalysis:
    chunks = split_git_patch(patch_text, truncated=truncated)
    files: list[dict[str, Any]] = []
    warnings: list[str] = []
    total_add = 0
    total_del = 0

    for idx, chunk in enumerate(chunks):
        fname = _file_from_chunk(chunk) or f"unknown_{idx}"
        counts = count_patch(chunk)
        total_add += counts["additions"]
        total_del += counts["deletions"]
        low = fname.lower()
        file_flags: list[str] = []
        if any(tok in low for tok in _SENSITIVE_FILE_TOKENS):
            file_flags.append("sensitive_path")
            warnings.append(f"Touches sensitive file: {fname}")
        if "GIT binary patch" in chunk or "Binary files " in chunk:
            file_flags.append("binary_change")
            warnings.append(f"Contains binary diff: {fname}")
        if counts["deletions"] > 200:
            file_flags.append("mass_deletion")
            warnings.append(f"Large deletion ({counts['deletions']} lines) in {fname}")
        files.append(
            {
                "file": fname,
                "additions": counts["additions"],
                "deletions": counts["deletions"],
                "flags": file_flags,
            }
        )

    return PatchAnalysis(
        file_count=len(files),
        total_additions=total_add,
        total_deletions=total_del,
        files=tuple(files),
        risk_warnings=tuple(warnings),
    )
