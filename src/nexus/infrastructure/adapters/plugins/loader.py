"""
Plugin system for NEXUS — dynamic tool loading from external modules.

Each plugin is a Python module/package that exposes:
    TOOLS: List[Tool]          — tool definitions to register
    HANDLERS: Dict[str, Callable] — async handler functions keyed by tool id

Optional metadata lets the capability gate reason about the plugin:
    CAPABILITY: dict           — e.g. {"effects": ["read_only"], "read_paths": ["docs/**"]}
    VERSION: str               — informational version string

Place plugin folders under the configured plugins directory (default: plugins/).
Each plugin folder must contain an __init__.py or a single .py file.

Every loaded plugin is recorded with :class:`TrustState.QUARANTINED` and
``routing_weight == 0.0``. A plugin's tools stay invisible to agents until the
host promotes it with deterministic evidence (:class:`InMemoryPluginRegistry`
applies the trust ladder). Declaring ``CAPABILITY`` describes the envelope; it
does not grant trust by itself.
"""

from __future__ import annotations

import importlib
import importlib.util
import sys
import traceback
from collections.abc import Callable, Iterable
from dataclasses import replace
from pathlib import Path
from typing import Any

from nexus.domain.entities.tool import Tool, ToolStatus
from nexus.domain.ports.plugin_registry import PluginKind, PluginRecord, PluginRegistry
from nexus.domain.ports.tool_registry import ToolRegistry
from nexus.domain.value_objects.capability import CapabilityScope, Effect
from nexus.domain.value_objects.trust import (
    TrustEvidence,
    TrustState,
    apply_verdict,
    evaluate_promotion,
)


class PluginInfo:
    """Metadata about a loaded plugin."""

    def __init__(
        self,
        name: str,
        path: str,
        tools: list[str],
        error: str | None = None,
        capability: CapabilityScope | None = None,
        version: str = "0",
    ) -> None:
        self.name = name
        self.path = path
        self.tools = tools
        self.error = error
        self.capability = capability
        self.version = version

    @property
    def plugin_id(self) -> str:
        return f"tool:{self.name}"

    def to_record(self) -> PluginRecord:
        """Describe this plugin for the registry; trust always starts at zero."""
        return PluginRecord(
            plugin_id=self.plugin_id,
            name=self.name,
            kind=PluginKind.TOOL,
            capability=self.capability or CapabilityScope.none(),
            trust=TrustState.QUARANTINED,
            version=self.version,
            source=self.path,
            tool_ids=tuple(self.tools),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "path": self.path,
            "tools": self.tools,
            "error": self.error,
            "capability": self.capability.to_dict() if self.capability is not None else None,
            "version": self.version,
            "trust": TrustState.QUARANTINED.value,
            "routing_weight": 0.0,
        }


class PluginLoader:
    """Discovers, loads, and registers plugins from a directory."""

    def __init__(
        self,
        plugins_dir: str | Path,
        registry: ToolRegistry,
        plugin_registry: PluginRegistry | None = None,
    ) -> None:
        self._plugins_dir = Path(plugins_dir)
        self._registry = registry
        self._plugin_registry = plugin_registry
        self._loaded: dict[str, PluginInfo] = {}
        self._handlers: dict[str, Callable] = {}

    @property
    def handlers(self) -> dict[str, Callable]:
        return dict(self._handlers)

    @property
    def records(self) -> list[PluginRecord]:
        return [info.to_record() for info in self._loaded.values()]

    def load_all(self) -> list[PluginInfo]:
        """Scan the plugins directory and load every valid plugin."""
        if not self._plugins_dir.exists():
            return []

        results = []
        for item in sorted(self._plugins_dir.iterdir()):
            if item.is_dir() and not item.name.startswith(("_", ".")):
                info = self._load_plugin_dir(item)
                results.append(info)
            elif item.suffix == ".py" and not item.name.startswith(("_", ".")):
                info = self._load_plugin_file(item)
                results.append(info)
        return results

    def load_plugin(self, name: str) -> PluginInfo | None:
        """Load a single plugin by name (folder or .py file)."""
        dir_path = self._plugins_dir / name
        if dir_path.is_dir():
            return self._load_plugin_dir(dir_path)
        file_path = self._plugins_dir / f"{name}.py"
        if file_path.exists():
            return self._load_plugin_file(file_path)
        return None

    def _load_plugin_dir(self, path: Path) -> PluginInfo:
        module_name = f"nexus_plugin_{path.name}"
        init_file = path / "__init__.py"
        if init_file.exists():
            return self._load_module(module_name, init_file, path.name)
        # Try loading any .py file in the directory
        py_files = list(path.glob("*.py"))
        if py_files:
            return self._load_module(module_name, py_files[0], path.name)
        return PluginInfo(path.name, str(path), [], error="No __init__.py or .py files found")

    def _load_plugin_file(self, path: Path) -> PluginInfo:
        module_name = f"nexus_plugin_{path.stem}"
        return self._load_module(module_name, path, path.stem)

    def _load_module(self, module_name: str, file_path: Path, plugin_name: str) -> PluginInfo:
        try:
            spec = importlib.util.spec_from_file_location(module_name, file_path)
            if spec is None or spec.loader is None:
                return PluginInfo(module_name, str(file_path), [], error="Could not create module spec")
            module = importlib.util.module_from_spec(spec)
            sys.modules[module_name] = module
            spec.loader.exec_module(module)

            tools: list[Tool] = getattr(module, "TOOLS", [])
            handlers: dict[str, Callable] = getattr(module, "HANDLERS", {})
            capability = _parse_capability(getattr(module, "CAPABILITY", None))
            version = str(getattr(module, "VERSION", "0"))

            tool_ids = []
            for tool in tools:
                if tool.status == ToolStatus.READY:
                    tool.status = ToolStatus.READY
                self._handlers[tool.id] = handlers.get(tool.id, self._make_sandbox_handler(tool))
                tool_ids.append(tool.id)

            info = PluginInfo(
                plugin_name,
                str(file_path),
                tool_ids,
                capability=capability,
                version=version,
            )
            self._loaded[plugin_name] = info
            if self._plugin_registry is not None:
                self._plugin_registry.register(info.to_record())
            return info
        except Exception as e:
            tb = traceback.format_exc()
            return PluginInfo(plugin_name, str(file_path), [], error=f"{e}\n{tb}")

    def _make_sandbox_handler(self, tool: Tool) -> Callable:
        """Fallback handler that runs tool code in the sandbox."""

        async def _handler(params: dict[str, Any]) -> dict[str, Any]:
            if tool.code:
                from nexus.infrastructure.adapters.sandbox.subprocess_sandbox import SubprocessSandbox

                sandbox = SubprocessSandbox()
                return await sandbox.run(tool.code, inputs=params)
            return {"error": f"No handler and no code for tool {tool.id}"}

        return _handler

    def get_loaded(self) -> dict[str, PluginInfo]:
        return dict(self._loaded)


def _parse_capability(raw: Any) -> CapabilityScope | None:
    """Read an optional plugin ``CAPABILITY`` declaration; garbage fails closed."""
    if raw is None:
        return None
    if isinstance(raw, CapabilityScope):
        return raw
    if isinstance(raw, dict):
        try:
            return CapabilityScope.from_dict(raw) or CapabilityScope.none()
        except ValueError:
            return CapabilityScope.none()
    if isinstance(raw, (list, tuple, set, frozenset)):
        try:
            return CapabilityScope(effects=frozenset(Effect(str(item)) for item in raw))
        except ValueError:
            return CapabilityScope.none()
    return CapabilityScope.none()


class InMemoryPluginRegistry(PluginRegistry):
    """Dict-backed registry used by the container and by tests.

    Registration is idempotent: reloading a plugin never loses a trust rung it
    already earned, and re-registration cannot smuggle in a higher state.
    """

    def __init__(self, records: Iterable[PluginRecord] = ()) -> None:
        self._records: dict[str, PluginRecord] = {record.plugin_id: record for record in records}

    def register(self, record: PluginRecord) -> PluginRecord:
        existing = self._records.get(record.plugin_id)
        if existing is not None and existing.trust is not record.trust:
            record = replace(record, trust=existing.trust)
        if existing is not None and existing.verdict and not record.verdict:
            # A pinned verdict survives a reload: the host's word is not
            # undone by the actor re-registering itself.
            record = replace(record, verdict=existing.verdict)
        self._records[record.plugin_id] = record
        return record

    def get(self, plugin_id: str) -> PluginRecord | None:
        return self._records.get(plugin_id)

    def list_all(
        self,
        *,
        kind: PluginKind | None = None,
        routable_only: bool = False,
    ) -> list[PluginRecord]:
        records = [record for record in self._records.values() if kind is None or record.kind is kind]
        if routable_only:
            records = [record for record in records if record.is_routable]
        return sorted(records, key=lambda record: record.plugin_id)

    def set_trust(self, plugin_id: str, state: TrustState) -> PluginRecord:
        record = self._require(plugin_id)
        updated = replace(record, trust=state)
        self._records[plugin_id] = updated
        return updated

    def apply_evidence(self, plugin_id: str, evidence: TrustEvidence) -> PluginRecord:
        record = self._require(plugin_id)
        return self.set_trust(plugin_id, evaluate_promotion(record.trust, evidence))

    def apply_verdict(
        self,
        plugin_id: str,
        verdict: str,
        reason: str | None = None,
    ) -> PluginRecord:
        """Pin the actor to the host's verdict (REFUTED/UNKNOWN are terminal)."""
        record = self._require(plugin_id)
        state = apply_verdict(record.trust, verdict)
        metadata = dict(record.metadata)
        if reason:
            metadata["verdict_reason"] = reason
        updated = replace(
            record,
            trust=state,
            verdict=str(verdict).strip().upper(),
            metadata=metadata,
        )
        self._records[plugin_id] = updated
        return updated

    def quarantine(self, plugin_id: str, reason: str | None = None) -> PluginRecord:
        del reason
        return self.set_trust(plugin_id, TrustState.QUARANTINED)

    def _require(self, plugin_id: str) -> PluginRecord:
        record = self._records.get(plugin_id)
        if record is None:
            raise KeyError(f"unknown plugin: {plugin_id}")
        return record
