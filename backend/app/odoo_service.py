"""Odoo connection service (Phase 3 task 3A-1).

The one entry point that turns a business's settings into a
verified connection: switch check, config resolution, handshake,
and persistence of the scan report. Sync (3A-2) builds on a
business that has passed through here.

Behaviour contract:
- Link OFF -> ``OdooLinkDisabledError``: a designed refusal, the
  dormant-feature state — the connector is never constructed.
- Settings incomplete / key absent -> ``OdooNotConfiguredError``.
- Instance deviates from the contract -> the deviation report is
  RECORDED first (the plan requires a documented deviation
  report), then ``OdooContractError`` propagates. No data read of
  any kind has happened at that point — the handshake performs
  only version/authenticate/fields_get calls.
- Healthy -> the scan report is recorded and returned.
"""
from __future__ import annotations

from uuid import UUID

from sqlalchemy.orm import Session

from app.odoo_client import OdooClient, OdooContractError, ScanReport
from app.odoo_settings import (
    odoo_connection_config,
    odoo_link_enabled,
    record_scan_report,
)


class OdooLinkDisabledError(RuntimeError):
    """The business has not enabled the Odoo link (``odoo.link``
    is OFF) — the designed dormant state, not a failure."""


def connect_business(
    session: Session,
    *,
    business_id: UUID,
    contract: dict[str, dict[str, str]] | None = None,
) -> ScanReport:
    """Verify the business's Odoo connection end to end and record
    the scan report. Flush-only persistence: the caller owns the
    transaction. ``contract`` scopes the handshake: the default is
    the full pinned contract; the write path (3C-1) passes its own
    minimal contract — a clean instance without the 3B modules
    installed has no ``pos.order`` to scan, and the write path
    never touches it."""
    if not odoo_link_enabled(session, business_id=business_id):
        raise OdooLinkDisabledError(
            "the Odoo link is not enabled for this business "
            "(setting 'odoo.link' is off)"
        )
    config = odoo_connection_config(session, business_id=business_id)
    client = OdooClient(config)
    try:
        report = client.handshake(contract=contract)
    except OdooContractError as exc:
        record_scan_report(session, business_id=business_id, report=exc.report)
        raise
    record_scan_report(session, business_id=business_id, report=report)
    return report
