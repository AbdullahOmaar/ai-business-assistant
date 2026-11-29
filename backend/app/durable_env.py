"""Host-side environment reads for the durable engine (D2, 3A-960).

The SDK sandbox re-imports workflow modules with a FROZEN copy of
``os.environ`` (taken when ``vercel.workflow`` is first imported).
A step that reads ``os.environ`` directly would see that stale copy:
in tests ``DATABASE_URL`` is set after the first import, so the step
would see nothing and fail.

This module is declared a passthrough module in the registry's
``SandboxPolicy`` (see ``durable_engine``), so the sandbox serves the
HOST's copy of it: its reads see the live process environment. It
holds no state of its own — one pure env read — so sharing it across
runs is safe.
"""
from __future__ import annotations

import os


def durable_database_url() -> str:
    """The database URL the steps open their session from (raw — no
    validation here; the PostgreSQL validation lives in
    ``app.database.get_database_url`` and the sqlite branch in
    ``durable_engine._step_session``)."""
    return os.environ.get("DATABASE_URL", "").strip()
