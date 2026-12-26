# Deployment identity and exact-origin acceptance

This is a **read-only acceptance procedure** for an isolated Demo/Preview deployment. It does not authorize deployment, authentication, tenant mutation, synthetic sessions, or database changes.

## Preconditions

- Record the expected full Git commit SHA from the reviewed PR head before opening provider dashboards.
- Use only the exact demo/preview web and API origins already listed in `backend/app/origin-policy.json`. Do not add aliases during acceptance.
- Keep provider logs and captured output free of secrets, tokens, cookies, passwords, Firebase configuration values, customer data, and database URLs.
- Do not call `POST /api/v1/demo/session`, any business mutation endpoint, or any endpoint other than the GET checks below.
- A successful HTTP response is not proof that the isolated demo is safe for live sessions. Keep synthetic-session acceptance blocked until isolation has been separately documented and authorized.

## 1. Static policy and CSP review (repository evidence)

1. Read `backend/app/origin-policy.json`; confirm the demo/preview web origins, API origins, and static `connect-src` origins are exact HTTPS origins with no wildcard.
2. Compare the `Content-Security-Policy` `connect-src` directive in both `frontend/vercel.json` and `frontend/public/_headers` against that policy. Each may contain only `'self'`, the exact API aliases approved by the policy, and the exact static origins from `connectSrcStatic`.
3. Confirm there is no wildcard, unlisted provider hostname, path, query, fragment, credential-bearing URL, or broad suffix match.
4. Run the focused tests:

   ```bash
   cd backend && python -m pytest -q tests/test_cors_origin_policy.py
   cd ../frontend && node --test scripts/runtime-config-env.spec.mjs
   ```

The backend test covers exact allowlisted origins on preflight and actual GET responses, rejects unlisted/lookalike origins on both paths, and rejects wildcard entries in the shared policy. The frontend test compares both hosting providers' static CSP directives to the same exact policy.

## 1A. Source-level exact-origin and security-header inventory (repository evidence only)

The current shared source policy in `backend/app/origin-policy.json` defines these exact Demo/Preview API origins:

- `https://ai-business-assistant-api.vercel.app`
- `https://ai-business-assistant-api-git-aiba-pl-ca9777-abdullahomarrefaat.vercel.app`

Its static `connect-src` origins are:

- `https://identitytoolkit.googleapis.com`
- `https://securetoken.googleapis.com`
- `https://ai-business-assistant-97f37.firebaseapp.com`
- `https://o4512476853764096.ingest.de.sentry.io`

The repository's `frontend/vercel.json` CSP and `frontend/public/_headers`
CSP currently use `'self'` plus exactly those two API origins and four static
origins in `connect-src`. Their other tracked response headers are
`X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`,
`Referrer-Policy: strict-origin-when-cross-origin`, and
`Permissions-Policy: camera=(), microphone=(), geolocation=(), payment=(), usb=()`.
The frontend regression `frontend/scripts/runtime-config-env.spec.mjs`
compares both static provider configurations with the shared policy and rejects
wildcard or non-exact sources.

This is **source/configuration evidence only**. It does not prove which headers
a provider actually published, whether a CDN/proxy overrides them, or whether
the current deployed runtime uses this commit. The actual enforced Web
`Content-Security-Policy` response header and deployed API CORS behavior remain
**NOT VERIFIED** until the GET-only/provider-correlated live checks below pass
on an identified deployment.

## 2. Read-only deployed API identity checks

Set shell variables locally to the already-approved API origin and expected full commit SHA. Do not put credentials in either variable. Example commands:

```bash
API_ORIGIN='https://<exact-approved-api-origin>'
EXPECTED_SHA='<full-reviewed-commit-sha>'

curl --fail-with-body --silent --show-error \
  --header 'Accept: application/json' \
  "$API_ORIGIN/health"

curl --fail-with-body --silent --show-error \
  --header 'Accept: application/json' \
  "$API_ORIGIN/readyz"

curl --fail-with-body --silent --show-error \
  --header 'Accept: application/json' \
  "$API_ORIGIN/version"
```

Acceptance interpretation:

- `GET /health`: require HTTP 200 and `{"status":"ok"}`. This proves process liveness only; it does not prove database readiness.
- `GET /readyz`: require HTTP 200 and `{"status":"ready"}`. A 503 is a failed readiness gate; do not work around it.
- `GET /version`: require the reported `commit` to equal the first 12 characters of `EXPECTED_SHA`. Also record `version`, `environment`, and `deploymentMode`; require the expected deployment mode. Treat `unknown`, missing identity, or a different commit as a failed identity gate.
- Record only HTTP status and the non-sensitive version identity fields. Never capture request headers containing credentials or environment values.

## 3. Read-only frontend runtime-config identity check

Use the exact approved web origin:

```bash
WEB_ORIGIN='https://<exact-approved-web-origin>'
curl --fail-with-body --silent --show-error \
  --header 'Accept: application/json' \
  "$WEB_ORIGIN/runtime-config.json"
```

Inspect the response locally without saving or publishing its values. Confirm:

- `apiBaseUrl` is exactly one of the API origins in `backend/app/origin-policy.json` for Demo Preview (or the explicitly approved exact custom API origin for production).
- Firebase/Sentry runtime configuration is structurally complete where enabled, but redact every value in notes, screenshots, logs, and tickets. These are not deployment identity fields.
- No environment-variable names, secret values, database URL, or demo credentials appear in the public runtime config.
- Empty placeholders or an unexpected API origin fail acceptance; do not repair this by broadening CSP/CORS.

## 4. Read-only browser-origin CORS probe

Issue only a GET to the liveness endpoint with an exact approved web origin:

```bash
curl --include --silent --show-error \
  --header 'Origin: https://<exact-approved-web-origin>' \
  "$API_ORIGIN/health"
```

Require the response's `Access-Control-Allow-Origin` to equal the request origin byte-for-byte. Repeat with one unlisted origin and require that header to be absent. The HTTP status alone is not the CORS verdict. Do not use wildcard origins or wildcard response headers.

## 5. Provider and cross-surface identity record

For each provider, record the project/service name, deployment URL, deployment state, branch, full source SHA shown by the provider (when available), and the sanitized build result. Confirm:

- Cloudflare Pages web deployment and Vercel API deployment are tied to the intended reviewed commit; compare the provider's full SHA with `EXPECTED_SHA` where exposed.
- API `/version.commit` matches the first 12 characters of the same full SHA.
- Frontend build metadata reports the same 12-character commit (the app's generated build-info metadata); do not infer this from a URL or branch name.
- Deployed Cloudflare and Vercel CSP headers contain only exact approved origins; the API CORS GET probe returns the exact allowed origin and omits the header for an unlisted origin.
- `/readyz` is ready before any separately authorized demo acceptance.

If a provider hides the full SHA or logs behind SSO/permissions, record the evidence as unavailable. Do not bypass access controls, exhaust quota with redeploys, or claim identity from an inferred branch name.

## Acceptance boundary

This procedure performs GET-only HTTP checks and repository-local tests. It does not create sessions, write live data, seed tenants, alter configuration, run migrations, deploy, or publish. Passing these checks is deployment-identity and origin-policy evidence only; it is not tenant-isolation acceptance or permission to enable public demo sessions.


## 6. Published evidence record and strict PASS rule

Complete one independent record for the API and one for the Web. A repository file, CI result, provider bot comment, branch URL, or provider “Ready” label is not a substitute for provider-correlated identity plus a matching live response.

| Field | API | Web |
|---|---|---|
| Provider project/service and deployment ID | Required | Required |
| Immutable canonical deployment URL | Required | Required |
| Environment, branch, full 40-character SHA | Required; SHA must equal reviewed candidate | Required; same reviewed candidate SHA |
| Successful terminal provider status | Required | Required |
| Runtime fingerprint | `GET /version` commit equals first 12 chars of full SHA | Served build-info commit equals first 12 chars of full SHA |
| Health/readiness | `GET /health` 200/status ok; `GET /readyz` 200/status ready | N/A |
| Canonical response | N/A | Canonical Web GET returns HTTP 200 |
| Runtime config | N/A | `GET /runtime-config.json`; API base exactly matches an approved API origin |
| Published security policy | N/A | Actual effective enforced response `Content-Security-Policy` header inspected |
| Deployed CORS controls | Approved Web Origin preflight + GET echo exact Origin; unlisted and lookalike origins omit `Access-Control-Allow-Origin` | N/A |

For the Web CSP, compare the actual enforced `connect-src` directive to exactly `'self'`, the approved API aliases, and `connectSrcStatic` from `backend/app/origin-policy.json`. Reject wildcard, unlisted host, suffix match, path, query, fragment, credentials, or broad scheme sources. For CORS, verify both positive and negative controls in a real browser context; the negative response must not be readable cross-origin.

**PASS only when** the API and Web records bind to the same reviewed full SHA, both provider deployments are successful and terminal, runtime fingerprints match, and published CSP plus deployed CORS controls pass. Missing evidence, SSO/quota restrictions, failed builds, or unavailable provider logs means BLOCKED/NOT VERIFIED. Record timestamp, exact URL, deployment ID, full SHA, HTTP status, and sanitized header/identity excerpt. Never store cookies, credentials, tokens, runtime secret values, customer data, or full HAR files.

### Current project-specific blocker handling

- Cloudflare Pages: retain build diagnosis as UNKNOWN until the owner/operator provides sanitized read-only logs for the existing failed deployment; do not retry or redeploy.
- Vercel Preview: retain identity as BLOCKED while SSO/quota prevents read-only correlation; do not bypass access controls or exhaust quota.
- Live Tenant A/B and authenticated 390×844 / 1440×900 remain separately authorized live-acceptance gates, not consequences of passing this procedure.


---

## 7. Explicit API/Web deployment-identity record — current candidate

This section pins the required fields independently for each surface. Values marked NOT VERIFIED or BLOCKED are deliberately not inferred from branch names, source configuration, GitHub check metadata, or stale provider comments.

**Reviewed candidate:** `3c009d6062a231e1499b2f50e90ef367d58d52f2` on `aiba/plat-02-trial-01`. This is the repository candidate SHA, not proof that either provider deployed it.

| Required field | API — Vercel | Web — Cloudflare Pages |
|---|---|---|
| Provider project/service | Expected project: `ai-business-assistant-api`; provider-side identity NOT VERIFIED | Project: `ai-business-assistant-web` (from existing GitHub Pages check link) |
| Provider deployment ID | **NOT VERIFIED** | Existing failed deployment: `6b01b214-e07d-47b3-bb41-a5b749dabc4d` |
| Immutable canonical deployment URL | **NOT VERIFIED** | **NOT VERIFIED**; dashboard URL is not a canonical served deployment URL |
| Provider-reported environment | **NOT VERIFIED** | **NOT VERIFIED** |
| Provider-reported branch | **NOT VERIFIED** | **NOT VERIFIED** |
| Provider-reported full 40-character SHA | **NOT VERIFIED**; candidate SHA above is GitHub PR head only | **NOT VERIFIED**; Pages check is attached to candidate SHA, but provider build identity/full SHA is not exposed in available logs |
| Terminal provider result | **NOT VERIFIED** for this candidate | **FAILURE / Build failed** for the existing deployment; not a successful terminal deployment |
| Runtime fingerprint | `GET /version` commit **NOT RUN**; required match is first 12 chars of provider full SHA | Served build-info fingerprint **NOT RUN** |
| Health/readiness | `GET /health` and `GET /readyz`: **NOT RUN** | Canonical Web HTTP 200: **NOT RUN** |
| Runtime config | N/A | `GET /runtime-config.json`: **NOT RUN** |
| Effective published security headers | N/A | Actual response headers **NOT VERIFIED** |
| Deployed exact-origin CORS | Positive and negative live probes **NOT RUN** | N/A |
| Identity verdict | **BLOCKED / NOT VERIFIED** | **BLOCKED / NOT VERIFIED** |

Do not substitute the GitHub check's attached `head_sha` for a provider-reported source SHA. The failed Pages deployment ID is useful evidence of the failed attempt only; it does not create a successful Web LKG or a canonical URL. No current Vercel API deployment ID is established. Historical Vercel comments/IDs are not carried forward as current identity.

### Published-header acceptance — source versus deployed response

Repository source currently tracks CSP in `frontend/vercel.json` and `frontend/public/_headers`, with `connect-src` constrained to `'self'`, exact API origins from `backend/app/origin-policy.json`, and its exact static origins. Tracked additional Web headers are:

- `X-Frame-Options: DENY`
- `X-Content-Type-Options: nosniff`
- `Referrer-Policy: strict-origin-when-cross-origin`
- `Permissions-Policy: camera=(), microphone=(), geolocation=(), payment=(), usb=()`

These are **repository/source and CI-test evidence only**. They do not establish what Cloudflare or Vercel actually served, whether a CDN/proxy overrode them, or which deployment is live.

A published-header PASS requires, on the identified canonical Web deployment:
1. Capture the actual HTTP response's effective enforced `Content-Security-Policy`; parse its `connect-src` and require exact equality with `'self'` plus the policy's exact API and static origins. Reject wildcard, unlisted hosts, suffix matches, broad schemes, paths, queries, fragments, and credentials.
2. Inspect the actual response values for `X-Frame-Options`, `X-Content-Type-Options`, `Referrer-Policy`, and `Permissions-Policy` against the tracked expected values above; record missing, duplicate, conflicting, or overridden values as failures.
3. From the approved Web origin, verify API preflight and GET return `Access-Control-Allow-Origin` byte-for-byte equal to the request Origin. Repeat with unlisted and lookalike origins and require the header absent and browser read blocked.
4. Bind every captured header/result to timestamp, canonical URL, provider deployment ID, provider-reported full SHA, and HTTP status. Redact secrets and cookies.

**Never infer published headers from source configuration.** Until provider identity and these live response checks are available, published CSP/CORS and Web security-header acceptance remain **NOT VERIFIED**. This section does not authorize provider writes, sessions, deploys, retries, or setting changes.


**Current ID fields, stated explicitly:** API deployment ID: **NOT VERIFIED**. Cloudflare deployment ID: `6b01b214-e07d-47b3-bb41-a5b749dabc4d` (failed build only; not a successful deployment identity).
