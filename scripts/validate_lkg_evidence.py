"""Canonical offline S1-08A LKG evidence validator; no network/provider calls."""
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
DEFAULT = ROOT / "docs/operations/lkg-candidate-inventory-2026-12-26.json"
S40 = re.compile(r"^[0-9a-f]{40}$")
S12 = re.compile(r"^[0-9a-f]{12}$")
TERMINAL = {"SUCCESS", "FAILURE", "CANCELLED", "TIMED_OUT"}


def parsed_https(value):
    if not isinstance(value, str) or not value.strip() or any(ch.isspace() for ch in value):
        return None
    try:
        parsed = urlsplit(value)
        _ = parsed.port
    except ValueError:
        return None
    if (parsed.scheme != "https" or not parsed.hostname or "*" in parsed.hostname
            or parsed.username is not None or parsed.password is not None
            or parsed.query or parsed.fragment):
        return None
    return parsed


def https_url(value):
    return parsed_https(value) is not None


def canonical_origin(value):
    parsed = parsed_https(value)
    if parsed is None or parsed.path not in ("", "/"):
        return None
    origin = f"https://{parsed.netloc.lower()}"
    return origin if value == origin else None


def origin_of(value):
    parsed = parsed_https(value)
    if parsed is None:
        return None
    return f"https://{parsed.netloc.lower()}"


def aware(value):
    if not isinstance(value, str) or not value.strip():
        return False
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return False
    return parsed.tzinfo is not None and parsed.utcoffset() is not None


def not_future(value):
    if not aware(value):
        return False
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return parsed <= datetime.now(timezone.utc)


def candidate_is_qualified(candidate, inventory=None):
    missing = []

    def need(ok, key):
        if not ok:
            missing.append(key)

    surface = candidate.get("surface")
    sha = candidate.get("source_sha")
    for key in ("surface", "provider", "project", "deployment_id", "environment", "branch"):
        need(isinstance(candidate.get(key), str) and bool(candidate[key].strip()), key)
    need(surface in {"API", "Web"}, "surface")
    immutable_url = candidate.get("immutable_url")
    need(https_url(immutable_url), "immutable_url")
    origin = candidate.get("origin_url")
    need(canonical_origin(origin) is not None, "origin_url")
    need(origin == origin_of(immutable_url), "origin_url_matches_immutable_url")
    need(isinstance(sha, str) and bool(S40.fullmatch(sha)), "source_sha")
    need(candidate.get("terminal_status") == "SUCCESS", "terminal_status=SUCCESS")
    need(not_future(candidate.get("observed_at")), "observed_at_valid_non_future")

    correlation = candidate.get("provider_correlation")
    need(isinstance(correlation, dict), "provider_correlation")
    if isinstance(correlation, dict):
        expected = {
            "repository": inventory.get("repository") if isinstance(inventory, dict) else None,
            "pull_request": inventory.get("pull_request") if isinstance(inventory, dict) else None,
            "provider": candidate.get("provider"),
            "project": candidate.get("project"),
            "deployment_id": candidate.get("deployment_id"),
            "immutable_url": immutable_url,
            "origin_url": origin,
            "environment": candidate.get("environment"),
            "branch": candidate.get("branch"),
            "source_sha": sha,
            "surface": surface,
        }
        for key, value in expected.items():
            need(value is not None and correlation.get(key) == value, "provider_correlation." + key)

    acceptance = candidate.get("owner_acceptance")
    need(isinstance(acceptance, dict), "owner_acceptance")
    if isinstance(acceptance, dict):
        for key in ("reference", "surface", "environment", "source_sha"):
            need(bool(acceptance.get(key)), "owner_acceptance." + key)
        need(not_future(acceptance.get("timestamp")), "owner_acceptance.timestamp")
        need(acceptance.get("surface") == surface, "owner_acceptance.surface_match")
        need(acceptance.get("environment") == candidate.get("environment"), "owner_acceptance.environment_match")
        need(isinstance(sha, str) and acceptance.get("source_sha") == sha, "owner_acceptance.sha_match")

    compatibility = candidate.get("compatibility_review")
    need(isinstance(compatibility, dict), "compatibility_review")
    if isinstance(compatibility, dict):
        for key in ("review_ref", "reviewed_by", "current_schema_revision",
                    "candidate_schema_revision", "api_contract_revision", "data_contract_revision",
                    "incident_review_ref", "incident_reviewed_by"):
            need(isinstance(compatibility.get(key), str) and bool(compatibility[key].strip()),
                 "compatibility_review." + key)
        need(isinstance(compatibility.get("dependent_releases"), list),
             "compatibility_review.dependent_releases")
        need(not_future(compatibility.get("reviewed_at")), "compatibility_review.reviewed_at")
        need(compatibility.get("unresolved_incidents") == [],
             "compatibility_review.unresolved_incidents_must_be_empty")
        need(not_future(compatibility.get("incident_reviewed_at")),
             "compatibility_review.incident_reviewed_at")
        need(compatibility.get("incident_clear") is True,
             "compatibility_review.incident_clear")
        need(compatibility.get("compatible") is True, "compatibility_review.compatible")

    recovery = candidate.get("recovery_target")
    need(isinstance(recovery, dict), "recovery_target")
    if isinstance(recovery, dict):
        for key in ("candidate_id", "deployment_id", "immutable_url", "surface",
                    "provider", "project", "environment", "branch", "source_sha"):
            need(isinstance(recovery.get(key), str) and bool(recovery[key].strip()),
                 "recovery_target." + key)
        need(https_url(recovery.get("immutable_url")), "recovery_target.immutable_url")
        need(recovery.get("available") is True, "recovery_target.available")
        need(recovery.get("read_access_verified") is True, "recovery_target.read_access_verified")
        need(not_future(recovery.get("verified_at")), "recovery_target.verified_at")
        need(isinstance(recovery.get("evidence"), str) and bool(recovery["evidence"].strip()),
             "recovery_target.evidence")
        if isinstance(inventory, dict):
            targets = inventory.get("recovery_targets")
            match = next((item for item in targets if isinstance(item, dict)
                          and item.get("candidate_id") == recovery.get("candidate_id")),
                         None) if isinstance(targets, list) else None
            need(match is not None, "recovery_target.candidate_id_exists")
            if isinstance(match, dict):
                for key in ("deployment_id", "immutable_url", "surface", "provider",
                            "project", "environment", "branch", "source_sha"):
                    need(match.get(key) == recovery.get(key), "recovery_target." + key + "_matches_inventory")
                need(match.get("available") is True, "recovery_target.inventory_available")
                need(match.get("read_access_verified") is True, "recovery_target.inventory_read_access_verified")
                need(match.get("read_access_verified") == recovery.get("read_access_verified"),
                     "recovery_target.read_access_verified_matches_inventory")
                need(not_future(match.get("verified_at")), "recovery_target.inventory_verified_at")
                need(isinstance(match.get("evidence"), str) and bool(match["evidence"].strip()),
                     "recovery_target.inventory_evidence")
        for key in ("surface", "provider", "project", "environment"):
            need(recovery.get(key) == candidate.get(key), "recovery_target." + key + "_match")

    runtime = candidate.get("runtime")
    need(isinstance(runtime, dict), "runtime")
    if isinstance(runtime, dict):
        need(runtime.get("origin_url") == origin, "runtime.origin_url_match")
        if surface == "API":
            for key, value in (("health_status_code", 200), ("health_status", "ok"),
                               ("ready_status_code", 200), ("ready_status", "ready")):
                need(runtime.get(key) == value, "runtime." + key)
            fingerprint = runtime.get("version_commit")
            need(isinstance(fingerprint, str) and bool(S12.fullmatch(fingerprint)),
                 "runtime.version_commit")
            if isinstance(fingerprint, str) and isinstance(sha, str) and S40.fullmatch(sha):
                need(fingerprint == sha[:12], "runtime.version_commit_match")
            need("http_status_code" not in runtime and "build_fingerprint" not in runtime,
                 "runtime.api_web_surface_separation")
        elif surface == "Web":
            need(runtime.get("http_status_code") == 200, "runtime.http_status_code")
            fingerprint = runtime.get("build_fingerprint")
            need(isinstance(fingerprint, str) and bool(S12.fullmatch(fingerprint)),
                 "runtime.build_fingerprint")
            if isinstance(fingerprint, str) and isinstance(sha, str) and S40.fullmatch(sha):
                need(fingerprint == sha[:12], "runtime.build_fingerprint_match")
            need(not any(key in runtime for key in
                         ("health_status_code", "health_status", "ready_status_code",
                          "ready_status", "version_commit")),
                 "runtime.api_web_surface_separation")
    return not missing, missing


def validate_inventory(data):
    errors = []
    if not isinstance(data, dict):
        return ["inventory root must be an object"]
    if data.get("schema_version") != 2:
        errors.append("schema_version must equal 2")
    if not isinstance(data.get("repository"), str) or not data["repository"].strip():
        errors.append("repository required")
    if not isinstance(data.get("pull_request"), int) or data["pull_request"] <= 0:
        errors.append("pull_request must be a positive integer")
    if not isinstance(data.get("branch"), str) or not data["branch"].strip():
        errors.append("branch required")
    candidates = data.get("candidates")
    if not isinstance(candidates, list) or not candidates:
        return errors + ["candidates must be a non-empty array"]
    targets = data.get("recovery_targets")
    if not isinstance(targets, list):
        errors.append("recovery_targets must be an array")
        targets = []
    target_ids = set()
    for i, target in enumerate(targets):
        if not isinstance(target, dict):
            errors.append(f"recovery_targets[{i}] must be an object")
            continue
        cid = target.get("candidate_id")
        if not isinstance(cid, str) or not cid.strip() or cid in target_ids:
            errors.append(f"recovery_targets[{i}].candidate_id missing or duplicated")
        else:
            target_ids.add(cid)

    candidate_ids = set()
    verified_surfaces = set()
    for index, candidate in enumerate(candidates):
        prefix = f"candidates[{index}]"
        if not isinstance(candidate, dict):
            errors.append(prefix + " must be an object")
            continue
        candidate_id = candidate.get("candidate_id")
        if not isinstance(candidate_id, str) or not candidate_id.strip():
            errors.append(prefix + ".candidate_id required")
        elif candidate_id in candidate_ids:
            errors.append(prefix + ".candidate_id duplicated")
        else:
            candidate_ids.add(candidate_id)
        if candidate.get("branch") is not None and candidate.get("branch") != data.get("branch"):
            errors.append(prefix + ".branch must match inventory branch")
        qualified, missing = candidate_is_qualified(candidate, data)
        if candidate.get("verdict") == "VERIFIED AS LKG":
            if not qualified:
                errors.append(prefix + " falsely claims VERIFIED AS LKG; STOP; missing/invalid: " + ", ".join(missing))
            else:
                verified_surfaces.add(candidate.get("surface"))
        elif candidate.get("verdict") != "NOT VERIFIED AS LKG":
            errors.append(prefix + ".verdict invalid")
        if candidate.get("terminal_status") not in TERMINAL:
            errors.append(prefix + ".terminal_status must be terminal")
        sha = candidate.get("source_sha")
        if sha is not None and (not isinstance(sha, str) or not S40.fullmatch(sha)):
            errors.append(prefix + ".source_sha must be null or full lowercase SHA")
        if not not_future(candidate.get("observed_at")):
            errors.append(prefix + ".observed_at must be timezone-aware and not future")
        if not isinstance(candidate.get("evidence"), str) or not candidate["evidence"].strip():
            errors.append(prefix + ".evidence required")

    surface_verdicts = data.get("surface_verdicts")
    if not isinstance(surface_verdicts, dict):
        errors.append("surface_verdicts must be object")
    else:
        for surface in ("API", "Web"):
            expected = "VERIFIED AS LKG" if surface in verified_surfaces else "NOT VERIFIED AS LKG"
            if surface_verdicts.get(surface) != expected:
                errors.append(f"surface_verdicts.{surface} must be {expected}")

    if data.get("decision") != "STOP":
        errors.append("decision must remain STOP until every required gate passes")
    stop = data.get("stop_policy")
    if not isinstance(stop, dict) or stop.get("provider_failure") != "STOP"             or stop.get("identity_mismatch") != "STOP"             or stop.get("incompatible_database") != "STOP"             or stop.get("missing_recovery_target") != "STOP"             or stop.get("unknown_evidence") != "STOP"             or stop.get("missing_owner_approval") != "STOP" \
             or stop.get("missing_read_access") != "STOP":
        errors.append("stop_policy must STOP for every defined blocker")
    if data.get("rollback_authorization") != "NOT AUTHORIZED":
        errors.append("rollback_authorization must remain NOT AUTHORIZED")
    authority = data.get("rollback_authority")
    if not isinstance(authority, dict) or authority.get("approval_required") is not True             or authority.get("approver") != "OWNER_OR_BOSS"             or authority.get("manager_role_grants_authority") is not False             or authority.get("scope") != "ONE_EXACT_SURFACE_TARGET_ACTION":
        errors.append("rollback_authority must require explicit Owner/Boss approval for one exact surface, target, and action")
    if data.get("live_rehearsal") != "NOT RUN":
        errors.append("live_rehearsal must remain NOT RUN")
    return errors


def main():
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        print("ERROR:", exc, file=sys.stderr)
        return 2
    errors = validate_inventory(data)
    if errors:
        for error in errors:
            print("FAIL:", error, file=sys.stderr)
        return 1
    print(f"PASS: {len(data['candidates'])} candidates; API and Web remain NOT VERIFIED AS LKG; decision STOP.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
