"""Compare NEXUS vs Claude on the same golden set.

Usage:
    python scripts/compare_models.py \
        --nexus-url http://127.0.0.1:8000 \
        --claude-key sk-ant-... \
        --output comparison-report.json

Requires a live NEXUS server and an Anthropic API key. Without a Claude key,
runs NEXUS only and reports its pass rate against the golden set.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from nexus.eval.harness import GOLDEN_SET


async def run_nexus(base_url: str, model: str, api_key: str) -> list:
    """Run the golden set against a live NEXUS server via its chat API."""
    import httpx

    results = []
    for case in GOLDEN_SET:
        payload = {
            "message": case.task,
            "stream": False,
            "effort": case.effort,
        }
        try:
            async with httpx.AsyncClient(timeout=120.0) as client:
                resp = await client.post(
                    f"{base_url}/v1/chat/stream",
                    headers={"Authorization": f"Bearer {api_key}"},
                    json=payload,
                )
            if resp.status_code == 200:
                data = resp.json()
                answer = data.get("response", "")
                # Simple grading: check expected keywords
                passed = all(kw.lower() in answer.lower() for kw in case.expected_keywords)
                results.append(
                    {
                        "case": case.task,
                        "category": case.category,
                        "model": "nexus",
                        "answer": answer[:500],
                        "passed": passed,
                    }
                )
            else:
                results.append(
                    {
                        "case": case.task,
                        "category": case.category,
                        "model": "nexus",
                        "error": f"HTTP {resp.status_code}",
                        "passed": False,
                    }
                )
        except Exception as exc:
            results.append(
                {
                    "case": case.task,
                    "category": case.category,
                    "model": "nexus",
                    "error": str(exc),
                    "passed": False,
                }
            )
    return results


async def run_claude(api_key: str) -> list:
    """Run the golden set against Claude via Anthropic API."""
    try:
        import anthropic
    except ImportError:
        return [
            {
                "case": "setup",
                "category": "setup",
                "model": "claude",
                "error": "anthropic package not installed",
                "passed": False,
            }
        ]

    client = anthropic.AsyncAnthropic(api_key=api_key)
    results = []
    for case in GOLDEN_SET:
        try:
            resp = await client.messages.create(
                model="claude-3-sonnet-20240229",
                max_tokens=1000,
                messages=[{"role": "user", "content": case.task}],
            )
            answer = resp.content[0].text if resp.content else ""
            passed = all(kw.lower() in answer.lower() for kw in case.expected_keywords)
            results.append(
                {
                    "case": case.task,
                    "category": case.category,
                    "model": "claude",
                    "answer": answer[:500],
                    "passed": passed,
                }
            )
        except Exception as exc:
            results.append(
                {
                    "case": case.task,
                    "category": case.category,
                    "model": "claude",
                    "error": str(exc),
                    "passed": False,
                }
            )
    return results


async def main() -> int:
    parser = argparse.ArgumentParser(description="Compare NEXUS vs Claude on the shared golden set.")
    parser.add_argument("--nexus-url", default=os.getenv("NEXUS_EVAL_BASE_URL"))
    parser.add_argument("--nexus-key", default=os.getenv("NEXUS_API_KEY", "sk-local-dev"))
    parser.add_argument("--claude-key", default=os.getenv("ANTHROPIC_API_KEY"))
    parser.add_argument("--output", default="comparison-report.json")
    args = parser.parse_args()

    nexus_results = []
    claude_results = []

    if args.nexus_url:
        print("Running NEXUS on golden set...")
        nexus_results = await run_nexus(args.nexus_url, "auto", args.nexus_key)
    else:
        print("No --nexus-url; skipping NEXUS run.")

    if args.claude_key:
        print("Running Claude on golden set...")
        claude_results = await run_claude(args.claude_key)
    else:
        print("No --claude-key; skipping Claude run.")

    # Combined report
    all_results = nexus_results + claude_results
    report = {
        "nexus_pass_rate": (
            sum(1 for r in nexus_results if r.get("passed")) / len(nexus_results) if nexus_results else 0.0
        ),
        "claude_pass_rate": (
            sum(1 for r in claude_results if r.get("passed")) / len(claude_results) if claude_results else 0.0
        ),
        "total_cases": len(GOLDEN_SET),
        "results": all_results,
    }

    Path(args.output).write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"\nReport written to {args.output}")
    print(f"NEXUS pass rate: {report['nexus_pass_rate']:.0%}")
    print(f"Claude pass rate: {report['claude_pass_rate']:.0%}")

    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
