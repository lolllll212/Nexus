"""
ToolExecutor adapter - dispatches tool calls.

Built-in tools run natively; self-generated tools are called over HTTP
at their deployed endpoint. If a tool has no endpoint, it runs in the sandbox.
"""

from __future__ import annotations

import asyncio
import contextvars
import json
import time
from collections import Counter, deque
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from nexus.domain.exceptions import ToolNotFoundError
from nexus.domain.ports.autonomy import AutonomyPolicy
from nexus.domain.ports.execution import ToolExecutor
from nexus.domain.ports.sandbox import Sandbox
from nexus.domain.ports.tool_registry import ToolRegistry
from nexus.infrastructure.adapters.sandbox.limits import tool_timeout

_APPROVAL_GATED_TOOLS = (
    "run_shell",
    "write_file",
    "edit_file",
    "delete_file",
    "create_directory",
    "create_repository",
    "write_files",
    "batch_edit_files",
    "move_path",
    "copy_path",
    "delete_directory",
)

# The chat workspace historically granted one-file tools. Treat those grants as
# equivalent to the newer batch/folder operations so existing approvals remain
# useful; the concrete handlers repeat this check per affected path.
_APPROVAL_ALIASES: dict[str, tuple[str, ...]] = {
    "write_files": ("write_file",),
    "batch_edit_files": ("edit_file",),
    "move_path": ("write_file", "edit_file"),
    "copy_path": ("write_file",),
    "delete_directory": ("delete_file",),
}

_DRY_RUN_APPROVAL_EXEMPT = {"write_files", "batch_edit_files"}

# Per-turn live-event sink for programmatic tool scripts. The chat routes bind
# it through the executor; the runner emits a start/finish event per sub-call so
# the UI stays responsive while one script does many tool calls.
_SCRIPT_EVENT_SINK: contextvars.ContextVar[Any] = contextvars.ContextVar(
    "nexus_script_event_sink", default=None
)


def _as_json_string(value: Any) -> str:
    """Encode structured tool input as JSON, never as a Python repr."""

    if isinstance(value, str):
        return value
    try:
        return json.dumps(value, ensure_ascii=False)
    except (TypeError, ValueError):
        return json.dumps(str(value), ensure_ascii=False)


def _normalize_params(tool_id: str, raw_params: dict[str, Any]) -> dict[str, Any]:
    params = dict(raw_params or {})

    def use_alias(canonical: str, aliases: tuple[str, ...], default: Any = None) -> None:
        if canonical not in params or params.get(canonical) in (None, ""):
            for alias in aliases:
                if alias in params and params[alias] not in (None, ""):
                    params[canonical] = params.pop(alias)
                    break
            else:
                if default is not None and canonical not in params:
                    params[canonical] = default
        for alias in aliases:
            params.pop(alias, None)

    if tool_id in ("project_scan", "find_files", "directory_tree", "code_diagnostics", "project_checks"):
        use_alias("path", ("dir", "root", "directory", "project_path"), ".")

    if tool_id == "find_files":
        use_alias("pattern", ("glob", "query", "name_pattern"), "*")
        if "extensions" not in params and "extension" in params:
            extension = params.pop("extension")
            params["extensions"] = extension if isinstance(extension, list) else [extension]

    elif tool_id == "directory_tree":
        use_alias("max_depth", ("depth",))
        use_alias("max_entries", ("limit",))

    elif tool_id == "read_files":
        if "paths" not in params:
            value = params.pop("files", None) or params.pop("file", None) or params.pop("path", None)
            if value is not None:
                params["paths"] = value if isinstance(value, list) else [value]
        elif isinstance(params.get("paths"), str):
            params["paths"] = [params["paths"]]
        params.pop("files", None)
        params.pop("file", None)
        params.pop("path", None)

    elif tool_id == "file_outline":
        use_alias("path", ("filename", "file"))

    elif tool_id == "find_symbol":
        use_alias("symbol", ("name", "query"))
        use_alias("path", ("dir", "root", "directory"), ".")
        if "extensions" not in params and "extension" in params:
            extension = params.pop("extension")
            params["extensions"] = extension if isinstance(extension, list) else [extension]

    elif tool_id == "git_diff":
        use_alias("repo_path", ("repo", "root", "directory"), ".")
        use_alias("path", ("pathspec", "file"))

    elif tool_id == "project_checks":
        use_alias("target", ("test_target", "test_path"))

    elif tool_id == "write_files":
        if "files" not in params and "path" in params and "content" in params:
            params["files"] = [{"path": params.pop("path"), "content": params.pop("content")}]
        files = params.get("files")
        if isinstance(files, list):
            normalized_files: list[Any] = []
            for item in files:
                if isinstance(item, dict):
                    item = dict(item)
                    if "path" not in item:
                        for alias in ("filename", "file", "file_path", "filepath", "target_path"):
                            if alias in item and item.get(alias) not in (None, ""):
                                item["path"] = item[alias]
                                break
                    if "content" not in item or item.get("content") is None:
                        for alias in ("text", "body", "code", "contents"):
                            if alias in item and item.get(alias) is not None:
                                item["content"] = item[alias]
                                break
                    for alias in ("filename", "file", "file_path", "filepath", "target_path"):
                        item.pop(alias, None)
                    for alias in ("text", "body", "code", "contents"):
                        item.pop(alias, None)
                normalized_files.append(item)
            params["files"] = normalized_files

    elif tool_id == "batch_edit_files":
        if "edits" not in params:
            params["edits"] = (
                params.pop("changes", None)
                or params.pop("replacements", None)
                or params.pop("files", None)
                or []
            )
        edits = params.get("edits")
        if isinstance(edits, list):
            normalized_edits: list[Any] = []
            for item in edits:
                if isinstance(item, dict):
                    item = dict(item)
                    if "path" not in item:
                        item["path"] = item.pop("filename", None) or item.pop("file", None)
                    if "old_text" not in item:
                        item["old_text"] = item.pop("old", None) or item.pop("search", None)
                    if "new_text" not in item:
                        item["new_text"] = item.pop("new", None) or item.pop("replacement", None)
                    for alias in ("filename", "file", "old", "search", "new", "replacement"):
                        item.pop(alias, None)
                normalized_edits.append(item)
            params["edits"] = normalized_edits
        params.pop("changes", None)
        params.pop("replacements", None)
        params.pop("files", None)

    elif tool_id in ("move_path", "copy_path"):
        use_alias("source", ("from", "source_path", "src", "path"))
        use_alias("destination", ("to", "target", "dest", "destination_path", "new_path"))

    elif tool_id == "delete_directory":
        use_alias("path", ("dir", "directory", "folder"))
        # Do not infer recursive=true: deleting a non-empty folder must be
        # stated explicitly by the caller in addition to confirm=true.

    if tool_id == "git_info":
        if "repo_path" not in params:
            params["repo_path"] = params.pop("path", ".")

    elif tool_id == "list_directory":
        if "path" not in params:
            params["path"] = params.pop("dir", ".")
        if "max_entries" not in params and "limit" in params:
            params["max_entries"] = params.pop("limit")
        params.pop("dir", None)

    elif tool_id == "read_file":
        if "path" not in params and "filename" in params:
            params["path"] = params.pop("filename")
        if "start_line" not in params and "from_line" in params:
            params["start_line"] = params.pop("from_line")
        if "start_line" not in params and "start" in params:
            params["start_line"] = params.pop("start")
        if "end_line" not in params and "to_line" in params:
            params["end_line"] = params.pop("to_line")
        if "end_line" not in params and "end" in params:
            params["end_line"] = params.pop("end")
        for alias in ("filename", "from_line", "start", "to_line", "end"):
            params.pop(alias, None)

    elif tool_id in ("write_file", "edit_file", "delete_file", "create_directory"):
        if "path" not in params or params.get("path") in (None, ""):
            for alias in ("filename", "file", "file_path", "filepath", "target_path", "target"):
                if alias in params and params.get(alias) not in (None, ""):
                    params["path"] = params.pop(alias)
                    break
        for alias in ("filename", "file", "file_path", "filepath", "target_path", "target"):
            params.pop(alias, None)
        if tool_id == "write_file":
            if "content" not in params or params.get("content") is None:
                for alias in ("text", "body", "code", "contents"):
                    if alias in params and params.get(alias) is not None:
                        params["content"] = params.pop(alias)
                        break
            for alias in ("text", "body", "code", "contents"):
                params.pop(alias, None)
        if tool_id == "edit_file":
            if "old_text" not in params and "old" in params:
                params["old_text"] = params.pop("old")
            if "old_text" not in params and "search" in params:
                params["old_text"] = params.pop("search")
            if "old_text" not in params and "old_content" in params:
                params["old_text"] = params.pop("old_content")
            if "new_text" not in params and "new" in params:
                params["new_text"] = params.pop("new")
            if "new_text" not in params and "replacement" in params:
                params["new_text"] = params.pop("replacement")
            if "new_text" not in params and "new_content" in params:
                params["new_text"] = params.pop("new_content")
            if "new_text" not in params and "content" in params:
                params["new_text"] = params.pop("content")
            for alias in ("old", "search", "old_content", "new", "replacement", "new_content", "content"):
                params.pop(alias, None)

    elif tool_id == "run_nexus_script":
        if "script" not in params or params.get("script") in (None, ""):
            for alias in ("code", "source"):
                if alias in params and params.get(alias) not in (None, ""):
                    params["script"] = params.pop(alias)
                    break
        for alias in ("code", "source"):
            params.pop(alias, None)

    elif tool_id == "create_repository":
        if "name" not in params:
            params["name"] = (
                params.pop("repo_name", None)
                or params.pop("project_name", None)
                or params.pop("repository", None)
                or ""
            )
        if "path" not in params:
            path_value = params.pop("destination", None) or params.pop("target_path", None)
            if path_value:
                params["path"] = path_value
        if "template" not in params:
            template_value = params.pop("stack", None) or params.pop("framework", None)
            if template_value:
                params["template"] = template_value
        if "initialize_git" not in params and "git" in params:
            params["initialize_git"] = params.pop("git")
        if "initial_commit" not in params and "commit" in params:
            params["initial_commit"] = params.pop("commit")
        if "include_ci" not in params and "ci" in params:
            params["include_ci"] = params.pop("ci")
        if "github_remote" not in params and "remote" in params:
            params["github_remote"] = params.pop("remote")
        for alias in (
            "repo_name",
            "project_name",
            "repository",
            "destination",
            "target_path",
            "stack",
            "framework",
        ):
            params.pop(alias, None)

    elif tool_id == "diff_text":
        if "old_text" not in params and "original" in params:
            params["old_text"] = params.pop("original")
        if "new_text" not in params and "modified" in params:
            params["new_text"] = params.pop("modified")
        params.pop("original", None)
        params.pop("modified", None)

    elif tool_id == "json_query":
        if "json_str" not in params:
            val = params.pop("data") if "data" in params else params.pop("json") if "json" in params else "{}"
            params["json_str"] = _as_json_string(val)
        elif not isinstance(params.get("json_str"), str):
            params["json_str"] = _as_json_string(params["json_str"])
        if "key_path" not in params:
            params["key_path"] = str(
                params.pop("query", None) or params.pop("path", None) or params.pop("key", None) or ""
            )
        params.pop("data", None)
        params.pop("query", None)
        params.pop("json", None)
        params.pop("path", None)

    elif tool_id == "json_transform":
        if "json_str" not in params:
            val = params.pop("data") if "data" in params else params.pop("json") if "json" in params else "{}"
            params["json_str"] = _as_json_string(val)
        elif not isinstance(params.get("json_str"), str):
            params["json_str"] = _as_json_string(params["json_str"])
        if "expression" not in params:
            params["expression"] = str(
                params.pop("query", None)
                or params.pop("expr", None)
                or params.pop("operations", None)
                or "keys(@)"
            )
        params.pop("data", None)
        params.pop("operations", None)
        params.pop("query", None)

    elif tool_id == "run_shell":
        if "command" not in params and "cmd" in params:
            params["command"] = params.pop("cmd")

    elif tool_id == "calculator":
        if "expression" not in params and "expr" in params:
            params["expression"] = params.pop("expr")

    elif tool_id == "web_search":
        if "query" not in params and "q" in params:
            params["query"] = params.pop("q")
        if "max_results" not in params and "limit" in params:
            params["max_results"] = params.pop("limit")
        params.pop("q", None)
        params.pop("limit", None)

    elif tool_id == "deep_research":
        # Models reach for the same aliases they use for a search, plus
        # "sources"/"depth" when they mean how many pages to open.
        use_alias("query", ("q", "topic", "question", "search"))
        use_alias("max_sources", ("sources", "max_results", "limit", "num_sources"))

    elif tool_id == "http_request":
        if "json_body" not in params and "json" in params:
            params["json_body"] = params.pop("json")
        if "timeout" not in params and "timeout_seconds" in params:
            params["timeout"] = params.pop("timeout_seconds")
        params.pop("json", None)
        params.pop("timeout_seconds", None)

    elif tool_id == "code_search_semantic":
        if "k" not in params and "top_k" in params:
            params["k"] = params.pop("top_k")
        if "k" not in params and "limit" in params:
            params["k"] = params.pop("limit")
        if "path" not in params and "directory" in params:
            params["path"] = params.pop("directory")
        for alias in ("top_k", "limit", "directory"):
            params.pop(alias, None)

    elif tool_id == "find_databases":
        if "path" not in params:
            params["path"] = params.pop("dir", ".")

    elif tool_id == "query_database":
        if "type" not in params:
            params["type"] = "sqlite"
        if "sql" not in params and "query" in params:
            params["sql"] = params.pop("query")
        params.pop("query", None)

    elif tool_id == "rea":
        # Models routinely reach for action/cmd or target/file; accept both.
        use_alias("command", ("action", "cmd", "operation"))
        use_alias("path", ("target", "file", "artifact", "target_path", "binary"))

    elif tool_id == "inspect_local_web":
        use_alias("url", ("href", "link", "address"))

    elif tool_id == "rea_mcp":
        use_alias("tool", ("name", "mcp_tool", "mcpTool"))
        use_alias("arguments", ("args", "params", "input"))

    elif tool_id == "blueprint_query":
        if "query" not in params and "q" in params:
            params["query"] = params.pop("q")

    return params


_REDACTED_PARAM_KEYS = frozenset(
    {
        "content",
        "code",
        "script",
        "source",
        "api_key",
        "apikey",
        "password",
        "token",
        "secret",
        "authorization",
    }
)


def _preview_params(params: dict[str, Any]) -> str:
    """Summarize params safely for telemetry without leaking secrets or huge blobs."""
    safe: dict[str, Any] = {}
    for key, value in (params or {}).items():
        if str(key).lower() in _REDACTED_PARAM_KEYS:
            safe[key] = f"<redacted:{len(str(value))} chars>"
        elif isinstance(value, str) and len(value) > 120:
            safe[key] = value[:117] + "..."
        else:
            safe[key] = value
    try:
        return json.dumps(safe, ensure_ascii=False, default=str)[:400]
    except (TypeError, ValueError):
        return "{}"


def _classify_tool_error(result: Any) -> tuple[str, bool, str]:
    """Return ``(error_kind, retryable, suggested_fix)`` for a failed tool result."""
    if not isinstance(result, dict):
        return ("runtime_error", False, "")
    explicit = str(result.get("error_kind") or "").strip()
    message = str(result.get("error") or "")
    lower = message.lower()
    if explicit == "plan_gate" or "no in_progress plan" in lower or "plan gate" in lower:
        return (
            "plan_gate",
            False,
            str(
                result.get("suggested_fix")
                or "Create and begin a bounded plan covering the target path before editing."
            ),
        )
    if (
        result.get("approval_required")
        or explicit == "approval_required"
        or "requires explicit approval" in lower
    ):
        return (
            "approval_required",
            False,
            str(
                result.get("suggested_fix")
                or "Grant the tool approval action in Workspace -> Tool Approvals or POST /v1/tools/approvals."
            ),
        )
    if explicit == "schema_validation":
        return (
            "schema_validation",
            False,
            str(result.get("suggested_fix") or "Fix the missing/invalid parameter names and retry."),
        )
    if result.get("syntax") or "would not parse" in lower or "syntaxerror" in lower:
        return ("syntax_error", False, "Fix the reported syntax lines before retrying.")
    if "timed out" in lower or "timeout" in lower:
        return ("timeout", True, "Narrow the scope or increase timeout slightly and retry.")
    if "429" in lower or "rate limit" in lower or "too many requests" in lower:
        return ("rate_limit", True, "Wait briefly before retrying the request.")
    if "not found" in lower or "does not exist" in lower:
        return ("not_found", False, "Discover the exact path/name first using list_directory or find_files.")
    if "permission" in lower or "access denied" in lower or "outside the workspace" in lower:
        return ("permission", False, "Use a permitted path inside the active workspace.")
    return (explicit or "runtime_error", False, str(result.get("suggested_fix") or ""))


def _is_failed_result(result: Any) -> bool:
    if not isinstance(result, dict):
        return False
    if result.get("error"):
        return True
    if result.get("ok") is False or result.get("success") is False:
        return True
    return False


class RegistryBackedToolExecutor(ToolExecutor):
    """Executes tools by looking them up in the registry."""

    # Mutating file tools that need per-path locking for concurrent safety.
    _MUTATING_FILE_TOOLS = frozenset(
        {
            "write_file",
            "edit_file",
            "delete_file",
            "create_directory",
            "write_files",
            "batch_edit_files",
            "move_path",
            "copy_path",
            "delete_directory",
        }
    )

    def __init__(
        self,
        registry: ToolRegistry,
        sandbox: Sandbox,
        builtins: dict[str, Any],
        autonomy_policy: AutonomyPolicy | None = None,
        max_history: int = 200,
    ) -> None:
        self._registry = registry
        self._sandbox = sandbox
        self._builtins = builtins
        self._autonomy_policy = autonomy_policy
        self._file_locks: dict[str, asyncio.Lock] = {}
        self._locks_guard = asyncio.Lock()
        self._history: deque[dict[str, Any]] = deque(maxlen=max(10, max_history))

    def recent_executions(self, limit: int = 100) -> list[dict[str, Any]]:
        """Newest-first snapshot of recent tool executions for observability UIs."""
        items = list(self._history)
        items.reverse()
        return items[: max(1, min(limit, len(self._history) or 1))]

    def execution_stats(self) -> dict[str, Any]:
        """Aggregate success/failure and error-kind breakdown across buffered calls."""
        items = list(self._history)
        total = len(items)
        succeeded = sum(1 for item in items if item["status"] == "success")
        failed = total - succeeded
        durations = [
            item["duration_ms"] for item in items if isinstance(item.get("duration_ms"), (int, float))
        ]
        by_error = Counter(item["error_kind"] for item in items if item.get("error_kind"))
        failing_tools = Counter(item["tool_id"] for item in items if item["status"] != "success")
        return {
            "total": total,
            "succeeded": succeeded,
            "failed": failed,
            "success_rate": round(succeeded / total, 4) if total else 1.0,
            "avg_duration_ms": round(sum(durations) / len(durations), 2) if durations else 0.0,
            "by_error_kind": dict(by_error.most_common()),
            "top_failing_tools": [
                {"tool_id": tool_id, "failures": count} for tool_id, count in failing_tools.most_common(10)
            ],
        }

    async def _record_outcome(
        self,
        tool_id: str,
        tool: Any,
        params: dict[str, Any],
        result: dict[str, Any],
        started: float,
    ) -> None:
        duration_ms = round((time.perf_counter() - started) * 1000.0, 2)
        failed = _is_failed_result(result)
        error_kind = ""
        retryable = False
        suggested_fix = ""
        error_text = ""
        if failed:
            error_kind, retryable, suggested_fix = _classify_tool_error(result)
            error_text = str(result.get("error") or result.get("message") or "tool returned failure")[:300]
            if not result.get("error_kind"):
                result["error_kind"] = error_kind
            if "retryable" not in result:
                result["retryable"] = retryable
            if suggested_fix and not result.get("suggested_fix"):
                result["suggested_fix"] = suggested_fix
        status = "awaiting" if error_kind == "approval_required" else ("error" if failed else "success")
        self._history.append(
            {
                "id": f"tex-{uuid4().hex[:10]}",
                "tool_id": tool_id,
                "status": status,
                "error_kind": error_kind or None,
                "error": error_text or None,
                "retryable": retryable,
                "suggested_fix": suggested_fix or None,
                "duration_ms": duration_ms,
                "params_preview": _preview_params(params),
                "ts": datetime.now(UTC).isoformat(),
            }
        )
        record_use = getattr(tool, "record_use", None)
        if callable(record_use):
            try:
                try:
                    record_use(not failed, error=error_text if failed else None)
                except TypeError:
                    record_use(not failed)
                await self._registry.update(tool)
            except Exception:
                pass

    def bind_script_events(self, sink: Any) -> contextvars.Token:
        """Bind the current turn's SSE sink for ``run_tool_script`` events."""
        return _SCRIPT_EVENT_SINK.set(sink)

    def reset_script_events(self, token: contextvars.Token) -> None:
        _SCRIPT_EVENT_SINK.reset(token)

    async def _file_lock_for(self, path: str | None) -> asyncio.Lock | None:
        """Return a per-path asyncio lock for mutating file operations."""
        if not path:
            return None
        normalized = str(path).strip()
        if not normalized:
            return None
        async with self._locks_guard:
            if normalized not in self._file_locks:
                self._file_locks[normalized] = asyncio.Lock()
            return self._file_locks[normalized]

    async def _execute_one(
        self,
        tool_id: str,
        params: dict[str, Any],
        tool: Any,
    ) -> dict[str, Any]:
        """Execute a single tool call with per-path file locking for mutating tools."""
        lock = None
        if tool_id in self._MUTATING_FILE_TOOLS:
            lock = await self._file_lock_for(params.get("path"))

        if lock is not None:
            async with lock:
                return await self._execute_unlocked(tool_id, params, tool)
        return await self._execute_unlocked(tool_id, params, tool)

    async def _execute_unlocked(
        self,
        tool_id: str,
        params: dict[str, Any],
        tool: Any,
    ) -> dict[str, Any]:
        """Core execution logic (no locking). Callers handle locking."""
        started = time.perf_counter()
        params = _normalize_params(tool_id, params)

        errors = tool.input_schema.validate(params)
        if errors:
            expected = sorted((getattr(tool.input_schema, "properties", None) or {}).keys())
            required = list(getattr(tool.input_schema, "required", None) or [])
            result: dict[str, Any] = {
                "error": "; ".join(errors),
                "error_kind": "schema_validation",
                "retryable": False,
                "expected_params": expected,
                "required_params": required,
                "suggested_fix": (
                    f"Call {tool_id} with required parameter(s): {', '.join(required)}."
                    if required
                    else f"Check valid parameters for {tool_id}: {', '.join(expected)}."
                ),
            }
            await self._record_outcome(tool_id, tool, params, result, started)
            return result

        # Human approval gate on destructive execution tools. Dry-run batch
        # previews are read-only and therefore do not need an approval grant.
        approval_needed = tool_id in _APPROVAL_GATED_TOOLS and not (
            tool_id in _DRY_RUN_APPROVAL_EXEMPT and params.get("dry_run") is True
        )
        if self._autonomy_policy and approval_needed:
            # Prefer authenticated execution context over model-supplied params;
            # schemas reject tenant/actor params for built-in tools anyway.
            from nexus.infrastructure.adapters.execution.extended_tools import get_execution_context

            ctx = get_execution_context()
            tenant_id = str(ctx.get("tenant_id") or params.get("tenant_id", "default"))
            action = f"tool:{tool_id}"
            actor = str(ctx.get("actor") or ctx.get("user_id") or params.get("actor", "user"))
            approved = False
            for candidate_tool in (tool_id, *_APPROVAL_ALIASES.get(tool_id, ())):
                candidate_action = f"tool:{candidate_tool}"
                approved = await self._autonomy_policy.require_approval(
                    candidate_action, actor=actor, tenant_id=tenant_id
                )
                if approved:
                    break
            if not approved:
                result = {
                    "error": f"Execution of tool '{tool_id}' requires explicit approval. Action '{action}' not approved.",
                    "error_kind": "approval_required",
                    "approval_required": True,
                    "action": action,
                    "retryable": False,
                    "suggested_fix": (
                        f"Approve '{action}' via POST /v1/tools/approvals (or in the Tools view) "
                        "before retrying."
                    ),
                }
                await self._record_outcome(tool_id, tool, params, result, started)
                return result

        # Route python execution directly through the configured sandbox (eliminates raw host execution)
        try:
            if tool_id == "run_python":
                code = params.get("code", "")
                timeout = tool_timeout(params.get("timeout", 30), default=30)
                raw_result = await self._sandbox.run_code(code, timeout=timeout)
            elif tool_id in self._builtins:
                if tool_id in {"run_tool_script", "run_nexus_script"}:
                    from nexus.infrastructure.adapters.sandbox.programmatic_tool_runner import (
                        reset_event_sink,
                        set_event_sink,
                    )

                    token = set_event_sink(_SCRIPT_EVENT_SINK.get())
                    try:
                        raw_result = await self._builtins[tool_id](params)
                    finally:
                        reset_event_sink(token)
                else:
                    raw_result = await self._builtins[tool_id](params)
            elif tool.endpoint:
                import aiohttp

                async with aiohttp.ClientSession() as session:
                    async with session.post(f"{tool.endpoint}/execute", json=params) as resp:
                        raw_result = await resp.json()
            else:
                raw_result = await self._sandbox.run(tool.code or "", inputs=params)
        except Exception as exc:  # noqa: BLE001
            raw_result = {"error": f"{tool_id} failed: {exc}"}

        result = raw_result if isinstance(raw_result, dict) else {"result": raw_result}
        await self._record_outcome(tool_id, tool, params, result, started)
        return result

    async def execute(self, tool_id: str, params: dict[str, Any]) -> dict[str, Any]:
        tool = await self._registry.get(tool_id)
        if tool is None:
            raise ToolNotFoundError(tool_id)
        return await self._execute_one(tool_id, params, tool)

    async def execute_parallel(self, calls: list[tuple[str, dict[str, Any]]]) -> list[dict[str, Any]]:
        """Execute multiple tool calls in parallel.

        Each call is a ``(tool_id, params)`` tuple. Results are returned in the
        same order as the input calls. If a single call fails, its result is an
        error dict rather than raising, so other calls are unaffected.
        """

        async def _run_one(tool_id: str, params: dict[str, Any]) -> dict[str, Any]:
            try:
                tool = await self._registry.get(tool_id)
                if tool is None:
                    return {"error": f"Tool '{tool_id}' not found"}
                return await self._execute_one(tool_id, params, tool)
            except ToolNotFoundError:
                return {"error": f"Tool '{tool_id}' not found"}
            except Exception as exc:  # noqa: BLE001
                return {"error": f"{tool_id} failed: {exc}"}

        return await asyncio.gather(*[_run_one(tid, p) for tid, p in calls])
