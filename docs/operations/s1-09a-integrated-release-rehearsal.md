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

## S1-09A exit criteria
- Runbook, evidence template, and failure/rollback decision tree are versioned.
- Evidence validator and unit tests pass in CI.
- Live/owner-gated scenarios remain explicitly NOT RUN/BLOCKED.
- No secrets, production changes, deployment, merge, or Ready transition occurred.

**Prepared does not mean rehearsed, accepted, deployed, or released.**
