"""Developer workbench API - workspace files, search, runners, and engine status.

Every route requires a verified identity. Mutating file operations and code or
shell execution are admin-only and still run through the extended-tool
approval policy and workspace confinement. Nothing here bypasses those gates.
"""

from __future__ import annotations

import hashlib
import os
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

from nexus.domain.exceptions import ToolNotFoundError
from nexus.domain.value_objects.identity import Identity
from nexus.infrastructure.adapters.execution.extended_tools import (
    EXTENDED_HANDLERS,
    get_autonomy_policy,
    get_workspace_root,
    set_execution_context,
)
from nexus.infrastructure.adapters.sandbox.fast_sandbox import (
    FastSandbox,
    default_binary_path,
)
from nexus.infrastructure.adapters.sandbox.limits import tool_timeout, unlimited_enabled
from nexus.infrastructure.adapters.sandbox.native_exec import load_native_exec
from nexus.infrastructure.api.dependencies import (
    get_container,
    require_admin,
    require_identity,
)
from nexus.infrastructure.di.container import Container

router = APIRouter(prefix="/v1/dev", tags=["developer"], dependencies=[Depends(require_identity)])


# ── Request models ──────────────────────────────────────────────────────────


class SaveFileRequest(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    path: str = Field(..., min_length=1, max_length=4000)
    content: str = ""
    overwrite: bool = True
    create_parents: bool = True
    validate_syntax: bool = Field(default=True, alias="validate")
    dry_run: bool = False
    append: bool = False


class DeleteFileRequest(BaseModel):
    path: str = Field(..., min_length=1, max_length=4000)
    confirm: bool = False


class CreateDirectoryRequest(BaseModel):
    path: str = Field(..., min_length=1, max_length=4000)
    parents: bool = True


class MovePathRequest(BaseModel):
    source: str = Field(..., min_length=1, max_length=4000)
    destination: str = Field(..., min_length=1, max_length=4000)
    overwrite: bool = False
    create_parents: bool = True


class RunPythonRequest(BaseModel):
    code: str = ""
    timeout: int | None = Field(default=None, ge=0, le=3600)


class RunShellRequest(BaseModel):
    command: str = Field(..., min_length=1, max_length=20_000)
    timeout: int | None = Field(default=None, ge=0, le=3600)
    max_chars: int | None = Field(default=None, ge=1, le=100_000)


# ── Helpers ─────────────────────────────────────────────────────────────────


def _identity_context(identity: Identity) -> dict[str, str]:
    role = getattr(identity.role, "value", identity.role)
    return {
        "tenant_id": identity.tenant_id,
        "actor": identity.user_id,
        "role": str(role),
    }


async def _invoke_handler(
    tool_id: str,
    params: dict[str, Any],
    identity: Identity,
) -> dict[str, Any]:
    handler = EXTENDED_HANDLERS[tool_id]
    set_execution_context(_identity_context(identity))
    try:
        result = await handler(params)
    finally:
        set_execution_context(None)
    if not isinstance(result, dict):
        return {"result": result}
    return result


def _approval_detail(result: dict[str, Any], fallback: str) -> dict[str, Any]:
    return {
        "error": str(result.get("error") or fallback),
        "action": str(result.get("action") or ""),
        "approval_required": True,
    }


def _require_success(result: dict[str, Any], *, fallback: str = "Request failed") -> dict[str, Any]:
    """Raise 403 for approval-gated failures, 400 for other handler errors."""
    if result.get("approval_required"):
        raise HTTPException(status_code=403, detail=_approval_detail(result, fallback))
    error = result.get("error")
    if error:
        raise HTTPException(status_code=400, detail=str(error))
    return result


def _configured_backend(container: Container) -> str:
    config = getattr(container, "config", None)
    configured = getattr(config, "sandbox_backend", None) if config is not None else None
    return str(configured or os.getenv("NEXUS_SANDBOX_BACKEND", "docker")).strip().lower()


def _native_status() -> dict[str, Any]:
    try:
        native = load_native_exec()
        path = getattr(native, "path", None)
        return {
            "available": bool(getattr(native, "available", False)),
            "path": str(path) if path is not None else None,
            "version": str(native.version()),
            "parallelism": int(native.available_parallelism()),
            "unlimited": bool(native.unlimited_enabled()),
        }
    except Exception as exc:  # noqa: BLE001 - status must never 500
        return {
            "available": False,
            "path": None,
            "version": "unavailable",
            "parallelism": 0,
            "unlimited": False,
            "error": str(exc),
        }


# ── Status ──────────────────────────────────────────────────────────────────


@router.get("/status")
async def developer_status(
    container: Container = Depends(get_container),
) -> dict[str, Any]:
    """Report workspace root, active sandbox, fast engine, and native helper state."""
    sandbox = getattr(container, "sandbox", None)
    active_backend = type(sandbox).__name__ if sandbox is not None else "unavailable"
    try:
        fast_available = bool(FastSandbox.available())
    except Exception:  # noqa: BLE001
        fast_available = False
    binary = getattr(sandbox, "_binary", None) if sandbox is not None else None
    binary_path = str(binary) if binary else str(default_binary_path())
    workers = int(getattr(sandbox, "_workers", 0) or 0) if sandbox is not None else 0

    return {
        "status": "ok",
        "workspace_root": str(get_workspace_root()),
        "sandbox": {
            "active_backend": active_backend,
            "configured_backend": _configured_backend(container),
            "fast_available": fast_available,
            "binary_path": binary_path,
            "workers": workers,
        },
        "native_helper": _native_status(),
        "unlimited_enabled": bool(unlimited_enabled()),
    }


# ── Read-only workspace inspection (identity required) ──────────────────────


@router.get("/files")
async def list_files(
    path: str = Query(".", max_length=4000),
    include_hidden: bool = Query(True),
    max_entries: int = Query(200, ge=1, le=1000),
    identity: Identity = Depends(require_identity),
) -> dict[str, Any]:
    result = await _invoke_handler(
        "list_directory",
        {
            "path": path,
            "include_hidden": include_hidden,
            "max_entries": max_entries,
        },
        identity,
    )
    return _require_success(result, fallback="Could not list directory")


@router.get("/file")
async def read_file(
    path: str = Query("", max_length=4000),
    encoding: str = Query("utf-8", max_length=64),
    mode: str = Query("full", max_length=32),
    max_chars: int = Query(20_000, ge=100, le=100_000),
    start_line: int | None = Query(None, ge=1),
    end_line: int | None = Query(None, ge=1),
    identity: Identity = Depends(require_identity),
) -> dict[str, Any]:
    params: dict[str, Any] = {
        "path": path,
        "encoding": encoding,
        "mode": mode,
        "max_chars": max_chars,
    }
    if start_line is not None:
        params["start_line"] = start_line
    if end_line is not None:
        params["end_line"] = end_line
    result = await _invoke_handler("read_file", params, identity)
    return _require_success(result, fallback="Could not read file")


@router.get("/search")
async def search_files(
    pattern: str = Query("", max_length=1000),
    path: str = Query(".", max_length=4000),
    include: str = Query("", max_length=500),
    max_results: int = Query(100, ge=1, le=1000),
    identity: Identity = Depends(require_identity),
) -> dict[str, Any]:
    result = await _invoke_handler(
        "grep",
        {
            "pattern": pattern,
            "path": path,
            "include": include,
            "max_results": max_results,
        },
        identity,
    )
    return _require_success(result, fallback="Search failed")


# ── Mutating file operations (admin only) ───────────────────────────────────


@router.post("/file/save")
async def save_file(
    req: SaveFileRequest,
    identity: Identity = Depends(require_admin),
) -> dict[str, Any]:
    result = await _invoke_handler(
        "write_file",
        {
            "path": req.path,
            "content": req.content,
            "overwrite": req.overwrite,
            "create_parents": req.create_parents,
            "validate": req.validate_syntax,
            "dry_run": req.dry_run,
            "append": req.append,
        },
        identity,
    )
    return _require_success(result, fallback="Could not save file")


@router.post("/file/delete")
async def delete_file(
    req: DeleteFileRequest,
    identity: Identity = Depends(require_admin),
) -> dict[str, Any]:
    result = await _invoke_handler(
        "delete_file",
        {"path": req.path, "confirm": req.confirm},
        identity,
    )
    return _require_success(result, fallback="Could not delete file")


@router.post("/directory/create")
async def create_directory(
    req: CreateDirectoryRequest,
    identity: Identity = Depends(require_admin),
) -> dict[str, Any]:
    result = await _invoke_handler(
        "create_directory",
        {"path": req.path, "parents": req.parents},
        identity,
    )
    return _require_success(result, fallback="Could not create directory")


@router.post("/file/move")
async def move_path(
    req: MovePathRequest,
    identity: Identity = Depends(require_admin),
) -> dict[str, Any]:
    result = await _invoke_handler(
        "move_path",
        {
            "source": req.source,
            "destination": req.destination,
            "overwrite": req.overwrite,
            "create_parents": req.create_parents,
        },
        identity,
    )
    return _require_success(result, fallback="Could not move path")


# ── Code and shell execution (admin only + approval policy) ─────────────────


@router.post("/run/python")
async def run_python(
    req: RunPythonRequest,
    identity: Identity = Depends(require_admin),
    container: Container = Depends(get_container),
) -> dict[str, Any]:
    sandbox = getattr(container, "sandbox", None)
    if sandbox is None:
        raise HTTPException(status_code=503, detail="Sandbox is not configured")
    timeout = tool_timeout(req.timeout, default=30, maximum=300)
    set_execution_context(_identity_context(identity))
    try:
        result = await sandbox.run_code(req.code, timeout=timeout)
    except Exception as exc:  # noqa: BLE001 - surface a clean error to the workbench
        raise HTTPException(status_code=502, detail=f"Python execution failed: {exc}") from exc
    finally:
        set_execution_context(None)
    if not isinstance(result, dict):
        result = {"output": str(result)}
    return result


@router.post("/run/shell")
async def run_shell(
    req: RunShellRequest,
    identity: Identity = Depends(require_admin),
    container: Container = Depends(get_container),
) -> dict[str, Any]:
    command = req.command.strip()
    if not command:
        raise HTTPException(status_code=400, detail="command is required")

    cmd_hash = hashlib.sha256(command.encode("utf-8")).hexdigest()[:16]
    action = f"tool:run_shell:{cmd_hash}"
    base_action = "tool:run_shell"

    policy = getattr(container, "autonomy_policy", None) or get_autonomy_policy()
    approved = False
    if policy is not None:
        try:
            approved = await policy.require_approval(
                action, actor=identity.user_id, tenant_id=identity.tenant_id
            ) or await policy.require_approval(
                base_action, actor=identity.user_id, tenant_id=identity.tenant_id
            )
        except Exception:  # noqa: BLE001 - fail closed
            approved = False
    if not approved:
        raise HTTPException(
            status_code=403,
            detail={
                "error": (
                    f"Approval required for run_shell ({action}). " "Grant run_shell approval, then retry."
                ),
                "action": action,
                "approval_required": True,
            },
        )

    payload: dict[str, Any] = {"command": command}
    if req.timeout is not None:
        payload["timeout"] = req.timeout
    if req.max_chars is not None:
        payload["max_chars"] = req.max_chars

    set_execution_context(_identity_context(identity))
    try:
        result = await container.executor.execute("run_shell", payload)
    except ToolNotFoundError as exc:
        raise HTTPException(status_code=404, detail="run_shell tool is not registered") from exc
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"Shell execution failed: {exc}") from exc
    finally:
        set_execution_context(None)

    if not isinstance(result, dict):
        result = {"output": str(result)}
    if result.get("approval_required"):
        raise HTTPException(
            status_code=403,
            detail=_approval_detail(result, f"Approval required for {action}"),
        )
    if result.get("error"):
        raise HTTPException(status_code=400, detail=str(result["error"]))
    return result
