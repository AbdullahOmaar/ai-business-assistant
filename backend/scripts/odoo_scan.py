"""Operator tool: run the Odoo fields_get handshake against one
instance and print the scan report (Phase 3 task 3A-1).

Usage:
    python scripts/odoo_scan.py --access-file /path/API-ACCESS.md
    ODOO_URL=... ODOO_DB=... ODOO_USERNAME=... ODOO_API_KEY=... \
        python scripts/odoo_scan.py

The access-file form reads the demo instance's API-ACCESS.md
in-process (the D4 study's pattern); the API key is never printed.
Exit codes: 0 = handshake passed, 1 = contract deviation (the
report is printed either way), 2 = unreachable / auth /
not-configured.
"""
from __future__ import annotations

import argparse
import os
import re
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.odoo_client import (
    OdooAuthError,
    OdooClient,
    OdooConfig,
    OdooContractError,
    OdooUnavailableError,
)


def _config_from_access_file(path: str) -> OdooConfig:
    with open(path, encoding="utf-8") as handle:
        text = handle.read()
    url = re.search(r"Base URL: (\S+)", text).group(1)
    database = re.search(r"Database: (\S+)", text).group(1)
    username = re.search(r"Username \(login\): (\S+)", text).group(1)
    api_key = re.search(r"API key: (\S+)", text).group(1)
    return OdooConfig(
        base_url=url, database=database, username=username, api_key=api_key
    )


def _config_from_env() -> OdooConfig:
    return OdooConfig(
        base_url=os.environ["ODOO_URL"],
        database=os.environ["ODOO_DB"],
        username=os.environ["ODOO_USERNAME"],
        api_key=os.environ["ODOO_API_KEY"],
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--access-file",
        default=None,
        help="API-ACCESS.md style file (demo instance); "
        "default: ODOO_* environment variables",
    )
    args = parser.parse_args()
    config = (
        _config_from_access_file(args.access_file)
        if args.access_file
        else _config_from_env()
    )
    client = OdooClient(config)
    try:
        report = client.handshake()
    except OdooContractError as exc:
        print(exc.report.to_json())
        print(f"DEVIATION: {exc}", file=sys.stderr)
        return 1
    except (OdooAuthError, OdooUnavailableError) as exc:
        print(f"UNAVAILABLE: {exc}", file=sys.stderr)
        return 2
    print(report.to_json())
    print("HANDSHAKE OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
