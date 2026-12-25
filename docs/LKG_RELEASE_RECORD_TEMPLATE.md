# Last-known-good (LKG) release record — template

Use one record per candidate source SHA. API and Web evidence are separate: a healthy API does not establish a healthy Web deployment, and a Web build does not establish API readiness. Copy this template into a dated evidence record only after observing the exact provider state. Do not fill unknowns by inference.

## Shared release identity

- Record date/time (UTC):
- Repository:
- PR / branch:
- Expected full source SHA:
- Base SHA:
- GitHub Verify run URL and ID:
- Exact-SHA Verify conclusion:
- Required job summary (success / failure / skipped / pending):
- GitGuardian result:
- Semaphore result and pipeline URL:
- Cloudflare Pages result and deployment ID:
- Vercel API result and deployment ID:
- Evidence links:
- Reviewer / acceptance decision:
- Open blockers:
- Data classification: synthetic / other (describe without including records):
- Authorization boundary: no session / no live write / no deploy unless separately approved.

## API LKG record

- Provider/project:
- Deployment URL (exact):
- Deployment ID:
- Source branch:
- Provider-reported full source SHA:
- API `/version` commit (12-character value):
- `/version` environment and deploymentMode:
- `GET /health` status and sanitized result:
- `GET /readyz` status and sanitized result:
- Exact API origin from the approved origin policy:
- CORS GET probe: exact approved Origin result:
- CORS negative probe: unlisted Origin has no `Access-Control-Allow-Origin`:
- API build / provider check:
- API deployment state:
- Evidence timestamps and links:
- Unknown/unavailable fields (state explicitly):

## Web LKG record

- Provider/project:
- Deployment URL (exact):
- Deployment ID:
- Source branch:
- Provider-reported full source SHA:
- Frontend build-info commit (12-character value):
- `GET /runtime-config.json` HTTP status:
- Runtime `apiBaseUrl` matches an exact approved API origin (yes/no):
- CSP `connect-src` matches exact approved origins (yes/no):
- No wildcard / no unlisted hostname (yes/no):
- Web build / provider check:
- Web deployment state:
- Mobile viewport evidence reference (390px), if separately authorized:
- Desktop viewport evidence reference (1440px), if separately authorized:
- Evidence timestamps and links:
- Unknown/unavailable fields (state explicitly):

## LKG decision

- [ ] API LKG established on the expected SHA.
- [ ] Web LKG established on the expected SHA.
- [ ] API and Web refer to the same reviewed source SHA.
- [ ] Exact-origin CORS/CSP evidence is complete.
- [ ] Tenant-isolation acceptance evidence is complete and separately reviewed.
- [ ] All required CI/provider checks are adjudicated.
- [ ] Release authorization recorded by the authorized decision-maker.

Decision: HOLD / ACCEPTED FOR NEXT GATE (not equivalent to merge or deploy).

## Redaction rules

Record statuses, IDs, timestamps, exact public origins, and non-sensitive version identity only. Never paste authorization headers, cookies, access tokens, Firebase configuration values, API keys, database URLs, service-account material, passwords, customer records, or raw runtime-config values. If a provider hides evidence behind SSO or quota, mark it unavailable; do not bypass access controls or claim LKG.
