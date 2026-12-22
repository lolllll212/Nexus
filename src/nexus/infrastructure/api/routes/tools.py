"""Tool routes - inspect, execute, and trigger self-evolution capabilities.

Listing tools requires identity. Direct execution is admin-only and still
passes through the registry executor's schema, sandbox, confinement, and
approval gates; generating a tool is additionally rate limited.
"""

from __future__ import annotations

from dataclasses import asdict, is_dataclass
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from nexus.application.tools.generate_tool import ToolSpecRequest
from nexus.domain.exceptions import ToolNotFoundError
from nexus.domain.value_objects.identity import Identity
from nexus.infrastructure.adapters.execution.extended_tools import set_execution_context
from nexus.infrastructure.api.dependencies import (
    get_container,
    require_admin,
    require_identity,
    require_quota,
    require_rate_limit,
)
from nexus.infrastructure.di.container import Container

router = APIRouter(prefix="/v1/tools", tags=["tools"], dependencies=[Depends(require_identity)])


APPROVAL_GATED_TOOLS = (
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

_TOOL_CATEGORIES: dict[str, str] = {
    "read_file": "files",
    "write_file": "files",
    "edit_file": "files",
    "delete_file": "files",
    "create_directory": "files",
    "create_repository": "projects",
    "list_directory": "files",
    "project_scan": "projects",
    "find_files": "files",
    "directory_tree": "files",
    "read_files": "files",
    "file_outline": "code",
    "find_symbol": "code",
    "code_diagnostics": "code",
    "git_diff": "code",
    "project_checks": "code",
    "secret_scan": "code",
    "release_readiness": "projects",
    "changelog_draft": "projects",
    "write_files": "files",
    "batch_edit_files": "files",
    "move_path": "files",
    "copy_path": "files",
    "delete_directory": "files",
    "grep": "code",
    "run_python": "code",
    "run_shell": "code",
    "pytest_runner": "code",
    "code_search_semantic": "code",
    "dependency_audit": "code",
    "git_info": "code",
    "diff_text": "code",
    "regex_extract": "code",
    "web_search": "web",
    "web_fetch": "web",
    "http_request": "web",
    "json_query": "data",
    "json_transform": "data",
    "csv_query": "data",
    "find_databases": "data",
    "query_database": "data",
    "calculator": "utilities",
    "current_datetime": "utilities",
    "hash_text": "utilities",
    "base64_encode": "utilities",
    "system_info": "system",
    "memory_graph_query": "memory",
    "blueprint_save": "memory",
    "blueprint_query": "memory",
    "process_multimodal_media": "multimodal",
    "rea": "analysis",
    "inspect_local_web": "web",
    "web_markdown": "web",
    "deep_research": "web",
    "todo_write": "utilities",
    "todo_read": "utilities",
    "git_log": "code",
    "git_commit": "code",
    "git_push": "code",
    "git_pull": "code",
    "hash_file": "utilities",
    "port_check": "system",
    "archive_list": "files",
    "env_inspect": "system",
    "run_tool_script": "code",
    "run_nexus_script": "code",
    "computer_use": "desktop",
    "screenshot": "desktop",
    "mouse_click": "desktop",
    "keyboard_type": "desktop",
    "repo_search": "code",
    "repo_coupling": "code",
    "graph_index": "memory",
    "memory_score": "memory",
    "blender_create_object": "3d",
    "blender_set_transform": "3d",
    "blender_set_material": "3d",
    "blender_physics_sim": "3d",
    "blender_render_scene": "3d",
    "blender_inspect_blend": "3d",
    "supervisor_health": "swarm",
    "supervisor_spawn": "swarm",
    "supervisor_list": "swarm",
    "supervisor_get": "swarm",
    "supervisor_logs": "swarm",
    "supervisor_terminate": "swarm",
    "supervisor_reap_session": "swarm",
    "supervisor_reap_all": "swarm",
    "supervisor_session_info": "swarm",
    "math_symbolic": "math",
    "math_numeric": "math",
    "math_geometry": "math",
    "math_theorem": "math",
    "math_autodiff": "math",
    "math_optimize": "math",
    "physics_classical": "physics",
    "physics_integrate": "physics",
    "physics_rigid_body": "physics",
    "physics_diff": "physics",
    "reasoning_logic": "reasoning",
    "reasoning_probabilistic": "reasoning",
    "reasoning_causal": "reasoning",
    "reasoning_symbolic": "reasoning",
    "rea_mcp": "analysis",
    "trust_gate": "governance",
    "ledger_append": "memory",
    "ledger_recall": "memory",
    "use_skill": "skills",
}

# Extra search/filter tags surfaced to discovery UIs. The tool's category is
# always included automatically, so this table only adds the specific terms a
# user is likely to type into the Tools page (for example "search" or
# "markdown").
_TOOL_TAGS: dict[str, tuple[str, ...]] = {
    "web_search": ("search", "research"),
    "web_fetch": ("fetch", "page"),
    "web_markdown": ("search", "markdown", "scrape"),
    "deep_research": ("search", "research", "citations"),
    "inspect_local_web": ("browser", "frontend", "local"),
    "http_request": ("api", "fetch", "http"),
    "json_query": ("json", "transform"),
    "json_transform": ("json", "transform"),
    "csv_query": ("csv", "data"),
    "find_databases": ("database", "discovery"),
    "query_database": ("sql", "database"),
    "rea": ("reverse-engineering", "analysis"),
    "rea_mcp": ("reverse-engineering", "analysis", "mcp"),
    "blueprint_save": ("blueprint",),
    "blueprint_query": ("blueprint",),
    "memory_graph_query": ("graph",),
    "use_skill": ("skills", "instructions"),
    "todo_write": ("planning", "tasks"),
    "todo_read": ("planning", "tasks"),
    "run_tool_script": ("programmatic", "batch"),
    "run_nexus_script": ("dsl", "vm", "sandbox", "bytecode", "deterministic"),
    "repo_search": ("search", "tfidf", "code", "native"),
    "repo_coupling": ("entropy", "spectral", "coupling", "architecture"),
    "graph_index": ("graph", "knowledge", "index"),
    "memory_score": ("memory", "tfidf", "native"),
    "write_file": ("write", "file", "edit", "approval"),
    "edit_file": ("patch", "file", "edit", "approval"),
    "write_files": ("batch", "write", "file", "approval"),
    "batch_edit_files": ("batch", "patch", "file", "edit", "approval"),
    "pytest_runner": ("tests", "pytest", "verify"),
    "code_diagnostics": ("lint", "diagnostics", "syntax"),
    "secret_scan": ("security", "secrets", "scan"),
    "dependency_audit": ("security", "dependencies", "audit"),
    "release_readiness": ("release", "checks", "quality"),
    "math_symbolic": ("math", "algebra", "symbolic"),
    "math_numeric": ("math", "numeric", "numpy"),
    "math_geometry": ("math", "geometry"),
    "math_theorem": ("math", "proof", "theorem"),
    "math_autodiff": ("math", "gradient", "autodiff"),
    "math_optimize": ("math", "optimization"),
    "physics_classical": ("physics", "mechanics", "simulation"),
    "physics_integrate": ("physics", "ode", "simulation"),
    "physics_rigid_body": ("physics", "rigid-body", "simulation"),
    "physics_diff": ("physics", "differentiable"),
    "reasoning_logic": ("reasoning", "logic", "sat"),
    "reasoning_probabilistic": ("reasoning", "bayes", "probability"),
    "reasoning_causal": ("reasoning", "causal"),
    "reasoning_symbolic": ("reasoning", "symbolic"),
    "computer_use": ("desktop", "automation"),
    "screenshot": ("desktop", "vision"),
    "trust_gate": ("verification", "smt", "certificate"),
    "ledger_append": ("ledger", "wal", "merkle", "smt"),
    "ledger_recall": ("ledger", "wal", "merkle", "verify"),
}


def _schema_dict(schema: Any) -> dict[str, Any]:
    if schema is None:
        return {}
    if is_dataclass(schema):
        return asdict(schema)
    if isinstance(schema, dict):
        return schema
    return {
        "type": getattr(schema, "type", "object"),
        "properties": getattr(schema, "properties", {}),
        "required": getattr(schema, "required", []),
        "description": getattr(schema, "description", ""),
    }


class ToolOut(BaseModel):
    id: str
    name: str
    description: str
    status: str
    use_count: int
    success_rate: float
    is_self_generated: bool
    endpoint: str | None = None
    input_schema: dict[str, Any] = Field(default_factory=dict)
    output_schema: dict[str, Any] = Field(default_factory=dict)
    requires_approval: bool = False
    category: str = "general"
    tags: list[str] = Field(default_factory=list)


class ToolExecuteRequest(BaseModel):
    tool_id: str = Field(..., min_length=1, max_length=200)
    params: dict[str, Any] = Field(default_factory=dict)


class ToolExecuteResponse(BaseModel):
    tool_id: str
    result: dict[str, Any]


class ToolApprovalOut(BaseModel):
    tool_id: str
    action: str
    approved: bool


class GrantToolApprovalsRequest(BaseModel):
    tool_ids: list[str] = Field(..., min_length=1, max_length=len(APPROVAL_GATED_TOOLS))


class GenerateRequest(BaseModel):
    name: str
    description: str = ""
    problem_statement: str = Field(..., min_length=10)
    requirements: list[str] = Field(default_factory=list)
    input_examples: list[dict] = Field(default_factory=list)
    expected_outputs: list[dict] = Field(default_factory=list)
    allowed_fs_globs: list[str] = Field(default_factory=list)
    allowed_egress_domains: list[str] = Field(default_factory=list)
    max_wall_ms: int = Field(default=5000, ge=1, le=60_000)
    max_memory_bytes: int = Field(default=128 * 1024 * 1024, ge=1, le=1024 * 1024 * 1024)


class GenerateResponse(BaseModel):
    tool_id: str
    name: str
    tests_passed: int
    endpoint: str | None = None


def _tool_category(tool_id: str) -> str:
    return _TOOL_CATEGORIES.get(tool_id, "general")


def _tool_tags(
    tool_id: str,
    category: str,
    *,
    requires_approval: bool,
    is_self_generated: bool,
) -> list[str]:
    tags = {category, *_TOOL_TAGS.get(tool_id, ())}
    if requires_approval:
        tags.add("approval")
    if is_self_generated:
        tags.add("self-generated")
    return sorted(tag for tag in tags if tag)


def _serialize_tool(tool: Any) -> ToolOut:
    requires_approval = tool.id in APPROVAL_GATED_TOOLS
    category = _tool_category(tool.id)
    return ToolOut(
        id=tool.id,
        name=tool.name,
        description=tool.description,
        status=tool.status.value,
        use_count=tool.use_count,
        success_rate=tool.success_rate,
        is_self_generated=tool.is_self_generated,
        endpoint=tool.endpoint,
        input_schema=_schema_dict(getattr(tool, "input_schema", None)),
        output_schema=_schema_dict(getattr(tool, "output_schema", None)),
        requires_approval=requires_approval,
        category=category,
        tags=_tool_tags(
            tool.id,
            category,
            requires_approval=requires_approval,
            is_self_generated=bool(tool.is_self_generated),
        ),
    )


@router.get("", response_model=list[ToolOut])
async def list_tools(container: Container = Depends(get_container)):
    tools = await container.tool_registry.list_all()
    return [_serialize_tool(t) for t in tools]


@router.get("/approvals", response_model=list[ToolApprovalOut])
async def list_tool_approvals(
    identity: Identity = Depends(require_admin),
    container: Container = Depends(get_container),
) -> list[ToolApprovalOut]:
    """Report whether each approval-gated tool is enabled for this tenant."""
    policy = getattr(container, "autonomy_policy", None)
    approvals: list[ToolApprovalOut] = []
    for tool_id in APPROVAL_GATED_TOOLS:
        action = f"tool:{tool_id}"
        approved = False
        if policy is not None:
            approved = await policy.require_approval(
                action, actor=identity.user_id, tenant_id=identity.tenant_id
            )
        approvals.append(ToolApprovalOut(tool_id=tool_id, action=action, approved=bool(approved)))
    return approvals


@router.post("/approvals/grant", response_model=list[ToolApprovalOut])
async def grant_tool_approvals(
    req: GrantToolApprovalsRequest,
    identity: Identity = Depends(require_admin),
    container: Container = Depends(get_container),
) -> list[ToolApprovalOut]:
    """Grant a tenant-wide approval for selected mutating tools (admin only)."""
    unknown = [tool_id for tool_id in req.tool_ids if tool_id not in APPROVAL_GATED_TOOLS]
    if unknown:
        raise HTTPException(
            status_code=400,
            detail=f"Tools are not approval-gated or do not exist: {', '.join(sorted(set(unknown)))}",
        )
    policy = getattr(container, "autonomy_policy", None)
    if policy is None:
        raise HTTPException(status_code=503, detail="Autonomy policy is not configured")

    granted: list[ToolApprovalOut] = []
    for tool_id in dict.fromkeys(req.tool_ids):
        action = f"tool:{tool_id}"
        await policy.grant_approval(action, approver=identity.user_id, tenant_id=identity.tenant_id)
        granted.append(ToolApprovalOut(tool_id=tool_id, action=action, approved=True))
    return granted


@router.post("/execute", response_model=ToolExecuteResponse)
async def execute_tool(
    req: ToolExecuteRequest,
    identity: Identity = Depends(require_admin),
    container: Container = Depends(get_container),
) -> ToolExecuteResponse:
    """Execute one registered tool for the chat workspace's Tools panel.

    Admin-only at the HTTP boundary; the executor still validates schemas and
    enforces per-tool approval, workspace confinement, and sandbox rules.
    """
    role = getattr(identity.role, "value", identity.role)
    set_execution_context({"tenant_id": identity.tenant_id, "actor": identity.user_id, "role": str(role)})
    try:
        result = await container.executor.execute(req.tool_id, req.params)
    except ToolNotFoundError as exc:
        raise HTTPException(status_code=404, detail=f"Tool not found: {req.tool_id}") from exc
    except Exception as exc:  # Defensive boundary: report, don't 500 the tool panel.
        raise HTTPException(status_code=502, detail=f"Tool execution failed: {exc}") from exc
    finally:
        set_execution_context(None)
    if not isinstance(result, dict):
        result = {"result": result}
    return ToolExecuteResponse(tool_id=req.tool_id, result=result)


@router.post(
    "/generate",
    response_model=GenerateResponse,
    dependencies=[
        Depends(require_admin),
        Depends(require_rate_limit("tool_gen")),
        Depends(require_quota("tool_gen")),
    ],
)
async def generate_tool(req: GenerateRequest, container: Container = Depends(get_container)):
    result = await container.tool_generator.execute(
        ToolSpecRequest(
            name=req.name,
            description=req.description,
            problem_statement=req.problem_statement,
            requirements=req.requirements,
            input_examples=req.input_examples,
            expected_outputs=req.expected_outputs,
            allowed_fs_globs=req.allowed_fs_globs,
            allowed_egress_domains=req.allowed_egress_domains,
            max_wall_ms=req.max_wall_ms,
            max_memory_bytes=req.max_memory_bytes,
        ),
        deploy=True,
    )
    return GenerateResponse(
        tool_id=result.tool.id,
        name=result.tool.name,
        tests_passed=result.tests_passed,
        endpoint=result.endpoint,
    )
