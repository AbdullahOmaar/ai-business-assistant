"""API versioning strategy (D7, Phase 2).

The version contract, in one place:

- ``v1`` is FROZEN. No v1 route, field, or error shape changes
  without a new major version — existing clients must never break
  on a later change. ``backend/tests/test_api_contracts.py`` pins
  the v1 surface (response shapes, the designed refusal shapes,
  and the version/health endpoints); any contract break fails CI
  before merge. The deprecation policy is announced here and in
  ``docs/API_VERSIONING.md``: NO v1 field is deprecated today.
- ``v2`` is the development version. Its namespace exists now
  (this module's router) so new surfaces can land beside v1
  without touching it, but NO business surface moves to v2 in
  this batch — the v2 publish timing stays held at the freeze
  gate (round 118/125 held record). Until then v2 carries only
  this discovery endpoint.

Version negotiation is by PATH (``/api/v1/...`` vs
``/api/v2/...``), not by header: a client pins its version in the
URL it calls, and a v1 URL keeps answering the v1 contract
forever. New majors are added here, never by editing v1 routes.
"""
from __future__ import annotations

from fastapi import APIRouter

router = APIRouter(prefix="/api/v2", tags=["api versions"])

# api version -> status. "frozen" means the contract is pinned by
# test_api_contracts.py and never changes; "preview" means the
# namespace exists for new surfaces but is not published yet.
API_VERSIONS: dict[str, dict[str, str]] = {
    "v1": {
        "status": "frozen",
        "note": "Pinned by backend/tests/test_api_contracts.py.",
    },
    "v2": {
        "status": "preview",
        "note": "Discovery only until the freeze gate publishes v2.",
    },
}

SUPPORTED_API_VERSIONS = ("v1", "v2")

# The announced deprecation policy (docs/API_VERSIONING.md): no v1
# field is deprecated today; a deprecation is announced here and in
# the doc FIRST, and only a new major version may remove anything.
DEPRECATION_POLICY = (
    "No v1 field is deprecated. Breaking changes land only in a new "
    "major version; deprecations are announced here before removal."
)


@router.get("/version")
def api_v2_version() -> dict:
    """Version discovery for the v2 namespace (public, like the
    root /version endpoint): which API versions exist, which one is
    frozen, and the deprecation policy in force."""
    return {
        "api_version": "v2",
        "status": API_VERSIONS["v2"]["status"],
        "supported_versions": list(SUPPORTED_API_VERSIONS),
        "v1_status": API_VERSIONS["v1"]["status"],
        "deprecation_policy": DEPRECATION_POLICY,
    }
