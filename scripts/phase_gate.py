"""CLI for the phased execution gate.

Usage::

    python scripts/phase_gate.py --status
    python scripts/phase_gate.py --require passive_indexing     # exit 0 pre-board
    python scripts/phase_gate.py --require full_training        # exit 2 pre-board
    python scripts/phase_gate.py --unlock-training --pass-rate 0.9

The nightly workflow uses ``--status`` to record the phase beside the eval
report, and ``--require`` to refuse heavy work before the exam phase ends.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from nexus.application.autonomy.phase_gate import PhaseGate  # noqa: E402
from nexus.domain.value_objects.phase_gate import ALL_CAPABILITIES  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="NEXUS phased execution gate")
    parser.add_argument("--status", action="store_true", help="print the phase status as JSON")
    parser.add_argument(
        "--require", choices=sorted(ALL_CAPABILITIES), help="exit non-zero if capability is gated"
    )
    parser.add_argument("--unlock-training", action="store_true", help="check the post-board training unlock")
    parser.add_argument(
        "--pass-rate", type=float, default=0.0, help="golden-set pass rate for the unlock check"
    )
    parser.add_argument("--min-pass-rate", type=float, default=None, help="override the eval threshold")
    args = parser.parse_args(argv)

    gate = PhaseGate()
    if args.status or not (args.require or args.unlock_training):
        payload = gate.status().to_dict()
        payload["eval_threshold"] = gate.eval_threshold()
        print(json.dumps(payload, indent=2))
        if not (args.require or args.unlock_training):
            return 0

    if args.unlock_training:
        ok, reason = gate.unlock_training(args.pass_rate, args.min_pass_rate)
        print(json.dumps({"unlocked": ok, "reason": reason}, indent=2))
        return 0 if ok else 2

    decision = gate.allow(args.require)
    print(json.dumps(decision.to_dict(), indent=2))
    return 0 if decision.allowed else 2


if __name__ == "__main__":
    raise SystemExit(main())
