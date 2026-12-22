"""Odoo link switch + per-business connection settings (3A-1).

The switch and the settings are plain BusinessSetting rows — the
same pattern as the ledger switch (``ledger_settings``), the BYOK
switch and the transport switch. This module owns the read side,
the key/default contract, resolution of a full connection config,
and persistence of the per-instance scan report. User-facing
writes of the plain settings go through the existing generic
settings endpoint, like the other switches.

Rules:
- DEFAULT OFF: the Odoo link is an optional integration (the
  owner's binding simplicity principle, 2026-11-29). Only an
  explicit true value on ``odoo.link`` enables the connector for
  the business.
- SECRETS NEVER LIVE IN SETTINGS: the BusinessSetting model itself
  documents that sensitive integration secrets do not belong in
  it. The settings therefore hold only the instance URL, database
  and username, plus ``odoo.api_key_env`` — the NAME of the
  environment variable that holds the API key. The key value is
  resolved from the live environment at connect time
  (``app.durable_env.secret_from_env``) and is never stored,
  logged, or echoed in an error.
- One business = one instance = one Odoo company (the D4 study's
  proven isolation), so connection settings are per business with
  no cross-business sharing.
"""
from __future__ import annotations

import json
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import durable_env
from app.models import BusinessSetting
from app.odoo_client import OdooConfig, ScanReport

# Configuration keys (BusinessSetting rows, per business).
ODOO_LINK_KEY = "odoo.link"
ODOO_URL_KEY = "odoo.url"
ODOO_DATABASE_KEY = "odoo.database"
ODOO_USERNAME_KEY = "odoo.username"
ODOO_API_KEY_ENV_KEY = "odoo.api_key_env"
ODOO_SCAN_REPORT_KEY = "odoo.scan_report"

#: Write capabilities (3C-2 + 3C-3): one per Odoo write operation,
#: each with its own DEFAULT-OFF setting key. The single 3C-1 spike
#: key ``odoo.write`` is retired — a business that only has it set
#: enables NO write; each capability must be switched on by its
#: own key, so no capability is ever enabled implicitly by another.
#: 3C-3 adds invoice posting (``action_post`` — a separate
#: capability with its own key, OUTSIDE 3C-2's allowlist) plus the
#: module writes: purchase-order create, stock-move create.
CAPABILITY_PARTNER_CREATE = "odoo.partner.create"
CAPABILITY_PARTNER_UPDATE = "odoo.partner.update"
CAPABILITY_INVOICE_CREATE = "odoo.invoice.create_draft"
CAPABILITY_INVOICE_POST = "odoo.invoice.post"
CAPABILITY_PURCHASE_CREATE = "odoo.purchase.create"
CAPABILITY_STOCK_MOVE_CREATE = "odoo.stock.move.create"
CAPABILITY_POS_SALE = "odoo.pos.sale"
WRITE_CAPABILITIES = frozenset(
    {
        CAPABILITY_PARTNER_CREATE,
        CAPABILITY_PARTNER_UPDATE,
        CAPABILITY_INVOICE_CREATE,
        CAPABILITY_INVOICE_POST,
        CAPABILITY_PURCHASE_CREATE,
        CAPABILITY_STOCK_MOVE_CREATE,
        CAPABILITY_POS_SALE,
    }
)
ODOO_WRITE_KEYS = {
    CAPABILITY_PARTNER_CREATE: "odoo.write.partner.create",
    CAPABILITY_PARTNER_UPDATE: "odoo.write.partner.update",
    CAPABILITY_INVOICE_CREATE: "odoo.write.invoice.create",
    CAPABILITY_INVOICE_POST: "odoo.write.invoice.post",
    CAPABILITY_PURCHASE_CREATE: "odoo.write.purchase.create",
    CAPABILITY_STOCK_MOVE_CREATE: "odoo.write.stock.move.create",
    CAPABILITY_POS_SALE: "odoo.write.pos.sale",
}

#: Environment variable consulted when a business names no other.
DEFAULT_API_KEY_ENV = "ODOO_API_KEY"

_TRUE_VALUES = ("true", "1", "yes", "on")


class OdooNotConfiguredError(RuntimeError):
    """The business has no complete Odoo connection settings (or
    the referenced API key is absent from the environment) — a
    designed error, never a stack trace or a silent skip."""


def _setting(session: Session, *, business_id: UUID, key: str) -> str | None:
    return session.scalar(
        select(BusinessSetting.setting_value).where(
            BusinessSetting.business_id == business_id,
            BusinessSetting.setting_key == key,
        )
    )


def odoo_link_enabled(session: Session, *, business_id: UUID) -> bool:
    """The per-business Odoo link switch. DEFAULT OFF: only an
    explicit true value enables the connector for the business."""
    value = _setting(session, business_id=business_id, key=ODOO_LINK_KEY)
    return (value or "").strip().lower() in _TRUE_VALUES


def odoo_write_capability_enabled(
    session: Session, *, business_id: UUID, capability: str
) -> bool:
    """The per-capability Odoo write switch (3C-2).

    DEFAULT OFF per capability, and SEPARATE from ``odoo.link``:
    enabling the read link never enables a write, and enabling
    one capability never enables another. Only an explicit true
    value on that capability's own key lets the write path
    execute it — and only through the B6 proposal flow in
    ``app.odoo_write``. An unknown capability is never enabled."""
    key = ODOO_WRITE_KEYS.get(capability)
    if key is None:
        return False
    value = _setting(session, business_id=business_id, key=key)
    return (value or "").strip().lower() in _TRUE_VALUES


def odoo_connection_config(
    session: Session, *, business_id: UUID
) -> OdooConfig:
    """Resolve the business's full connection config.

    Raises OdooNotConfiguredError listing what is missing (setting
    keys and the env var NAME — never a secret value)."""
    url = (_setting(session, business_id=business_id, key=ODOO_URL_KEY) or "").strip()
    database = (
        _setting(session, business_id=business_id, key=ODOO_DATABASE_KEY) or ""
    ).strip()
    username = (
        _setting(session, business_id=business_id, key=ODOO_USERNAME_KEY) or ""
    ).strip()
    env_name = (
        _setting(session, business_id=business_id, key=ODOO_API_KEY_ENV_KEY)
        or DEFAULT_API_KEY_ENV
    ).strip()
    missing: list[str] = []
    if not url:
        missing.append(ODOO_URL_KEY)
    if not database:
        missing.append(ODOO_DATABASE_KEY)
    if not username:
        missing.append(ODOO_USERNAME_KEY)
    api_key = durable_env.secret_from_env(env_name) if env_name else ""
    if not api_key:
        missing.append(f"environment variable {env_name or '(unnamed)'}")
    if missing:
        raise OdooNotConfiguredError(
            "Odoo connection is not configured for this business; "
            f"missing: {', '.join(missing)}"
        )
    return OdooConfig(
        base_url=url,
        database=database,
        username=username,
        api_key=api_key,
    )


def record_scan_report(
    session: Session, *, business_id: UUID, report: ScanReport
) -> None:
    """Persist the latest scan report for the business's instance.

    Stored as a compact JSON BusinessSetting (the model's value
    column caps at 1000 chars): status, server version, contract
    version, scan time, per-model pinned/live counts and the
    deviation list. On a deviating instance the deviation list is
    capped so the row always fits; the full count is preserved.
    Flush-only — the caller owns the transaction, like the ledger
    services."""
    payload = report.as_dict()
    deviations = payload["deviations"]
    text = report.to_json()
    if len(text) > 1000 and isinstance(deviations, list) and deviations:
        payload["deviations"] = deviations[:3]
        payload["deviations_truncated"] = len(deviations)
        text = json.dumps(payload, ensure_ascii=False, sort_keys=True)
    row = session.scalar(
        select(BusinessSetting).where(
            BusinessSetting.business_id == business_id,
            BusinessSetting.setting_key == ODOO_SCAN_REPORT_KEY,
        )
    )
    if row is None:
        session.add(
            BusinessSetting(
                business_id=business_id,
                setting_key=ODOO_SCAN_REPORT_KEY,
                setting_value=text,
            )
        )
    else:
        row.setting_value = text
    session.flush()
