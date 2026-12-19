"""
GoalCheckRunner - executes executable checks for autonomous goal progress.

This replaces LLM judgment with executable verification:
- verifier: pytest test IDs, script paths, tool calls that return pass/fail
- metric: SQL queries, PromQL, log aggregation that return numeric values
- gate: predicate functions, threshold checks, policy evaluations
"""

from __future__ import annotations

import asyncio
import json
import time
from dataclasses import dataclass
from typing import Protocol

from nexus.domain.entities.goal import CheckResult, Goal, GoalCheck
from nexus.domain.ports.execution import ToolExecutor
from nexus.domain.ports.goal_check import GoalCheckRunnerPort
from nexus.domain.ports.sandbox import Sandbox


class SandboxExecutor(Protocol):
    """Minimal sandbox interface for running checks."""

    async def run(self, code: str, timeout: float = 30.0) -> tuple[int, str, str]: ...


@dataclass
class VerifierResult:
    """Result of a verifier check."""

    passed: bool
    score: float  # 0.0 - 1.0
    evidence: str


class GoalCheckRunnerUseCase(GoalCheckRunnerPort):
    """
    Runs executable goal checks in a sandbox.

    Check kinds:
    - verifier: pytest test, script, or tool call that returns pass/fail
    - metric: SQL, PromQL, or tool call that returns a numeric value
    - gate: predicate function or policy check that returns boolean
    """

    def __init__(
        self,
        sandbox: Sandbox,
        tool_executor: ToolExecutor | None = None,
    ) -> None:
        self._sandbox = sandbox
        self._tool_executor = tool_executor

    async def run_check(self, check: GoalCheck, goal: Goal, tenant_id: str) -> CheckResult:
        """Execute a single check based on its kind."""
        start = time.time()

        try:
            if check.kind == "verifier":
                result = await self._run_verifier(check, goal, tenant_id)
            elif check.kind == "metric":
                result = await self._run_metric(check, goal, tenant_id)
            elif check.kind == "gate":
                result = await self._run_gate(check, goal, tenant_id)
            else:
                raise ValueError(f"Unknown check kind: {check.kind}")

            evidence_ref = f"check_{check.kind}_{goal.id}_{int(start * 1000)}"

            return CheckResult(
                check=check,
                observed=result.score,
                passed=result.passed,
                evidence_ref=evidence_ref,
            )

        except Exception:
            # Check execution failure = not passed, score 0
            return CheckResult(
                check=check,
                observed=0.0,
                passed=False,
                evidence_ref=f"check_error_{goal.id}_{int(start * 1000)}",
            )

    async def _run_verifier(self, check: GoalCheck, goal: Goal, tenant_id: str) -> VerifierResult:
        """
        Run a verifier check. Spec formats:
        - pytest: "pytest::test_module::test_function"
        - script: "script::path/to/script.py"
        - tool: "tool::tool_name::args_json"
        - shell: "shell::command"
        """
        spec = check.spec.strip()

        if spec.startswith("pytest::"):
            return await self._run_pytest(spec[8:])
        elif spec.startswith("script::"):
            return await self._run_script(spec[8:])
        elif spec.startswith("tool::"):
            return await self._run_tool(spec[6:], tenant_id)
        elif spec.startswith("shell::"):
            return await self._run_shell(spec[7:])
        else:
            # Default: treat as pytest
            return await self._run_pytest(spec)

    async def _run_pytest(self, test_path: str) -> VerifierResult:
        """Run a pytest test and return pass/fail."""
        try:
            proc = await asyncio.create_subprocess_exec(
                "python",
                "-m",
                "pytest",
                test_path,
                "-v",
                "--tb=short",
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd="C:/Users/ashut/nexus",  # TODO: make configurable
            )
            stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=60.0)

            passed = proc.returncode == 0
            output = stdout.decode() + stderr.decode()

            # Extract score from pytest output if possible
            score = 1.0 if passed else 0.0

            return VerifierResult(passed=passed, score=score, evidence=output[:2000])

        except asyncio.TimeoutError:
            return VerifierResult(passed=False, score=0.0, evidence="pytest timeout")
        except Exception as e:
            return VerifierResult(passed=False, score=0.0, evidence=f"pytest error: {e}")

    async def _run_script(self, script_path: str) -> VerifierResult:
        """Run a Python script and check exit code."""
        try:
            proc = await asyncio.create_subprocess_exec(
                "python",
                script_path,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd="C:/Users/ashut/nexus",
            )
            stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=60.0)

            passed = proc.returncode == 0
            output = stdout.decode() + stderr.decode()

            return VerifierResult(passed=passed, score=1.0 if passed else 0.0, evidence=output[:2000])

        except asyncio.TimeoutError:
            return VerifierResult(passed=False, score=0.0, evidence="script timeout")
        except Exception as e:
            return VerifierResult(passed=False, score=0.0, evidence=f"script error: {e}")

    async def _run_tool(self, spec: str, tenant_id: str) -> VerifierResult:
        """Run a tool via the tool executor."""
        if self._tool_executor is None:
            return VerifierResult(passed=False, score=0.0, evidence="no tool executor")

        try:
            # Parse: "tool_name::json_args"
            parts = spec.split("::", 1)
            tool_name = parts[0]
            args = json.loads(parts[1]) if len(parts) > 1 else {}

            # Execute tool
            result = await self._tool_executor.execute(tool_name, args)

            # Tool result interpretation: success = passed, extract numeric if possible
            passed = not getattr(result, "error", None)
            score = 1.0 if passed else 0.0

            evidence = str(result)[:2000]
            return VerifierResult(passed=passed, score=score, evidence=evidence)

        except Exception as e:
            return VerifierResult(passed=False, score=0.0, evidence=f"tool error: {e}")

    async def _run_shell(self, command: str) -> VerifierResult:
        """Run a shell command."""
        try:
            proc = await asyncio.create_subprocess_shell(
                command,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd="C:/Users/ashut/nexus",
            )
            stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=60.0)

            passed = proc.returncode == 0
            output = stdout.decode() + stderr.decode()

            return VerifierResult(passed=passed, score=1.0 if passed else 0.0, evidence=output[:2000])

        except asyncio.TimeoutError:
            return VerifierResult(passed=False, score=0.0, evidence="shell timeout")
        except Exception as e:
            return VerifierResult(passed=False, score=0.0, evidence=f"shell error: {e}")

    async def _run_metric(self, check: GoalCheck, goal: Goal, tenant_id: str) -> VerifierResult:
        """
        Run a metric check. Spec formats:
        - sql: "sql::query::connection_name"
        - promql: "promql::query"
        - tool: "tool::tool_name::args_json" (returns numeric)
        - python: "python::expression" (evaluated in sandbox)
        """
        spec = check.spec.strip()

        if spec.startswith("sql::"):
            return await self._run_sql_metric(spec[5:])
        elif spec.startswith("promql::"):
            return await self._run_promql_metric(spec[8:])
        elif spec.startswith("tool::"):
            result = await self._run_tool(spec[6:], tenant_id)
            # Try to extract numeric from tool result
            try:
                score = float(result.evidence.strip())
                passed = score >= check.target
                return VerifierResult(
                    passed=passed, score=min(max(score, 0.0), 1.0), evidence=result.evidence
                )
            except ValueError:
                return VerifierResult(
                    passed=False, score=0.0, evidence=f"tool returned non-numeric: {result.evidence}"
                )
        elif spec.startswith("python::"):
            return await self._run_python_metric(spec[8:])
        else:
            return VerifierResult(passed=False, score=0.0, evidence=f"unknown metric spec: {spec}")

    async def _run_sql_metric(self, spec: str) -> VerifierResult:
        """Run SQL query and return numeric result."""
        # TODO: implement with actual DB connection
        return VerifierResult(passed=False, score=0.0, evidence="SQL metrics not yet implemented")

    async def _run_promql_metric(self, query: str) -> VerifierResult:
        """Run PromQL query and return numeric result."""
        # TODO: implement with Prometheus client
        return VerifierResult(passed=False, score=0.0, evidence="PromQL metrics not yet implemented")

    async def _run_python_metric(self, expression: str) -> VerifierResult:
        """Evaluate a Python expression in the sandbox."""
        try:
            # This is a placeholder - real implementation would use sandbox
            return VerifierResult(passed=False, score=0.0, evidence="Python metrics need sandbox integration")
        except Exception as e:
            return VerifierResult(passed=False, score=0.0, evidence=f"python metric error: {e}")

    async def _run_gate(self, check: GoalCheck, goal: Goal, tenant_id: str) -> VerifierResult:
        """
        Run a gate check. Spec formats:
        - predicate: "predicate::python_expression" (evaluates to bool)
        - policy: "policy::policy_name"
        - budget: "budget::max_spend_pct"
        """
        spec = check.spec.strip()

        if spec.startswith("predicate::"):
            expr = spec[11:]
            try:
                # Evaluate in sandbox
                # For now, simple eval with restricted globals
                result = eval(expr, {"__builtins__": {}}, {"goal": goal, "tenant_id": tenant_id})
                passed = bool(result)
                return VerifierResult(
                    passed=passed, score=1.0 if passed else 0.0, evidence=f"predicate={expr} result={result}"
                )
            except Exception as e:
                return VerifierResult(passed=False, score=0.0, evidence=f"predicate error: {e}")

        elif spec.startswith("policy::"):
            # TODO: integrate with policy store
            return VerifierResult(passed=False, score=0.0, evidence="policy gates not yet implemented")

        elif spec.startswith("budget::"):
            try:
                max_pct = float(spec[8:])
                spent_pct = goal.budget_spent / max(goal.budget_units, 1)
                passed = spent_pct <= max_pct
                return VerifierResult(
                    passed=passed, score=1.0 - spent_pct, evidence=f"budget {spent_pct:.0%} <= {max_pct:.0%}"
                )
            except ValueError:
                return VerifierResult(passed=False, score=0.0, evidence=f"invalid budget spec: {spec}")

        else:
            return VerifierResult(passed=False, score=0.0, evidence=f"unknown gate spec: {spec}")


class GoalCheckSuiteRunnerUseCase:
    """Runs all checks for a goal and aggregates results."""

    def __init__(self, runner: GoalCheckRunnerPort) -> None:
        self._runner = runner

    async def run_all_checks(self, goal: Goal, tenant_id: str) -> tuple[CheckResult, ...]:
        """Run all declared checks for a goal sequentially."""
        if not goal.checks:
            return ()

        results = []
        for check in goal.checks:
            result = await self._runner.run_check(check, goal, tenant_id)
            results.append(result)

        return tuple(results)

    def compute_progress(self, goal: Goal, results: tuple[CheckResult, ...]) -> float:
        """Compute weighted progress from check results."""
        if not results:
            return 0.0

        total_weight = sum(r.check.weight for r in results)
        if total_weight == 0:
            return 0.0

        weighted_score = sum(r.observed * r.check.weight for r in results)
        return min(max(weighted_score / total_weight, 0.0), 1.0)

    def compute_forecast_residual(self, goal: Goal, results: tuple[CheckResult, ...]) -> float:
        """Compute how far observed deviates from forecast."""
        if not results or not goal.checks:
            return 0.0

        # For simplicity, compare aggregate progress to aggregate forecast at this step
        eval_step = len([e for e in goal.history if e.kind == "evaluated"]) + 1
        forecast_values = []

        for check in goal.checks:
            if check.forecast and eval_step <= len(check.forecast):
                forecast_values.append(check.forecast[eval_step - 1])

        if not forecast_values:
            return 0.0

        expected = sum(f * c.weight for f, c in zip(forecast_values, goal.checks)) / sum(
            c.weight for c in goal.checks
        )
        actual = self.compute_progress(goal, results)

        return actual - expected  # positive = ahead, negative = behind
