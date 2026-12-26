"""Exact CORS policy backed by the shared origin-policy.json."""
from __future__ import annotations

import json
import os
from pathlib import Path
from urllib.parse import urlsplit

POLICY_PATH = Path(__file__).with_name("origin-policy.json")


def _exact_https_origin(value: str, *, provider_alias: bool = False) -> str:
    if "*" in value:
        raise ValueError("Origin must be exact; wildcard origins are forbidden.")
    try:
        parsed = urlsplit(value)
        _ = parsed.port
    except ValueError as exc:
        raise ValueError("Origin is invalid.") from exc
    if (parsed.scheme != "https" or not parsed.netloc or not parsed.hostname
        or parsed.username is not None or parsed.password is not None
        or parsed.path not in ("", "/") or parsed.query or parsed.fragment
        or value.rstrip("/") != f"https://{parsed.netloc}"):
        raise ValueError("Origin must be an exact HTTPS origin.")
    if not provider_alias and parsed.hostname.lower().endswith((".vercel.app", ".pages.dev")):
        raise ValueError("Production origin must use an exact custom domain.")
    return f"{parsed.scheme}://{parsed.netloc}"


def load_origin_policy() -> dict:
    try:
        policy = json.loads(POLICY_PATH.read_text(encoding="utf-8"))
        demo = policy["demoPreview"]
        if policy["version"] != 1 or not demo["apiOrigins"] or not demo["webOrigins"]:
            raise ValueError("Shared origin policy is incomplete.")
        for value in (*demo["apiOrigins"], *demo["webOrigins"]):
            _exact_https_origin(value, provider_alias=True)
        for value in policy["connectSrcStatic"]:
            _exact_https_origin(value)
        if not isinstance(policy["probeHeader"], str) or not policy["probeHeader"].startswith("X-AIBA-"):
            raise ValueError("Shared probe header is invalid.")
        return policy
    except (OSError, KeyError, TypeError, json.JSONDecodeError) as exc:
        raise RuntimeError("Shared exact-origin policy is unavailable.") from exc


def _development_origins() -> list[str]:
    values = []
    for item in os.getenv("CORS_ALLOWED_ORIGINS", "").split(","):
        value = item.strip()
        if not value:
            continue
        try:
            parsed = urlsplit(value)
            # Accessing .port validates numeric syntax and the legal TCP range.
            _ = parsed.port
        except ValueError as exc:
            raise ValueError("Development CORS values must be exact origins.") from exc
        if ("*" in value or parsed.scheme not in ("http", "https") or not parsed.hostname
            or parsed.username is not None or parsed.password is not None
            or parsed.netloc.endswith(":")
            or parsed.path not in ("", "/") or parsed.query or parsed.fragment):
            raise ValueError("Development CORS values must be exact origins without wildcards or credentials.")
        if parsed.scheme == "http" and parsed.hostname not in ("localhost", "127.0.0.1", "::1"):
            raise ValueError("Non-local development origins must use HTTPS.")
        values.append(f"{parsed.scheme}://{parsed.netloc}")
    return list(dict.fromkeys(values))


def cors_settings() -> list[str]:
    mode = os.getenv("AIBA_DEPLOYMENT_MODE", "").strip().lower()
    if not mode:
        if os.getenv("VERCEL_ENV", "").strip().lower() in ("preview", "production"):
            raise RuntimeError("AIBA_DEPLOYMENT_MODE is required in production; browser access is disabled.")
        mode = "development"
    policy = load_origin_policy()
    if mode == "demo":
        return list(dict.fromkeys(policy["demoPreview"]["webOrigins"]))
    if mode == "production":
        origin = os.getenv("AIBA_PRODUCTION_WEB_ORIGIN", "").strip()
        if not origin:
            raise RuntimeError("AIBA_PRODUCTION_WEB_ORIGIN is required; browser access is disabled.")
        return [_exact_https_origin(origin)]
    if mode == "development":
        return _development_origins()
    raise RuntimeError("AIBA_DEPLOYMENT_MODE must be demo, production, or development.")
