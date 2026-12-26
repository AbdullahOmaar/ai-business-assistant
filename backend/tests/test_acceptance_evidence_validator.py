"""Negative/positive tests for strict provider-correlated acceptance evidence."""
from datetime import datetime, timedelta, timezone
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
from acceptance_evidence import validate_acceptance_evidence  # noqa: E402

SHA = "a" * 40
NOW = datetime(2026, 12, 26, 3, 0, tzinfo=timezone.utc)
API_ORIGIN = "https://api.example.test"
WEB_ORIGIN = "https://web.example.test"
STATIC = [
    "https://identitytoolkit.googleapis.com",
    "https://securetoken.googleapis.com",
    "https://aiba.example.test",
]
CONNECT = ["'self'", API_ORIGIN, *STATIC]
SECURITY = {
    "x-frame-options": "DENY",
    "x-content-type-options": "nosniff",
    "referrer-policy": "strict-origin-when-cross-origin",
    "permissions-policy": "camera=(), microphone=(), geolocation=(), payment=(), usb=()",
}


def records():
    api = {
        "surface": "API", "provider": "Vercel", "project": "api-project",
        "deployment_id": "api-deploy-001", "immutable_url": API_ORIGIN + "/immutable/api-1",
        "origin_url": API_ORIGIN, "environment": "Preview", "branch": "aiba/plat-02-trial-01",
        "repository": "AbdullahOmaar/ai-business-assistant", "pull_request": 568,
        "source_sha": SHA, "terminal_status": "success",
        "timestamp": (NOW - timedelta(minutes=2)).isoformat(),
        "provider_correlation": {
            "repository": "AbdullahOmaar/ai-business-assistant", "pull_request": 568,
            "branch": "aiba/plat-02-trial-01", "provider": "Vercel", "project": "api-project",
            "deployment_id": "api-deploy-001", "immutable_url": API_ORIGIN + "/immutable/api-1",
            "origin_url": API_ORIGIN, "environment": "Preview", "source_sha": SHA, "surface": "API",
        },
        "version_commit": SHA[:12], "version_environment": "Preview", "deployment_mode": "preview",
        "health_status_code": 200, "health_status": "ok",
        "ready_status_code": 200, "ready_status": "ready",
        "access_control_allow_origin": WEB_ORIGIN,
        "cors_negative_controls": [
            {"kind": "unlisted", "request_origin": "https://unlisted.example.test",
             "access_control_allow_origin": None, "browser_read_blocked": True},
            {"kind": "lookalike", "request_origin": "https://web.example.test.attacker.invalid",
             "access_control_allow_origin": None, "browser_read_blocked": True},
        ],
    }
    web = {
        "surface": "Web", "provider": "Cloudflare Pages", "project": "web-project",
        "deployment_id": "web-deploy-001", "immutable_url": WEB_ORIGIN + "/immutable/web-1",
        "origin_url": WEB_ORIGIN, "environment": "Preview", "branch": "aiba/plat-02-trial-01",
        "repository": "AbdullahOmaar/ai-business-assistant", "pull_request": 568,
        "source_sha": SHA, "terminal_status": "success",
        "timestamp": (NOW - timedelta(minutes=3)).isoformat(),
        "provider_correlation": {
            "repository": "AbdullahOmaar/ai-business-assistant", "pull_request": 568,
            "branch": "aiba/plat-02-trial-01", "provider": "Cloudflare Pages", "project": "web-project",
            "deployment_id": "web-deploy-001", "immutable_url": WEB_ORIGIN + "/immutable/web-1",
            "origin_url": WEB_ORIGIN, "environment": "Preview", "source_sha": SHA, "surface": "Web",
        },
        "http_status": 200, "build_fingerprint": SHA[:12],
        "runtime_config_api_base_url": API_ORIGIN, "runtime_config_has_no_secrets": True,
        "content_security_policy": "default-src 'self'; connect-src " + " ".join(CONNECT),
        "security_headers": SECURITY.copy(),
    }
    ci = {"run_id": 12345, "run_url": "https://github.com/example/repo/actions/runs/12345",
          "head_sha": SHA, "conclusion": "success",
          "jobs": {"backend-accounting": "success", "all-checks-passed": "success"}}
    return api, web, ci


def evaluate(api=None, web=None, ci=None, **kw):
    a, w, c = records()
    return validate_acceptance_evidence(
        expected_sha=kw.get("expected_sha", SHA),
        expected_environment=kw.get("expected_environment", "Preview"),
        expected_api_origin=kw.get("expected_api_origin", API_ORIGIN),
        expected_web_origin=kw.get("expected_web_origin", WEB_ORIGIN),
        expected_repository=kw.get("expected_repository", "AbdullahOmaar/ai-business-assistant"),
        expected_pull_request=kw.get("expected_pull_request", 568),
        expected_branch=kw.get("expected_branch", "aiba/plat-02-trial-01"),
        expected_api_provider=kw.get("expected_api_provider", "Vercel"),
        expected_api_project=kw.get("expected_api_project", "api-project"),
        expected_web_provider=kw.get("expected_web_provider", "Cloudflare Pages"),
        expected_web_project=kw.get("expected_web_project", "web-project"),
        expected_connect_sources=kw.get("expected_connect_sources", CONNECT),
        ci=c if ci is None else ci, api=a if api is None else api, web=w if web is None else web,
        now=kw.get("now", NOW), max_age_seconds=kw.get("max_age_seconds", 600),
    )


def test_complete_provider_correlated_api_web_and_exact_head_ci_pass():
    api, web, ci = records()
    assert evaluate(api=api, web=web, ci=ci) == {"status": "PASS", "reasons": []}
    assert api["deployment_id"] != web["deployment_id"]


def test_ci_requires_exact_sha_and_required_terminal_jobs():
    api, web, ci = records()
    ci["head_sha"] = "b" * 40
    result = evaluate(api=api, web=web, ci=ci)
    assert result["status"] == "BLOCKED"
    assert "CI head SHA does not match expected full SHA" in result["reasons"]
    api, web, ci = records()
    ci["jobs"]["all-checks-passed"] = "failure"
    result = evaluate(api=api, web=web, ci=ci)
    assert result["status"] == "FAIL"


def test_provider_correlation_binds_repo_pr_branch_project_and_deployment():
    for field, value in (("repository", "other/repo"), ("pull_request", 999),
                         ("branch", "main"), ("project", "other"),
                         ("deployment_id", "other-deployment"), ("source_sha", "b" * 40)):
        api, web, ci = records()
        api["provider_correlation"][field] = value
        assert evaluate(api=api, web=web, ci=ci)["status"] == "BLOCKED"


def test_provider_mismatch_or_terminal_failure_is_fail():
    api, web, ci = records()
    web["provider"] = "Wrong provider"
    assert evaluate(api=api, web=web, ci=ci)["status"] == "BLOCKED"
    api, web, ci = records()
    api["terminal_status"] = "failure"
    assert evaluate(api=api, web=web, ci=ci)["status"] == "FAIL"


def test_origin_must_be_canonical_and_match_immutable_url():
    for value in (API_ORIGIN + "/path", API_ORIGIN + "?x=1", "https://u:p@api.example.test"):
        api, web, ci = records()
        api["origin_url"] = value
        assert evaluate(api=api, web=web, ci=ci)["status"] != "PASS"
    api, web, ci = records()
    api["origin_url"] = "https://other.example.test"
    assert any("origin_url does not match immutable deployment URL" in reason
               for reason in evaluate(api=api, web=web, ci=ci)["reasons"])


def test_api_web_must_share_exact_full_sha_environment_and_branch():
    for field, value in (("source_sha", "b" * 40), ("environment", "Production"), ("branch", "main")):
        api, web, ci = records()
        web[field] = value
        assert evaluate(api=api, web=web, ci=ci)["status"] != "PASS"


def test_runtime_health_readiness_and_fingerprints_are_enforced():
    api, web, ci = records()
    api["health_status_code"] = 503
    assert evaluate(api=api, web=web, ci=ci)["status"] == "FAIL"
    api, web, ci = records()
    api["ready_status"] = "not_ready"
    assert evaluate(api=api, web=web, ci=ci)["status"] == "FAIL"
    api, web, ci = records()
    web["build_fingerprint"] = "b" * 12
    assert evaluate(api=api, web=web, ci=ci)["status"] == "FAIL"


def test_cors_requires_exact_positive_and_both_negative_controls():
    api, web, ci = records()
    api["access_control_allow_origin"] = "https://lookalike.example.test"
    assert evaluate(api=api, web=web, ci=ci)["status"] == "FAIL"
    api, web, ci = records()
    api["cors_negative_controls"] = api["cors_negative_controls"][:1]
    result = evaluate(api=api, web=web, ci=ci)
    assert result["status"] == "NOT VERIFIED"
    assert "API CORS requires both unlisted and lookalike negative controls" in result["reasons"]
    api, web, ci = records()
    api["cors_negative_controls"][1]["browser_read_blocked"] = False
    assert evaluate(api=api, web=web, ci=ci)["status"] == "NOT VERIFIED"


def test_csp_requires_exact_single_allowlist_and_rejects_wildcards_broad_schemes_paths():
    for csp in (
        "default-src 'self'; connect-src *",
        "default-src 'self'; connect-src https: " + " ".join(CONNECT),
        "default-src 'self'; connect-src " + " ".join(CONNECT) + " https://evil.example.test",
        "default-src 'self'; connect-src https://api.example.test/path",
        "default-src 'self'; connect-src " + " ".join(CONNECT) + "; connect-src 'self'",
    ):
        api, web, ci = records()
        web["content_security_policy"] = csp
        assert evaluate(api=api, web=web, ci=ci)["status"] == "FAIL"


def test_runtime_config_and_effective_security_headers_are_required():
    api, web, ci = records()
    web.pop("runtime_config_api_base_url")
    assert evaluate(api=api, web=web, ci=ci)["status"] == "NOT VERIFIED"
    api, web, ci = records()
    web["security_headers"]["x-frame-options"] = "SAMEORIGIN"
    assert evaluate(api=api, web=web, ci=ci)["status"] == "FAIL"


def test_stale_future_naive_and_missing_evidence_timestamps_never_pass():
    for timestamp in ((NOW - timedelta(hours=2)).isoformat(),
                      (NOW + timedelta(seconds=1)).isoformat(), "2026-12-26T02:59:00", None):
        api, web, ci = records()
        api["timestamp"] = timestamp
        assert evaluate(api=api, web=web, ci=ci)["status"] == "NOT VERIFIED"



def test_missing_provider_project_surface_is_not_verified_not_misclassified_as_fail():
    api, web, ci = records()
    api.pop("provider")
    result = evaluate(api=api, web=web, ci=ci)
    assert result["status"] == "NOT VERIFIED"
    assert "API provider is missing" in result["reasons"]


def test_negative_cors_control_cannot_reuse_the_approved_web_origin():
    api, web, ci = records()
    api["cors_negative_controls"][0]["request_origin"] = WEB_ORIGIN
    result = evaluate(api=api, web=web, ci=ci)
    assert result["status"] == "FAIL"
    assert any("reused the approved Web origin" in reason for reason in result["reasons"])


def test_invalid_expected_values_fail_closed():
    assert evaluate(expected_sha="abc")["status"] == "NOT VERIFIED"
    assert evaluate(expected_api_origin=API_ORIGIN + "/path")["status"] == "NOT VERIFIED"
    assert evaluate(expected_pull_request=0)["status"] == "NOT VERIFIED"


def test_unparseable_origin_url_is_rejected_without_pass():
    malformed = "https://[not-an-ipv6-host"
    for label in ("API", "Web"):
        api, web, ci = records()
        target = api if label == "API" else web
        target["origin_url"] = malformed
        result = evaluate(api=api, web=web, ci=ci)
        assert result["status"] != "PASS"
        assert (
            f"{label} canonical origin_url is missing or invalid"
            in result["reasons"]
        )


def test_unknown_terminal_provider_status_fails_closed():
    for label in ("API", "Web"):
        api, web, ci = records()
        target = api if label == "API" else web
        target["terminal_status"] = "BOGUS"
        result = evaluate(api=api, web=web, ci=ci)
        assert result["status"] == "FAIL"
        assert (
            f"{label} deployment did not reach successful terminal status"
            in result["reasons"]
        )

def test_api_and_web_pin_independent_complete_provider_identity_records():
    required = (
        "surface", "provider", "project", "deployment_id", "environment",
        "branch", "immutable_url", "source_sha",
    )
    api, web, ci = records()
    for field in required:
        assert api[field] and web[field]
    assert api["surface"] == "API"
    assert web["surface"] == "Web"
    assert api["source_sha"] == web["source_sha"] == SHA
    assert api["provider"] != web["provider"]
    assert api["project"] != web["project"]
    assert api["deployment_id"] != web["deployment_id"]
    assert api["immutable_url"] != web["immutable_url"]
    assert evaluate(api=api, web=web, ci=ci) == {"status": "PASS", "reasons": []}


def test_api_web_identity_records_cannot_be_swapped_or_mixed():
    api, web, ci = records()
    result = evaluate(api=web, web=api, ci=ci)
    assert result["status"] != "PASS"
    assert any("API surface identity is mismatched" == reason
               or "Web surface identity is mismatched" == reason
               for reason in result["reasons"])


def test_api_and_web_each_reject_short_sha_substitution():
    for surface in ("API", "Web"):
        api, web, ci = records()
        target = api if surface == "API" else web
        target["source_sha"] = SHA[:12]
        result = evaluate(api=api, web=web, ci=ci)
        assert result["status"] != "PASS"
        assert f"{surface} full 40-character source SHA is missing or invalid" in result["reasons"]


def test_api_and_web_identity_fields_are_independently_required():
    required = ("provider", "project", "deployment_id", "environment", "branch",
                "immutable_url", "source_sha")
    for surface in ("API", "Web"):
        for field in required:
            api, web, ci = records()
            target = api if surface == "API" else web
            target.pop(field)
            result = evaluate(api=api, web=web, ci=ci)
            assert result["status"] != "PASS", (surface, field)
            expected_fragments = {
                "provider": f"{surface} provider is missing",
                "project": f"{surface} project is missing",
                "deployment_id": f"{surface} deployment ID is missing",
                "environment": f"{surface} environment is missing",
                "branch": f"{surface} branch is missing",
                "immutable_url": f"{surface} immutable HTTPS deployment URL is missing or invalid",
                "source_sha": f"{surface} full 40-character source SHA is missing or invalid",
            }
            assert expected_fragments[field] in result["reasons"], (
                surface, field, result["reasons"]
            )



def test_api_identity_mismatches_are_blocked_and_never_pass():
    for field, value in (
        ("provider", "Wrong API provider"), ("project", "wrong-api-project"),
        ("environment", "Production"), ("branch", "main"),
        ("source_sha", "b" * 40), ("surface", "Web"),
    ):
        api, web, ci = records()
        api[field] = value
        result = evaluate(api=api, web=web, ci=ci)
        assert result["status"] == "BLOCKED", (field, result)
        assert result["status"] != "PASS"


def test_web_identity_mismatches_are_blocked_and_never_pass():
    for field, value in (
        ("provider", "Wrong Web provider"), ("project", "wrong-web-project"),
        ("environment", "Production"), ("branch", "main"),
        ("source_sha", "b" * 40), ("surface", "API"),
    ):
        api, web, ci = records()
        web[field] = value
        result = evaluate(api=api, web=web, ci=ci)
        assert result["status"] == "BLOCKED", (field, result)
        assert result["status"] != "PASS"


def test_api_web_records_swapped_are_blocked_not_failed_or_passed():
    api, web, ci = records()
    result = evaluate(api=web, web=api, ci=ci)
    assert result["status"] == "BLOCKED"
    assert result["status"] != "PASS"


def test_missing_identity_evidence_remains_not_verified():
    api, web, ci = records()
    api.pop("provider")
    result = evaluate(api=api, web=web, ci=ci)
    assert result["status"] == "NOT VERIFIED"
    assert "API provider is missing" in result["reasons"]


def test_provider_correlation_candidate_mismatch_is_blocked():
    api, web, ci = records()
    api["provider_correlation"]["project"] = "different-project"
    result = evaluate(api=api, web=web, ci=ci)
    assert result["status"] == "BLOCKED"
    assert any("provider correlation project" in reason for reason in result["reasons"])


def test_observed_provider_failure_remains_fail_not_blocked():
    api, web, ci = records()
    web["terminal_status"] = "failure"
    result = evaluate(api=api, web=web, ci=ci)
    assert result["status"] == "FAIL"
