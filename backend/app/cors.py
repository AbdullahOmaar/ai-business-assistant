"""CORS origin policy for the API.

Two independent allowlists:

* ``CORS_ALLOWED_ORIGINS`` — exact origins, comma-separated (unchanged).
* ``CORS_ALLOWED_ORIGIN_REGEX`` — one regular expression matched against the
  whole ``Origin`` header.

The regex exists because the frontend's origin is not stable: it changes when
the Vercel project is re-created, renamed, or served from a preview URL
(``ai-business-assistant-web-<suffix>-<team>.vercel.app``). An origin that is
missing from the exact list gets HTTP 400 on every preflight, the browser then
blocks every API call, and the signed-in user sees the app's "cannot reach the
data server" state instead of a working workspace. Allowing the project's own
alias family once keeps previews and re-created projects usable without
pinning each hostname.

Both values stay operator-owned environment settings; no origin is baked into
code.
"""
from __future__ import annotations

import os

ORIGINS_ENV = "CORS_ALLOWED_ORIGINS"
ORIGIN_REGEX_ENV = "CORS_ALLOWED_ORIGIN_REGEX"


def parse_allowed_origins(raw: str | None) -> list[str]:
    """Split the exact-origin list; blanks are dropped and trailing slashes removed."""
    if not raw:
        return []
    return [origin.strip().rstrip("/") for origin in raw.split(",") if origin.strip()]


def parse_origin_regex(raw: str | None) -> str | None:
    """Return a usable regex, or ``None`` when the setting is absent or blank."""
    if raw is None or not raw.strip():
        return None
    return raw.strip()


def cors_settings() -> tuple[list[str], str | None]:
    """Read both allowlists from the environment."""
    return (
        parse_allowed_origins(os.getenv(ORIGINS_ENV)),
        parse_origin_regex(os.getenv(ORIGIN_REGEX_ENV)),
    )
