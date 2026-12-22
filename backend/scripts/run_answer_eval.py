"""Run the D3 answer-quality golden set (3A-963) and enforce the gate.

Usage (from backend/ as the working directory):
    python scripts/run_answer_eval.py [--threshold 1.0] [--json report.json]

Exit code 0 when the score meets the threshold, 1 otherwise. Any case the
runner cannot execute counts as failed, never as skipped (fail-closed).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from answer_eval.runner import (
    DEFAULT_THRESHOLD,
    load_all_golden,
    print_report,
    run_cases,
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the D3 answer-quality golden set.")
    parser.add_argument(
        "--threshold",
        type=float,
        default=DEFAULT_THRESHOLD,
        help="Minimum pass percentage for the gate (default 100 = every case must pass).",
    )
    parser.add_argument(
        "--json",
        type=Path,
        default=None,
        help="Optional path to write the full report as JSON.",
    )
    args = parser.parse_args(argv)

    summary = run_cases(load_all_golden(), threshold=args.threshold)
    print_report(summary)
    if args.json is not None:
        args.json.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"Report written to {args.json}")
    return 0 if summary["gate"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
