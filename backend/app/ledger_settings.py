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
- D7 (2026-11-30): the read resolves through the general registry
  (``app.feature_switches``) — the tier default is OFF at every
  tier, so the "explicit true only" rule above still holds exactly,
  and the operator kill switch (``FEATURE_LEDGER_KILL``) now beats
  a per-business ``true`` as well. The key contract is unchanged.
"""
from __future__ import annotations

from uuid import UUID

from sqlalchemy.orm import Session

from app.feature_switches import is_feature_enabled

# Configuration key (a BusinessSetting row, per business).
LEDGER_ENABLED_KEY = "ledger.enabled"


def ledger_enabled(session: Session, *, business_id: UUID) -> bool:
    """The per-business ledger switch. DEFAULT OFF: only an explicit
    true value enables posting for the business. Resolves through
    the general feature registry (D7) — see its docstring for the
    kill-switch rule."""
    return is_feature_enabled(session, business_id=business_id, feature_key="ledger")
