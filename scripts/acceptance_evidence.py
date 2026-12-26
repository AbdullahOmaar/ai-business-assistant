"""Offline strict validation of provider-correlated API/Web acceptance evidence.

No network, provider, browser, database, or deployment actions are performed.
Evidence must be independently observed and supplied by the caller. Missing
facts produce NOT VERIFIED; observed contradictions/failures produce FAIL.
"""
from __future__ import annotations

import re
from datetime import datetime
from typing import Any, Mapping, Sequence
from urllib.parse import urlsplit

_SHA40 = re.compile(r"^[0-9a-f]{40}$")
_SHA12 = re.compile(r"^[0-9a-f]{12}$")
_NONTERMINAL = {"queued", "building", "pending", "in_progress"}
_DEFAULT_SECURITY_HEADERS = {
    "x-frame-options": "DENY",
    "x-content-type-options": "nosniff",
    "referrer-policy": "strict-origin-when-cross-origin",
    "permissions-policy": "camera=(), microphone=(), geolocation=(), payment=(), usb=()",
}


def _text(record: Mapping[str, Any], key: str) -> str | None:
    value = record.get(key)
    return value.strip() if isinstance(value, str) and value.strip() else None


def _parsed_https(value: str | None):
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = urlsplit(value)
        _ = parsed.port
    except ValueError:
        return None
    if (parsed.scheme != "https" or not parsed.hostname or parsed.username is not None
            or parsed.password is not None or parsed.query or parsed.fragment):
        return None
    return parsed


def _https_url(value: str | None) -> bool:
    return _parsed_https(value) is not None


def _https_origin(value: str | None) -> bool:
    parsed = _parsed_https(value)
    if parsed is None or parsed.path not in ("", "/"):
        return False
    return value == f"https://{parsed.netloc.lower()}"


def _timestamp(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo is not None and parsed.utcoffset() is not None else None


def _connect_src(header: str) -> tuple[list[set[str]], int]:
    directives = []
    for directive in header.split(";"):
        tokens = directive.strip().split()
        if tokens and tokens[0].lower() == "connect-src":
            directives.append(set(tokens[1:]))
    return directives, len(directives)


def _origin_source(value: str) -> bool:
    if value == "'self'":
        return True
    return _https_origin(value)


def validate_acceptance_evidence(
    *,
    expected_sha: str,
    expected_environment: str,
    expected_api_origin: str,
    expected_web_origin: str,
    expected_repository: str,
    expected_pull_request: int,
    expected_branch: str,
    expected_api_provider: str,
    expected_api_project: str,
    expected_web_provider: str,
    expected_web_project: str,
    expected_connect_sources: Sequence[str],
    ci: Mapping[str, Any],
    api: Mapping[str, Any],
    web: Mapping[str, Any],
    now: datetime,
    max_age_seconds: int,
    expected_security_headers: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """Validate one exact candidate across CI, provider identities and live evidence.

    Freshness is caller-supplied; this function invents no project age limit.
    The API and Web deployment IDs remain independent, while both must correlate
    to the same repository/PR/branch/full source SHA/environment.
    """
    missing: list[str] = []
    identity_mismatches: list[str] = []
    failures: list[str] = []

    def need(ok: bool, reason: str) -> None:
        if not ok:
            missing.append(reason)

    def block(ok: bool, reason: str) -> None:
        if not ok:
            identity_mismatches.append(reason)

    def fail(ok: bool, reason: str) -> None:
        if not ok:
            failures.append(reason)

    if not isinstance(expected_sha, str) or not _SHA40.fullmatch(expected_sha):
        return {"status": "NOT VERIFIED", "reasons": ["expected_sha must be a full 40-character lowercase SHA"]}
    if not all(isinstance(v, str) and v.strip() for v in (
        expected_environment, expected_repository, expected_branch,
        expected_api_provider, expected_api_project, expected_web_provider, expected_web_project,
    )):
        return {"status": "NOT VERIFIED", "reasons": ["expected environment/repository/branch/provider/project identity is incomplete"]}
    if isinstance(expected_pull_request, bool) or not isinstance(expected_pull_request, int) or expected_pull_request <= 0:
        return {"status": "NOT VERIFIED", "reasons": ["expected_pull_request must be a positive integer"]}
    if not _https_origin(expected_api_origin) or not _https_origin(expected_web_origin):
        return {"status": "NOT VERIFIED", "reasons": ["expected API and Web values must be exact canonical HTTPS origins"]}
    if not isinstance(now, datetime) or now.tzinfo is None or now.utcoffset() is None:
        return {"status": "NOT VERIFIED", "reasons": ["now must be timezone-aware"]}
    if isinstance(max_age_seconds, bool) or not isinstance(max_age_seconds, int) or max_age_seconds < 0:
        return {"status": "NOT VERIFIED", "reasons": ["max_age_seconds must be an explicit non-negative integer"]}
    if not isinstance(expected_connect_sources, (list, tuple, set)) or not expected_connect_sources:
        return {"status": "NOT VERIFIED", "reasons": ["expected_connect_sources must be a non-empty exact allowlist"]}
    expected_sources = set(expected_connect_sources)
    if ("'self'" not in expected_sources or expected_api_origin not in expected_sources
            or any(not _origin_source(source) for source in expected_sources)):
        return {"status": "NOT VERIFIED", "reasons": ["expected_connect_sources contains a missing or non-exact source"]}

    sha = expected_sha
    fingerprint = sha[:12]
    required_jobs = ("backend-accounting", "all-checks-passed")

    # CI must describe the exact full SHA and required terminal jobs, not just a green badge.
    ci_head = _text(ci, "head_sha")
    need(ci_head is not None and bool(_SHA40.fullmatch(ci_head or "")), "CI full head SHA is missing or invalid")
    if ci_head is not None:
        block(ci_head == sha, "CI head SHA does not match expected full SHA")
    ci_conclusion = _text(ci, "conclusion")
    need(ci_conclusion is not None, "exact-head CI conclusion is missing")
    if ci_conclusion is not None:
        fail(ci_conclusion.lower() == "success", "exact-head CI conclusion is not success")
    run_id = ci.get("run_id")
    need(isinstance(run_id, int) and not isinstance(run_id, bool) and run_id > 0, "exact-head Verify run ID is missing")
    run_url = _text(ci, "run_url")
    need(_https_url(run_url), "exact-head Verify run URL is missing or invalid")
    jobs = ci.get("jobs")
    need(isinstance(jobs, Mapping), "exact-head CI job verdicts are missing")
    if isinstance(jobs, Mapping):
        for job in required_jobs:
            verdict = jobs.get(job)
            need(isinstance(verdict, str) and bool(verdict.strip()), f"CI job {job} verdict is missing")
            if isinstance(verdict, str) and verdict.strip():
                fail(verdict.lower() == "success", f"CI job {job} did not succeed")

    def check_record(surface: str, record: Mapping[str, Any], *, provider: str,
                     project: str, origin: str) -> None:
        for key, label in (("deployment_id", "deployment ID"), ("provider", "provider"),
                           ("project", "project"), ("surface", "surface")):
            need(_text(record, key) is not None, f"{surface} {label} is missing")
        record_provider = _text(record, "provider")
        record_project = _text(record, "project")
        record_surface = _text(record, "surface")
        if record_provider is not None:
            block(record_provider == provider, f"{surface} provider does not match expected provider")
        if record_project is not None:
            block(record_project == project, f"{surface} project does not match expected project")
        if record_surface is not None:
            block(record_surface == surface, f"{surface} surface identity is mismatched")

        immutable = _text(record, "immutable_url")
        need(_https_url(immutable), f"{surface} immutable HTTPS deployment URL is missing or invalid")
        origin_url = _text(record, "origin_url")
        need(_https_origin(origin_url), f"{surface} canonical origin_url is missing or invalid")
        if origin_url is not None:
            block(origin_url == origin, f"{surface} origin_url does not match expected canonical origin")
        if immutable is not None and _https_url(immutable) and origin_url is not None and _https_origin(origin_url):
            parsed = _parsed_https(immutable)
            immutable_origin = f"https://{parsed.netloc.lower()}"
            block(immutable_origin == origin_url, f"{surface} origin_url does not match immutable deployment URL")

        environment = _text(record, "environment")
        need(environment is not None, f"{surface} environment is missing")
        if environment is not None:
            block(environment == expected_environment, f"{surface} environment does not match expected environment")
        branch = _text(record, "branch")
        need(branch is not None, f"{surface} branch is missing")
        if branch is not None:
            block(branch == expected_branch, f"{surface} branch does not match expected branch")
        repository = _text(record, "repository")
        need(repository is not None, f"{surface} repository is missing")
        if repository is not None:
            block(repository == expected_repository, f"{surface} repository does not match expected repository")
        pull_request = record.get("pull_request")
        need(isinstance(pull_request, int) and not isinstance(pull_request, bool), f"{surface} PR number is missing")
        if isinstance(pull_request, int) and not isinstance(pull_request, bool):
            block(pull_request == expected_pull_request, f"{surface} PR number does not match expected PR")

        source_sha = _text(record, "source_sha")
        need(source_sha is not None and bool(_SHA40.fullmatch(source_sha or "")),
             f"{surface} full 40-character source SHA is missing or invalid")
        if source_sha is not None and _SHA40.fullmatch(source_sha):
            block(source_sha == sha, f"{surface} source SHA does not match expected full SHA")
        state = _text(record, "terminal_status")
        need(state is not None, f"{surface} terminal provider status is missing")
        if state is not None:
            normalized = state.lower()
            need(normalized not in _NONTERMINAL, f"{surface} deployment has not reached terminal status")
            if normalized not in _NONTERMINAL:
                fail(normalized == "success", f"{surface} deployment did not reach successful terminal status")
        observed = _timestamp(record.get("timestamp"))
        need(observed is not None, f"{surface} timezone-aware evidence timestamp is missing or invalid")
        if observed is not None:
            age = (now - observed).total_seconds()
            need(age >= 0, f"{surface} evidence timestamp is in the future")
            need(age <= max_age_seconds, f"{surface} evidence is stale for supplied freshness window")

        correlation = record.get("provider_correlation")
        need(isinstance(correlation, Mapping), f"{surface} provider correlation record is missing")
        if isinstance(correlation, Mapping):
            expected = {
                "repository": expected_repository, "pull_request": expected_pull_request,
                "branch": expected_branch, "provider": provider, "project": project,
                "deployment_id": _text(record, "deployment_id"), "immutable_url": immutable,
                "origin_url": origin, "environment": expected_environment,
                "source_sha": sha, "surface": surface,
            }
            for key, value in expected.items():
                if correlation.get(key) is None:
                    need(False, f"{surface} provider correlation {key} is missing")
                elif correlation.get(key) != value:
                    block(False, f"{surface} provider correlation {key} does not match candidate identity")

    check_record("API", api, provider=expected_api_provider, project=expected_api_project, origin=expected_api_origin)
    check_record("Web", web, provider=expected_web_provider, project=expected_web_project, origin=expected_web_origin)

    # API live runtime, positive CORS and two independently named negative controls.
    for key, reason in (("health_status_code", "API /health HTTP status is missing"),
                        ("health_status", "API /health body status is missing"),
                        ("ready_status_code", "API /readyz HTTP status is missing"),
                        ("ready_status", "API /readyz body status is missing")):
        need(api.get(key) is not None, reason)
    if api.get("health_status_code") is not None and api.get("health_status") is not None:
        fail(api.get("health_status_code") == 200 and api.get("health_status") == "ok",
             "API /health did not return HTTP 200/status ok")
    if api.get("ready_status_code") is not None and api.get("ready_status") is not None:
        fail(api.get("ready_status_code") == 200 and api.get("ready_status") == "ready",
             "API /readyz did not return HTTP 200/status ready")
    api_fp = _text(api, "version_commit")
    need(api_fp is not None and bool(_SHA12.fullmatch(api_fp or "")), "API /version commit fingerprint is missing or invalid")
    if api_fp is not None and _SHA12.fullmatch(api_fp):
        fail(api_fp == fingerprint, "API /version fingerprint does not match expected SHA")
    api_version_environment = _text(api, "version_environment")
    need(api_version_environment is not None, "API /version environment is missing")
    if api_version_environment is not None:
        fail(api_version_environment == expected_environment, "API /version environment does not match expected environment")
    api_mode = _text(api, "deployment_mode")
    need(api_mode is not None, "API /version deploymentMode is missing")
    positive_cors = _text(api, "access_control_allow_origin")
    need(positive_cors is not None, "published API Access-Control-Allow-Origin is missing")
    if positive_cors is not None:
        fail(positive_cors == expected_web_origin, "published API CORS origin does not exactly match expected Web origin")
    negative_controls = api.get("cors_negative_controls")
    need(isinstance(negative_controls, list), "API CORS negative-control evidence is missing")
    if isinstance(negative_controls, list):
        names = set()
        for index, control in enumerate(negative_controls):
            if not isinstance(control, Mapping):
                missing.append(f"API CORS negative control {index} is malformed")
                continue
            name = _text(control, "kind")
            need(name in {"unlisted", "lookalike"}, f"API CORS negative control {index} kind is invalid")
            if name:
                names.add(name)
            request_origin = _text(control, "request_origin")
            need(_https_origin(request_origin), f"API CORS negative control {index} request origin is invalid")
            fail(control.get("access_control_allow_origin") in (None, ""),
                 f"API CORS negative control {index} unexpectedly returned Access-Control-Allow-Origin")
            need(control.get("browser_read_blocked") is True,
                 f"API CORS negative control {index} browser read denial is missing")
            if request_origin is not None:
                fail(request_origin != expected_web_origin,
                     f"API CORS negative control {index} reused the approved Web origin")
        need(names == {"unlisted", "lookalike"}, "API CORS requires both unlisted and lookalike negative controls")

    # Web canonical response, runtime config, exact enforced CSP and security headers.
    need(web.get("http_status") is not None, "canonical Web HTTP status is missing")
    if web.get("http_status") is not None:
        fail(web.get("http_status") == 200, "canonical Web deployment did not return HTTP 200")
    web_fp = _text(web, "build_fingerprint")
    need(web_fp is not None and bool(_SHA12.fullmatch(web_fp or "")), "Web build fingerprint is missing or invalid")
    if web_fp is not None and _SHA12.fullmatch(web_fp):
        fail(web_fp == fingerprint, "Web build fingerprint does not match expected SHA")
    runtime_api = _text(web, "runtime_config_api_base_url")
    need(runtime_api is not None, "Web runtime-config apiBaseUrl is missing")
    if runtime_api is not None:
        fail(runtime_api == expected_api_origin, "Web runtime-config apiBaseUrl is not the exact expected API origin")
    need(web.get("runtime_config_has_no_secrets") is True, "Web runtime-config secret-exclusion evidence is missing")
    csp = _text(web, "content_security_policy")
    need(csp is not None, "published enforced Web Content-Security-Policy is missing")
    if csp is not None:
        directives, count = _connect_src(csp)
        need(count >= 1, "published CSP connect-src directive is missing")
        fail(count <= 1, "published CSP contains duplicate connect-src directives")
        if count == 1:
            sources = directives[0]
            fail(sources == expected_sources, "published CSP connect-src does not exactly equal approved origin allowlist")
            fail(not any(not _origin_source(source) for source in sources),
                 "published CSP connect-src contains wildcard, broad scheme, path, or non-exact source")
    headers = web.get("security_headers")
    expected_headers = dict(expected_security_headers or _DEFAULT_SECURITY_HEADERS)
    need(isinstance(headers, Mapping), "published Web security-header evidence is missing")
    if isinstance(headers, Mapping):
        normalized = {str(k).lower(): v for k, v in headers.items()}
        for key, value in expected_headers.items():
            need(key in normalized, f"published Web security header {key} is missing")
            if key in normalized:
                fail(normalized[key] == value, f"published Web security header {key} does not match expected value")
        fail(set(normalized) == set(expected_headers), "published Web security-header set has unexpected or missing fields")

    reasons = missing + identity_mismatches + failures
    status = "FAIL" if failures else (
        "BLOCKED" if identity_mismatches else ("NOT VERIFIED" if missing else "PASS")
    )
    return {"status": status, "reasons": reasons}
