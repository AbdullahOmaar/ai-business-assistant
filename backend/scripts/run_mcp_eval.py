#!/usr/bin/env python3
"""Run the EVL-043 MCP golden set (Phase 2 task D4).

Usage:
    python scripts/run_mcp_eval.py [--threshold 100] [--json]

Runs the golden cases (backend/answer_eval/golden_mcp.json)
through the real MCP endpoint against the study-seeded fake Odoo
and prints a per-case report. The exit code is 0 only when the
pass rate meets the threshold (default 100% — the regression
gate), matching scripts/run_answer_eval.py.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from answer_eval.mcp_runner import (
    DEFAULT_THRESHOLD,
    load_golden_mcp,
    print_report,
    run_cases,
)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--threshold",
        type=int,
        default=DEFAULT_THRESHOLD,
        help="Minimum pass-rate percent required (default: 100).",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Print the machine-readable summary instead of the report.",
    )
    args = parser.parse_args()
    if not 0 <= args.threshold <= 100:
        parser.error("--threshold must be between 0 and 100")

    cases = load_golden_mcp()
    summary = run_cases(cases, threshold=args.threshold)
    if args.json:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    else:
        print_report(summary)
    return 0 if summary["gate"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
