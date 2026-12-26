#!/usr/bin/env python3
"""Validate S1-09A preparation evidence; never runs live checks."""
import json
import re
from pathlib import Path
from urllib.parse import urlsplit

TEMPLATE = Path(__file__).resolve().parents[1] / "docs/operations/s1-09a-evidence-template.json"
_SHA40 = re.compile(r"^[0-9a-f]{40}$")
ACCEPTANCE = {
    "public_api", "authenticated_api", "tenant_a_b_isolation", "cors_access",
    "mobile_390x844", "desktop_1440x900", "trial_14_dynamic_days",
    "whatsapp_service_caps_300_1000_2000", "whatsapp_offer_allowances_10_30_60",
    "whatsapp_topup_100_490_egp_30_sar", "lkg_rollback_live",
}
GATES = {
    "s1_08b_live_lkg_rollback", "s1_09b_live_rehearsal", "live_tenant_a_b",
    "live_authenticated_390_1440", "live_deployment_acceptance",
}
IDENTITY_FIELDS = (
    "surface", "provider", "project", "branch", "immutable_url",
    "deployment_id", "environment", "commit_sha", "canonical_origin",
)


def _origin(url):
    if not isinstance(url, str) or not url.strip():
        return None
    try:
        parsed = urlsplit(url)
        _ = parsed.port
    except ValueError:
        return None
    if (parsed.scheme != "https" or not parsed.hostname or parsed.username is not None
            or parsed.password is not None or parsed.query or parsed.fragment):
        return None
    return f"https://{parsed.netloc.lower()}"


def validate(data):
    errors = []
    if data.get("schema_version") != 1 or data.get("story") != "S1-09A":
        errors.append("schema/story identity is invalid")
    if data.get("mode") != "PREPARATION_ONLY":
        errors.append("mode must remain PREPARATION_ONLY")
    if data.get("rehearsal_status") != "NOT_RUN":
        errors.append("rehearsal_status must remain NOT_RUN")
    candidate = data.get("candidate", {})
    if candidate.get("pr") != 568 or candidate.get("branch") != "aiba/plat-02-trial-01":
        errors.append("candidate must identify PR #568 and the authorized parallel branch")
    candidate_sha = candidate.get("head_sha", "")
    placeholder = candidate_sha == "REPLACE_WITH_FULL_SHA_AT_REHEARSAL"
    if not placeholder and (not isinstance(candidate_sha, str) or not _SHA40.fullmatch(candidate_sha)):
        errors.append("candidate head_sha must be a full lowercase SHA-1 or template placeholder")

    for key, label in (("api", "API"), ("web", "Web")):
        item = data.get(key, {})
        state = item.get("identity_status")
        if state not in {"UNKNOWN", "VERIFIED"}:
            errors.append(f"{label} identity_status must be UNKNOWN or VERIFIED")
            continue
        if item.get("surface") != label:
            errors.append(f"{label} surface identity is mismatched")
        populated = [field for field in IDENTITY_FIELDS if field != "surface" and item.get(field) not in (None, "", "UNKNOWN")]
        if state == "UNKNOWN":
            if populated:
                errors.append(f"{label} UNKNOWN identity cannot contain asserted identity fields")
            continue
        missing = [field for field in IDENTITY_FIELDS if not isinstance(item.get(field), str) or not item[field].strip()]
        if missing:
            errors.append(f"{label} VERIFIED identity is missing: {', '.join(missing)}")
            continue
        if not _SHA40.fullmatch(item["commit_sha"]):
            errors.append(f"{label} commit_sha must be a full 40-character lowercase SHA")
        elif placeholder or item["commit_sha"] != candidate_sha:
            errors.append(f"{label} commit_sha does not match candidate.head_sha")
        if item["branch"] != candidate.get("branch"):
            errors.append(f"{label} branch does not match candidate branch")
        immutable_origin = _origin(item["immutable_url"])
        canonical_origin = _origin(item["canonical_origin"])
        if immutable_origin is None:
            errors.append(f"{label} immutable_url must be an immutable HTTPS deployment URL")
        if canonical_origin is None or item["canonical_origin"] != canonical_origin:
            errors.append(f"{label} canonical_origin must be an exact HTTPS origin")
        if immutable_origin is not None and canonical_origin is not None and immutable_origin != canonical_origin:
            errors.append(f"{label} canonical_origin does not match immutable_url origin")

    acceptance = data.get("acceptance", {})
    if set(acceptance) != ACCEPTANCE:
        errors.append("acceptance matrix is incomplete or has unexpected keys")
    if any(value != "NOT_RUN" for value in acceptance.values()):
        errors.append("preparation template must not claim live acceptance was run")
    gates = data.get("owner_gates", {})
    if set(gates) != GATES or any(value != "BLOCKED" for value in gates.values()):
        errors.append("all owner/Boss-gated live activities must remain BLOCKED")
    expected = {
        "trial_days": 14, "whatsapp_service_caps": [300, 1000, 2000],
        "whatsapp_offer_allowances": [10, 30, 60], "whatsapp_topup_units": 100,
        "whatsapp_topup_egp": 490, "whatsapp_topup_sar": 30,
    }
    if data.get("commercial_invariants") != expected:
        errors.append("commercial invariants differ from approved trial/WhatsApp constants")
    if not isinstance(data.get("evidence"), list):
        errors.append("evidence must be a list")
    return errors


def main():
    try:
        data = json.loads(TEMPLATE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        print(f"S1-09A evidence template invalid: {exc}")
        return 1
    errors = validate(data)
    if errors:
        for error in errors:
            print(f"ERROR: {error}")
        return 1
    print("S1-09A template valid; live rehearsal and owner-gated checks remain NOT RUN.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
