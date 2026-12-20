"""NexusScript DSL, bytecode compiler, `.nxb` codec, and capability-metered VM."""

from nexus.domain.nexus_script.ast_nodes import (
    CapabilityViolationError,
    CompileError,
    FuelExhaustedError,
    NexusScriptError,
    Program,
    ResourceLimitError,
    Span,
    VmTrap,
)
from nexus.domain.nexus_script.compiler import (
    NXB_MAGIC,
    NXB_VERSION,
    CompiledFunction,
    CompiledProgram,
    Instruction,
    OpCode,
    compile_ast,
    compile_source,
    decode_nxb,
    disassemble,
    encode_nxb,
)
from nexus.domain.nexus_script.lexer import Token, TokenKind, tokenize
from nexus.domain.nexus_script.parser import parse_source
from nexus.domain.nexus_script.vm import (
    CapabilityGrant,
    ExecutionResult,
    ToolInvoker,
    ToolReplayRecord,
    TraceEntry,
    execute_program,
    replay_program,
)

__all__ = [
    "CapabilityGrant",
    "CapabilityViolationError",
    "CompileError",
    "CompiledFunction",
    "CompiledProgram",
    "ExecutionResult",
    "FuelExhaustedError",
    "Instruction",
    "NXB_MAGIC",
    "NXB_VERSION",
    "NexusScriptError",
    "OpCode",
    "Program",
    "ResourceLimitError",
    "Span",
    "Token",
    "TokenKind",
    "ToolInvoker",
    "ToolReplayRecord",
    "TraceEntry",
    "VmTrap",
    "compile_ast",
    "compile_source",
    "decode_nxb",
    "disassemble",
    "encode_nxb",
    "execute_program",
    "parse_source",
    "replay_program",
    "tokenize",
]
