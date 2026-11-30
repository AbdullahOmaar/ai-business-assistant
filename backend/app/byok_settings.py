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
- D7 (2026-11-30): the read resolves through the general registry
  (``app.feature_switches``) — the tier default is OFF at every
  tier, so the "explicit true only" rule above still holds exactly,
  and the operator kill switch (``FEATURE_BYOK_KILL``) now beats
  a per-business ``true`` as well. The key contract is unchanged.
"""
from __future__ import annotations

from uuid import UUID

from sqlalchemy.orm import Session

from app.feature_switches import is_feature_enabled

# Configuration key (a BusinessSetting row, per business).
BYOK_ENABLED_KEY = "byok.enabled"


def byok_enabled(session: Session, *, business_id: UUID) -> bool:
    """The per-business BYOK switch. DEFAULT OFF: only an explicit
    true value lets the business's own key resolve. Resolves through
    the general feature registry (D7) — see its docstring for the
    kill-switch rule."""
    return is_feature_enabled(session, business_id=business_id, feature_key="byok")
