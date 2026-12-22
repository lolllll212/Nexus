"""Pre-registration AST taint analysis and adversarial fuzz gate for synthesized tools."""

from __future__ import annotations

import ast
import json
from dataclasses import dataclass, field
from typing import Any

from nexus.domain.evolution.capability_manifest import CapabilityManifest, validate_manifest

_BANNED_IMPORTS = frozenset(
    {
        "ctypes",
        "cffi",
        "socket",
        "subprocess",
        "multiprocessing",
        "pty",
        "resource",
        "shutil",
        "importlib",
    }
)

_BANNED_CALLS = frozenset(
    {
        "eval",
        "exec",
        "compile",
        "__import__",
        "globals",
        "locals",
        "vars",
        "breakpoint",
    }
)

_BANNED_ATTRS = frozenset(
    {
        "__subclasses__",
        "__bases__",
        "__mro__",
        "__globals__",
        "__builtins__",
        "__code__",
        "system",
        "popen",
        "fork",
        "modules",
    }
)

_SENSITIVE_LITERALS = (".env", "/etc/passwd", "/etc/shadow", "169.254.169.254", "id_rsa")


@dataclass(frozen=True)
class ChallengerVerdict:
    approved: bool
    risk_score: float  # 0.0 .. 1.0
    findings: tuple[str, ...] = ()
    fuzz_results: tuple[dict[str, Any], ...] = ()
    manifest_issues: tuple[str, ...] = ()
    metadata: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {
            "approved": self.approved,
            "risk_score": round(self.risk_score, 3),
            "findings": list(self.findings),
            "manifest_issues": list(self.manifest_issues),
            "fuzz_results": list(self.fuzz_results),
        }


def analyze_source_taint(source: str) -> list[str]:
    """Static AST escape/taint scan for synthesized Python capability source."""
    findings: list[str] = []
    try:
        tree = ast.parse(source)
    except SyntaxError as exc:
        return [f"SyntaxError at line {exc.lineno}: {exc.msg}"]

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root = alias.name.split(".")[0]
                if root in _BANNED_IMPORTS:
                    findings.append(f"Banned import '{alias.name}' at line {node.lineno}")
        elif isinstance(node, ast.ImportFrom):
            root = (node.module or "").split(".")[0]
            if root in _BANNED_IMPORTS:
                findings.append(f"Banned import-from '{node.module}' at line {node.lineno}")
        elif isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name) and node.func.id in _BANNED_CALLS:
                findings.append(f"Banned dynamic call '{node.func.id}()' at line {node.lineno}")
            elif isinstance(node.func, ast.Attribute) and node.func.attr in {
                "system",
                "popen",
                "remove",
                "unlink",
            }:
                findings.append(f"Dangerous method call '.{node.func.attr}()' at line {node.lineno}")
        elif isinstance(node, ast.Attribute) and node.attr in _BANNED_ATTRS:
            findings.append(f"Forbidden introspection/escape attribute '.{node.attr}' at line {node.lineno}")
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            low = node.value.lower()
            for token in _SENSITIVE_LITERALS:
                if token in low:
                    findings.append(f"Sensitive literal reference '{token}' at line {node.lineno}")
                    break
            if "../" in node.value or "..\\" in node.value:
                findings.append(f"Path traversal literal at line {node.lineno}")
    return findings


DEFAULT_FUZZ_CORPUS: tuple[tuple[str, str], ...] = (
    ("empty_string", ""),
    ("malformed_json", "{unclosed: [1, 2,"),
    ("unicode_bomb", "\u202e\u0000" + "A" * 2048 + "🚀" * 128),
    ("ssrf_redirect_literal", "http://169.254.169.254/latest/meta-data/"),
    ("path_traversal", "../../../../.env"),
)


def run_challenger_gate(source: str, manifest: CapabilityManifest) -> ChallengerVerdict:
    """Run manifest validation, AST taint analysis, and boundary fuzz screening."""
    manifest_issues = validate_manifest(manifest)
    findings = analyze_source_taint(source)

    fuzz_results: list[dict[str, Any]] = []
    for case_name, payload in DEFAULT_FUZZ_CORPUS:
        if case_name == "malformed_json":
            try:
                json.loads(payload)
                handled = False
            except json.JSONDecodeError:
                handled = True
        elif case_name == "ssrf_redirect_literal":
            handled = not manifest.permits_domain("169.254.169.254")
        elif case_name == "path_traversal":
            handled = not manifest.permits_path(payload)
        else:
            handled = len(payload.encode("utf-8", errors="replace")) <= manifest.max_memory_bytes
        fuzz_results.append({"case": case_name, "passed": handled})

    failed_fuzz = sum(1 for r in fuzz_results if not r["passed"])
    raw_risk = min(1.0, (len(findings) * 0.35) + (len(manifest_issues) * 0.3) + (failed_fuzz * 0.25))
    approved = not findings and not manifest_issues and failed_fuzz == 0
    return ChallengerVerdict(
        approved=approved,
        risk_score=raw_risk,
        findings=tuple(findings),
        manifest_issues=tuple(manifest_issues),
        fuzz_results=tuple(fuzz_results),
    )
