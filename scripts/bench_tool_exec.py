#!/usr/bin/env python3
"""Benchmark cold SubprocessSandbox against warm Rust FastSandbox.

Usage:
    python scripts/bench_tool_exec.py --iterations 20
    python scripts/bench_tool_exec.py --json

The fast sandbox requires `python scripts/build_native.py` (native artifacts
are gitignored). Without the binary the benchmark reports it as unavailable.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import statistics
import sys
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from nexus.domain.ports.sandbox import Sandbox  # noqa: E402
from nexus.infrastructure.adapters.sandbox.fast_sandbox import FastSandbox  # noqa: E402
from nexus.infrastructure.adapters.sandbox.subprocess_sandbox import (  # noqa: E402
    SubprocessSandbox,
)

SNIPPET = "print(sum(i * i for i in range(100)))"


async def _measure(sandbox: Sandbox, iterations: int) -> list[float]:
    samples: list[float] = []
    for _ in range(iterations):
        started = time.perf_counter()
        result = await sandbox.run_code(SNIPPET, timeout=30)
        elapsed_ms = (time.perf_counter() - started) * 1000.0
        if result.get("error"):
            raise RuntimeError(f"sandbox call failed: {result['error']}")
        samples.append(elapsed_ms)
    return samples


def _summarize(samples: list[float]) -> dict[str, Any]:
    ordered = sorted(samples)
    p95_index = min(len(ordered) - 1, int(0.95 * len(ordered)))
    return {
        "samples_ms": [round(value, 3) for value in samples],
        "mean_ms": round(statistics.fmean(samples), 3),
        "median_ms": round(statistics.median(samples), 3),
        "min_ms": round(ordered[0], 3),
        "p95_ms": round(ordered[p95_index], 3),
        "max_ms": round(ordered[-1], 3),
    }


async def _run(args: argparse.Namespace) -> int:
    python_bin = args.python or sys.executable
    report: dict[str, Any] = {"iterations": args.iterations, "snippet": SNIPPET}
    exit_code = 0

    if not args.fast_only:
        cold = SubprocessSandbox(python_bin)
        report["subprocess"] = _summarize(await _measure(cold, args.iterations))

    if not args.subprocess_only:
        if not FastSandbox.available():
            print(
                "fast sandbox unavailable: run `python scripts/build_native.py` first",
                file=sys.stderr,
            )
            report["fast"] = {"available": False}
            exit_code = 1
        else:
            warm = FastSandbox(python_bin, workers=args.workers, timeout=30)
            try:
                await warm.run_code("print('warmup')", timeout=30)
                samples = await _measure(warm, args.iterations)
            finally:
                await warm.aclose()
            report["fast"] = {"available": True, "summary": _summarize(samples)}

    fast_summary = report.get("fast", {}).get("summary")
    cold_summary = report.get("subprocess")
    if fast_summary and cold_summary:
        report["speedup_median"] = round(cold_summary["median_ms"] / max(fast_summary["median_ms"], 0.001), 2)

    if args.json:
        print(json.dumps(report, indent=2))
    else:
        header = f"{'backend':<12} {'median':>9} {'mean':>9} {'min':>9} {'p95':>9} {'max':>9}"
        print(f"snippet: {SNIPPET}  (iterations={args.iterations})")
        print(header)
        print("-" * len(header))
        if cold_summary:
            print(
                f"{'subprocess':<12} {cold_summary['median_ms']:>9.2f} "
                f"{cold_summary['mean_ms']:>9.2f} {cold_summary['min_ms']:>9.2f} "
                f"{cold_summary['p95_ms']:>9.2f} {cold_summary['max_ms']:>9.2f}"
            )
        if fast_summary:
            print(
                f"{'fast':<12} {fast_summary['median_ms']:>9.2f} "
                f"{fast_summary['mean_ms']:>9.2f} {fast_summary['min_ms']:>9.2f} "
                f"{fast_summary['p95_ms']:>9.2f} {fast_summary['max_ms']:>9.2f}"
            )
        if "speedup_median" in report:
            print(f"median speedup: {report['speedup_median']}x")
    return exit_code


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--iterations", type=int, default=10, help="calls per backend")
    parser.add_argument("--workers", type=int, default=None, help="warm worker count")
    parser.add_argument("--python", default=None, help="Python interpreter for both sandboxes")
    parser.add_argument("--fast-only", action="store_true", help="skip SubprocessSandbox")
    parser.add_argument("--subprocess-only", action="store_true", help="skip FastSandbox")
    parser.add_argument("--json", action="store_true", help="emit machine-readable JSON")
    args = parser.parse_args()
    if args.iterations < 1:
        parser.error("--iterations must be at least 1")
    if args.fast_only and args.subprocess_only:
        parser.error("--fast-only and --subprocess-only are mutually exclusive")
    return asyncio.run(_run(args))


if __name__ == "__main__":
    raise SystemExit(main())
