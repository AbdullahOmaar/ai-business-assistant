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


def byok_master_key() -> str:
    """The platform BYOK master key (a Vercel secret, never in code).

    Read here — not in ``app.byok_keys`` directly — so durable
    steps (which run in the sandbox) see the LIVE process env
    through this passthrough module, exactly like
    ``durable_database_url`` above. Empty when unset; callers turn
    that into a designed 503, never a stack trace.
    """
    return os.environ.get("BYOK_MASTER_KEY", "").strip()


def platform_openai_key() -> str:
    """The platform OpenAI key, for the same live-env reason as
    ``byok_master_key`` (steps that resolve a key read it here)."""
    return os.environ.get("OPENAI_API_KEY", "").strip()


def secret_from_env(name: str) -> str:
    """A named secret from the live process environment (3A-1).

    Integration settings store only the NAME of the environment
    variable that holds a secret (for example an Odoo API key);
    the secret value itself is resolved here, at call time, and
    never persisted. Empty when unset — callers turn that into a
    designed error, never a stack trace. The value is never logged
    by this module."""
    return os.environ.get(name, "").strip()
