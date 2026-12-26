#!/usr/bin/env python3
"""Validate the S1-09A rehearsal evidence template; never runs live checks."""
import json
from pathlib import Path

TEMPLATE = Path(__file__).resolve().parents[1] / "docs/operations/s1-09a-evidence-template.json"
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
    sha = candidate.get("head_sha", "")
    if sha != "REPLACE_WITH_FULL_SHA_AT_REHEARSAL" and (
        len(sha) != 40 or any(ch not in "0123456789abcdef" for ch in sha)
    ):
        errors.append("candidate head_sha must be a full lowercase SHA-1 or template placeholder")
    for surface in ("api", "web"):
        item = data.get(surface, {})
        state = item.get("identity_status")
        fields = ("deployment_id", "commit_sha", "canonical_origin")
        if state not in {"UNKNOWN", "VERIFIED"}:
            errors.append(f"{surface}.identity_status must be UNKNOWN or VERIFIED")
        if state == "VERIFIED" and not all(item.get(k) for k in fields):
            errors.append(f"{surface} cannot be VERIFIED without deployment ID, SHA, and origin")
        if state == "UNKNOWN" and any(item.get(k) for k in fields):
            errors.append(f"{surface} UNKNOWN identity cannot contain asserted identity fields")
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
