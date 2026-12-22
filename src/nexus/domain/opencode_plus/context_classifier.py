"""Context Usage Classifier & Compaction Planner inspired by opencode-dev.

Upgrades over opencode-dev `session/context-usage-classify.ts`:
- Differential chars/token ratios (4.0 prose, 3.5 code/schemas/tool I/O).
- Exact bucket breakdown + urgency tier (ok / watch / compact_now / critical).
- Ranked eviction/paging candidates pointing to the biggest reclaimable tool outputs.
- Hardware/tier forecast (Tier 1 local edge vs Tier 2 cloud fast vs Tier 3 long-context).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

BucketId = Literal[
    "system",
    "agents_local",
    "agents_global",
    "skills",
    "mcp",
    "files",
    "shell",
    "codemode",
    "agents",
    "notices",
    "user",
    "assistant",
    "thinking",
]

Urgency = Literal["ok", "watch", "compact_now", "critical"]

_FILE_TOOLS = frozenset(
    {"read_file", "edit_file", "write_file", "glob", "grep", "directory_tree", "find_files"}
)
_SHELL_TOOLS = frozenset({"run_command", "bash", "shell", "exec_cmd", "terminal"})
_DENSE_BUCKETS = frozenset({"files", "shell", "codemode", "mcp"})


def estimate_tokens(chars: int, *, chars_per_token: float = 4.0) -> int:
    if chars <= 0:
        return 0
    return max(1, round(chars / max(1.0, chars_per_token)))


def classify_message_bucket(
    role: str, content: str, *, tool_name: str | None = None, source: str = ""
) -> BucketId:
    low_src = source.lower()
    if low_src in {"core/codemode", "core/codemode-agents"}:
        return "codemode"
    if low_src in {"core/mcp-guidance"} or low_src.startswith("mcp"):
        return "mcp"
    if low_src in {"core/skill-guidance"} or low_src.startswith("skill"):
        return "skills"
    if low_src in {"core/instructions", "core/cwd-instructions"}:
        return "agents_local"
    if low_src == "global_instructions":
        return "agents_global"

    if tool_name:
        t = tool_name.lower()
        if t in _FILE_TOOLS:
            return "files"
        if t in _SHELL_TOOLS:
            return "shell"
        if t in {"skill"}:
            return "skills"
        if t in {"subagent", "task", "swarm"}:
            return "agents"
        return "codemode"

    r = role.lower()
    if r == "system":
        return "system"
    if r in {"thought", "thinking", "reasoning"}:
        return "thinking"
    if r == "user":
        return "user"
    if r in {"assistant", "nexus"}:
        return "assistant"
    if r in {"tool", "observation"}:
        return "codemode"
    return "notices"


@dataclass(frozen=True)
class ContextUsageReport:
    context_window: int
    total_tokens: int
    free_tokens: int
    utilization_pct: float
    urgency: Urgency
    recommended_tier: str
    buckets: dict[str, int]
    eviction_candidates: tuple[dict[str, Any], ...]

    def as_dict(self) -> dict[str, Any]:
        return {
            "context_window": self.context_window,
            "total_tokens": self.total_tokens,
            "free_tokens": self.free_tokens,
            "utilization_pct": round(self.utilization_pct, 2),
            "urgency": self.urgency,
            "recommended_tier": self.recommended_tier,
            "buckets": dict(self.buckets),
            "eviction_candidates": list(self.eviction_candidates),
        }


def analyze_context_usage(
    messages: list[dict[str, Any]],
    *,
    context_window: int = 131_072,
    system_prompt: str = "",
) -> ContextUsageReport:
    win = max(1024, int(context_window))
    buckets: dict[str, int] = {}
    candidates: list[dict[str, Any]] = []

    if system_prompt:
        buckets["system"] = estimate_tokens(len(system_prompt), chars_per_token=4.0)

    for idx, msg in enumerate(messages):
        role = str(msg.get("role") or "user")
        content = str(msg.get("content") or "")
        tool_name = str(msg.get("tool_name") or msg.get("name") or "") or None
        source = str(msg.get("source") or "")
        bucket = classify_message_bucket(role, content, tool_name=tool_name, source=source)
        cpt = 3.5 if bucket in _DENSE_BUCKETS else 4.0
        toks = estimate_tokens(len(content), chars_per_token=cpt)
        buckets[bucket] = buckets.get(bucket, 0) + toks
        if bucket in {"files", "shell", "codemode", "thinking"} and toks >= 250:
            preview = " ".join(content.split())[:80]
            candidates.append(
                {
                    "index": idx,
                    "bucket": bucket,
                    "tool_name": tool_name or role,
                    "estimated_tokens": toks,
                    "action": "page_to_arena" if bucket != "thinking" else "collapse_thought",
                    "preview": preview,
                }
            )

    total = sum(buckets.values())
    free = max(0, win - total)
    pct = min(100.0, (total / win) * 100.0)
    if pct >= 88.0:
        urgency: Urgency = "critical"
    elif pct >= 70.0:
        urgency = "compact_now"
    elif pct >= 50.0:
        urgency = "watch"
    else:
        urgency = "ok"

    if total <= 4096:
        rec_tier = "tier_1_local_edge"
    elif total <= 32_000:
        rec_tier = "tier_2_cloud_fast"
    else:
        rec_tier = "tier_3_frontier_long_ctx"

    candidates.sort(key=lambda item: int(item["estimated_tokens"]), reverse=True)
    return ContextUsageReport(
        context_window=win,
        total_tokens=total,
        free_tokens=free,
        utilization_pct=pct,
        urgency=urgency,
        recommended_tier=rec_tier,
        buckets=dict(sorted(buckets.items(), key=lambda kv: kv[1], reverse=True)),
        eviction_candidates=tuple(candidates[:6]),
    )
