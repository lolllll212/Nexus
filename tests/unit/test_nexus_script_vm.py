"""Unit tests for Phase 3 NexusScript DSL, `.nxb` codec, VM, and sandbox runner."""

from __future__ import annotations

from typing import Any

import pytest

from nexus.domain.nexus_script import (
    NXB_MAGIC,
    NXB_VERSION,
    CapabilityGrant,
    CapabilityViolationError,
    CompileError,
    FuelExhaustedError,
    ResourceLimitError,
    VmTrap,
    compile_source,
    decode_nxb,
    disassemble,
    encode_nxb,
    execute_program,
    parse_source,
    replay_program,
)
from nexus.infrastructure.adapters.sandbox.nexus_script_runner import NexusScriptRunner


async def test_functions_recursion_loops_and_collections() -> None:
    source = """
    // Mutual recursion via hoisted function declarations
    fn is_even(n) {
      if n == 0 { return true }
      return is_odd(n - 1)
    }
    fn is_odd(n) {
      if n == 0 { return false }
      return is_even(n - 1)
    }

    let items = []
    for i in range(6) {
      if is_even(i) {
        items = push(items, i * 10)
      }
    }

    let total = 0
    let idx = 0
    while idx < len(items) {
      total = total + items[idx]
      idx = idx + 1
    }

    {"items": items, "total": total, "tag": upper(input.tag), "ok": true and not false}
    """
    program = compile_source(source)
    result = await execute_program(program, inputs={"tag": "nexus"})
    assert result.value == {"items": [0, 20, 40], "total": 60, "tag": "NEXUS", "ok": True}
    assert result.tool_calls == 0
    assert result.fuel_used == result.steps


async def test_short_circuit_and_or() -> None:
    source = """
    let a = false and tool.read_file({"path": "nope"})
    let b = true or tool.read_file({"path": "nope"})
    [a, b]
    """
    program = compile_source(source)
    assert program.required_tools == ("read_file",)
    # Even with zero capabilities granted, short-circuited branches must not trap.
    res = await execute_program(program, grant=CapabilityGrant(allowed_tools=frozenset()))
    assert res.value == [False, True]


def test_nxb_binary_roundtrip_tamper_detection_and_disassembly() -> None:
    program = compile_source('let x = tool.read_file({"path": "README.md"})\nlen(x)')
    blob = encode_nxb(program)
    assert blob.startswith(NXB_MAGIC)
    assert blob[4] == NXB_VERSION

    restored = decode_nxb(blob)
    assert restored.bytecode_hash == program.bytecode_hash
    assert restored.required_tools == ("read_file",)
    assert restored.constants == program.constants

    listing = disassemble(restored)
    assert "CALL_TOOL      " in listing
    assert "tool.read_file" in listing

    # Flipping a payload byte must fail SHA-256 verification.
    tampered = bytearray(blob)
    tampered[-2] ^= 0xFF
    with pytest.raises(CompileError, match="integrity check failed"):
        decode_nxb(bytes(tampered))

    with pytest.raises(CompileError, match="magic"):
        decode_nxb(b"BAD!" + blob[4:])


async def test_fuel_exhaustion_and_stack_recursion_limits() -> None:
    inf_loop = compile_source("while true { let x = 1 }")
    with pytest.raises(FuelExhaustedError):
        await execute_program(inf_loop, grant=CapabilityGrant(max_fuel=120))

    deep_rec = compile_source("fn boom(n) { return boom(n + 1) }\nboom(0)")
    with pytest.raises(ResourceLimitError, match="call depth"):
        await execute_program(deep_rec, grant=CapabilityGrant(max_fuel=50_000, max_call_depth=12))

    heap_bomb = compile_source("range(500)")
    with pytest.raises(ResourceLimitError, match="max_heap_items"):
        await execute_program(heap_bomb, grant=CapabilityGrant(max_heap_items=50))


def test_parser_rejects_bad_syntax_and_excessive_nesting() -> None:
    with pytest.raises(CompileError, match="line 1:"):
        parse_source("let = 42")
    with pytest.raises(CompileError, match="unterminated string"):
        parse_source('let s = "oops')
    with pytest.raises(CompileError, match="maximum AST depth"):
        parse_source("(" * 80 + "1" + ")" * 80)


async def test_capability_denial_and_tool_call_budget() -> None:
    program = compile_source('tool.run_shell({"cmd": "whoami"})')
    called = False

    async def invoker(name: str, args: dict[str, Any]) -> Any:
        nonlocal called
        called = True
        return "root"

    with pytest.raises(CapabilityViolationError, match="run_shell"):
        await execute_program(
            program,
            grant=CapabilityGrant(allowed_tools=frozenset({"read_file"})),
            tool_invoker=invoker,
        )
    assert called is False

    two_calls = compile_source('tool.read_file({"p": "a"})\ntool.read_file({"p": "b"})')

    async def ok_invoker(name: str, args: dict[str, Any]) -> Any:
        return args["p"]

    with pytest.raises(ResourceLimitError, match="tool call budget"):
        await execute_program(
            two_calls,
            grant=CapabilityGrant(allowed_tools=frozenset({"read_file"}), max_tool_calls=1),
            tool_invoker=ok_invoker,
        )


async def test_deterministic_trace_hash_and_offline_replay() -> None:
    source = """
    let files = tool.find_files({"pattern": "*.py"})
    let out = []
    for f in files {
      if ends_with(f, ".py") {
        let content = tool.read_file({"path": f})
        out = push(out, {"file": f, "size": len(content)})
      }
    }
    out
    """
    program = compile_source(source)
    files_db = {"a.py": "print(1)", "b.py": "x = 42\nprint(x)"}

    async def invoker(name: str, args: dict[str, Any]) -> Any:
        if name == "find_files":
            return sorted(files_db.keys())
        return files_db[args["path"]]

    grant = CapabilityGrant(allowed_tools=frozenset({"find_files", "read_file"}))
    run1 = await execute_program(program, grant=grant, tool_invoker=invoker)
    run2 = await execute_program(program, grant=grant, tool_invoker=invoker)

    assert run1.value == [
        {"file": "a.py", "size": 8},
        {"file": "b.py", "size": 15},
    ]
    assert run1.trace_hash == run2.trace_hash
    assert run1.bytecode_hash == run2.bytecode_hash
    assert len(run1.replay_log) == 3

    replayed = await replay_program(program, run1.replay_log, grant=grant)
    assert replayed.value == run1.value
    assert replayed.trace_hash == run1.trace_hash

    # Divergent inputs must fail replay verification immediately.
    tampered_source = source.replace('"*.py"', '"*.md"')
    with pytest.raises(VmTrap, match="replay divergence"):
        await replay_program(compile_source(tampered_source), run1.replay_log, grant=grant)


async def test_nexus_script_runner_intersects_capabilities() -> None:
    runner = NexusScriptRunner()
    # Requesting a disallowed tool ("run_shell") must NOT widen ALLOWED_SCRIPT_TOOLS.
    grant = runner.build_grant(requested_tools=["read_file", "run_shell"], max_fuel=999_999_999)
    assert "read_file" in grant.allowed_tools
    assert "run_shell" not in grant.allowed_tools
    assert grant.max_fuel == 500_000

    async def invoker(name: str, args: dict[str, Any]) -> Any:
        return {"text": "hello world"}

    ok = await runner.run(
        source='tool.read_file({"path": "x"}).text',
        capabilities=["read_file", "run_shell"],
        tool_invoker=invoker,
        emit_disassembly=True,
    )
    assert ok["ok"] is True
    assert ok["result"] == "hello world"
    assert ok["granted_tools"] == ["read_file"]
    assert "disassembly" in ok

    denied = await runner.run(
        source='tool.run_shell({"cmd": "ls"})',
        capabilities=["read_file", "run_shell"],
        tool_invoker=invoker,
    )
    assert denied["ok"] is False
    assert denied["error_type"] == "CapabilityViolationError"

    # Running pre-compiled .nxb bytes works identically.
    blob = encode_nxb(compile_source("1 + 2 * 3"))
    from_nxb = await runner.run(bytecode_nxb=blob)
    assert from_nxb["ok"] is True
    assert from_nxb["result"] == 7

    bad = await runner.run(source=None, bytecode_nxb=None)
    assert bad["ok"] is False


async def test_nexus_script_runner_lru_bytecode_cache() -> None:
    runner = NexusScriptRunner(max_cache_entries=2)
    r1 = await runner.run(source="10 + 5")
    r2 = await runner.run(source="10 + 5")
    assert r1["cache_hit"] is False
    assert r2["cache_hit"] is True
    assert r1["bytecode_hash"] == r2["bytecode_hash"]

    await runner.run(source="20 + 1")
    await runner.run(source="30 + 1")  # evicts "10 + 5"
    stats = runner.cache_stats()
    assert stats["entries"] == 2
    assert stats["hits"] == 1
    assert stats["misses"] == 3

    r3 = await runner.run(source="10 + 5")
    assert r3["cache_hit"] is False


async def test_run_nexus_script_registered_and_executes_via_executor() -> None:
    import base64

    from nexus.infrastructure.adapters.execution.builtin_tools import (
        BuiltinToolRegistry,
        default_builtin_tools,
    )
    from nexus.infrastructure.adapters.execution.extended_tools import EXTENDED_HANDLERS
    from nexus.infrastructure.adapters.execution.registry_tool_executor import (
        RegistryBackedToolExecutor,
    )

    tools = default_builtin_tools()
    assert any(tool.id == "run_nexus_script" for tool in tools)
    assert "run_nexus_script" in EXTENDED_HANDLERS

    executor = RegistryBackedToolExecutor(
        registry=BuiltinToolRegistry(tools),
        sandbox=None,  # type: ignore[arg-type]
        builtins=EXTENDED_HANDLERS,
    )
    res = await executor.execute(
        "run_nexus_script",
        {"source": "input.x * input.y", "inputs": {"x": 6, "y": 7}},
    )
    assert res["ok"] is True
    assert res["result"] == 42

    blob_b64 = base64.b64encode(encode_nxb(compile_source("3 + 4"))).decode("ascii")
    from_b64 = await executor.execute("run_nexus_script", {"bytecode_b64": blob_b64})
    assert from_b64["ok"] is True
    assert from_b64["result"] == 7

    bad_b64 = await executor.execute("run_nexus_script", {"bytecode_b64": "!!!not-base64!!!"})
    assert bad_b64["ok"] is False
    assert bad_b64["error_type"] == "DecodeError"
