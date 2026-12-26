# S1-09A — Integrated release rehearsal preparation

**Status: PREPARATION ONLY. No live rehearsal was run.** This prepares an evidence-led rehearsal; it does not authorize release, deployment, merge, publication, or owner-gated activity.

## Objective and boundary
Prepare one integrated rehearsal across API and Web release candidates, with reproducible evidence and explicit stop/rollback decisions. S1-09A executes repository-local validation and disposable-CI checks only.

**Out of scope / NOT RUN:** S1-08B live LKG/rollback; S1-09B live rehearsal; live tenant A/B; authenticated browser journeys; live 390×844 / 1440×900 acceptance; Vercel SSO/identity validation; provider-log diagnosis; manual deployment/publish; production mutation; PR merge or Ready transition.

## Immutable commercial and data constraints
- Dynamic trial: **14 days**, never 10.
- WhatsApp service caps: **300 / 1,000 / 2,000**.
- WhatsApp offer allowances: **10 / 30 / 60**.
- Top-up: **100 units = 490 EGP / 30 SAR**.
- These are rehearsal assertions only; do not change live configuration here.
- No migrations against persistent, production, or unknown databases. Disposable ephemeral CI PostgreSQL only.
- No credentials, tokens, customer data, or secrets in evidence artifacts.

## Candidate identity and evidence rules
Record API and Web separately: full commit SHA, deployment/provider ID, environment, canonical origin, build/run ID, observation timestamp, and evidence source. A short SHA is insufficient. Missing identity fields mean **UNKNOWN / NOT VERIFIED**; stop dependent acceptance claims.

Each assertion is **PASS** (directly observed, timestamped, evidence-linked), **FAIL** (observed failure, sanitized evidence), **BLOCKED** (named external/owner gate and unblocking step), or **NOT RUN** (not attempted). CI/synthetic checks are not live acceptance. Green Verify is CI evidence only, not proof of a deployed candidate.

## Preparation checklist

### A. Freeze and identify
- [ ] Confirm target PR is Open, Draft, Unmerged; record its exact current head SHA.
- [ ] Confirm protected/base PR remains frozen; do not modify it.
- [ ] Record API and Web candidate identities independently; missing provider IDs remain UNKNOWN.
- [ ] Record exact Verify run URL/ID/SHA, terminal conclusion, and every required job conclusion.
- [ ] Record Cloudflare, GitGuardian, and Semaphore separately; provider failures never become CI passes.

### B. Validate test design (repository/CI only)
- [ ] Deterministic validators and unit tests pass on exact candidate SHA.
- [ ] CI database is disposable ephemeral PostgreSQL only; any selected migrations run only inside it.
- [ ] Public and authenticated API paths have explicit expected outcomes and evidence slots.
- [ ] Tenant isolation scenarios use two synthetic tenants and assert cross-tenant denial; no live tenant data.
- [ ] CORS/Access checks specify exact origins and expected policy; no wildcard workaround.
- [ ] Mobile 390×844 and desktop 1440×900 are future live checks, not claimed as executed.
- [ ] Trial and WhatsApp constants above appear in the assertion matrix.

### C. Future S1-09B sequence (not executed here)
1. Owner confirms rehearsal window, approved environment, candidate identities, and permitted actions.
2. Match API/Web full SHAs and deployment IDs to the approved candidate.
3. Run public health/readiness, then authenticated journeys with owner-provided test principals.
4. Run tenant A/B isolation; verify cross-tenant reads/writes are denied.
5. Run CORS/Access and identity/SSO checks against exact approved origins.
6. Capture authenticated 390×844 mobile and 1440×900 desktop evidence.
7. Verify dynamic 14-day trial and WhatsApp tier/top-up values using approved non-billable fixtures.
8. Any required FAIL or unresolved UNKNOWN stops acceptance.
9. If rollback criteria are met, use the decision tree; live rollback requires explicit owner/Boss authorization.
10. Owner reviews evidence and explicitly accepts. Only a separate authorized decision may change PR readiness or merge state.

## Canonical S1-09A preparation artifact map

This is the bounded preparation scope already established by the repository's release-identity, tenant-isolation, security, visual-smoke, ACC and rollback sources. Reuse these canonical artifacts; do not create duplicate plans or treat their repository evidence as live acceptance.

| Rehearsal area | Canonical source(s) | Preparation status | Future acceptance boundary |
|---|---|---|---|
| API/Web identity and exact-origin policy | `docs/DEPLOYMENT_IDENTITY_ACCEPTANCE.md`; `docs/ACCEPTANCE_EVIDENCE_AUDIT_2026-12-26.md`; `scripts/acceptance_evidence.py` | Read-only procedure, separate surface records and offline validator are present. | Provider deployment IDs/immutable URLs/full SHAs, published CSP/CORS and effective headers remain NOT VERIFIED until directly correlated. |
| Provider blocker register | `docs/ACCEPTANCE_EVIDENCE_AUDIT_2026-12-26.md` §§ 12–13; `docs/TEN-01_ACC_LKG_EVIDENCE_2026-12-26.md` | Existing dated audit is the register; keep provider statuses separate from GitHub Verify. | Cloudflare/Semaphore diagnosis remains owner/provider-gated; never infer a cause from a failed status. |
| Security checklist and route controls | `docs/SECURITY_ROUTE_INVENTORY.md`; `docs/SECURITY_VERIFICATION.md`; `docs/DEPLOYMENT_IDENTITY_ACCEPTANCE.md` | Source-level route × role × tenant, audit and exact-origin controls are documented. | Repository/security-test evidence is not a live penetration test or authenticated production smoke. |
| Tenant A/B isolation | `docs/TEN_01_TENANT_ISOLATION_TEST_PLAN.md`; `backend/tests/test_business_tenant_boundaries.py`; `backend/tests/test_route_role_tenant_matrix.py` | Synthetic, disposable-fixture coverage and bidirectional denial plan are present. | Deployed Tenant A→B and B→A remain NOT RUN; no live tenant data or sessions in S1-09A. |
| Authenticated API smoke | `scripts/release-smoke-authenticated-api.py`; exact-head `authenticated-api-smoke` job; `docs/PR563_LIVE_ACCEPTANCE_EXECUTION_CHECKLIST.md` | API smoke harness and CI job are present; evidence must be tied to the exact SHA. | CI synthetic principals do not equal an authenticated live browser journey; live browser acceptance remains NOT RUN. |
| Responsive/visual evidence | `docs/S1-06_VISUAL_SMOKE_CI.md`; `docs/MOBILE_RELEASE_CHECKLIST.md`; `frontend/tools/visual-regression/README.md` | CI capture covers signed-out Arabic/English mobile 390×844 and Arabic desktop 1440×900. | Authenticated live 390×844 and 1440×900 remain NOT RUN; screenshots must retain deployment ID/full SHA and reviewer metadata. |
| LKG and rollback | `docs/TEN-01_ACC_LKG_EVIDENCE_2026-12-26.md`; `docs/ROLLBACK_RUNBOOK.md`; `docs/operations/s1-09a-failure-rollback-decision-tree.md` | Separate API/Web LKG fields, STOP conditions and explicit Owner/Boss authority are documented. | API/Web LKG remain NOT VERIFIED; rollback remains NOT AUTHORIZED / NOT RUN. |
| Aggregate release disposition | `docs/TEN-01_ACC_LKG_EVIDENCE_2026-12-26.md`; `docs/PR563_LIVE_ACCEPTANCE_EXECUTION_CHECKLIST.md` | Preserve the existing ACC ledger and evidence taxonomy. | ACC remains 0 PASS / 1 FAIL / 5 BLOCKED / 3 NOT RUN; Sprint 0 remains 0/10 absent new direct live evidence. |

### Exact-head CI baseline before this S1-09A checkpoint

Verify [run 51898658689](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/51898658689) completed SUCCESS with 13/13 jobs on full SHA `b515c6b75e10efb77f4346bdc9394047c19774d7`, including `backend-accounting` and `all-checks-passed`. Backend regression: **1,781 passed / 2 skipped / 56 warnings**. GitGuardian passed; Cloudflare Pages was a separate FAILURE with cause UNKNOWN. This is the S1-08A baseline only: the S1-09A checkpoint below requires a fresh Verify on its resulting SHA.

### S1-09A test execution contract

The evidence-validator unit suite is part of the S1-09A exit criteria. Backend CI runs pytest from `backend/` with `backend/pyproject.toml` setting `testpaths = ["tests"]`; a test left in the repository-root `tests/` directory is therefore outside the backend regression suite. Keep the validator tests under `backend/tests/` so the full backend regression executes them on the exact candidate SHA. This is test-placement only: it does not add live probes, provider access, or a new acceptance claim.

## S1-09A exit criteria
- Runbook, evidence template, and failure/rollback decision tree are versioned.
- Evidence validator and unit tests pass in CI.
- Live/owner-gated scenarios remain explicitly NOT RUN/BLOCKED.
- No secrets, production changes, deployment, merge, or Ready transition occurred.

**Prepared does not mean rehearsed, accepted, deployed, or released.**

## Exact-head CI evidence provenance — 2026-12-26

Verify [run 51901657407](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/51901657407) completed SUCCESS on full SHA `b62116bcc0216649249e536362eff1e2f3d994e1`: 13/13 jobs, including `backend-accounting` and `all-checks-passed`; backend **1,793 passed / 2 skipped / 56 warnings**. GitGuardian SUCCESS; Cloudflare Pages separate FAILURE, cause UNKNOWN.

The backend-accounting artifact `backend-pytest-results` (artifact ID `17893873258`) contains `pytest.xml`. It confirms collection of `tests.test_acceptance_evidence_validator` only; it does **not** contain an LKG validator test module. At that SHA the LKG implementation was `scripts/lkg_inventory_validator.py`, and its tests were under repository-root `tests/`, outside backend-accounting's `backend/` pytest collection root. Therefore this artifact does not prove LKG validation in CI. The earlier S1-08A closure wording is withdrawn: **S1-08A NEEDS REVISION** until direct tests of `scripts/validate_lkg_evidence.py` under `backend/tests/` appear in an exact-head backend artifact. Verify [run 51902345043](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/51902345043) is a separate 13/13 SUCCESS on SHA `24c6ac069c011c6fca8bd788c526f6d2fe089766`; it predates this correction and cannot prove the new LKG tests. CI evidence remains distinct from live LKG/rollback acceptance.
