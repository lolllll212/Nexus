"""
GenerateToolUseCase - the self-evolution capability.

When the conscious loop hits a problem with no available tool, this use case:
  1. Analyzes the problem into a ToolSpecRequest
  2. Asks the LLM to write the tool's Python source
  3. Tests it in the sandbox against its own examples
  4. Deploys it (through the DeploymentProvider port)
  5. Registers it in the ToolRegistry

NEXUS literally builds its own new capabilities. On-the-fly engineering.
"""

import ast
import re
from dataclasses import dataclass, field
from typing import Any

from nexus.domain.entities.tool import Tool, ToolStatus
from nexus.domain.evolution import (
    CapabilityManifest,
    ChallengerVerdict,
    SkillLineageLedger,
    run_challenger_gate,
)
from nexus.domain.exceptions import ToolGenerationError
from nexus.domain.ports.deployment import DeploymentProvider, DeploymentRequest
from nexus.domain.ports.execution import ToolExecutor
from nexus.domain.ports.llm_provider import LLMProvider
from nexus.domain.ports.sandbox import Sandbox
from nexus.domain.ports.tool_registry import ToolRegistry
from nexus.domain.value_objects.schema import JSONSchema


@dataclass
class ToolSpecRequest:
    """What the brain needs a tool to do."""

    name: str
    description: str
    problem_statement: str
    requirements: list[str] = field(default_factory=list)
    input_examples: list[dict[str, Any]] = field(default_factory=list)
    expected_outputs: list[dict[str, Any]] = field(default_factory=list)
    allowed_fs_globs: list[str] = field(default_factory=list)
    allowed_egress_domains: list[str] = field(default_factory=list)
    max_wall_ms: int = 5000
    max_memory_bytes: int = 128 * 1024 * 1024


@dataclass
class GenerateToolResult:
    tool: Tool
    tests_passed: int
    endpoint: str | None = None
    verdict: ChallengerVerdict | None = None


MAX_TOOL_NAME_LENGTH = 64


def _validate_request(name: str, description: str) -> None:
    """Validate tool request parameters before prompt construction."""
    if not (1 <= len(name) <= MAX_TOOL_NAME_LENGTH):
        raise ToolGenerationError(f"Tool name must be 1-{MAX_TOOL_NAME_LENGTH} characters")
    if not re.fullmatch(r"^[a-z][a-z0-9_]*$", name):
        raise ToolGenerationError(
            f"Tool name must match ^[a-z][a-z0-9_]{{0,{MAX_TOOL_NAME_LENGTH - 1}}}$: got '{name}'"
        )
    if len(description) > 500:
        raise ToolGenerationError("Description exceeds 500-character limit")


def _validate_code(code: str) -> None:
    """AST-validate generated tool code: require `def solve`, deny dangerous imports."""
    try:
        tree = ast.parse(code)
    except SyntaxError as exc:
        raise ToolGenerationError(f"Generated code has syntax error: {exc}") from exc

    has_solve = any(isinstance(node, ast.FunctionDef) and node.name == "solve" for node in ast.walk(tree))
    if not has_solve:
        raise ToolGenerationError("Generated code must contain a top-level function `def solve(...)`")

    dangerous_names = {
        "subprocess",
        "socket",
        "ctypes",
        "eval",
        "exec",
        "compile",
        "__import__",
        "os",
        "importlib",
        "builtins",
        "__builtins__",
        "getattr",
        "setattr",
        "delattr",
        "globals",
        "locals",
        "vars",
    }
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root_name = alias.name.split(".")[0]
                if alias.name in dangerous_names or root_name in dangerous_names:
                    raise ToolGenerationError(f"Dangerous import detected: {alias.name}")
        if isinstance(node, ast.ImportFrom):
            if node.module and node.module.split(".")[0] in dangerous_names:
                raise ToolGenerationError(f"Dangerous import from detected: {node.module}")
        if isinstance(node, ast.Name) and node.id in dangerous_names:
            raise ToolGenerationError(f"Dangerous name detected: {node.id}")


def _build_prompt_safe(request: ToolSpecRequest) -> str:
    """Build the LLM prompt with delimiters and untrusted-data discipline."""
    parts = [
        "You are NEXUS, a self-evolving AI. Write a complete, self-contained",
        "Python function `solve(input_data: dict) -> dict` that solves the",
        "following problem. Return ONLY the code, no markdown fences, no",
        "explanations.\n\n",
        "--- PROBLEM ---\n",
        request.problem_statement,
        "\n\n--- NAME ---\n",
        request.name,
        "\n\n--- DESCRIPTION ---\n",
        request.description,
    ]
    if request.requirements:
        parts.append("\n\n--- REQUIRED PACKAGES ---\n" + ", ".join(request.requirements))
    if request.input_examples:
        parts.append("\n\n--- EXAMPLE INPUTS ---\n" + str(request.input_examples))
    if request.expected_outputs:
        parts.append("\n\n--- EXPECTED OUTPUTS ---\n" + str(request.expected_outputs))
    parts.append("\n\n--- OUTPUT ---\n")
    return "".join(parts)


class GenerateToolUseCase:
    """Write, test, deploy, and register a brand-new tool."""

    def __init__(
        self,
        llm: LLMProvider,
        sandbox: Sandbox,
        registry: ToolRegistry,
        executor: ToolExecutor,
        deployer: DeploymentProvider | None = None,
        lineage: SkillLineageLedger | None = None,
    ) -> None:
        self._llm = llm
        self._sandbox = sandbox
        self._registry = registry
        self._executor = executor
        self._deployer = deployer
        self._lineage = lineage or SkillLineageLedger()

    @property
    def lineage(self) -> SkillLineageLedger:
        return self._lineage

    async def execute(
        self,
        request: ToolSpecRequest,
        deploy: bool = True,
        *,
        manifest: CapabilityManifest | None = None,
    ) -> GenerateToolResult:
        # --- 1. Generate the Python source ---
        code = await self._write_tool(request)

        # --- 1b. Fail-closed CapabilityManifest + Challenger Gate ---
        cap_manifest = manifest or CapabilityManifest(
            tool_name=request.name,
            allowed_fs_globs=tuple(request.allowed_fs_globs),
            allowed_egress_domains=tuple(request.allowed_egress_domains),
            max_wall_ms=request.max_wall_ms,
            max_memory_bytes=request.max_memory_bytes,
            allow_subprocess=False,
        )
        verdict = run_challenger_gate(code, cap_manifest)
        if not verdict.approved:
            detail = {
                "error": "challenger_gate_rejected",
                "tool_name": request.name,
                "verdict": verdict.as_dict(),
                "manifest": cap_manifest.as_dict(),
            }
            raise ToolGenerationError(f"Challenger Gate rejected '{request.name}': {detail}")

        # Infer schemas from the examples if none given
        input_schema = self._infer_schema(request.input_examples)
        output_schema = self._infer_schema(request.expected_outputs)

        tool = Tool(
            name=request.name,
            description=request.description,
            code=code,
            input_schema=input_schema,
            output_schema=output_schema,
            status=ToolStatus.TESTING,
            is_self_generated=True,
        )

        # --- 2. Test against examples in the sandbox ---
        passed = 0
        if request.input_examples and request.expected_outputs:
            for inp, expected in zip(request.input_examples, request.expected_outputs):
                result = await self._sandbox.run(code, inputs=inp, timeout=30)
                if result.get("error") is None:
                    actual = result.get("result")
                    if actual != expected and str(actual) != str(expected):
                        break
                    passed += 1
                else:
                    break
            if passed < min(len(request.input_examples), len(request.expected_outputs)):
                tool.status = ToolStatus.FAILED
                raise ToolGenerationError(
                    f"Tool '{request.name}' failed example verification ({passed} passed)"
                )
        elif request.input_examples:
            for inp in request.input_examples:
                result = await self._sandbox.run(code, inputs=inp, timeout=30)
                if result.get("error") is None:
                    passed += 1
                else:
                    break
            if passed == 0:
                tool.status = ToolStatus.FAILED
                raise ToolGenerationError(f"Tool '{request.name}' failed all tests")

        # --- 3. Deploy (optional) ---
        endpoint = None
        if deploy and self._deployer is not None:
            info = await self._deployer.deploy(
                DeploymentRequest(
                    tool_id=tool.id,
                    name=tool.name,
                    code=code,
                    requirements=request.requirements,
                    auto_scale=True,
                )
            )
            endpoint = info.endpoint
            tool.endpoint = endpoint
            tool.deployment = info.__dict__

        # --- 4. Register + record evolutionary lineage ---
        tool.status = ToolStatus.DEPLOYED if endpoint else ToolStatus.READY
        await self._registry.register(tool)
        self._lineage.register(tool.id, version="1.0.0")

        return GenerateToolResult(tool=tool, tests_passed=passed, endpoint=endpoint, verdict=verdict)

    async def _write_tool(self, request: ToolSpecRequest) -> str:
        """Ask the LLM to author the tool's implementation."""
        _validate_request(request.name, request.description)
        prompt = _build_prompt_safe(request)
        code = await self._llm.complete(
            [{"role": "system", "content": prompt}, {"role": "user", "content": "Generate the tool code."}],
            temperature=0.2,
        )
        if "```" in code:
            parts = code.split("```")
            code = parts[1] if len(parts) > 1 else code
            if code.startswith("python"):
                code = code[len("python") :].lstrip()
        _validate_code(code)
        return code

    def _infer_schema(self, examples: list[dict[str, Any]]) -> JSONSchema:
        """Build a loose JSON schema from example payloads."""
        properties = {}
        for example in examples:
            for key, value in example.items():
                properties[key] = {"type": _python_type_to_json_type(value)}
        return JSONSchema(type="object", properties=properties, required=list(properties.keys()))


def _python_type_to_json_type(value: Any) -> str:
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, int):
        return "integer"
    if isinstance(value, float):
        return "number"
    if isinstance(value, str):
        return "string"
    if isinstance(value, list):
        return "array"
    if isinstance(value, dict):
        return "object"
    return "string"
