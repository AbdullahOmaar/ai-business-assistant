# PR #563 acceptance evidence — 2026-12-25 / refreshed 2026-12-26 00:03 EET

## Scope and exact heads
- Repository: `AbdullahOmaar/ai-business-assistant`
- PR #563: OPEN / DRAFT / UNMERGED / HOLD; frozen head `365e04dd1816a285bc2064d145c51d02e687231a`.
- PR #568: OPEN / DRAFT / UNMERGED; branch `aiba/plat-02-trial-01`; the 13/13 source SHA recorded below is `72733a70a40c1093b8fa6d63b1ba2d3cb5c46de6`; base is the frozen #563 head. The later docs checkpoint advances the branch; resolve the live current head from [PR #568](https://github.com/AbdullahOmaar/ai-business-assistant/pull/568).
- This is acceptance/hosting/demo evidence only. No new features. #568 remains CI evidence only; do not mark Ready, merge, publish, or deploy.

## Verify — exact same head
- Workflow run [51854675026](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/51854675026): COMPLETED / SUCCESS, exact head `72733a70a40c1093b8fa6d63b1ba2d3cb5c46de6`.
- Aggregate [all-checks-passed job 160317218632](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/51854675026/job/160317218632): SUCCESS.
- **13/13 Verify jobs SUCCESS** on that exact head: detect-changes; answer-eval; backend-accounting; frontend-production-build; frontend-unit-tests; backend-container; project-knowledge; secrets-scan; frontend-dependency-audit; authenticated-api-smoke; backend-dependency-audit; release-chain; all-checks-passed.
- Backend job [160315489428](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/51854675026/job/160315489428): 1,739 passed, 2 skipped, 56 warnings.
- Authenticated API smoke [160315489625](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/51854675026/job/160315489625): SUCCESS. Log evidence: exact candidate API SHA; readiness; unauthenticated denial; two isolated synthetic identities/workspaces; bidirectional cross-tenant workspace denial; exact-origin CORS positive preflight/GET and lookalike-origin rejection; EGP draft create/edit/reload; invoice audit events; cross-tenant invoice/workspace/audit denial. CI-only; not deployed/live acceptance.

## Migration boundary actually observed
The stacked PR selector selected migration-bearing jobs despite this checkpoint's docs-only change. Both disposable-CI-PostgreSQL migration steps completed SUCCESS:
- `backend-accounting` job 160315489428: “Apply migrations and check schema drift”.
- `authenticated-api-smoke` job 160315489625: “Apply candidate migrations to disposable PostgreSQL”.
The smoke log records candidate migrations through `0044_demo_default_trial_plan`, including `0041_whatsapp_billing` and `0043_tenant_queue`. These are temporary CI databases only. No permanent, production, shared, or unknown-identity database migration is evidenced or authorized.

**Correction:** A docs-only change does **not** avoid migration jobs on this stacked PR. #568's aggregate diff against #563 contains earlier backend/frontend source and migration-bearing paths; selector can and did choose those jobs. Never rely on a docs-only commit to suppress migration execution.

## Hosting and external CI
- **Cloudflare #563:** deployment `579421ae-92be-4e69-8616-74b9f4f23132`, Build failed. Provider logs, first failing command, exit code and cause: **UNKNOWN**.
- **Cloudflare #568:** deployment `118639fa-2f07-4070-9f84-b1d6af2318e2`; GitHub bot reports commit prefix `72733a7`, Build failed. Full provider log and cause: **UNKNOWN**. [Provider log link](https://dash.cloudflare.com/?to=/32f70300440eb1d46232e314ce407fa8/pages/view/ai-business-assistant-web/118639fa-2f07-4070-9f84-b1d6af2318e2).
- **Semaphore:** exact-head status ID `62564152599`, FAILURE; [pipeline](https://abdullahomar.semaphoreci.com/workflows/2e23b23a-2992-4ae6-8490-8a10a2d150de?pipeline_id=657267e8-c3c8-4fff-915d-83849b2fea38). Provider task/step logs and root cause: **UNKNOWN**.
- **Vercel Preview SSO:** #563 Preview read-only acceptance job [160148136537](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/51802316048/job/160148136537) failed while resolving the protected Preview origin through SSO. Access past SSO remains **BLOCKED**; no bypass or protection change.
- **Vercel deployment quota:** API and Web bot comments report `api-deployments-free-per-day`; no current API/Web candidate deployment ID, full-SHA correlation, and immutable URL are established. The unrelated Ready API deployment is excluded because its branch/SHA is not correlated to this head.

## Live acceptance matrix
| Evidence | Current status | What is and is not established |
|---|---|---|
| GitHub Verify #568 | **PASS 13/13** | Exact same full head SHA above; CI only |
| Cloudflare provider build logs | **UNKNOWN / BLOCKED** | Both Pages builds report failed; provider logs and root cause unavailable |
| Semaphore logs | **UNKNOWN / BLOCKED** | Exact-head pipeline failure known; failed step/cause unavailable |
| Vercel Preview SSO | **BLOCKED** | Protected Preview origin did not resolve past SSO |
| Authenticated 390×844 screenshot | **NOT RUN** | No live authenticated capture |
| Authenticated 1440×900 screenshot | **NOT RUN** | No live authenticated capture |
| Live Tenant A→B / B→A | **NOT RUN** | CI synthetic tests do not substitute for deployed authenticated sessions |
| Published CSP / deployed CORS | **NOT RUN** | CI CORS regression does not prove published response headers/browser behavior |
| API LKG | **NOT VERIFIED** | No complete provider identity, live health/version, prior owner acceptance and availability evidence |
| Web LKG | **NOT VERIFIED** | No complete provider identity, live fingerprint, prior owner acceptance and availability evidence |
| Rollback | **NOT AUTHORIZED / NOT RUN** | No target selected or action performed |

## Decision
- #568 Verify is green **13/13** on exact head `72733a70a40c1093b8fa6d63b1ba2d3cb5c46de6`.
- #563 live acceptance remains **NOT ACCEPTED / HOLD**. Green CI is not live demo acceptance.
- #568 stays Draft/Open/unmerged. No Ready, merge, publish, deploy, provider write, permanent database migration, rollback, or feature expansion.
- Commercial invariants: dynamic 14-day trial (never 10); WhatsApp service caps 300/1,000/2,000; offer packs 10/30/60; prepaid top-up 100 = 490 EGP / 30 SAR; free-only/no card. Vercel Hobby is internal demo only; Neon remains separate.
- No secrets, tokens, credentials, contact data, or customer data included.


## Documentation refresh succession
The 13/13 result above belongs only to predecessor SHA `72733a70a40c1093b8fa6d63b1ba2d3cb5c46de6` / run `51854675026`. First documentation refresh commit was `4d29ff33a449c686cdc6e5e02ef7c09966834afb`; Verify run `51855574164` on that exact SHA was still IN PROGRESS at the last observed check. Resolve the live current branch head from PR #568; do not treat the predecessor's 13/13 as a pass for a later docs commit.


---

## EXEC-PULSE-20261226-0013 — exact-head Verify refresh and live-acceptance handoff

**Read-only recheck immediately before this documentation update**
- PR #563 remains OPEN / DRAFT / UNMERGED / HOLD at frozen head `365e04dd1816a285bc2064d145c51d02e687231a`. No writes were made to that PR or its branch.
- PR #568 remains OPEN / DRAFT / UNMERGED; head branch `aiba/plat-02-trial-01`; exact full head `f6dd17bb7710849b2981a8d03645d16e94348062`. This PR remains a CI-evidence/documentation vehicle only. No Ready, merge, publish, or manual deploy.
- Exact-head Verify run [51855804226](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/51855804226): **COMPLETED / SUCCESS, 13/13 jobs** on the exact full SHA above. Aggregate [all-checks-passed job 160321319208](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/51855804226/job/160321319208): **SUCCESS**.
- Selected successful jobs: detect-changes, release-chain, frontend-production-build, answer-eval, backend-accounting, authenticated-api-smoke, frontend-unit-tests, secrets-scan, project-knowledge, frontend-dependency-audit, backend-dependency-audit, backend-container, all-checks-passed.
- Backend regression [job 160319279455](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/51855804226/job/160319279455): **1,739 passed, 2 skipped, 56 warnings**. Frontend unit tests [job 160319279480](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/51855804226/job/160319279480): **1,034 tests; SUCCESS**.
- Authenticated API smoke [job 160319279457](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/51855804226/job/160319279457): SUCCESS. It includes candidate-SHA/readiness checks, unauthenticated denial, synthetic tenant/workspace isolation in both directions, exact-origin CORS positive and lookalike-origin rejection, EGP draft create/edit/reload, audit events, and cross-tenant invoice/workspace/audit denial. **CI-only; not live browser acceptance.**
- Migration-bearing CI jobs completed only against disposable CI PostgreSQL. The migration steps are not evidence of a production/shared/Neon migration and do not authorize one.
- The exact-head workflow jobs were independently fetched and checked; all 13 jobs show completed/success, including the aggregate.

### Hosting and independent-provider status — do not promote CI to live PASS
- Cloudflare Pages on #568: check [160319117116](https://github.com/AbdullahOmaar/ai-business-assistant/runs/160319117116) reports **FAILURE** on the exact candidate; linked deployment in the checkpoint is `54070ea4-fe64-4428-b0ac-c541badc54d6`. Full provider log, first failing command, exit code and root cause remain **UNKNOWN / BLOCKED**.
- Semaphore exact-head pipeline remains **FAILURE**: [pipeline](https://abdullahomar.semaphoreci.com/workflows/6f266102-330f-4b20-8ecd-a5ae3591e324?pipeline_id=66bde66c-bd72-4597-91e4-c1e416d9cc73). Failed task/step and root cause remain **UNKNOWN**; no rerun initiated.
- Vercel Preview past protected SSO remains **BLOCKED**; Vercel API/Web deployment quota has been reported exhausted. No candidate API+Web deployment pair with provider-correlated full SHA and immutable URLs is established. No SSO bypass, quota workaround, account change or provider write.
- Authenticated browser screenshots 390×844 and 1440×900: **NOT RUN**.
- Live Tenant A→B and B→A checks with owner-side before/after state: **NOT RUN**.
- Published CSP and deployed exact-origin CORS browser positive/negative checks: **NOT RUN**.
- API LKG and Web LKG: **NOT VERIFIED**.
- Rollback: **NOT AUTHORIZED / NOT RUN**.

### Ready-to-execute live acceptance sequence (preparation only)
Execute only after an owner-approved supported read-only Vercel Preview path past normal SSO is available, API and Web deployment identities are independently correlated to the same authorized candidate, and synthetic test identities are supplied through a secure channel. Do not bypass SSO or copy credentials into this repository.

1. **Prove deployment identity separately for API and Web:** provider deployment ID, immutable URL, Preview environment, branch, full 40-character SHA, terminal state and timestamp. Stop if either identity is missing or mismatched.
2. **API runtime:** capture sanitized `/version`, `/health`, and `/readyz` from the identified API deployment. Require Preview/demo mode and exact candidate SHA; require healthy/ready.
3. **Web runtime/security:** verify served runtime API origin and actual enforced CSP response header. Require exact approved `connect-src`; reject wildcard/unapproved origins.
4. **CORS browser controls:** run approved-origin preflight and actual browser-readable request, then unapproved and near-match negative controls. Record sanitized origin, URL, status, relevant headers and browser result.
5. **Mobile visual:** authenticate with authorized synthetic identity; viewport exactly **390×844 CSS px**; capture genuine full viewport without crop/reconstruction. Record URL, deployment ID, full SHA, browser/version, device scale factor, timestamp and artifact hash/link.
6. **Desktop visual:** repeat at exactly **1440×900 CSS px** on the same approved candidate; deployment identity/SHA must match the mobile capture.
7. **Tenant A positive control:** use a clean authenticated A profile to create/read an A-owned synthetic sentinel through normal UI/API; record opaque ID, request ID and owner-side state.
8. **A→B denial:** from B profile, attempt A sentinel list/search/detail and harmless mutation. Require non-enumerating 403/404, no metadata/body disclosure, and unchanged A owner-side state.
9. **Tenant B positive control:** create/read B-owned synthetic sentinel and record equivalent evidence.
10. **B→A denial:** from A profile, attempt B sentinel list/search/detail and harmless mutation; require the same denial and unchanged B owner-side state.
11. **Session/cache repeat and cleanup:** repeat negative checks after hard refresh and a fresh authenticated session; remove both synthetic sentinels through the normal application workflow and verify owner-side absence. No real customer data or direct SQL.
12. **LKG and recovery record:** evaluate API and Web independently against the full LKG contract in `docs/ROLLBACK_RUNBOOK.md`; require immutable ID/URL/full SHA, terminal success, prior owner acceptance on same surface/environment, live health/fingerprint, compatibility and availability. Otherwise keep NOT VERIFIED. No rollback or redeploy without a separate explicit owner decision naming surface and exact target.
13. **Integrated verdict:** every artifact must map to the same authorized candidate and timestamp window. Missing, inaccessible, skipped or mismatched evidence remains BLOCKED/NOT RUN; no inferred PASS.

**Handoff/stop conditions:** The first blocker is the missing supported read-only Vercel Preview access past SSO and provider-correlated deployment identity. Do not start authenticated steps until both are cleared. Cloudflare and Semaphore log access remain separate Phase 1 blockers. Do not request secrets in chat or commit them.

**Verdict:** Verify 13/13 PASS on exact #568 head `f6dd17bb7710849b2981a8d03645d16e94348062`; PR #563 acceptance remains **NOT ACCEPTED / HOLD**. PR #568 remains Draft/Open/unmerged. No points are credited to the blocked live acceptance tasks merely from CI.

Commercial invariants unchanged: dynamic trial 14 days (never 10); WhatsApp service caps 300/1,000/2,000; offers 10/30/60; top-up 100 = EGP 490 / SAR 30. No pricing/payment/provider assumptions added.
