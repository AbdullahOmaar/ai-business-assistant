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
- D7 (2026-11-30): the read resolves through the general registry
  (``app.feature_switches``) — the tier default is OFF at every
  tier, so the "explicit true only" rule above still holds exactly,
  and the operator kill switch (``FEATURE_DURABLE_ENGINE_KILL``)
  now beats a per-business ``true`` as well. The key contract is
  unchanged.
"""
from __future__ import annotations

from uuid import UUID

from sqlalchemy.orm import Session

from app.feature_switches import is_feature_enabled

# Configuration key (a BusinessSetting row, per business).
DURABLE_ENGINE_ENABLED_KEY = "durable_engine.enabled"


def durable_engine_enabled(session: Session, *, business_id: UUID) -> bool:
    """The per-business master switch. DEFAULT OFF: only an explicit
    true value enables the durable engine. Resolves through the
    general feature registry (D7) — see its docstring for the
    kill-switch rule."""
    return is_feature_enabled(session, business_id=business_id, feature_key="durable_engine")
