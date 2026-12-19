"""Single-pass AST → stack bytecode compiler, `.nxb` codec, and disassembler."""

from __future__ import annotations

import hashlib
import json
import struct
from dataclasses import dataclass
from enum import IntEnum
from typing import Any

from nexus.domain.nexus_script.ast_nodes import (
    ArrayLit,
    AssignStmt,
    BinaryOp,
    CallExpr,
    CompileError,
    Expr,
    ExprStmt,
    FnDecl,
    ForEachStmt,
    Ident,
    IfStmt,
    IndexExpr,
    LetStmt,
    Literal,
    MapLit,
    MemberExpr,
    Program,
    ReturnStmt,
    Span,
    Stmt,
    UnaryOp,
    WhileStmt,
)
from nexus.domain.nexus_script.parser import parse_source

NXB_MAGIC = b"NXSB"
NXB_VERSION = 1
_HEADER_STRUCT = struct.Struct(">4sB32sI")


class OpCode(IntEnum):
    CONST = 1
    LOAD_LOCAL = 2
    STORE_LOCAL = 3
    LOAD_GLOBAL = 4
    POP = 5
    DUP = 6
    ADD = 10
    SUB = 11
    MUL = 12
    DIV = 13
    MOD = 14
    NEG = 15
    NOT = 16
    EQ = 20
    NE = 21
    LT = 22
    LE = 23
    GT = 24
    GE = 25
    BUILD_LIST = 30
    BUILD_MAP = 31
    INDEX_GET = 32
    JUMP = 40
    JUMP_IF_FALSE = 41
    CALL = 50
    CALL_TOOL = 51
    RETURN = 52
    HALT = 53


@dataclass(frozen=True, slots=True)
class Instruction:
    op: OpCode
    arg: int = 0
    aux: int = 0
    line: int = 0


@dataclass(frozen=True, slots=True)
class CompiledFunction:
    name: str
    params: tuple[str, ...]
    local_count: int
    code: tuple[Instruction, ...]


@dataclass(frozen=True, slots=True)
class CompiledProgram:
    constants: tuple[Any, ...]
    functions: tuple[CompiledFunction, ...]
    main: CompiledFunction
    required_tools: tuple[str, ...]
    bytecode_hash: str


class _FnBuilder:
    def __init__(self, name: str, params: tuple[str, ...], is_top_level: bool) -> None:
        self.name = name
        self.params = params
        self.is_top_level = is_top_level
        self.locals: dict[str, int] = {p: i for i, p in enumerate(params)}
        self.local_count = len(params)
        self.code: list[Instruction] = []

    def alloc_local(self, name: str) -> int:
        slot = self.local_count
        self.local_count += 1
        self.locals[name] = slot
        return slot

    def emit(self, op: OpCode, arg: int = 0, aux: int = 0, line: int = 0) -> int:
        idx = len(self.code)
        self.code.append(Instruction(op=op, arg=arg, aux=aux, line=line))
        return idx

    def patch(self, idx: int, target: int) -> None:
        ins = self.code[idx]
        self.code[idx] = Instruction(op=ins.op, arg=target, aux=ins.aux, line=ins.line)

    def freeze(self) -> CompiledFunction:
        return CompiledFunction(
            name=self.name,
            params=self.params,
            local_count=self.local_count,
            code=tuple(self.code),
        )


_BINARY_OPS: dict[str, OpCode] = {
    "+": OpCode.ADD,
    "-": OpCode.SUB,
    "*": OpCode.MUL,
    "/": OpCode.DIV,
    "%": OpCode.MOD,
    "==": OpCode.EQ,
    "!=": OpCode.NE,
    "<": OpCode.LT,
    "<=": OpCode.LE,
    ">": OpCode.GT,
    ">=": OpCode.GE,
}


class _Compiler:
    def __init__(self) -> None:
        self._constants: list[Any] = []
        self._const_index: dict[str, int] = {}
        self._functions: list[CompiledFunction] = []
        self._fn_names: set[str] = set()
        self._required_tools: set[str] = set()
        self._loop_uid = 0

    def _const(self, value: Any) -> int:
        key = json.dumps([type(value).__name__, value], sort_keys=True)
        existing = self._const_index.get(key)
        if existing is not None:
            return existing
        idx = len(self._constants)
        self._constants.append(value)
        self._const_index[key] = idx
        return idx

    def compile(self, program: Program) -> CompiledProgram:
        # Hoist top-level function declarations so mutual recursion works cleanly.
        for stmt in program.body:
            if isinstance(stmt, FnDecl):
                if stmt.name in self._fn_names:
                    raise CompileError(f"duplicate function declaration {stmt.name!r}", stmt.span)
                self._fn_names.add(stmt.name)

        for stmt in program.body:
            if isinstance(stmt, FnDecl):
                self._compile_fn(stmt)

        main_b = _FnBuilder(name="<main>", params=(), is_top_level=True)
        last_was_expr = False
        for stmt in program.body:
            if isinstance(stmt, FnDecl):
                continue
            if isinstance(stmt, ExprStmt):
                self._compile_expr(main_b, stmt.expr)
                last_was_expr = True
            else:
                if last_was_expr:
                    main_b.emit(OpCode.POP, line=stmt.span.line)
                    last_was_expr = False
                self._compile_stmt(main_b, stmt)

        if not last_was_expr:
            main_b.emit(OpCode.CONST, self._const(None))
        main_b.emit(OpCode.HALT)

        main_fn = main_b.freeze()
        functions = tuple(self._functions)
        constants = tuple(self._constants)
        required_tools = tuple(sorted(self._required_tools))
        payload = _canonical_payload(constants, functions, main_fn, required_tools)
        digest = hashlib.sha256(payload).hexdigest()
        return CompiledProgram(
            constants=constants,
            functions=functions,
            main=main_fn,
            required_tools=required_tools,
            bytecode_hash=digest,
        )

    def _compile_fn(self, decl: FnDecl) -> None:
        if len(decl.params) != len(set(decl.params)):
            raise CompileError(f"duplicate parameter name in function {decl.name!r}", decl.span)
        b = _FnBuilder(name=decl.name, params=decl.params, is_top_level=False)
        for stmt in decl.body:
            self._compile_stmt(b, stmt)
        b.emit(OpCode.CONST, self._const(None), line=decl.span.line)
        b.emit(OpCode.RETURN, line=decl.span.line)
        self._functions.append(b.freeze())

    def _compile_block(self, b: _FnBuilder, stmts: tuple[Stmt, ...]) -> None:
        for stmt in stmts:
            self._compile_stmt(b, stmt)

    def _compile_stmt(self, b: _FnBuilder, stmt: Stmt) -> None:
        line = stmt.span.line
        if isinstance(stmt, FnDecl):
            raise CompileError("nested function declarations are not supported", stmt.span)
        if isinstance(stmt, LetStmt):
            self._compile_expr(b, stmt.value)
            slot = b.locals.get(stmt.name)
            if slot is None:
                slot = b.alloc_local(stmt.name)
            b.emit(OpCode.STORE_LOCAL, slot, line=line)
            return
        if isinstance(stmt, AssignStmt):
            slot = b.locals.get(stmt.name)
            if slot is None:
                raise CompileError(f"cannot assign to undeclared variable {stmt.name!r}", stmt.span)
            self._compile_expr(b, stmt.value)
            b.emit(OpCode.STORE_LOCAL, slot, line=line)
            return
        if isinstance(stmt, ReturnStmt):
            if b.is_top_level:
                if stmt.value is not None:
                    self._compile_expr(b, stmt.value)
                else:
                    b.emit(OpCode.CONST, self._const(None), line=line)
                b.emit(OpCode.HALT, line=line)
                return
            if stmt.value is not None:
                self._compile_expr(b, stmt.value)
            else:
                b.emit(OpCode.CONST, self._const(None), line=line)
            b.emit(OpCode.RETURN, line=line)
            return
        if isinstance(stmt, ExprStmt):
            self._compile_expr(b, stmt.expr)
            b.emit(OpCode.POP, line=line)
            return
        if isinstance(stmt, IfStmt):
            self._compile_expr(b, stmt.condition)
            jmp_else = b.emit(OpCode.JUMP_IF_FALSE, 0, line=line)
            self._compile_block(b, stmt.then_body)
            if stmt.else_body:
                jmp_end = b.emit(OpCode.JUMP, 0, line=line)
                b.patch(jmp_else, len(b.code))
                self._compile_block(b, stmt.else_body)
                b.patch(jmp_end, len(b.code))
            else:
                b.patch(jmp_else, len(b.code))
            return
        if isinstance(stmt, WhileStmt):
            loop_start = len(b.code)
            self._compile_expr(b, stmt.condition)
            jmp_exit = b.emit(OpCode.JUMP_IF_FALSE, 0, line=line)
            self._compile_block(b, stmt.body)
            b.emit(OpCode.JUMP, loop_start, line=line)
            b.patch(jmp_exit, len(b.code))
            return
        if isinstance(stmt, ForEachStmt):
            uid = self._loop_uid
            self._loop_uid += 1
            iter_slot = b.alloc_local(f"$iter_{uid}")
            idx_slot = b.alloc_local(f"$idx_{uid}")
            var_slot = b.locals.get(stmt.var_name)
            if var_slot is None:
                var_slot = b.alloc_local(stmt.var_name)

            self._compile_expr(b, stmt.iterable)
            b.emit(OpCode.STORE_LOCAL, iter_slot, line=line)
            b.emit(OpCode.CONST, self._const(0), line=line)
            b.emit(OpCode.STORE_LOCAL, idx_slot, line=line)

            loop_start = len(b.code)
            b.emit(OpCode.LOAD_LOCAL, idx_slot, line=line)
            b.emit(OpCode.LOAD_GLOBAL, self._const("len"), line=line)
            b.emit(OpCode.LOAD_LOCAL, iter_slot, line=line)
            b.emit(OpCode.CALL, 1, line=line)
            b.emit(OpCode.LT, line=line)
            jmp_exit = b.emit(OpCode.JUMP_IF_FALSE, 0, line=line)

            b.emit(OpCode.LOAD_LOCAL, iter_slot, line=line)
            b.emit(OpCode.LOAD_LOCAL, idx_slot, line=line)
            b.emit(OpCode.INDEX_GET, line=line)
            b.emit(OpCode.STORE_LOCAL, var_slot, line=line)

            self._compile_block(b, stmt.body)

            b.emit(OpCode.LOAD_LOCAL, idx_slot, line=line)
            b.emit(OpCode.CONST, self._const(1), line=line)
            b.emit(OpCode.ADD, line=line)
            b.emit(OpCode.STORE_LOCAL, idx_slot, line=line)
            b.emit(OpCode.JUMP, loop_start, line=line)
            b.patch(jmp_exit, len(b.code))
            return
        raise CompileError(f"unsupported statement node {type(stmt).__name__}", stmt.span)

    def _compile_expr(self, b: _FnBuilder, expr: Expr) -> None:
        line = expr.span.line
        if isinstance(expr, Literal):
            b.emit(OpCode.CONST, self._const(expr.value), line=line)
            return
        if isinstance(expr, Ident):
            slot = b.locals.get(expr.name)
            if slot is not None:
                b.emit(OpCode.LOAD_LOCAL, slot, line=line)
            else:
                b.emit(OpCode.LOAD_GLOBAL, self._const(expr.name), line=line)
            return
        if isinstance(expr, UnaryOp):
            self._compile_expr(b, expr.operand)
            if expr.op == "-":
                b.emit(OpCode.NEG, line=line)
            elif expr.op == "not":
                b.emit(OpCode.NOT, line=line)
            else:
                raise CompileError(f"unsupported unary operator {expr.op!r}", expr.span)
            return
        if isinstance(expr, BinaryOp):
            if expr.op == "and":
                self._compile_expr(b, expr.left)
                b.emit(OpCode.DUP, line=line)
                jmp_false = b.emit(OpCode.JUMP_IF_FALSE, 0, line=line)
                b.emit(OpCode.POP, line=line)
                self._compile_expr(b, expr.right)
                b.patch(jmp_false, len(b.code))
                return
            if expr.op == "or":
                self._compile_expr(b, expr.left)
                b.emit(OpCode.DUP, line=line)
                jmp_eval_right = b.emit(OpCode.JUMP_IF_FALSE, 0, line=line)
                jmp_end = b.emit(OpCode.JUMP, 0, line=line)
                b.patch(jmp_eval_right, len(b.code))
                b.emit(OpCode.POP, line=line)
                self._compile_expr(b, expr.right)
                b.patch(jmp_end, len(b.code))
                return
            op = _BINARY_OPS.get(expr.op)
            if op is None:
                raise CompileError(f"unsupported binary operator {expr.op!r}", expr.span)
            self._compile_expr(b, expr.left)
            self._compile_expr(b, expr.right)
            b.emit(op, line=line)
            return
        if isinstance(expr, ArrayLit):
            for el in expr.elements:
                self._compile_expr(b, el)
            b.emit(OpCode.BUILD_LIST, len(expr.elements), line=line)
            return
        if isinstance(expr, MapLit):
            for key, val in expr.entries:
                b.emit(OpCode.CONST, self._const(key), line=line)
                self._compile_expr(b, val)
            b.emit(OpCode.BUILD_MAP, len(expr.entries), line=line)
            return
        if isinstance(expr, IndexExpr):
            self._compile_expr(b, expr.target)
            self._compile_expr(b, expr.index)
            b.emit(OpCode.INDEX_GET, line=line)
            return
        if isinstance(expr, MemberExpr):
            self._compile_expr(b, expr.target)
            b.emit(OpCode.CONST, self._const(expr.name), line=line)
            b.emit(OpCode.INDEX_GET, line=line)
            return
        if isinstance(expr, CallExpr):
            # Host tool call sugar: tool.<name>(arg)
            if (
                isinstance(expr.callee, MemberExpr)
                and isinstance(expr.callee.target, Ident)
                and expr.callee.target.name == "tool"
            ):
                tool_name = expr.callee.name
                self._required_tools.add(tool_name)
                if len(expr.args) > 1:
                    raise CompileError(
                        f"tool.{tool_name}() accepts at most one map argument",
                        expr.span,
                    )
                if len(expr.args) == 1:
                    self._compile_expr(b, expr.args[0])
                else:
                    b.emit(OpCode.BUILD_MAP, 0, line=line)
                b.emit(OpCode.CALL_TOOL, self._const(tool_name), 1, line=line)
                return
            self._compile_expr(b, expr.callee)
            for arg in expr.args:
                self._compile_expr(b, arg)
            b.emit(OpCode.CALL, len(expr.args), line=line)
            return
        raise CompileError(f"unsupported expression node {type(expr).__name__}", expr.span)


def _fn_to_dict(fn: CompiledFunction) -> dict[str, Any]:
    return {
        "name": fn.name,
        "params": list(fn.params),
        "local_count": fn.local_count,
        "code": [[int(ins.op), ins.arg, ins.aux, ins.line] for ins in fn.code],
    }


def _fn_from_dict(data: dict[str, Any]) -> CompiledFunction:
    return CompiledFunction(
        name=str(data["name"]),
        params=tuple(str(p) for p in data["params"]),
        local_count=int(data["local_count"]),
        code=tuple(
            Instruction(op=OpCode(row[0]), arg=int(row[1]), aux=int(row[2]), line=int(row[3]))
            for row in data["code"]
        ),
    )


def _canonical_payload(
    constants: tuple[Any, ...],
    functions: tuple[CompiledFunction, ...],
    main: CompiledFunction,
    required_tools: tuple[str, ...],
) -> bytes:
    body = {
        "constants": list(constants),
        "functions": [_fn_to_dict(fn) for fn in functions],
        "main": _fn_to_dict(main),
        "required_tools": list(required_tools),
    }
    return json.dumps(body, sort_keys=True, separators=(",", ":")).encode("utf-8")


def compile_ast(program: Program) -> CompiledProgram:
    """Compile a parsed NexusScript AST to bytecode."""
    return _Compiler().compile(program)


def compile_source(source: str) -> CompiledProgram:
    """Lex, parse, and compile NexusScript source code to bytecode."""
    return compile_ast(parse_source(source))


def encode_nxb(program: CompiledProgram) -> bytes:
    """Serialize a CompiledProgram into a SHA-256 authenticated `.nxb` binary blob."""
    payload = _canonical_payload(program.constants, program.functions, program.main, program.required_tools)
    digest = hashlib.sha256(payload).digest()
    return _HEADER_STRUCT.pack(NXB_MAGIC, NXB_VERSION, digest, len(payload)) + payload


def decode_nxb(blob: bytes) -> CompiledProgram:
    """Deserialize and integrity-check a `.nxb` binary bytecode blob."""
    if len(blob) < _HEADER_STRUCT.size:
        raise CompileError("truncated .nxb header", Span(1, 1))
    magic, version, digest, length = _HEADER_STRUCT.unpack_from(blob, 0)
    if magic != NXB_MAGIC:
        raise CompileError("invalid .nxb magic header", Span(1, 1))
    if version != NXB_VERSION:
        raise CompileError(f"unsupported .nxb bytecode version {version}", Span(1, 1))
    payload = blob[_HEADER_STRUCT.size :]
    if len(payload) != length:
        raise CompileError(".nxb payload length mismatch", Span(1, 1))
    actual_digest = hashlib.sha256(payload).digest()
    if actual_digest != digest:
        raise CompileError(".nxb bytecode integrity check failed", Span(1, 1))
    data = json.loads(payload.decode("utf-8"))
    return CompiledProgram(
        constants=tuple(data["constants"]),
        functions=tuple(_fn_from_dict(fn) for fn in data["functions"]),
        main=_fn_from_dict(data["main"]),
        required_tools=tuple(str(t) for t in data["required_tools"]),
        bytecode_hash=actual_digest.hex(),
    )


def disassemble(program: CompiledProgram) -> str:
    """Render a readable disassembly listing for inspection and auditing."""
    lines: list[str] = [
        f"; NexusScript bytecode v{NXB_VERSION} sha256={program.bytecode_hash[:16]}",
        f"; required_tools={list(program.required_tools)}",
    ]
    for fn in (*program.functions, program.main):
        lines.append(f"\nfn {fn.name}({', '.join(fn.params)}) locals={fn.local_count}:")
        for pc, ins in enumerate(fn.code):
            if ins.op is OpCode.CONST:
                comment = f" ; {program.constants[ins.arg]!r}"
            elif ins.op is OpCode.LOAD_GLOBAL:
                comment = f" ; {program.constants[ins.arg]}"
            elif ins.op is OpCode.CALL_TOOL:
                comment = f" ; tool.{program.constants[ins.arg]}"
            else:
                comment = ""
            lines.append(f"  {pc:04d}  {ins.op.name:<14} {ins.arg:<4} {ins.aux:<2}{comment}")
    return "\n".join(lines)
