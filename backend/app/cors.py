"""Exact-origin CORS policy for the API.

The stable Cloudflare Pages demo and current PR preview are explicit literal
origins. Additional deployment origins are supplied through the operator-owned
``CORS_ALLOWED_ORIGINS`` setting as a comma-separated exact-origin list.
No origin regex, wildcard, suffix match, or scheme relaxation is accepted.
"""
from __future__ import annotations

import os

ORIGINS_ENV = "CORS_ALLOWED_ORIGINS"

# Exact first-party Cloudflare Pages origins used by the stable demo and the
# current PR preview. Other preview origins must be added explicitly by the
# operator before browser access is permitted.
FIRST_PARTY_EXACT_ORIGINS = (
    "https://ai-business-assistant-web.pages.dev",
    "https://aiba-platform-tenant-identit.ai-business-assistant-web.pages.dev",
)


def parse_allowed_origins(raw: str | None) -> list[str]:
    """Split the exact-origin list; blanks are dropped and trailing slashes removed."""
    if not raw:
        return []
    return [origin.strip().rstrip("/") for origin in raw.split(",") if origin.strip()]


def cors_settings() -> list[str]:
    """Read operator exact origins plus the two literal first-party demo origins."""
    configured = parse_allowed_origins(os.getenv(ORIGINS_ENV))
    return list(dict.fromkeys((*FIRST_PARTY_EXACT_ORIGINS, *configured)))
