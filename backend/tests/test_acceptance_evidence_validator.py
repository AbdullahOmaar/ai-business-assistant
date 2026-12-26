from datetime import datetime, timedelta, timezone
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

from acceptance_evidence import validate_acceptance_evidence  # noqa: E402


EXPECTED_SHA = "a" * 40
NOW = datetime(2026, 12, 26, 3, 0, tzinfo=timezone.utc)
API_ORIGIN = "https://api.example.test"
WEB_ORIGIN = "https://web.example.test"


def valid_records():
    api = {
        "deployment_id": "api-deploy-001",
        "immutable_url": "https://api-deploy-001.example.test",
        "environment": "preview",
        "source_sha": EXPECTED_SHA,
        "terminal_status": "success",
        "timestamp": (NOW - timedelta(minutes=2)).isoformat(),
        "version_commit": EXPECTED_SHA[:12],
        "health_status_code": 200,
        "health_status": "ok",
        "ready_status_code": 200,
        "ready_status": "ready",
        "access_control_allow_origin": WEB_ORIGIN,
    }
    web = {
        "deployment_id": "web-deploy-001",
        "immutable_url": "https://web-deploy-001.example.test",
        "environment": "preview",
        "source_sha": EXPECTED_SHA,
        "terminal_status": "success",
        "timestamp": (NOW - timedelta(minutes=3)).isoformat(),
        "http_status": 200,
        "build_fingerprint": EXPECTED_SHA[:12],
        "content_security_policy": (
            "default-src 'self'; "
            f"connect-src 'self' {API_ORIGIN}"
        ),
    }
    ci = {"head_sha": EXPECTED_SHA, "conclusion": "success"}
    return api, web, ci


def evaluate(api=None, web=None, ci=None, **overrides):
    valid_api, valid_web, valid_ci = valid_records()
    return validate_acceptance_evidence(
        expected_sha=overrides.pop("expected_sha", EXPECTED_SHA),
        expected_environment=overrides.pop("expected_environment", "preview"),
        expected_api_origin=overrides.pop("expected_api_origin", API_ORIGIN),
        expected_web_origin=overrides.pop("expected_web_origin", WEB_ORIGIN),
        ci=valid_ci if ci is None else ci,
        api=valid_api if api is None else api,
        web=valid_web if web is None else web,
        now=overrides.pop("now", NOW),
        max_age_seconds=overrides.pop("max_age_seconds", 600),
    )


def test_independent_api_and_web_records_pass_when_all_identity_matches():
    api, web, ci = valid_records()
    result = evaluate(api=api, web=web, ci=ci)
    assert result == {"status": "PASS", "reasons": []}
    assert api["deployment_id"] != web["deployment_id"]


def test_missing_deployment_id_is_not_verified():
    api, web, _ = valid_records()
    api.pop("deployment_id")
    result = evaluate(api=api, web=web)
    assert result["status"] == "NOT VERIFIED"
    assert "API deployment ID is missing" in result["reasons"]


def test_missing_full_sha_is_not_verified():
    api, web, _ = valid_records()
    web.pop("source_sha")
    result = evaluate(api=api, web=web)
    assert result["status"] == "NOT VERIFIED"
    assert "Web full 40-character source SHA is missing or invalid" in result["reasons"]


def test_wrong_environment_is_not_verified():
    api, web, _ = valid_records()
    web["environment"] = "production"
    result = evaluate(api=api, web=web)
    assert result["status"] == "NOT VERIFIED"
    assert "Web environment does not match the expected environment" in result["reasons"]


def test_api_web_full_sha_mismatch_is_not_verified():
    api, web, _ = valid_records()
    web["source_sha"] = "b" * 40
    result = evaluate(api=api, web=web)
    assert result["status"] == "NOT VERIFIED"
    assert "Web source SHA does not match the expected full SHA" in result["reasons"]


def test_api_and_web_short_fingerprint_mismatch_is_not_verified():
    api, web, _ = valid_records()
    api["version_commit"] = "b" * 12
    web["build_fingerprint"] = "c" * 12
    result = evaluate(api=api, web=web)
    assert result["status"] == "NOT VERIFIED"
    assert "API /version fingerprint does not match the expected full SHA" in result["reasons"]
    assert "Web build fingerprint does not match the expected full SHA" in result["reasons"]


def test_stale_evidence_is_not_verified_using_caller_supplied_window():
    api, web, _ = valid_records()
    api["timestamp"] = (NOW - timedelta(minutes=11)).isoformat()
    result = evaluate(api=api, web=web, max_age_seconds=600)
    assert result["status"] == "NOT VERIFIED"
    assert "API evidence is stale for the supplied freshness window" in result["reasons"]


def test_api_health_failure_is_a_fail_not_a_pass():
    api, web, _ = valid_records()
    api["health_status_code"] = 503
    result = evaluate(api=api, web=web)
    assert result["status"] == "FAIL"
    assert "API /health did not return HTTP 200/status ok" in result["reasons"]


def test_api_readiness_failure_is_a_fail_not_a_pass():
    api, web, _ = valid_records()
    api["ready_status_code"] = 503
    api["ready_status"] = "not_ready"
    result = evaluate(api=api, web=web)
    assert result["status"] == "FAIL"
    assert "API /readyz did not return HTTP 200/status ready" in result["reasons"]


def test_missing_published_headers_cannot_produce_pass():
    api, web, _ = valid_records()
    api.pop("access_control_allow_origin")
    web.pop("content_security_policy")
    result = evaluate(api=api, web=web)
    assert result["status"] == "NOT VERIFIED"
    assert "published API Access-Control-Allow-Origin header is missing" in result["reasons"]
    assert "published enforced Web Content-Security-Policy header is missing" in result["reasons"]


def test_mismatched_cors_origin_is_a_fail():
    api, web, _ = valid_records()
    api["access_control_allow_origin"] = "https://lookalike.example.test"
    result = evaluate(api=api, web=web)
    assert result["status"] == "FAIL"
    assert "published API CORS origin does not exactly match the expected Web origin" in result["reasons"]


def test_missing_or_mismatched_csp_connect_src_cannot_pass():
    api, web, _ = valid_records()
    web["content_security_policy"] = "default-src 'self'; connect-src *"
    result = evaluate(api=api, web=web)
    assert result["status"] == "FAIL"
    assert "published CSP connect-src contains a wildcard" in result["reasons"]
    assert "published CSP connect-src does not contain the exact expected API origin" in result["reasons"]


def test_ci_must_be_successful_on_the_exact_full_sha():
    api, web, ci = valid_records()
    ci["head_sha"] = "b" * 40
    result = evaluate(api=api, web=web, ci=ci)
    assert result["status"] == "NOT VERIFIED"
    assert "CI head SHA does not match the expected full SHA" in result["reasons"]


def test_deployments_must_reach_successful_terminal_state():
    api, web, _ = valid_records()
    web["terminal_status"] = "building"
    result = evaluate(api=api, web=web)
    assert result["status"] == "NOT VERIFIED"
    assert "Web deployment has not reached terminal status" in result["reasons"]


def test_future_dated_api_and_web_evidence_is_not_verified():
    api, web, _ = valid_records()
    api["timestamp"] = (NOW + timedelta(seconds=1)).isoformat()
    web["timestamp"] = (NOW + timedelta(seconds=1)).isoformat()

    result = evaluate(api=api, web=web)

    assert result["status"] == "NOT VERIFIED"
    assert "API evidence timestamp is in the future" in result["reasons"]
    assert "Web evidence timestamp is in the future" in result["reasons"]


def test_naive_or_missing_timestamp_is_not_verified():
    api, web, _ = valid_records()
    api["timestamp"] = "2026-12-26T02:59:00"
    result = evaluate(api=api, web=web)
    assert result["status"] == "NOT VERIFIED"
    assert "API timezone-aware evidence timestamp is missing or invalid" in result["reasons"]


def test_missing_api_health_and_web_status_are_not_verified():
    api, web, _ = valid_records()
    api.pop("health_status_code")
    web.pop("http_status")
    result = evaluate(api=api, web=web)
    assert result["status"] == "NOT VERIFIED"
    assert "API /health HTTP status evidence is missing" in result["reasons"]
    assert "canonical Web HTTP status evidence is missing" in result["reasons"]


def test_incomplete_expected_sha_cannot_pass():
    result = evaluate(expected_sha="abc")
    assert result["status"] == "NOT VERIFIED"
    assert result["reasons"] == [
        "expected_sha must be a full 40-character hexadecimal SHA"
    ]


def test_expected_origins_must_be_exact_https_origins():
    result = evaluate(expected_api_origin="https://api.example.test/path")
    assert result["status"] == "NOT VERIFIED"
    assert result["reasons"] == [
        "expected API and Web values must be exact HTTPS origins"
    ]
