# API versioning strategy (D7, Phase 2)

## The contract

- **v1 is frozen.** No v1 route, field, or error shape changes
  without a new major version. Existing clients must never break
  on a later change. `backend/tests/test_api_contracts.py` pins
  the v1 surface — response shapes, the designed refusal shapes,
  and the version/health endpoints — and any contract break fails
  CI before merge.
- **v2 is the development version.** Its namespace exists
  (`/api/v2/...`, `backend/app/api_versions.py`) so new surfaces
  can land beside v1 without touching it. No business surface
  moves to v2 in the D7 batch: v2 carries only the discovery
  endpoint `GET /api/v2/version` until the freeze gate publishes
  v2 (held record, rounds 118/125).
- **Versioning is by path**, not by header: a client pins its
  version in the URL it calls (`/api/v1/...` vs `/api/v2/...`),
  and a v1 URL keeps answering the v1 contract forever. New
  majors are added in `app/api_versions.py`, never by editing v1
  routes.

## Deprecation policy (announced)

**No v1 field is deprecated today.** When a field is ever
deprecated, the deprecation is announced here AND in
`app/api_versions.py` (the `DEPRECATION_POLICY` string, which the
`GET /api/v2/version` endpoint reports) FIRST — and only a new
major version may remove anything. A removal without a prior
announcement in this file is a contract break, and the contract
tests exist to catch it.

## What "frozen" covers

- Response shapes: the keys and types of every v1 response the
  contract tests pin (`/version`, `/health`, `GET
  /api/v1/businesses/{business_id}`, `GET
  /api/v1/businesses/{business_id}/features`).
- Refusal shapes: unauthenticated → 401, non-member /
  cross-tenant → 403, disabled feature → 422 with the canonical
  detail `"<Label> is disabled for this business."` (see
  `app.feature_switches.feature_disabled_detail`).
- Additive changes are allowed in v1: a NEW optional field in a
  response, or a NEW route, does not break the contract (clients
  ignore unknown fields). Removing or renaming a field, changing
  a type, or changing a status code does.

## Adding a v2 surface

1. Add the route to a v2 router (new module under `app/`, or
   `app/api_versions.py` for versioning itself), include it in
   `app/main.py`, and register it in the route matrix
   (`backend/tests/test_route_role_tenant_matrix.py`).
2. Pin its contract in `backend/tests/test_api_contracts.py`
   (request/response shapes, auth, refusal shapes).
3. Record the addition here (what moved, what v1 keeps answering).
4. The v2 publish timing stays an owner/freeze-gate decision —
   this batch ships the strategy and the namespace, not a v2
   launch.
