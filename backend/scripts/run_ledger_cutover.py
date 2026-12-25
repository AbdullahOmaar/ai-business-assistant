#!/usr/bin/env python3
"""Ledger cutover tools CLI (C1 phase 4, 3A-964).

Operator entry point for ``app.ledger_cutover`` — the reviewed
cutover procedure of ``c1-drafts/c1-cutover-plan.md``. There is no
API route for any of this by design: a cutover is run by an
operator, on a reviewed candidate, never from the app.

Subcommands:

- ``audit`` — the read-only source audit (operational records vs
  the ledger). Prints the report as JSON; exit 0 when clean,
  exit 1 when discrepancies were found (the report is still
  printed — a discrepancy is a finding, not a crash).
- ``trial-balance`` — the per-currency trial balance, optionally
  as of a date. Read-only; exit 0.
- ``opening-balances`` — post ONE opening journal entry per
  currency as of ``--cutover-date``. Refused while the business's
  ``ledger.enabled`` switch is OFF. Idempotent: re-running with
  unchanged data returns the existing entries.
- ``cutover`` — the full reviewed sequence: source audit (halts,
  posting nothing, on any discrepancy), opening balances, and the
  trial balance at the cutover date.

Safety properties:

- ``DATABASE_URL`` comes from the environment only; nothing
  secret is accepted on the command line or printed. Output is
  report data (ids, amounts, dates) only.
- The write subcommands run in ONE transaction: any failure rolls
  back, so a failed run writes nothing.
- NO real cutover is executed by shipping this script. A real run
  happens only at the reviewer-approved cutover (first day of a
  new month, after the qualified external review — the activation
  gate in the cutover plan).

Usage (from the backend directory, with DATABASE_URL exported
from the secret store)::

    python scripts/run_ledger_cutover.py audit --business-id <uuid>
    python scripts/run_ledger_cutover.py trial-balance --business-id <uuid> --as-of 2026-12-01
    python scripts/run_ledger_cutover.py cutover --business-id <uuid> --cutover-date 2026-12-01

Tested on synthetic data only (see ``tests/test_ledger_cutover.py``
and ``tests/test_ledger_reports.py``).
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from dataclasses import asdict
from datetime import date
from decimal import Decimal
from pathlib import Path
from uuid import UUID

BACKEND_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND_DIR))


def _jsonable(value: object) -> object:
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, (date, UUID)):
        return str(value)
    if isinstance(value, dict):
        return {key: _jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(item) for item in value]
    return value


def _print_json(payload: dict) -> None:
    print(json.dumps(_jsonable(payload), indent=2, ensure_ascii=False))


def _audit_payload(audit) -> dict:
    payload = asdict(audit)
    payload["clean"] = audit.clean
    return payload


def _trial_balance_payload(balance) -> dict:
    payload = asdict(balance)
    payload["balanced"] = balance.balanced
    return payload


def _run(session, args: argparse.Namespace) -> int:
    from app.ledger_cutover import (
        CutoverAuditError,
        audit_sources,
        post_opening_balances,
        run_cutover,
    )
    from app.ledger_reports import trial_balance

    if args.command == "audit":
        audit = audit_sources(
            session, business_id=args.business_id, from_date=args.from_date
        )
        _print_json(_audit_payload(audit))
        return 0 if audit.clean else 1
    if args.command == "trial-balance":
        balance = trial_balance(
            session, business_id=args.business_id, as_of=args.as_of
        )
        _print_json(_trial_balance_payload(balance))
        return 0
    if args.command == "opening-balances":
        openings = post_opening_balances(
            session,
            business_id=args.business_id,
            cutover_date=args.cutover_date,
            actor_subject=args.actor,
        )
        session.commit()
        _print_json({"opening_balances": [asdict(item) for item in openings]})
        return 0
    if args.command == "cutover":
        try:
            report = run_cutover(
                session,
                business_id=args.business_id,
                cutover_date=args.cutover_date,
                actor_subject=args.actor,
            )
        except CutoverAuditError as exc:
            session.rollback()
            _print_json(_audit_payload(exc.audit))
            print(
                "run_ledger_cutover: cutover HALTED — the source audit "
                "found discrepancies; nothing was posted.",
                file=sys.stderr,
            )
            return 1
        session.commit()
        _print_json(
            {
                "audit": _audit_payload(report.audit),
                "opening_balances": [
                    asdict(item) for item in report.opening_balances
                ],
                "trial_balance": _trial_balance_payload(report.trial_balance),
            }
        )
        return 0
    raise AssertionError(f"unknown command {args.command!r}")


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="run_ledger_cutover",
        description="Ledger cutover tools (C1 phase 4): source audit, "
        "opening balances, trial balance.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    audit = sub.add_parser("audit", help="Read-only source audit.")
    audit.add_argument("--business-id", type=UUID, required=True)
    audit.add_argument("--from-date", type=date.fromisoformat, default=None)

    balance = sub.add_parser("trial-balance", help="Per-currency trial balance.")
    balance.add_argument("--business-id", type=UUID, required=True)
    balance.add_argument("--as-of", type=date.fromisoformat, default=None)

    opening = sub.add_parser(
        "opening-balances", help="Post one opening entry per currency."
    )
    opening.add_argument("--business-id", type=UUID, required=True)
    opening.add_argument("--cutover-date", type=date.fromisoformat, required=True)
    opening.add_argument("--actor", default="ledger-cutover-cli")

    cutover = sub.add_parser("cutover", help="Audit + opening balances + trial balance.")
    cutover.add_argument("--business-id", type=UUID, required=True)
    cutover.add_argument("--cutover-date", type=date.fromisoformat, required=True)
    cutover.add_argument("--actor", default="ledger-cutover-cli")
    return parser


def main() -> int:
    args = _parser().parse_args()
    if not os.environ.get("DATABASE_URL", "").strip():
        print("run_ledger_cutover: DATABASE_URL is not set.", file=sys.stderr)
        return 2
    from sqlalchemy.orm import sessionmaker

    from app.database import create_database_engine
    from app.ledger_posting import LedgerError

    engine = create_database_engine()
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    session = factory()
    try:
        return _run(session, args)
    except LedgerError as exc:
        session.rollback()
        print(
            f"run_ledger_cutover: FAILED — nothing was written: "
            f"{exc.__class__.__name__}: {exc}",
            file=sys.stderr,
        )
        return 1
    except Exception as exc:  # noqa: BLE001 - report + non-zero, no internals
        session.rollback()
        print(
            f"run_ledger_cutover: FAILED — nothing was written: "
            f"{exc.__class__.__name__}",
            file=sys.stderr,
        )
        return 1
    finally:
        session.close()
        engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
