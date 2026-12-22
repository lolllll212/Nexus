"""Parallel wave-based ExecutionDag runner using asyncio.TaskGroup + ArtifactArena paging."""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from nexus.domain.cortex_v3.arena import ArtifactArena, ArtifactRef
from nexus.domain.cortex_v3.dag import DagNode, ExecutionDag, resolve_params

ToolInvoker = Callable[[str, dict[str, Any]], Awaitable[Any]]


@dataclass(frozen=True)
class DagNodeResult:
    node_id: str
    tool: str
    wave_index: int
    ok: bool
    duration_ms: float
    output: Any = None
    prompt_digest: str = ""
    artifact_ref: ArtifactRef | None = None
    error: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "node_id": self.node_id,
            "tool": self.tool,
            "wave_index": self.wave_index,
            "ok": self.ok,
            "duration_ms": round(self.duration_ms, 2),
            "prompt_digest": self.prompt_digest,
            "artifact_ref": self.artifact_ref.as_dict() if self.artifact_ref else None,
            "error": self.error,
        }


@dataclass(frozen=True)
class DagExecutionReport:
    node_results: tuple[DagNodeResult, ...]
    wave_count: int
    total_duration_ms: float
    max_parallelism: int
    raw_outputs: dict[str, Any] = field(default_factory=dict)

    @property
    def all_ok(self) -> bool:
        return all(r.ok for r in self.node_results)

    def as_prompt_context(self) -> str:
        """Render compact digests / ``<artifact_ref>`` tags instead of full tool payloads."""
        lines = [
            f"[{r.node_id} · {r.tool} · {'ok' if r.ok else 'err'}]: {r.prompt_digest}"
            for r in self.node_results
        ]
        return "\n".join(lines)

    def as_dict(self) -> dict[str, Any]:
        return {
            "all_ok": self.all_ok,
            "wave_count": self.wave_count,
            "max_parallelism": self.max_parallelism,
            "total_duration_ms": round(self.total_duration_ms, 2),
            "nodes": [r.as_dict() for r in self.node_results],
        }


def _to_text(value: Any) -> str:
    if isinstance(value, str):
        return value
    try:
        return json.dumps(value, ensure_ascii=False, default=str)
    except Exception:
        return str(value)


class ParallelDagExecutor:
    """Executes independent DAG branches concurrently and pages large outputs to an ArtifactArena."""

    def __init__(
        self,
        *,
        arena: ArtifactArena | None = None,
        inline_limit_chars: int = 1600,
    ) -> None:
        self._arena = arena or ArtifactArena()
        self._inline_limit_chars = max(120, int(inline_limit_chars))

    @property
    def arena(self) -> ArtifactArena:
        return self._arena

    async def execute(self, dag: ExecutionDag, invoker: ToolInvoker) -> DagExecutionReport:
        waves = dag.parallel_waves()
        started = time.perf_counter()
        raw_outputs: dict[str, Any] = {}
        results: list[DagNodeResult] = []
        max_parallelism = max((len(w) for w in waves), default=0)

        for wave_idx, wave in enumerate(waves):
            wave_results: dict[str, DagNodeResult] = {}

            async def _run_node(
                node: DagNode, w_idx: int = wave_idx, store: dict[str, DagNodeResult] = wave_results
            ) -> None:
                node_start = time.perf_counter()
                resolved_params = resolve_params(node.params, raw_outputs)
                try:
                    output = await asyncio.wait_for(
                        invoker(node.tool, resolved_params),
                        timeout=max(0.05, float(node.timeout_s)),
                    )
                    text = _to_text(output)
                    artifact_ref: ArtifactRef | None = None
                    if len(text) > self._inline_limit_chars:
                        artifact_ref = self._arena.put(output)
                        prompt_digest = artifact_ref.to_xml_tag()
                    else:
                        prompt_digest = text
                    store[node.id] = DagNodeResult(
                        node_id=node.id,
                        tool=node.tool,
                        wave_index=w_idx,
                        ok=True,
                        duration_ms=(time.perf_counter() - node_start) * 1000.0,
                        output=output,
                        prompt_digest=prompt_digest,
                        artifact_ref=artifact_ref,
                    )
                except Exception as exc:
                    store[node.id] = DagNodeResult(
                        node_id=node.id,
                        tool=node.tool,
                        wave_index=w_idx,
                        ok=False,
                        duration_ms=(time.perf_counter() - node_start) * 1000.0,
                        prompt_digest=f"ERROR: {type(exc).__name__}: {exc}",
                        error=f"{type(exc).__name__}: {exc}",
                    )

            async with asyncio.TaskGroup() as tg:
                for node in wave:
                    tg.create_task(_run_node(node))

            for node in wave:
                res = wave_results[node.id]
                results.append(res)
                raw_outputs[node.id] = res.output if res.ok else f"ERROR: {res.error}"

        return DagExecutionReport(
            node_results=tuple(results),
            wave_count=len(waves),
            total_duration_ms=(time.perf_counter() - started) * 1000.0,
            max_parallelism=max_parallelism,
            raw_outputs=raw_outputs,
        )
