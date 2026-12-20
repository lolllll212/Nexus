"""Deterministic fuel- and capability-metered stack VM for NexusScript."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from nexus.domain.nexus_script.ast_nodes import (
    CapabilityViolationError,
    FuelExhaustedError,
    ResourceLimitError,
    VmTrap,
)
from nexus.domain.nexus_script.compiler import CompiledFunction, CompiledProgram, OpCode

ToolInvoker = Callable[[str, dict[str, Any]], Awaitable[Any]]


@dataclass(frozen=True, slots=True)
class CapabilityGrant:
    """Explicit least-privilege execution policy for a NexusScript VM run."""

    allowed_tools: frozenset[str] = frozenset()
    max_fuel: int = 50_000
    max_tool_calls: int = 20
    max_stack_depth: int = 256
    max_call_depth: int = 64
    max_heap_items: int = 10_000
    max_trace_entries: int = 512


@dataclass(frozen=True, slots=True)
class TraceEntry:
    step: int
    fn_name: str
    pc: int
    op: str
    fuel_left: int
    tool: str | None = None
    args_digest: str | None = None
    result_digest: str | None = None


@dataclass(frozen=True, slots=True)
class ToolReplayRecord:
    """Recorded host tool call enabling exact offline deterministic replay."""

    call_index: int
    tool: str
    args_digest: str
    result: Any


@dataclass(frozen=True, slots=True)
class ExecutionResult:
    value: Any
    fuel_used: int
    steps: int
    tool_calls: int
    bytecode_hash: str
    trace_hash: str
    trace: tuple[TraceEntry, ...]
    replay_log: tuple[ToolReplayRecord, ...]


@dataclass(slots=True)
class _Frame:
    fn: CompiledFunction
    locals: list[Any]
    pc: int = 0


def _canonical_digest(value: Any) -> str:
    try:
        blob = json.dumps(value, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")
    except TypeError:
        blob = repr(value).encode("utf-8")
    return hashlib.sha256(blob).hexdigest()


def _is_truthy(value: Any) -> bool:
    return bool(value)


def _builtin_table(max_heap_items: int) -> dict[str, Callable[..., Any]]:
    def _check_len(obj: Any) -> Any:
        if isinstance(obj, (list, dict, str, tuple)) and len(obj) > max_heap_items:
            raise ResourceLimitError(f"value size exceeds max_heap_items ({max_heap_items})")
        return obj

    def _push(seq: list[Any], item: Any) -> list[Any]:
        if not isinstance(seq, list):
            raise VmTrap("push() expects a list")
        out = [*seq, item]
        return _check_len(out)

    def _range(*args: Any) -> list[int]:
        if len(args) == 1:
            start, stop, step = 0, int(args[0]), 1
        elif len(args) == 2:
            start, stop, step = int(args[0]), int(args[1]), 1
        elif len(args) == 3:
            start, stop, step = int(args[0]), int(args[1]), int(args[2])
        else:
            raise VmTrap("range() expects 1 to 3 integer arguments")
        if step == 0:
            raise VmTrap("range() step cannot be zero")
        r = range(start, stop, step)
        if len(r) > max_heap_items:
            raise ResourceLimitError(f"range() size {len(r)} exceeds max_heap_items ({max_heap_items})")
        return list(r)

    def _type_of(v: Any) -> str:
        if v is None:
            return "null"
        if isinstance(v, bool):
            return "bool"
        if isinstance(v, int):
            return "int"
        if isinstance(v, float):
            return "float"
        if isinstance(v, str):
            return "string"
        if isinstance(v, list):
            return "list"
        if isinstance(v, dict):
            return "map"
        return type(v).__name__

    return {
        "len": len,
        "str": str,
        "int": int,
        "float": float,
        "bool": bool,
        "keys": lambda m: list(m.keys()) if isinstance(m, dict) else _trap("keys() expects a map"),
        "values": lambda m: list(m.values()) if isinstance(m, dict) else _trap("values() expects a map"),
        "range": _range,
        "push": _push,
        "append": _push,
        "slice": lambda s, a, b=None: s[int(a) : None if b is None else int(b)],
        "join": lambda sep, xs: _check_len(str(sep).join(str(x) for x in xs)),
        "split": lambda s, sep=None: _check_len(str(s).split(sep)),
        "trim": lambda s: str(s).strip(),
        "lower": lambda s: str(s).lower(),
        "upper": lambda s: str(s).upper(),
        "contains": lambda haystack, needle: needle in haystack,
        "starts_with": lambda s, prefix: str(s).startswith(str(prefix)),
        "ends_with": lambda s, suffix: str(s).endswith(str(suffix)),
        "replace": lambda s, old, new: _check_len(str(s).replace(str(old), str(new))),
        "abs": abs,
        "min": min,
        "max": max,
        "sum": sum,
        "round": round,
        "type_of": _type_of,
        "json_encode": lambda v: _check_len(json.dumps(v, sort_keys=True)),
        "json_decode": lambda s: _check_len(json.loads(str(s))),
    }


def _trap(message: str) -> Any:
    raise VmTrap(message)


def _index_get(target: Any, index: Any) -> Any:
    if isinstance(target, dict):
        return target.get(index)
    if isinstance(target, (list, tuple, str)):
        if not isinstance(index, int) or isinstance(index, bool):
            raise VmTrap("sequence index must be an integer")
        if index < -len(target) or index >= len(target):
            raise VmTrap(f"index {index} out of bounds for length {len(target)}")
        return target[index]
    raise VmTrap(f"cannot index value of type {type(target).__name__}")


def _add(left: Any, right: Any, max_heap_items: int) -> Any:
    if isinstance(left, str) and isinstance(right, str):
        if len(left) + len(right) > max_heap_items:
            raise ResourceLimitError(f"string length exceeds max_heap_items ({max_heap_items})")
        return left + right
    if isinstance(left, list) and isinstance(right, list):
        if len(left) + len(right) > max_heap_items:
            raise ResourceLimitError(f"list length exceeds max_heap_items ({max_heap_items})")
        return [*left, *right]
    if isinstance(left, (int, float)) and isinstance(right, (int, float)):
        return left + right
    raise VmTrap(f"unsupported operands for '+': {type(left).__name__} and {type(right).__name__}")


async def execute_program(
    program: CompiledProgram,
    *,
    grant: CapabilityGrant | None = None,
    inputs: dict[str, Any] | None = None,
    tool_invoker: ToolInvoker | None = None,
) -> ExecutionResult:
    """Execute a compiled NexusScript program under deterministic metering."""
    policy = grant or CapabilityGrant()
    fuel = max(0, int(policy.max_fuel))
    initial_fuel = fuel
    functions: dict[str, CompiledFunction] = {fn.name: fn for fn in program.functions}
    builtins = _builtin_table(policy.max_heap_items)
    globals_env: dict[str, Any] = dict(builtins)
    globals_env.update(functions)
    if inputs:
        globals_env["input"] = dict(inputs)
    else:
        globals_env["input"] = {}

    frames: list[_Frame] = [_Frame(fn=program.main, locals=[None] * program.main.local_count)]
    stack: list[Any] = []
    trace_entries: list[TraceEntry] = []
    replay_records: list[ToolReplayRecord] = []
    hasher = hashlib.sha256(program.bytecode_hash.encode("utf-8"))
    steps = 0
    tool_calls = 0

    def _push_stack(value: Any) -> None:
        if len(stack) >= policy.max_stack_depth:
            raise ResourceLimitError(f"stack depth exceeded {policy.max_stack_depth}")
        stack.append(value)

    while True:
        if not frames:
            raise VmTrap("call stack underflow")
        frame = frames[-1]
        if frame.pc >= len(frame.fn.code):
            raise VmTrap(f"instruction pointer out of bounds in {frame.fn.name}")
        if fuel <= 0:
            raise FuelExhaustedError(f"fuel exhausted after {steps} instructions")

        ins = frame.fn.code[frame.pc]
        pc = frame.pc
        frame.pc += 1
        fuel -= 1
        steps += 1

        tool_name: str | None = None
        args_digest: str | None = None
        result_digest: str | None = None

        op = ins.op
        if op is OpCode.CONST:
            _push_stack(program.constants[ins.arg])
        elif op is OpCode.LOAD_LOCAL:
            _push_stack(frame.locals[ins.arg])
        elif op is OpCode.STORE_LOCAL:
            frame.locals[ins.arg] = stack.pop()
        elif op is OpCode.LOAD_GLOBAL:
            name = str(program.constants[ins.arg])
            if name not in globals_env:
                raise VmTrap(f"undefined symbol {name!r}")
            _push_stack(globals_env[name])
        elif op is OpCode.POP:
            stack.pop()
        elif op is OpCode.DUP:
            _push_stack(stack[-1])
        elif op is OpCode.ADD:
            right = stack.pop()
            left = stack.pop()
            _push_stack(_add(left, right, policy.max_heap_items))
        elif op is OpCode.SUB:
            right = stack.pop()
            left = stack.pop()
            _push_stack(left - right)
        elif op is OpCode.MUL:
            right = stack.pop()
            left = stack.pop()
            _push_stack(left * right)
        elif op is OpCode.DIV:
            right = stack.pop()
            left = stack.pop()
            if right == 0:
                raise VmTrap("division by zero")
            _push_stack(left / right)
        elif op is OpCode.MOD:
            right = stack.pop()
            left = stack.pop()
            if right == 0:
                raise VmTrap("modulo by zero")
            _push_stack(left % right)
        elif op is OpCode.NEG:
            _push_stack(-stack.pop())
        elif op is OpCode.NOT:
            _push_stack(not _is_truthy(stack.pop()))
        elif op is OpCode.EQ:
            right = stack.pop()
            left = stack.pop()
            _push_stack(left == right)
        elif op is OpCode.NE:
            right = stack.pop()
            left = stack.pop()
            _push_stack(left != right)
        elif op is OpCode.LT:
            right = stack.pop()
            left = stack.pop()
            _push_stack(left < right)
        elif op is OpCode.LE:
            right = stack.pop()
            left = stack.pop()
            _push_stack(left <= right)
        elif op is OpCode.GT:
            right = stack.pop()
            left = stack.pop()
            _push_stack(left > right)
        elif op is OpCode.GE:
            right = stack.pop()
            left = stack.pop()
            _push_stack(left >= right)
        elif op is OpCode.BUILD_LIST:
            count = ins.arg
            if count > policy.max_heap_items:
                raise ResourceLimitError(f"list literal exceeds max_heap_items ({policy.max_heap_items})")
            items = stack[-count:] if count else []
            if count:
                del stack[-count:]
            _push_stack(list(items))
        elif op is OpCode.BUILD_MAP:
            count = ins.arg
            if count > policy.max_heap_items:
                raise ResourceLimitError(f"map literal exceeds max_heap_items ({policy.max_heap_items})")
            mapping: dict[str, Any] = {}
            pairs = stack[-2 * count :] if count else []
            if count:
                del stack[-2 * count :]
            for idx in range(0, len(pairs), 2):
                mapping[str(pairs[idx])] = pairs[idx + 1]
            _push_stack(mapping)
        elif op is OpCode.INDEX_GET:
            index = stack.pop()
            target = stack.pop()
            _push_stack(_index_get(target, index))
        elif op is OpCode.JUMP:
            frame.pc = ins.arg
        elif op is OpCode.JUMP_IF_FALSE:
            cond = stack.pop()
            if not _is_truthy(cond):
                frame.pc = ins.arg
        elif op is OpCode.CALL:
            argc = ins.arg
            args = stack[-argc:] if argc else []
            if argc:
                del stack[-argc:]
            callee = stack.pop()
            if isinstance(callee, CompiledFunction):
                if len(args) != len(callee.params):
                    raise VmTrap(
                        f"function {callee.name}() expects {len(callee.params)} args, got {len(args)}"
                    )
                if len(frames) >= policy.max_call_depth:
                    raise ResourceLimitError(f"call depth exceeded {policy.max_call_depth}")
                local_slots = list(args) + [None] * (callee.local_count - len(args))
                frames.append(_Frame(fn=callee, locals=local_slots))
            elif callable(callee):
                try:
                    _push_stack(callee(*args))
                except VmTrap:
                    raise
                except Exception as exc:
                    raise VmTrap(f"builtin call failed: {exc}") from exc
            else:
                raise VmTrap(f"value of type {type(callee).__name__} is not callable")
        elif op is OpCode.CALL_TOOL:
            tool_name = str(program.constants[ins.arg])
            raw_arg = stack.pop()
            if not isinstance(raw_arg, dict):
                raise VmTrap(f"tool.{tool_name}() expects a map argument")
            if tool_name not in policy.allowed_tools:
                raise CapabilityViolationError(
                    f"capability denied for tool {tool_name!r}; allowed={sorted(policy.allowed_tools)}"
                )
            if tool_calls >= policy.max_tool_calls:
                raise ResourceLimitError(f"tool call budget exceeded ({policy.max_tool_calls})")
            if tool_invoker is None:
                raise CapabilityViolationError(f"no host tool invoker bound for tool {tool_name!r}")
            args_digest = _canonical_digest(raw_arg)
            result = await tool_invoker(tool_name, dict(raw_arg))
            result_digest = _canonical_digest(result)
            replay_records.append(
                ToolReplayRecord(
                    call_index=tool_calls,
                    tool=tool_name,
                    args_digest=args_digest,
                    result=result,
                )
            )
            tool_calls += 1
            _push_stack(result)
        elif op is OpCode.RETURN:
            ret_val = stack.pop()
            frames.pop()
            _push_stack(ret_val)
        elif op is OpCode.HALT:
            final_val = stack.pop() if stack else None
            hasher.update(f"{steps}:{frame.fn.name}:{pc}:HALT\n".encode("utf-8"))
            if len(trace_entries) < policy.max_trace_entries:
                trace_entries.append(
                    TraceEntry(step=steps, fn_name=frame.fn.name, pc=pc, op="HALT", fuel_left=fuel)
                )
            return ExecutionResult(
                value=final_val,
                fuel_used=initial_fuel - fuel,
                steps=steps,
                tool_calls=tool_calls,
                bytecode_hash=program.bytecode_hash,
                trace_hash=hasher.hexdigest(),
                trace=tuple(trace_entries),
                replay_log=tuple(replay_records),
            )
        else:
            raise VmTrap(f"unknown opcode {op!r}")

        hasher.update(
            f"{steps}:{frame.fn.name}:{pc}:{op.name}:{tool_name or ''}:{args_digest or ''}:{result_digest or ''}\n".encode(
                "utf-8"
            )
        )
        if len(trace_entries) < policy.max_trace_entries:
            trace_entries.append(
                TraceEntry(
                    step=steps,
                    fn_name=frame.fn.name,
                    pc=pc,
                    op=op.name,
                    fuel_left=fuel,
                    tool=tool_name,
                    args_digest=args_digest,
                    result_digest=result_digest,
                )
            )


async def replay_program(
    program: CompiledProgram,
    replay_log: tuple[ToolReplayRecord, ...],
    *,
    grant: CapabilityGrant | None = None,
    inputs: dict[str, Any] | None = None,
) -> ExecutionResult:
    """Replay a NexusScript execution offline using recorded tool results.

    Verifies that every host tool call occurs in the exact recorded order with
    identical canonical argument digests — zero live side effects.
    """
    cursor = 0

    async def _replay_invoker(tool_name: str, args: dict[str, Any]) -> Any:
        nonlocal cursor
        if cursor >= len(replay_log):
            raise VmTrap(f"replay log exhausted at unexpected tool call {tool_name!r}")
        rec = replay_log[cursor]
        actual_digest = _canonical_digest(args)
        if rec.tool != tool_name or rec.args_digest != actual_digest:
            raise VmTrap(
                f"replay divergence at call #{cursor}: expected {rec.tool!r} ({rec.args_digest[:12]}), "
                f"got {tool_name!r} ({actual_digest[:12]})"
            )
        cursor += 1
        return rec.result

    result = await execute_program(
        program,
        grant=grant,
        inputs=inputs,
        tool_invoker=_replay_invoker,
    )
    if cursor != len(replay_log):
        raise VmTrap(f"replay finished early: consumed {cursor} of {len(replay_log)} recorded calls")
    return result
