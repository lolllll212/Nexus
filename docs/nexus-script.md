# NexusScript DSL & Deterministic Capability-Metered VM

NexusScript is NEXUS's Phase 3 sandboxed orchestration language: a compact,
pure-stdlib stack bytecode VM that replaces ad-hoc Python tool scripts and
`eval()` expressions with deterministic, capability-metered, replayable
execution.

## Architecture

Located strictly in the zero-dependency domain layer
(`src/nexus/domain/nexus_script/`) plus a host adapter in infrastructure:

| Module | Responsibility |
|---|---|
| `ast_nodes.py` | Immutable AST nodes, `Span`, and VM trap/error hierarchy |
| `lexer.py` | Hand-written scanner with line/column spans (`MAX_SOURCE_BYTES = 128_000`) |
| `parser.py` | Recursive-descent parser (`MAX_AST_DEPTH = 64`) |
| `compiler.py` | Single-pass AST → stack bytecode, static `required_tools` manifest, `.nxb` SHA-256 codec, disassembler |
| `vm.py` | Fuel- and capability-metered stack VM with rolling SHA-256 `trace_hash` and offline `replay_program` |
| `nexus_script_runner.py` | Host sandbox adapter intersecting requested capabilities with `ALLOWED_SCRIPT_TOOLS` |

## Language Overview

```text
// Functions are hoisted (mutual recursion supported)
fn fib(n) {
  if n <= 1 {
    return n
  }
  return fib(n - 1) + fib(n - 2)
}

let files = tool.find_files({"pattern": "*.py"})
let matched = []
for f in files {
  if ends_with(f, "_test.py") and not starts_with(f, "vendor/") {
    matched = push(matched, f)
  }
}

{"count": len(matched), "fib7": fib(7), "input_tag": input.tag}
```

### Supported Constructs
- Statements: `let`, assignment, `fn`, `return`, `if` / `else if` / `else`, `while`, `for x in iter`, expression statements.
- Expressions: literals (`int`, `float`, `string`, `bool`, `null`), lists, maps, unary `-`/`not`, binary `+ - * / % == != < <= > >=`, short-circuit `and`/`or`, indexing `a[i]`, member lookup `obj.field`, function calls, host tool calls `tool.<name>({...})`.
- Pure stdlib builtins: `len`, `str`, `int`, `float`, `bool`, `keys`, `values`, `range`, `push`, `append`, `slice`, `join`, `split`, `trim`, `lower`, `upper`, `contains`, `starts_with`, `ends_with`, `replace`, `abs`, `min`, `max`, `sum`, `round`, `type_of`, `json_encode`, `json_decode`.

## `.nxb` Binary Format & Verification

`encode_nxb(program)` emits:

`magic ("NXSB", 4B) | version (1B) | sha256(payload) (32B) | length (uint32 BE) | canonical JSON payload`

`decode_nxb(blob)` validates magic, version, length, and SHA-256 before returning
a `CompiledProgram`. Any single flipped byte fails with `CompileError`.

## Security & Determinism Guarantees

1. **No `eval`, `exec`, OS, filesystem, or import statements** exist in the VM.
2. **Least-privilege capabilities**: `CALL_TOOL` verifies `tool_name in grant.allowed_tools` before invoking the host bridge; `NexusScriptRunner.build_grant()` intersects requested tools with `ALLOWED_SCRIPT_TOOLS` and can never widen it.
3. **Bounded resources**: instruction `max_fuel`, `max_tool_calls`, `max_stack_depth`, `max_call_depth`, and `max_heap_items` prevent infinite loops and memory bombs.
4. **Offline deterministic replay**: `ExecutionResult.replay_log` records canonical `(call_index, tool, args_digest, result)` tuples; `replay_program()` re-executes the bytecode offline and raises `VmTrap` on any divergence, producing the exact same `trace_hash`.

## Built-In Tool: `run_nexus_script`

`run_nexus_script` is registered in `extended_tools.py` and forwarded through
`RegistryBackedToolExecutor` (preserving the SSE script event sink and host
approval gates). It accepts either `source` or base64-encoded `bytecode_b64`
(`.nxb`), optional `inputs`, optional `capabilities` (strictly intersected with
`ALLOWED_SCRIPT_TOOLS`), `max_fuel`, `max_tool_calls`, and `emit_disassembly`.

`NexusScriptRunner` maintains a bounded LRU compilation cache (default 128
entries, keyed by SHA-256 of source) and reports `cache_hit` on each invocation.
