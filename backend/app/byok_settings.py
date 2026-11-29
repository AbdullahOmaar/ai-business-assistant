"""BYOK master switch (D5, 3A-961).

The switch is a plain BusinessSetting row — the same Shouna
pattern as the durable-engine switch (``durable_settings``) and
the transport switch. This module owns only the read + the
key/default contract; it never writes settings. The write path is
the BYOK toggle endpoint (``byok_keys_api``), which audits
``byok.activated`` / ``byok.deactivated``.

Rules:
- DEFAULT OFF: only an explicit true value lets the business's own
  key resolve. A business that never configured it keeps the
  platform key (or the "not configured" message) — adding keys is
  still allowed while OFF, so the owner can set up before enabling.
- Turning the switch off after use is safe by construction: key
  rows stay stored (this module only reads), and a run already
  started keeps its recorded cost_basis; only *new* resolutions
  skip the customer key.
"""
from __future__ import annotations

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import BusinessSetting

# Configuration key (a BusinessSetting row, per business).
BYOK_ENABLED_KEY = "byok.enabled"

_TRUE_VALUES = ("true", "1", "yes", "on")


def _setting(session: Session, *, business_id: UUID, key: str) -> str | None:
    return session.scalar(
        select(BusinessSetting.setting_value).where(
            BusinessSetting.business_id == business_id,
            BusinessSetting.setting_key == key,
        )
    )


def byok_enabled(session: Session, *, business_id: UUID) -> bool:
    """The per-business BYOK switch. DEFAULT OFF: only an explicit
    true value lets the business's own key resolve."""
    value = _setting(session, business_id=business_id, key=BYOK_ENABLED_KEY)
    return (value or "").strip().lower() in _TRUE_VALUES
