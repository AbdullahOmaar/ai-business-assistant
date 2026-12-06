> Repository-wide CI provider selection, required checks, exact-SHA evidence, branch/review rules and merge eligibility are defined in [AGENTS.md](../AGENTS.md). This runbook is limited to production-specific deployment, migration, recovery and runtime verification.

# Production deployment runbook

This application uses Angular + FastAPI + PostgreSQL. Firebase Authentication verifies identity; it is not a host for this Python API.

## Required backend environment

Set these as platform secrets/configuration (never commit real values):

- `DATABASE_URL`: PostgreSQL SQLAlchemy URL using `postgresql+psycopg://...`.
- `FIREBASE_PROJECT_ID`: exact Firebase project ID used by the frontend.
- `FIREBASE_SERVICE_ACCOUNT_JSON`: service-account JSON for the same Firebase project, stored as a secret. Omit only when the host provides working Google Application Default Credentials.
- `CORS_ALLOWED_ORIGINS`: comma-separated exact frontend origins, e.g. the Vercel production origin.
- `CORS_ALLOWED_ORIGIN_REGEX`: optional. One regular expression matched against the whole `Origin` header, for origins that
  are not fixed - Vercel preview URLs and re-created projects (`https://ai-business-assistant-web[a-z0-9-]*\.vercel\.app`).
  Keep it anchored to the project's own hostnames; never use `.*` or a bare `https://.*\.vercel\.app`.
- `OPENAI_API_KEY`: optional. AI chat returns 503 until configured; keep this key backend-only.
- `BYOK_MASTER_KEY`: platform secret (D5, 3A-961) — the Fernet master key encrypting customer BYOK keys. Without it, BYOK add/rotate/verify answer a designed 503. Rotation: `docs/BACKEND_HOSTING.md`.
- `OPENAI_MODEL`: retired in D5 — the chat model now comes from the tier mapping (`model_tier_models`: standard `gpt-4.1-mini`, premium `gpt-4.1`). The variable is ignored.

For AIBA's current pre-release environment, the Owner's 2026-11-15 decision permits MASTER to apply safe additive/backward-compatible migrations after reviewing the exact migration diff and generated SQL, validating the upgrade against disposable PostgreSQL CI, and recording a rollback/recovery plan. No separate per-migration approval is required for this synthetic development environment. Destructive/data-loss migrations, database restore/overwrite, and unreviewed direct database mutation remain approval-gated. Before importing real customer/business data, obtain a new Owner decision. For any other real-customer production environment, confirm the applicable backup, restore and approval requirements before migration.

```bash
cd backend
alembic upgrade head
```

### CORS is part of the release check

A browser origin that is in neither allowlist is answered with HTTP 400 on the preflight, so the
browser drops every API call and the signed-in user sees the app's "cannot reach the data server"
state. Two deployment changes can break a working app this way without touching code:

- the web project is re-created or renamed, which changes its `*.vercel.app` hostname;
- the web project moves to another Vercel account, which leaves the old hostname on a paused project
  (the old URL then answers `402 DEPLOYMENT_DISABLED`).

After any frontend hostname change, check the preflight from the new origin before announcing the URL:

```bash
curl -s -o /dev/null -D - -X OPTIONS https://ai-business-assistant-api.vercel.app/api/v1/businesses \
  -H 'Origin: https://<new-web-origin>' -H 'Access-Control-Request-Method: GET' \
  | grep -i -E '^HTTP/|access-control-allow-origin'
```

`200` plus a matching `access-control-allow-origin` means the app can talk to the API. `400` with no
header means every screen behind sign-in is dead for real users. Environment changes take effect on
the next deployment, so plan the redeploy with the origin change.

Start command:

```bash
uvicorn app.main:app --host 0.0.0.0 --port $PORT
```

Health checks:
- `/health` is process liveness only.
- `/readyz` returns ready only when PostgreSQL connectivity and trusted Firebase token verification are configured.

## Vercel Web build and preview safety

The Web Vercel project root is `frontend`. The repository-owned `frontend/vercel.json` explicitly runs `node scripts/write-build-info.mjs && ng build` and publishes `dist/ai-business-assistant/browser` (the Angular application builder's browser output directory). This is required because the Angular framework auto-detected build can invoke `ng build` directly and bypass npm's `prebuild` lifecycle, leaving the UI commit label and service-worker cache name as `unknown`.

Run the current repository-required validation defined in [AGENTS.md](../AGENTS.md) before promoting a candidate. A successful Vercel build confirms compilation and generated deployment metadata only; it does not replace CI or exact-SHA release evidence.

Preview builds keep the checked-in current development runtime config by default. Under the Owner decision effective 2026-11-15, the currently deployed provider-Production API/Firebase project contains synthetic pre-release data and is authorized for Preview sign-in and authenticated QA. `scripts/write-build-info.mjs` must not replace that config with an empty setup-required config or reject the current Production identifiers. A complete set of optional `ABA_PREVIEW_*` variables may intentionally override the defaults; partial overrides fail the build rather than mixing values. Preview uses the existing API endpoint and Firebase web-client settings; backend database URLs and Firebase service-account credentials remain server-side only. Use synthetic test identities and application records. If sign-in fails, check the exact Preview origin against the backend CORS allowlist and Firebase authorized-domain list; do not use a separate paid Neon/Firebase QA project as a generic prerequisite. GitHub CI remains isolated from Production.

## Frontend runtime configuration

The public runtime config contains only public Firebase web-app identifiers and the API base URL; never place service-account JSON or an OpenAI key in frontend assets. Configure:
- `apiBaseUrl`: deployed FastAPI origin, without a trailing slash.
- `firebase.apiKey`, `firebase.authDomain`, `firebase.projectId`, and `firebase.appId`: values from the intended Firebase web app.

Enable the Firebase Email/Password sign-in provider in the Firebase Console if that is the chosen sign-in method. Add the frontend's production domain to Firebase Authentication's authorized domains.


## Production release cadence and approval

- Treat deployment as a release event, not a per-commit action; batch related work and deploy only affected projects.
- MASTER may merge eligible non-Draft/READY PRs and deploy ordinary product releases under the standing delegation in `AGENTS.md`, after exact-head checks, full diff review, blocking-thread resolution, repository protections, deployment-coupling review and rollback planning. No separate per-task or per-PR Owner approval is required.
- Before deployment, verify the exact merged `main` SHA, affected Vercel projects, Ignore Build Step behavior, migration compatibility, and the recovery/rollback plan where applicable.
- After deployment, verify the intended deployment SHA, production alias, API `/health`, `/readyz`, `/version` where applicable, and safe feature-specific smoke checks. A READY build or HTTP 200 alone is not complete release evidence.

Reserved Owner approvals remain mandatory for destructive/data-loss operations, live financial effects, new financial semantics, real external messages, tax filing, provider security changes and paid provisioning.

## Repository CI and merge requirements

Follow the current [AGENTS.md CI, merge and deployment requirements](../AGENTS.md#ci-merge-and-deployment). This runbook does not restate CI providers, workflow job lists, review rules or branch protections.

## Release gates

1. Verify the current repository-required exact-SHA validation and merge gates in [AGENTS.md](../AGENTS.md) are satisfied for the approved release commit. Do not reuse evidence from a different SHA.
2. Confirm the production database's current Alembic revision and schema without modifying data.
3. Take a production backup and prove it can be restored into an isolated non-production database; record recovery evidence.
4. Review migration SQL and run the migration against disposable PostgreSQL CI services or a restored non-production clone. MASTER may apply safe additive/backward-compatible migrations in the current synthetic pre-release environment after exact diff/SQL review and a rollback/recovery plan; destructive/data-loss changes remain approval-gated.
5. Confirm Firebase token verification rejects missing, expired, revoked, and wrong-project tokens in a controlled staging environment.
6. Test that a user cannot list, read, or mutate another workspace by changing `business_id`, resource IDs, or allocation references.
7. Configure exact CORS origins and confirm the frontend can sign in and make authenticated API calls.
8. Verify AI answers only cite source IDs returned by the current workspace; keep provider keys backend-only and test the no-key fallback.
9. Review Python and npm dependency audits and resolve release-blocking high-severity findings.
10. After an approved deployment, verify the deployed frontend/API SHAs, `/readyz`, sign-in, invoice/payment/return flows, and rollback procedure.

Do not reuse the existing inactive Supabase project named for n8n without explicit confirmation that it belongs to this app. Do not store production credentials in GitHub files.


## Release 0.2.0 authorization and restore gates

The current application defines only `OWNER` and `STAFF`. The approved least-privilege policy is enforced on the API (never only in the UI):

- OWNER only: issue or void invoices; record payments; post stock movements; receive purchase orders; approve sales returns; change pricing rules or business settings; deactivate customers/products; preview or execute bulk CSV imports; export CSV.
- STAFF: read workspace-scoped records and reports, manage ordinary customer/product data, create/edit draft invoices, create draft sales returns, and create expenses/purchase orders. Any action not explicitly granted must remain denied by default.
- Every sensitive route needs a STAFF-denied test and a positive OWNER test. Tenant isolation must be tested independently by attempting to use another business's IDs.

Firebase token acceptance must be tied to the configured project: validate the Admin SDK result's `aud` against `FIREBASE_PROJECT_ID` and `iss` against `https://securetoken.google.com/{FIREBASE_PROJECT_ID}`. Invalid, expired, revoked, and foreign-project tokens must fail closed with no principal.

### Backup/restore acceptance

A successful migration test against a disposable PostgreSQL database is not evidence that production backups can be restored. Before production approval:

1. Confirm the active Neon plan, free quota, branch/snapshot limits, and potential storage/compute charges.
2. If and only if the drill can be completed without paid resources (or the owner separately approves the exact cost), create a recovery point and restore it to a separate branch/database. Never overwrite the production branch.
3. Compare schema/migration revision, row counts and critical relationships; verify representative invoice, payment, allocation, stock movement, and sales-return totals without exposing customer data in logs.
4. Run application smoke tests against the restored database and record duration, errors, and the cleanup plan.
5. If the plan or cost cannot be verified, leave the restore gate open; do not create snapshots, compute, or upgrade resources.

### Current release blockers

- CI must pass on the exact final candidate commit, including OWNER/STAFF route tests and the foreign-project Firebase token test.
- The actual backup/restore drill must be proven with a confirmed zero-cost path.
- The owner must explicitly approve the final merge and production deployment.
- After deployment, verify `/health`, `/readyz`, `/version`, Firebase login, workspace isolation, invoice creation/issue, payment, returns, and installed-PWA update on a mobile device.

## Release trigger — v0.2.0

- Release source commit: `0754a5c2887726f7c6b03f3fdba83f6b104e6272`.
- Backend tests, backend container verification, backend/frontend verification, and Python/JavaScript dependency audits passed on the release candidate.
- The initial Vercel production hooks were intentionally skipped because the squash commit did not contain the projects' required `[release-web]` / `[release-api]` build markers. A follow-up release-marker commit is used to trigger those configured deployments; this documentation update does not change application behavior.
- No production schema migration or production data rewrite is included in this release.

## Mobile version visibility follow-up

- Follow-up commit: `7a62565fecc1d46781a8ec50c24da0c807cc79c7`.
- The compact mobile version row is rendered inside the visible main content because the full top bar is hidden at narrow widths.
- Frontend CI and dependency audit passed before merge. Verify the deployed UI and installed-PWA cache after the release-marker deployment completes.


## Post-release accounting hotfix — 2026-10-25

- PR #124 fixes invoice-discount cent allocation for sales returns using deterministic largest-remainder allocation across all invoice lines. Both draft return creation and approval use the same allocation.
- Regression coverage includes 500 one-dollar lines with a $2.45 discount; total returnable value must reconcile to $497.55.
- Required CI passed before merge: backend tests, backend container verification, backend/frontend verification, and Python/JavaScript dependency audits.
- No production schema migration or historical data rewrite is required for this code fix.
- After deployment, verify `/health` and `/readyz` return 200, `/version` reports the deployed commit, and run the approved sales-return smoke test against a disposable/non-production invoice before using discounted returns operationally.

## Return rounding hardening

- Merged fix commit: `1210641021493e3669865ae945acb8c2f4ff967d`.
- Sales-return line amounts are allocated from the stored invoice net subtotal in integer cents with deterministic largest-remainder allocation.
- Regression coverage creates and issues a real discounted invoice through the API, then creates and approves a full return and verifies the return total equals the invoice total.
- Backend, container, frontend/backend verification, and dependency audit passed before merge; independent review found no major issues.


## Platform Admin Screen and explicit super-admin access

- The platform-wide endpoints live under `/api/v1/platform-admin`. They use the same trusted Firebase ID-token verifier and PostgreSQL request-session dependencies as the rest of the API.
- Platform access is denied unless `PLATFORM_SUPER_ADMIN_UIDS` is configured in the **backend server environment** as a comma-separated list of exact verified principals. Each item must use the fully qualified subject returned by the server, `firebase:{FIREBASE_PROJECT_ID}:{firebase_uid}`. Do not place emails, passwords, tokens, or service-account JSON in this variable, source code, the frontend runtime config, or screenshots. The variable being unset or empty denies all platform-admin access.
- Never add this allowlist through the UI, a request body, a workspace role, or automatic first-user registration. Only an authorized infrastructure administrator may configure the server environment after independently verifying the Firebase UID and intended project.
- `GET /api/v1/platform-admin/overview`, `/businesses`, `/businesses/{id}`, and `/audit-events` are read-only. Monetary totals remain separated by currency; they are not converted or added together.
- `PATCH /api/v1/platform-admin/businesses/{id}/status` requires an explanatory reason and records a business-scoped audit event in the same database transaction. It disables/enables workspace access via the existing membership authorization behavior; it does not delete the workspace, its membership rows, invoices, payments, or other records. Treat the audit event and change as one commit.
- The existing workspace `OWNER` and `STAFF` roles do not imply platform access. This screen does not create Firebase users, invite platform admins, mutate membership roles, or change invoice/payment/allocation balances because the current application has no safe user-directory/invitation or privileged financial-correction workflow.
- Before allowing production use, add the allowlist only through the platform’s secret/configuration settings after explicit identity verification; then test the `403` denial cases and authorized access against a non-production deployment. Do not enable it with a guessed UID.


## Release Preflight & Fast-Path Procedure (mandatory)

The goal is to remove avoidable waiting and repeated discovery without weakening any gate. Apply this procedure to every substantive work package before implementation reaches merge readiness.

### 1. Preflight — discover release impact early

At task start, record a compact release profile on the existing Notion task / GitHub PR:
- Current main/base SHA, working branch and accountable owner.
- Likely affected applications/projects (Web/API/etc.) and explicitly unaffected projects.
- Whether GitHub merge to main automatically triggers production deployment for each affected Vercel project; confirm Git integration, production branch, release markers, Ignore Build Step and project root/dependency boundaries.
- Whether schema/migration, secrets/configuration, paid resources, production data, or external side effects are involved.
- Applicable GitHub Actions workflow, required exact-head jobs, and current runner/quota availability.
- Required owner decisions: merge authorization, production deployment authorization, and any separate production data/migration approval.

Do this once before coding. Recheck only when a relevant configuration, scope, branch/base or release target changes. Never defer deployment-coupling discovery until after the owner says “merge”.

### 2. Candidate Ready — one evidence packet, exact SHA

Maintain one current packet in the existing task/PR rather than scattering evidence across repeated status messages:
- PR URL, base SHA, exact head SHA, changed-file inventory and merge-base/divergence.
- Acceptance criteria mapped to tests and results.
- GitHub Actions workflow URL and substantive job outcomes on the exact head.
- Current review submissions and provider/repository-enforced requirements (a comment is not an approval).
- Diff/security/data-integrity review, migrations and production side-effect assessment.
- Release profile: affected projects, automatic deployment behavior, release markers/ignore rules, and explicit non-targets.
- NOT RUN / BLOCKED checks with the precise reason and remaining owner decision.

Use a clear state: **NOT READY**, **READY TO MERGE**, or **READY TO MERGE + DEPLOY**. Never call it ready while a required gate is unknown or failed.

### 3. Evidence reuse and efficient orchestration

- Reuse checks only while their exact tested SHA and relevant workflow/configuration remain valid.
- A new commit invalidates exact-head checks; a base update may invalidate merge/conflict evidence and any checks whose semantics depend on the merged result. Recompute only affected evidence.
- Run independent read-only lookups concurrently: PR metadata/diff, reviews, exact-head CI, deployment configuration and task acceptance. Do not serialize unrelated reads.
- Serialize dependent writes: branch/PR edits, merges, release-marker commits and deployment actions. Read back each result before starting its dependent action.
- Avoid polling unrelated projects or repeating unchanged health/runtime queries. Poll only the affected deployment until terminal state, then perform one complete verification pass.
- Treat ignored/canceled deployment due to a configured Ignore Build Step as “not deployed / intentionally skipped”, not as a build failure. Confirm the intended project was or was not affected.

### 4. MASTER release decision — standing delegation

Before a merge/deployment decision, MASTER records one concise evidence packet containing:
1. PR and exact head SHA.
2. Required exact-head checks and substantive outcomes, including SKIPPED/NOT RUN.
3. Current diff review and blocking-thread state.
4. Merge/deployment coupling, affected projects, migration/data side effects, and rollback plan.
5. The post-deployment smoke criteria and evidence owner.

This packet is an execution record, not a request for per-task or per-PR Owner approval. MASTER may proceed when all repository-enforced protections and release gates pass. Stop for the reserved Owner approvals listed in `AGENTS.md`; never infer permission for those actions and never bypass branch protections.

### 5. Merge, deploy and verify

After authorization and all gates:
- Merge exactly once through the normal repository path; do not bypass branch protections.
- Verify PR merged state, merge commit SHA, updated main SHA and required main checks.
- Trigger/allow deployment only for affected projects and only under the recorded authorization. Do not deploy unchanged projects.
- Verify terminal deployment state, production alias, exact deployed SHA/version, API readiness/version endpoints where applicable, safe authenticated journey smoke tests and runtime errors.
- Record skipped projects, NOT RUN checks, warnings, rollback/recovery notes and remaining acceptance criteria.
- Keep the task PARTIALLY COMPLETE until every applicable live criterion is evidenced.

### 6. Role contract

This procedure is mandatory for Master, Chat 1–5, QA, integration contributors and external AI agents. The task owner prepares the packet; the accountable maintainer/Project Master validates the evidence and records the full diff self-review; QA contributors may add test evidence; only the authorized owner grants reserved approvals. Review requirements for controlled/security/architecture changes and Project Knowledge publication follow `AGENTS.md` and `docs/project-knowledge/04_KNOWLEDGE_GOVERNANCE_AND_CHANGELOG.md`; maintainer self-review does not replace any applicable independent non-author review or authorized approval. Formal provider-enforced branch protections must be honored and never bypassed. Do not infer a separate approval-count requirement unless it is observable in the current ruleset.

**Non-negotiable:** this fast path is an orchestration optimization, not a gate reduction. It never waives exact-SHA checks, provider-enforced review/protection, the approved CI transition policy and exact-SHA requirements, standing MASTER delegation and reserved Owner approvals, security/privacy controls, migration approval, backup/restore evidence, or production verification.


## Owner reconfirmation — direct Production development environment — 2026-11-20

- At 09:09 EET on 2026-11-20, the Owner reconfirmed that the currently deployed Production provider environment is the active development environment for this pre-release phase, and that direct work against it is permitted.
- Separate Preview projects or dedicated QA infrastructure are not prerequisites for this development workflow. Use the existing Production environment for development and validation with synthetic identities and synthetic records only.
- This reconfirms the Owner decision documented on 2026-11-15; it does not authorize real-customer data, real financial effects, external messages, destructive operations, credential/security changes, or non-additive migrations.
- This development-environment authorization is not itself a merge or deployment instruction and does not waive applicable CI, review, recovery, or release gates.
