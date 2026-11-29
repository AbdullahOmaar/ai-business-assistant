"""Durable engine settings (D2, 3A-960).

The master switch is a plain BusinessSetting row, written through the
existing owner-only PUT /settings/{key} endpoint — the same pattern
as the transport switch (transport_settings.py) and the WhatsApp kill
switch. This module owns only the read + the key/default contract; it
never writes settings.

Rules:
- DEFAULT OFF: only an explicit true value enables the durable
  engine. A business that never configured it sees zero effect — the
  start endpoint answers 409 with a plain message.
- Turning the switch off after use is safe by construction: run rows
  stay stored (this module only reads), and a run already waiting at
  its approval hook keeps its recorded state; only *new* runs are
  refused.
"""
from __future__ import annotations

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import BusinessSetting

# Configuration key (a BusinessSetting row, per business).
DURABLE_ENGINE_ENABLED_KEY = "durable_engine.enabled"

_TRUE_VALUES = ("true", "1", "yes", "on")


def _setting(session: Session, *, business_id: UUID, key: str) -> str | None:
    return session.scalar(
        select(BusinessSetting.setting_value).where(
            BusinessSetting.business_id == business_id,
            BusinessSetting.setting_key == key,
        )
    )


def durable_engine_enabled(session: Session, *, business_id: UUID) -> bool:
    """The per-business master switch. DEFAULT OFF: only an explicit
    true value enables the durable engine."""
    value = _setting(session, business_id=business_id, key=DURABLE_ENGINE_ENABLED_KEY)
    return (value or "").strip().lower() in _TRUE_VALUES
