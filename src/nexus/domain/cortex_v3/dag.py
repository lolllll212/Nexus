"""Typed Plan-Then-Execute DAG compiler & edge interpolation (pure domain)."""

from __future__ import annotations

import re
from collections import deque
from dataclasses import dataclass, field
from typing import Any

_REF_RE = re.compile(r"\$([a-zA-Z0-9_-]+)\.(output|stdout|result)(?:\.([a-zA-Z0-9_.-]+))?")


class DagValidationError(ValueError):
    """Raised when an execution DAG has unknown refs, duplicate ids, or cycles."""


@dataclass(frozen=True)
class DagNode:
    """Single executable step inside a compiled execution DAG."""

    id: str
    tool: str
    params: dict[str, Any] = field(default_factory=dict)
    depends_on: tuple[str, ...] = ()
    read_only: bool = True
    timeout_s: float = 30.0

    def inferred_dependencies(self) -> tuple[str, ...]:
        """Collect explicit dependencies plus any ``$node.output`` param references."""
        deps: set[str] = set(self.depends_on)
        for value in _iter_strings(self.params):
            for match in _REF_RE.finditer(value):
                deps.add(match.group(1))
        return tuple(sorted(deps))


def _iter_strings(value: Any):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from _iter_strings(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from _iter_strings(item)


def _lookup_path(payload: Any, path: str | None) -> Any:
    if not path:
        return payload
    cur = payload
    for part in path.split("."):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        else:
            return ""
    return cur


def resolve_params(params: dict[str, Any], outputs: dict[str, Any]) -> dict[str, Any]:
    """Resolve ``$node_id.output`` / ``$node_id.stdout`` placeholders recursively."""

    def _resolve(value: Any) -> Any:
        if isinstance(value, str):
            whole = _REF_RE.fullmatch(value.strip())
            if whole:
                node_id, _field, path = whole.groups()
                raw = outputs.get(node_id, "")
                return _lookup_path(raw, path)

            def _sub(match: re.Match[str]) -> str:
                node_id, _field, path = match.groups()
                return str(_lookup_path(outputs.get(node_id, ""), path))

            return _REF_RE.sub(_sub, value)
        if isinstance(value, dict):
            return {k: _resolve(v) for k, v in value.items()}
        if isinstance(value, list):
            return [_resolve(item) for item in value]
        if isinstance(value, tuple):
            return tuple(_resolve(item) for item in value)
        return value

    return _resolve(params)


@dataclass(frozen=True)
class ExecutionDag:
    """Validated directed acyclic graph of tool invocations grouped into parallel waves."""

    nodes: tuple[DagNode, ...]

    def validate(self) -> None:
        if not self.nodes:
            return
        ids = [n.id for n in self.nodes]
        if len(set(ids)) != len(ids):
            raise DagValidationError("DAG contains duplicate node ids")
        known = set(ids)
        for node in self.nodes:
            if not node.id.strip() or not node.tool.strip():
                raise DagValidationError("DAG nodes require non-empty id and tool")
            for dep in node.inferred_dependencies():
                if dep == node.id:
                    raise DagValidationError(f"DAG node '{node.id}' depends on itself")
                if dep not in known:
                    raise DagValidationError(f"DAG node '{node.id}' references unknown node '{dep}'")
        # Check acyclicity via parallel_waves().
        self._compute_waves()

    def parallel_waves(self) -> list[list[DagNode]]:
        """Group nodes into topological execution waves (all nodes in a wave run concurrently)."""
        self.validate()
        return self._compute_waves()

    def _compute_waves(self) -> list[list[DagNode]]:
        if not self.nodes:
            return []
        by_id = {n.id: n for n in self.nodes}
        in_degree: dict[str, int] = {n.id: 0 for n in self.nodes}
        dependents: dict[str, list[str]] = {n.id: [] for n in self.nodes}

        for node in self.nodes:
            deps = node.inferred_dependencies()
            in_degree[node.id] = len(deps)
            for dep in deps:
                dependents[dep].append(node.id)

        ready = deque(sorted(nid for nid, deg in in_degree.items() if deg == 0))
        waves: list[list[DagNode]] = []
        visited = 0

        while ready:
            wave_ids = [ready.popleft() for _ in range(len(ready))]
            waves.append([by_id[nid] for nid in wave_ids])
            visited += len(wave_ids)
            next_ready: list[str] = []
            for nid in wave_ids:
                for child in dependents[nid]:
                    in_degree[child] -= 1
                    if in_degree[child] == 0:
                        next_ready.append(child)
            for child in sorted(next_ready):
                ready.append(child)

        if visited != len(self.nodes):
            raise DagValidationError("DAG contains a dependency cycle")
        return waves

    def as_plan_dict(self) -> dict[str, Any]:
        waves = self.parallel_waves()
        return {
            "node_count": len(self.nodes),
            "wave_count": len(waves),
            "max_parallelism": max((len(w) for w in waves), default=0),
            "waves": [
                [
                    {
                        "id": n.id,
                        "tool": n.tool,
                        "depends_on": list(n.inferred_dependencies()),
                        "read_only": n.read_only,
                        "timeout_s": n.timeout_s,
                    }
                    for n in wave
                ]
                for wave in waves
            ],
        }
