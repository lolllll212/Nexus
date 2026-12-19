"""NexusScript AST nodes, source spans, and VM/compiler error hierarchy.

Pure Python standard library only (zero external or outer-layer imports).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True, slots=True)
class Span:
    """1-based source location."""

    line: int
    col: int


class NexusScriptError(Exception):
    """Base error for all NexusScript compilation and execution failures."""


class CompileError(NexusScriptError):
    """Syntax, scope, or bytecode compilation error."""

    def __init__(self, message: str, span: Span | None = None) -> None:
        self.span = span
        prefix = f"line {span.line}:{span.col}: " if span is not None else ""
        super().__init__(f"{prefix}{message}")


class VmTrap(NexusScriptError):
    """Runtime trap raised by the deterministic NexusScript VM."""


class FuelExhaustedError(VmTrap):
    """Raised when a script exhausts its instruction fuel budget."""


class CapabilityViolationError(VmTrap):
    """Raised when a script invokes a host tool outside its CapabilityGrant."""


class ResourceLimitError(VmTrap):
    """Raised when stack depth, call depth, or heap item budget is exceeded."""


# ── Expressions ─────────────────────────────────────────────────────────────


@dataclass(frozen=True, slots=True)
class Expr:
    span: Span


@dataclass(frozen=True, slots=True)
class Literal(Expr):
    value: Any


@dataclass(frozen=True, slots=True)
class Ident(Expr):
    name: str


@dataclass(frozen=True, slots=True)
class UnaryOp(Expr):
    op: str
    operand: Expr


@dataclass(frozen=True, slots=True)
class BinaryOp(Expr):
    op: str
    left: Expr
    right: Expr


@dataclass(frozen=True, slots=True)
class CallExpr(Expr):
    callee: Expr
    args: tuple[Expr, ...]


@dataclass(frozen=True, slots=True)
class IndexExpr(Expr):
    target: Expr
    index: Expr


@dataclass(frozen=True, slots=True)
class MemberExpr(Expr):
    target: Expr
    name: str


@dataclass(frozen=True, slots=True)
class ArrayLit(Expr):
    elements: tuple[Expr, ...]


@dataclass(frozen=True, slots=True)
class MapLit(Expr):
    entries: tuple[tuple[str, Expr], ...]


# ── Statements ──────────────────────────────────────────────────────────────


@dataclass(frozen=True, slots=True)
class Stmt:
    span: Span


@dataclass(frozen=True, slots=True)
class LetStmt(Stmt):
    name: str
    value: Expr


@dataclass(frozen=True, slots=True)
class AssignStmt(Stmt):
    name: str
    value: Expr


@dataclass(frozen=True, slots=True)
class FnDecl(Stmt):
    name: str
    params: tuple[str, ...]
    body: tuple[Stmt, ...]


@dataclass(frozen=True, slots=True)
class ReturnStmt(Stmt):
    value: Expr | None


@dataclass(frozen=True, slots=True)
class IfStmt(Stmt):
    condition: Expr
    then_body: tuple[Stmt, ...]
    else_body: tuple[Stmt, ...]


@dataclass(frozen=True, slots=True)
class WhileStmt(Stmt):
    condition: Expr
    body: tuple[Stmt, ...]


@dataclass(frozen=True, slots=True)
class ForEachStmt(Stmt):
    var_name: str
    iterable: Expr
    body: tuple[Stmt, ...]


@dataclass(frozen=True, slots=True)
class ExprStmt(Stmt):
    expr: Expr


@dataclass(frozen=True, slots=True)
class Program:
    body: tuple[Stmt, ...]
