"""General-ledger activation switch (C1 phase 2, 3A-964).

The switch is a plain BusinessSetting row — the same pattern as
the BYOK switch (``byok_settings``), the durable-engine switch
(``durable_settings``) and the transport switch. This module owns
only the read + the key/default contract; it never writes settings.
The write path is the existing generic settings endpoint, like the
other switches.

Rules:
- DEFAULT OFF: the ledger is an optional advanced feature (the
  owner's binding simplicity principle, 2026-11-29: advanced
  features are opt-in, never imposed on every business). Only an
  explicit true value lets the posting service create posted
  activity for the business.
- Turning the switch off after use is safe by construction: entry
  rows stay stored (this module only reads) and already-posted
  entries keep their state; only *new* postings are refused.
"""
from __future__ import annotations

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import BusinessSetting

# Configuration key (a BusinessSetting row, per business).
LEDGER_ENABLED_KEY = "ledger.enabled"

_TRUE_VALUES = ("true", "1", "yes", "on")


def _setting(session: Session, *, business_id: UUID, key: str) -> str | None:
    return session.scalar(
        select(BusinessSetting.setting_value).where(
            BusinessSetting.business_id == business_id,
            BusinessSetting.setting_key == key,
        )
    )


def ledger_enabled(session: Session, *, business_id: UUID) -> bool:
    """The per-business ledger switch. DEFAULT OFF: only an explicit
    true value enables posting for the business."""
    value = _setting(session, business_id=business_id, key=LEDGER_ENABLED_KEY)
    return (value or "").strip().lower() in _TRUE_VALUES
