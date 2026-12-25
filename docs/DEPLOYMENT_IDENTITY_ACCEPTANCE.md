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
