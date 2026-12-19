"""Exact-origin CORS policy for the API.

The stable Cloudflare Pages demo and current PR preview are explicit literal
origins. Additional deployment origins are supplied through the operator-owned
``CORS_ALLOWED_ORIGINS`` setting as a comma-separated exact-origin list.
No origin regex, wildcard, suffix match, or scheme relaxation is accepted.
"""
from __future__ import annotations

import os
from urllib.parse import urlsplit

ORIGINS_ENV = "CORS_ALLOWED_ORIGINS"

# Exact first-party Cloudflare Pages origins used by the stable demo and the
# current PR preview. Other preview origins must be added explicitly by the
# operator before browser access is permitted.
FIRST_PARTY_EXACT_ORIGINS = (
    "https://ai-business-assistant-web.pages.dev",
    "https://aiba-platform-tenant-identit.ai-business-assistant-web.pages.dev",
)


def _validate_exact_origin(origin: str) -> str:
    """Reject wildcards and values that are not serialized HTTP(S) origins."""
    if "*" in origin:
        raise ValueError("CORS_ALLOWED_ORIGINS must contain exact origins; wildcards are forbidden.")
    try:
        parsed = urlsplit(origin)
        hostname = parsed.hostname
        # Accessing .port validates malformed port syntax.
        _ = parsed.port
    except ValueError as exc:
        raise ValueError("CORS_ALLOWED_ORIGINS contains an invalid origin.") from exc
    if (
        parsed.scheme not in {"https", "http"}
        or not parsed.netloc
        or not hostname
        or parsed.username is not None
        or parsed.password is not None
        or parsed.path not in {"", "/"}
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError("CORS_ALLOWED_ORIGINS must contain origin-only HTTP(S) URLs.")
    if parsed.scheme == "http" and hostname not in {"localhost", "127.0.0.1", "::1"}:
        raise ValueError("Non-local CORS origins must use HTTPS.")
    return origin.rstrip("/")


def parse_allowed_origins(raw: str | None) -> list[str]:
    """Split and validate exact origins; blanks are dropped and trailing slashes removed."""
    if not raw:
        return []
    return list(dict.fromkeys(
        _validate_exact_origin(origin.strip())
        for origin in raw.split(",")
        if origin.strip()
    ))


def cors_settings() -> list[str]:
    """Read operator exact origins plus the two literal first-party demo origins."""
    configured = parse_allowed_origins(os.getenv(ORIGINS_ENV))
    return list(dict.fromkeys((*FIRST_PARTY_EXACT_ORIGINS, *configured)))
