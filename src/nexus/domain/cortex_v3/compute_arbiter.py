"""4-tier hardware- and VRAM-aware local/cloud compute arbiter (pure domain)."""

from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum
from typing import Any


class ComputeTier(IntEnum):
    TIER_0_DETERMINISTIC = 0  # Sub-ms regex/BM25/AST/cached habits
    TIER_1_LOCAL_EDGE = 1  # 1.5B-3B GGUF/ONNX fitting <= 4 GB VRAM
    TIER_2_CLOUD_FAST = 2  # Fast/coding specialists (Nemotron/DeepSeek/Qwen)
    TIER_3_FRONTIER = 3  # Deep architectural synthesis / competing hypotheses


@dataclass(frozen=True)
class ArbiterRequest:
    task_kind: str  # classify | extract | route | code | research | architecture | chat
    estimated_tokens: int = 512
    complexity: float = 0.4  # 0.0 (trivial) .. 1.0 (frontier)
    requires_vision: bool = False
    requires_code: bool = False
    available_vram_mb: int = 4096
    local_edge_ready: bool = False
    open_models: frozenset[str] = frozenset()


@dataclass(frozen=True)
class ArbiterDecision:
    tier: ComputeTier
    model_hint: str
    reason: str
    max_tokens: int
    parallel_safe: bool

    def as_dict(self) -> dict[str, Any]:
        return {
            "tier": int(self.tier),
            "tier_name": self.tier.name,
            "model_hint": self.model_hint,
            "reason": self.reason,
            "max_tokens": self.max_tokens,
            "parallel_safe": self.parallel_safe,
        }


class TieredComputeArbiter:
    """Routes work to the cheapest tier capable of satisfying quality & VRAM bounds."""

    TIER_0_TASKS = frozenset({"regex", "bm25", "ast_check", "cache_hit", "habit"})
    TIER_1_TASKS = frozenset({"classify", "extract", "prune", "route", "tag"})

    def __init__(
        self,
        *,
        local_model: str = "qwen2.5-coder-3b-instruct",
        cloud_fast_models: tuple[str, ...] = (
            "nvidia/nemotron-3.5-lightning-30b-a3b",
            "qwen/qwen4-35b-a3b",
            "deepseek-ai/deepseek-v4.1-flash",
        ),
        frontier_models: tuple[str, ...] = (
            "meta/llama-3.3-70b-instruct",
            "deepseek-ai/deepseek-r1",
            "nvidia/llama-3.1-nemotron-ultra-253b-v1",
        ),
        min_edge_vram_mb: int = 2048,
    ) -> None:
        self._local_model = local_model
        self._cloud_fast_models = cloud_fast_models
        self._frontier_models = frontier_models
        self._min_edge_vram_mb = min_edge_vram_mb

    def _pick_healthy(self, candidates: tuple[str, ...], open_models: frozenset[str]) -> str:
        for model in candidates:
            if model not in open_models:
                return model
        return candidates[0]

    def route(self, req: ArbiterRequest) -> ArbiterDecision:
        kind = req.task_kind.strip().lower()
        complexity = max(0.0, min(1.0, float(req.complexity)))

        if kind in self.TIER_0_TASKS or (complexity <= 0.1 and not req.requires_vision):
            return ArbiterDecision(
                tier=ComputeTier.TIER_0_DETERMINISTIC,
                model_hint="deterministic",
                reason=f"Zero-LLM fast path for task_kind='{kind}'",
                max_tokens=0,
                parallel_safe=True,
            )

        edge_capable = req.local_edge_ready and req.available_vram_mb >= self._min_edge_vram_mb
        if (
            edge_capable
            and not req.requires_vision
            and (kind in self.TIER_1_TASKS or (complexity < 0.35 and req.estimated_tokens <= 4096))
        ):
            return ArbiterDecision(
                tier=ComputeTier.TIER_1_LOCAL_EDGE,
                model_hint=self._local_model,
                reason=f"Local edge model fits {req.available_vram_mb} MB VRAM",
                max_tokens=1024,
                parallel_safe=False,
            )

        if (
            complexity >= 0.78
            or kind in {"architecture", "frontier", "hypothesis"}
            or req.estimated_tokens >= 32000
        ):
            return ArbiterDecision(
                tier=ComputeTier.TIER_3_FRONTIER,
                model_hint=self._pick_healthy(self._frontier_models, req.open_models),
                reason=f"High-complexity task (complexity={complexity:.2f}, tokens={req.estimated_tokens})",
                max_tokens=4096,
                parallel_safe=True,
            )

        return ArbiterDecision(
            tier=ComputeTier.TIER_2_CLOUD_FAST,
            model_hint=self._pick_healthy(self._cloud_fast_models, req.open_models),
            reason="Balanced fast/coding cloud specialist tier",
            max_tokens=2048,
            parallel_safe=True,
        )
