"""CORS origin policy for the API.

The policy combines exact first-party Cloudflare Pages origins with two
operator-owned environment settings:

* ``CORS_ALLOWED_ORIGINS`` — additional exact origins, comma-separated.
* ``CORS_ALLOWED_ORIGIN_REGEX`` — optional regex for the Vercel project
  alias family, matched against the whole ``Origin`` header.

The stable demo and the current PR preview are explicit literal origins below.
Other Pages previews are not implicitly trusted; operators must add each
required origin to ``CORS_ALLOWED_ORIGINS``. The regex is optional and is
not a wildcard origin. No ``*`` origin is accepted, and credentials remain
enabled only for origins admitted by these allowlists.
"""
from __future__ import annotations

import os

ORIGINS_ENV = "CORS_ALLOWED_ORIGINS"
ORIGIN_REGEX_ENV = "CORS_ALLOWED_ORIGIN_REGEX"

# Exact first-party Cloudflare Pages origins used by the stable demo and the
# current PR preview. These are literal origins, not a wildcard or
# a suffix match; every other preview must be added through the operator-owned
# CORS_ALLOWED_ORIGINS setting before it can call the API from a browser.
FIRST_PARTY_EXACT_ORIGINS = (
    "https://ai-business-assistant-web.pages.dev",
    "https://aiba-platform-tenant-identit.ai-business-assistant-web.pages.dev",
)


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
    """Read operator allowlists plus the two exact first-party demo origins."""
    configured = parse_allowed_origins(os.getenv(ORIGINS_ENV))
    # Keep first-party origins explicit and deduplicate without changing order.
    exact_origins = list(dict.fromkeys((*FIRST_PARTY_EXACT_ORIGINS, *configured)))
    return exact_origins, parse_origin_regex(os.getenv(ORIGIN_REGEX_ENV))
