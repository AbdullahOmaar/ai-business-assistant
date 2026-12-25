# Public Demo Access — isolated Tenant A/B

The public demo session endpoint is opt-in and authenticates one fixed synthetic
identity through Firebase Identity Toolkit REST. It returns a Firebase ID token
and refresh token to the browser; no Firebase Admin SDK, service account, or
custom-token minting is required. The browser selects only a slot letter; it
cannot submit an email, password, Firebase UID, or workspace identifier.

## API-only configuration

Set these values on the API deployment only:

- `AIBA_DEPLOYMENT_MODE=demo`
- `DEMO_LOGIN_ENABLED=true`
- `DEMO_LOGIN_ALLOWED_ORIGINS=https://<exact-preview-origin>` — comma-separated
  exact HTTPS origins only; no wildcard, path, query, or fragment.
- `DEMO_TENANT_A_EMAIL` and `DEMO_TENANT_B_EMAIL` — pre-provisioned synthetic
  Firebase Auth identities.
- `DEMO_TENANT_A_PASSWORD` and `DEMO_TENANT_B_PASSWORD` — synthetic passwords
  for those identities; API Preview only, never frontend runtime configuration.
- Existing public Firebase Web API key via `FIREBASE_WEB_API_KEY` or
  `AIBA_RUNTIME_FIREBASE_API_KEY`; this is the Firebase client configuration key,
  not a service-account credential.
- `DEMO_TENANT_A_BUSINESS_ID` and `DEMO_TENANT_B_BUSINESS_ID` — the exact
  existing synthetic workspace UUID for each identity.
- `DATABASE_URL` must identify the one approved isolated Neon PostgreSQL
  database: the exact host and database name enforced by the backend code-owned
  allowlist. The backend always validates this URL before Firebase or database
  writes. Optional `AIBA_DEMO_DATABASE_HOST` and
  `AIBA_DEMO_DATABASE_NAME` values, if present, are additional exact-match
  assertions; they are not required duplicate configuration. A supplied
  mismatch fails closed. Do not substitute another host/database or use a
  wildcard. Firebase Admin credentials are not used.

Do not configure the same email or workspace for both slots. Each Firebase
identity must have exactly one `business_memberships` row, pointing to its
configured active workspace. Neither identity may be listed in
`PLATFORM_SUPER_ADMIN_UIDS` or have an active `PlatformRoleGrant`.

## Entry links and API contract

Use two separate browser profiles/sessions:

- Tenant A: `https://<approved-preview-origin>/?demoTenant=A`
- Tenant B: `https://<approved-preview-origin>/?demoTenant=B`

The UI sends only `{"tenant_slot":"A"}` or `{"tenant_slot":"B"}` to
`POST /api/v1/demo/session`. Missing, repeated, malformed, or unsupported
slots fail closed. The server maps each slot to its configured Firebase email
and business ID; it never accepts identity/workspace values from the client
and never falls back to the legacy shared demo identity or public password.

The endpoint is available only in explicit demo mode with
`DEMO_LOGIN_ENABLED=true`, requires an exact allowlisted `Origin`, applies
the existing shared atomic rate limit before Firebase work, and returns `id_token`, `refresh_token`, `expires_in`, `local_id`, and `email`
with `Cache-Control: no-store, private` plus `Pragma: no-cache`. The frontend
keeps tokens in memory and refreshes the ID token through Firebase Secure Token
REST before expiry. It verifies
exactly one membership for the configured active workspace. Platform
super-admin and delegated platform roles are rejected. Ordinary tenant
authorization remains in force.

## Live isolation acceptance

Use separate authorized sessions and synthetic sentinel records only. Verify
A can create/read/update/list/search its own sentinel; B receives 403/404 and
no record, count, name, or other identifying data for A. Repeat in the
opposite direction and verify each tenant's own positive control. Remove
sentinels through the application and verify absence in both sessions.
Capture sanitized request/status evidence and post-cleanup checks. CI-only
tests are not live acceptance.

## Disable and rollback

Set `DEMO_LOGIN_ENABLED=false` (or remove it) to make the endpoint return 404;
this is the immediate kill switch. Remove A/B environment values as a
secondary disable. Code rollback is one revert of the single batch commit.
No database migration is required or introduced.
