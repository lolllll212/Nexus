"""Capability gate - classify tools by effect and hand out narrowed views.

Two jobs, both pure application logic:

1. **Classification.** Every tool id maps to a set of :class:`Effect` values.
   The catalog covers the shipped tools explicitly; unknown ids fail closed to
   ``EXEC`` so a new tool never silently looks harmless.
2. **Filtering.** :class:`ScopedToolRegistry` is a view over a
   :class:`ToolRegistry` that hides tools the caller's scope cannot afford and
   tools owned by quarantined plugins (``routing_weight == 0.0``).

Filtering is effect-level. Path and host grants carried on a scope are
declarative bounds that an execution adapter enforces when it inspects call
parameters - the registry never sees arguments, so it cannot enforce them here.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping

from nexus.domain.entities.tool import Tool
from nexus.domain.ports.plugin_registry import PluginRecord
from nexus.domain.ports.tool_registry import ToolRegistry
from nexus.domain.value_objects.capability import CapabilityScope, Effect

_READ = frozenset({Effect.READ_ONLY})
_NET = frozenset({Effect.READ_ONLY, Effect.NET})
_WRITE = frozenset({Effect.READ_ONLY, Effect.FS_WRITE})
_GIT = frozenset({Effect.READ_ONLY, Effect.FS_WRITE, Effect.NET})
_EXEC = frozenset({Effect.READ_ONLY, Effect.EXEC})
_UNKNOWN = frozenset({Effect.EXEC})


def _group(effects: frozenset[Effect], ids: str) -> dict[str, frozenset[Effect]]:
    return {tool_id: effects for tool_id in ids.split()}


#: Explicit effect catalog for shipped tools. Keep in sync when adding tools.
TOOL_EFFECTS: dict[str, frozenset[Effect]] = {
    **_group(
        _NET,
        "web_search web_fetch web_markdown deep_research inspect_local_web "
        "http_request dependency_audit port_check",
    ),
    **_group(
        _GIT,
        "git_push git_pull create_repository",
    ),
    **_group(
        _READ,
        "calculator todo_read git_log hash_file archive_list env_inspect read_file "
        "list_directory project_scan find_files directory_tree read_files file_outline "
        "find_symbol code_diagnostics git_diff project_checks secret_scan release_readiness "
        "changelog_draft json_query json_transform current_datetime diff_text hash_text "
        "base64_encode git_info grep system_info find_databases csv_query memory_graph_query "
        "code_search_semantic regex_extract blender_inspect_blend supervisor_health "
        "supervisor_list supervisor_get supervisor_logs supervisor_session_info blueprint_query "
        "ledger_recall repo_coupling trust_gate math_symbolic math_numeric math_geometry "
        "math_theorem math_autodiff math_optimize physics_classical physics_integrate "
        "physics_rigid_body physics_diff reasoning_logic reasoning_probabilistic "
        "reasoning_causal reasoning_symbolic",
    ),
    **_group(
        _WRITE,
        "write_file edit_file delete_file create_directory write_files batch_edit_files "
        "move_path copy_path delete_directory todo_write blueprint_save ledger_append git_commit",
    ),
    **_group(
        _EXEC,
        "run_python run_shell pytest_runner supervisor_spawn supervisor_terminate "
        "supervisor_reap_session supervisor_reap_all query_database rea rea_mcp screenshot "
        "mouse_click keyboard_type process_multimodal_media blender_create_object "
        "blender_set_transform blender_set_material blender_physics_sim blender_render_scene",
    ),
}

_PREFIX_EFFECTS: tuple[tuple[str, frozenset[Effect]], ...] = (
    ("math_", _READ),
    ("physics_", _READ),
    ("reasoning_", _READ),
)


def classify_tool(tool_id: str) -> frozenset[Effect]:
    """Effects a tool id may cause; unknown ids fail closed to ``EXEC``."""
    key = tool_id.strip().lower()
    known = TOOL_EFFECTS.get(key)
    if known is not None:
        return known
    for prefix, effects in _PREFIX_EFFECTS:
        if key.startswith(prefix):
            return effects
    return _UNKNOWN


class CapabilityGate:
    """Maps tools to effects and decides what a scope can see."""

    def __init__(self, catalog: Mapping[str, frozenset[Effect]] | None = None) -> None:
        self._catalog = dict(catalog) if catalog is not None else dict(TOOL_EFFECTS)

    def effects_for(self, tool_id: str) -> frozenset[Effect]:
        key = tool_id.strip().lower()
        if key in self._catalog:
            return self._catalog[key]
        for prefix, effects in _PREFIX_EFFECTS:
            if key.startswith(prefix):
                return effects
        return _UNKNOWN

    def permits(
        self,
        scope: CapabilityScope | None,
        tool: Tool,
        *,
        allowlist: Iterable[str] | None = None,
        hidden: Iterable[str] = (),
    ) -> bool:
        if tool.id in hidden or tool.name in hidden:
            return False
        if allowlist is not None:
            allowed = set(allowlist)
            if tool.name not in allowed and tool.id not in allowed:
                return False
        if scope is None:
            return True
        return self.effects_for(tool.id) <= scope.effects

    @staticmethod
    def quarantined_tool_ids(records: Iterable[PluginRecord]) -> frozenset[str]:
        """Tool ids owned by plugins with no routing weight."""
        return frozenset(
            tool_id for record in records if not record.is_routable for tool_id in record.tool_ids
        )


class ScopedToolRegistry(ToolRegistry):
    """A registry view narrowed to one capability scope and allowlist."""

    def __init__(
        self,
        inner: ToolRegistry,
        gate: CapabilityGate,
        *,
        scope: CapabilityScope | None = None,
        allowlist: Iterable[str] | None = None,
        hidden: Iterable[str] = (),
    ) -> None:
        self._inner = inner
        self._gate = gate
        self._scope = scope
        self._allowlist = frozenset(allowlist) if allowlist is not None else None
        self._hidden = frozenset(hidden)

    def _visible(self, tool: Tool) -> bool:
        return self._gate.permits(
            self._scope,
            tool,
            allowlist=self._allowlist,
            hidden=self._hidden,
        )

    async def register(self, tool: Tool) -> None:
        await self._inner.register(tool)

    async def get(self, tool_id: str) -> Tool | None:
        tool = await self._inner.get(tool_id)
        if tool is None or not self._visible(tool):
            return None
        return tool

    async def search(self, query: str, limit: int = 5) -> list[Tool]:
        candidates = await self._inner.search(query, limit * 4)
        return [tool for tool in candidates if self._visible(tool)][:limit]

    async def list_all(self) -> list[Tool]:
        return [tool for tool in await self._inner.list_all() if self._visible(tool)]

    async def update(self, tool: Tool) -> None:
        await self._inner.update(tool)

    @property
    def scope(self) -> CapabilityScope | None:
        return self._scope


def scoped_view(
    inner: ToolRegistry,
    *,
    scope: CapabilityScope | None,
    allowlist: Iterable[str] | None,
    plugin_records: Iterable[PluginRecord] = (),
    gate: CapabilityGate | None = None,
    hidden: Iterable[str] = (),
) -> ScopedToolRegistry:
    """Build the narrowed registry handed to one agent run."""
    active_gate = gate or CapabilityGate()
    hidden_ids = set(hidden) | active_gate.quarantined_tool_ids(plugin_records)
    return ScopedToolRegistry(
        inner,
        active_gate,
        scope=scope,
        allowlist=allowlist,
        hidden=hidden_ids,
    )
