"""Offline validation of correlated API and Web acceptance evidence.

This module never fetches provider data. Callers must supply independently
observed records and an explicit freshness window; incomplete or mismatched
identity is never promoted to PASS.
"""
from __future__ import annotations

import re
from datetime import datetime
from typing import Any, Mapping
from urllib.parse import urlsplit


_SHA40 = re.compile(r"^[0-9a-fA-F]{40}$")
_SHA12 = re.compile(r"^[0-9a-fA-F]{12}$")
_NONTERMINAL_STATES = {"queued", "building", "pending", "in_progress"}


def _text(record: Mapping[str, Any], key: str) -> str | None:
    value = record.get(key)
    if not isinstance(value, str) or not value.strip():
        return None
    return value.strip()


def _https_url(value: str | None) -> bool:
    if value is None:
        return False
    try:
        parsed = urlsplit(value)
        return (
            parsed.scheme == "https"
            and bool(parsed.hostname)
            and parsed.username is None
            and parsed.password is None
            and not parsed.query
            and not parsed.fragment
        )
    except ValueError:
        return False


def _https_origin(value: str | None) -> bool:
    if not _https_url(value):
        return False
    parsed = urlsplit(value or "")
    return parsed.path in ("", "/")


def _timestamp(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        return None
    return parsed


def _csp_connect_sources(header: str) -> set[str]:
    for directive in header.split(";"):
        tokens = directive.strip().split()
        if tokens and tokens[0].lower() == "connect-src":
            return set(tokens[1:])
    return set()


def validate_acceptance_evidence(
    *,
    expected_sha: str,
    expected_environment: str,
    expected_api_origin: str,
    expected_web_origin: str,
    ci: Mapping[str, Any],
    api: Mapping[str, Any],
    web: Mapping[str, Any],
    now: datetime,
    max_age_seconds: int,
) -> dict[str, Any]:
    """Return PASS only when independent API/Web and exact-head CI evidence agree.

    The freshness window is intentionally caller-supplied: no fixed age limit
    has been approved for this project. Timestamps must be timezone-aware.
    """
    unverified: list[str] = []
    failures: list[str] = []

    def need(condition: bool, reason: str) -> None:
        if not condition:
            unverified.append(reason)

    def fail(condition: bool, reason: str) -> None:
        if not condition:
            failures.append(reason)

    if not isinstance(expected_sha, str) or not _SHA40.fullmatch(expected_sha):
        return {
            "status": "NOT VERIFIED",
            "reasons": ["expected_sha must be a full 40-character hexadecimal SHA"],
        }
    if not isinstance(expected_environment, str) or not expected_environment.strip():
        return {"status": "NOT VERIFIED", "reasons": ["expected_environment is required"]}
    if not _https_origin(expected_api_origin) or not _https_origin(expected_web_origin):
        return {
            "status": "NOT VERIFIED",
            "reasons": ["expected API and Web values must be exact HTTPS origins"],
        }
    if not isinstance(now, datetime) or now.tzinfo is None or now.utcoffset() is None:
        return {"status": "NOT VERIFIED", "reasons": ["now must be timezone-aware"]}
    if (
        isinstance(max_age_seconds, bool)
        or not isinstance(max_age_seconds, int)
        or max_age_seconds < 0
    ):
        return {
            "status": "NOT VERIFIED",
            "reasons": ["max_age_seconds must be an explicit non-negative integer"],
        }

    expected_sha = expected_sha.lower()
    expected_fingerprint = expected_sha[:12]

    ci_sha = _text(ci, "head_sha")
    need(ci_sha is not None, "CI head SHA is missing")
    if ci_sha is not None:
        need(
            bool(_SHA40.fullmatch(ci_sha)) and ci_sha.lower() == expected_sha,
            "CI head SHA does not match the expected full SHA",
        )
    ci_conclusion = _text(ci, "conclusion")
    need(ci_conclusion is not None, "exact-head CI conclusion is missing")
    if ci_conclusion is not None:
        fail(ci_conclusion.lower() == "success", "exact-head CI conclusion is not success")

    def check_identity(surface: str, record: Mapping[str, Any]) -> None:
        need(
            _text(record, "deployment_id") is not None,
            f"{surface} deployment ID is missing",
        )

        deployment_url = _text(record, "immutable_url")
        need(
            _https_url(deployment_url),
            f"{surface} immutable HTTPS deployment URL is missing or invalid",
        )

        environment = _text(record, "environment")
        need(environment is not None, f"{surface} environment is missing")
        if environment is not None:
            need(
                environment == expected_environment,
                f"{surface} environment does not match the expected environment",
            )

        source_sha = _text(record, "source_sha")
        need(
            source_sha is not None and bool(_SHA40.fullmatch(source_sha or "")),
            f"{surface} full 40-character source SHA is missing or invalid",
        )
        if source_sha is not None and _SHA40.fullmatch(source_sha):
            need(
                source_sha.lower() == expected_sha,
                f"{surface} source SHA does not match the expected full SHA",
            )

        terminal_status = _text(record, "terminal_status")
        need(terminal_status is not None, f"{surface} terminal deployment status is missing")
        if terminal_status is not None:
            normalized_status = terminal_status.lower()
            if normalized_status in _NONTERMINAL_STATES:
                need(False, f"{surface} deployment has not reached terminal status")
            else:
                fail(
                    normalized_status == "success",
                    f"{surface} deployment did not reach successful terminal status",
                )

        observed_at = _timestamp(record.get("timestamp"))
        need(
            observed_at is not None,
            f"{surface} timezone-aware evidence timestamp is missing or invalid",
        )
        if observed_at is not None:
            age_seconds = (now - observed_at).total_seconds()
            need(
                age_seconds >= 0,
                f"{surface} evidence timestamp is in the future",
            )
            need(
                age_seconds <= max_age_seconds,
                f"{surface} evidence is stale for the supplied freshness window",
            )

    check_identity("API", api)
    check_identity("Web", web)

    api_version_commit = _text(api, "version_commit")
    need(
        api_version_commit is not None and bool(_SHA12.fullmatch(api_version_commit or "")),
        "API /version commit fingerprint is missing or invalid",
    )
    if api_version_commit is not None and _SHA12.fullmatch(api_version_commit):
        need(
            api_version_commit.lower() == expected_fingerprint,
            "API /version fingerprint does not match the expected full SHA",
        )

    for key, reason in (
        ("health_status_code", "API /health HTTP status evidence is missing"),
        ("health_status", "API /health body status evidence is missing"),
    ):
        need(api.get(key) is not None, reason)
    if api.get("health_status_code") is not None and api.get("health_status") is not None:
        fail(
            api.get("health_status_code") == 200 and api.get("health_status") == "ok",
            "API /health did not return HTTP 200/status ok",
        )

    for key, reason in (
        ("ready_status_code", "API /readyz HTTP status evidence is missing"),
        ("ready_status", "API /readyz body status evidence is missing"),
    ):
        need(api.get(key) is not None, reason)
    if api.get("ready_status_code") is not None and api.get("ready_status") is not None:
        fail(
            api.get("ready_status_code") == 200 and api.get("ready_status") == "ready",
            "API /readyz did not return HTTP 200/status ready",
        )

    cors_origin = _text(api, "access_control_allow_origin")
    need(cors_origin is not None, "published API Access-Control-Allow-Origin header is missing")
    if cors_origin is not None:
        fail(
            cors_origin == expected_web_origin,
            "published API CORS origin does not exactly match the expected Web origin",
        )

    need(web.get("http_status") is not None, "canonical Web HTTP status evidence is missing")
    if web.get("http_status") is not None:
        fail(web.get("http_status") == 200, "canonical Web deployment did not return HTTP 200")

    build_fingerprint = _text(web, "build_fingerprint")
    need(
        build_fingerprint is not None and bool(_SHA12.fullmatch(build_fingerprint or "")),
        "Web build fingerprint is missing or invalid",
    )
    if build_fingerprint is not None and _SHA12.fullmatch(build_fingerprint):
        need(
            build_fingerprint.lower() == expected_fingerprint,
            "Web build fingerprint does not match the expected full SHA",
        )

    csp_header = _text(web, "content_security_policy")
    need(
        csp_header is not None,
        "published enforced Web Content-Security-Policy header is missing",
    )
    if csp_header is not None:
        sources = _csp_connect_sources(csp_header)
        need(bool(sources), "published CSP connect-src directive is missing")
        if sources:
            fail("*" not in sources, "published CSP connect-src contains a wildcard")
            fail(
                expected_api_origin in sources,
                "published CSP connect-src does not contain the exact expected API origin",
            )

    reasons = unverified + failures
    if failures:
        status = "FAIL"
    elif unverified:
        status = "NOT VERIFIED"
    else:
        status = "PASS"
    return {"status": status, "reasons": reasons}
