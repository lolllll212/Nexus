"""In-process NexusScript sandbox runner with capability intersection.

Replaces subprocess spawn and localhost RPC bridge overhead with a pure
bytecode VM that executes deterministically inside the host process while
enforcing:
- strict intersection of requested capabilities with ``ALLOWED_SCRIPT_TOOLS``;
- clamped fuel and host tool-call budgets;
- tamper-evident ``.nxb`` bytecode hashes and SHA-256 execution trace hashes;
- compact replay logs for offline deterministic verification.
"""

from __future__ import annotations

import hashlib
import json
from collections import OrderedDict
from typing import Any

from nexus.domain.nexus_script import (
    CapabilityGrant,
    CompiledProgram,
    NexusScriptError,
    ToolInvoker,
    compile_source,
    decode_nxb,
    disassemble,
    encode_nxb,
    execute_program,
)
from nexus.infrastructure.adapters.sandbox.programmatic_tool_runner import (
    ALLOWED_SCRIPT_TOOLS,
    MAX_SCRIPT_OUTPUT_CHARS,
    MAX_SUB_CALLS_PER_SCRIPT,
    _truncate,
)

DEFAULT_MAX_FUEL = 50_000
MAX_FUEL_LIMIT = 500_000
DEFAULT_CACHE_ENTRIES = 128


def _clamp_int(value: Any, *, default: int, minimum: int, maximum: int) -> int:
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return default
    return max(minimum, min(maximum, parsed))


class NexusScriptRunner:
    """Host adapter executing NexusScript source or `.nxb` bytecode safely."""

    def __init__(
        self,
        *,
        allowed_tools: frozenset[str] = ALLOWED_SCRIPT_TOOLS,
        max_fuel_limit: int = MAX_FUEL_LIMIT,
        max_tool_calls_limit: int = MAX_SUB_CALLS_PER_SCRIPT,
        max_cache_entries: int = DEFAULT_CACHE_ENTRIES,
    ) -> None:
        self._allowed_tools = allowed_tools
        self._max_fuel_limit = max(1, int(max_fuel_limit))
        self._max_tool_calls_limit = max(0, int(max_tool_calls_limit))
        self._max_cache_entries = max(0, int(max_cache_entries))
        self._cache: OrderedDict[str, tuple[CompiledProgram, int]] = OrderedDict()
        self._cache_hits = 0
        self._cache_misses = 0

    def cache_stats(self) -> dict[str, int]:
        """Return bounded LRU `.nxb` compilation cache telemetry."""
        return {
            "entries": len(self._cache),
            "max_entries": self._max_cache_entries,
            "hits": self._cache_hits,
            "misses": self._cache_misses,
        }

    def _compile_cached(self, source: str) -> tuple[CompiledProgram, int, bool]:
        digest = hashlib.sha256(source.encode("utf-8")).hexdigest()
        if self._max_cache_entries > 0:
            cached = self._cache.get(digest)
            if cached is not None:
                self._cache.move_to_end(digest)
                self._cache_hits += 1
                return cached[0], cached[1], True
        self._cache_misses += 1
        program = compile_source(source)
        nxb_size = len(encode_nxb(program))
        if self._max_cache_entries > 0:
            self._cache[digest] = (program, nxb_size)
            self._cache.move_to_end(digest)
            while len(self._cache) > self._max_cache_entries:
                self._cache.popitem(last=False)
        return program, nxb_size, False

    def build_grant(
        self,
        *,
        requested_tools: list[str] | tuple[str, ...] | set[str] | None = None,
        max_fuel: int = DEFAULT_MAX_FUEL,
        max_tool_calls: int | None = None,
    ) -> CapabilityGrant:
        """Intersect requested capabilities with host allowlist — never widen."""
        if requested_tools is None:
            effective = self._allowed_tools
        else:
            effective = self._allowed_tools.intersection(str(name) for name in requested_tools)
        clamped_fuel = _clamp_int(
            max_fuel,
            default=DEFAULT_MAX_FUEL,
            minimum=1,
            maximum=self._max_fuel_limit,
        )
        clamped_calls = _clamp_int(
            max_tool_calls if max_tool_calls is not None else self._max_tool_calls_limit,
            default=self._max_tool_calls_limit,
            minimum=0,
            maximum=self._max_tool_calls_limit,
        )
        return CapabilityGrant(
            allowed_tools=frozenset(effective),
            max_fuel=clamped_fuel,
            max_tool_calls=clamped_calls,
        )

    async def run(
        self,
        *,
        source: str | None = None,
        bytecode_nxb: bytes | None = None,
        inputs: dict[str, Any] | None = None,
        capabilities: list[str] | None = None,
        max_fuel: int = DEFAULT_MAX_FUEL,
        max_tool_calls: int | None = None,
        tool_invoker: ToolInvoker | None = None,
        emit_disassembly: bool = False,
    ) -> dict[str, Any]:
        """Compile (or verify `.nxb`) and execute under a least-privilege grant."""
        if (source is None) == (bytecode_nxb is None):
            return {"ok": False, "error": "Provide exactly one of 'source' or 'bytecode_nxb'"}

        try:
            program: CompiledProgram
            cache_hit = False
            if bytecode_nxb is not None:
                program = decode_nxb(bytecode_nxb)
                nxb_bytes = len(bytecode_nxb)
            else:
                assert source is not None
                program, nxb_bytes, cache_hit = self._compile_cached(source)

            grant = self.build_grant(
                requested_tools=capabilities,
                max_fuel=max_fuel,
                max_tool_calls=max_tool_calls,
            )
            result = await execute_program(
                program,
                grant=grant,
                inputs=inputs,
                tool_invoker=tool_invoker,
            )
        except NexusScriptError as exc:
            return {
                "ok": False,
                "error_type": type(exc).__name__,
                "error": str(exc),
            }

        encoded_value = _truncate(
            json.dumps(result.value, sort_keys=True, default=str),
            MAX_SCRIPT_OUTPUT_CHARS,
        )
        payload: dict[str, Any] = {
            "ok": True,
            "result": result.value,
            "result_preview": encoded_value,
            "fuel_used": result.fuel_used,
            "steps": result.steps,
            "tool_calls": result.tool_calls,
            "required_tools": list(program.required_tools),
            "granted_tools": sorted(grant.allowed_tools),
            "bytecode_hash": result.bytecode_hash,
            "trace_hash": result.trace_hash,
            "nxb_bytes": nxb_bytes,
            "cache_hit": cache_hit,
            "replay_log": [
                {
                    "call_index": rec.call_index,
                    "tool": rec.tool,
                    "args_digest": rec.args_digest,
                    "result": rec.result,
                }
                for rec in result.replay_log
            ],
        }
        if emit_disassembly:
            payload["disassembly"] = _truncate(disassemble(program), MAX_SCRIPT_OUTPUT_CHARS)
        return payload
