# S1-09A failure and rollback decision tree

This decision aid is for a future owner-authorized S1-09B rehearsal. S1-09A does not execute these actions.

```mermaid
flowchart TD
  A[Start: identify API and Web] --> B{Full SHA and deployment IDs verified?}
  B -- No --> X[STOP: UNKNOWN / BLOCKED; request owner/provider evidence]
  B -- Yes --> C{Verify terminal green on exact SHA?}
  C -- No --> Y[STOP: classify CI failure; fix or await required checks]
  C -- Yes --> D{Live checks authorized and available?}
  D -- No --> Z[STOP: S1-09B remains owner-gated]
  D -- Yes --> E[Run approved checks and capture evidence]
  E --> F{Required FAIL or unresolved UNKNOWN?}
  F -- No --> H[Owner reviews evidence and explicitly accepts]
  F -- Yes --> G[STOP acceptance; preserve sanitized evidence]
  G --> I{Rollback trigger met and owner authorizes?}
  I -- No --> J[Hold candidate; no deployment or mutation]
  I -- Yes --> K[Owner executes approved rollback runbook]
  K --> L[Verify restored identity and health]
```

## Stop conditions
Stop and mark the affected gate FAIL or BLOCKED if API/Web identity differs from the approved candidate; any full SHA/deployment ID is unknown; Verify is not terminal green on the exact SHA; Vercel SSO/identity, Cloudflare Access, CORS, or tenant isolation is unexpected; cross-tenant access succeeds; an authenticated journey fails; commercial invariants differ; or evidence is missing, ambiguous, or contains secrets/customer data.

## Rollback decision
Consider rollback only after a documented trigger such as a tenant-isolation breach, data-integrity risk, sustained critical API/Web outage, or release-identity mismatch. A non-critical visual defect is recorded and triaged, not silently waived.

1. Stop acceptance and preserve sanitized logs, timestamps, SHA, deployment IDs, and impact.
2. Mark acceptance FAIL; do not merge, publish, or claim acceptance.
3. Compare with the last independently verified LKG. If LKG identity is unproven, mark UNKNOWN; do not guess.
4. Obtain explicit owner/Boss authorization and the approved provider-specific rollback procedure.
5. Only the authorized operator performs live rollback; this document does not authorize it.
6. Verify restored API/Web identities and health against the approved evidence plan.
7. If restoration cannot be proven, keep the incident open and escalate; never claim rollback success.

## Hard boundary
No live LKG/rollback, tenant A/B, authenticated viewport acceptance, deployment, persistent-database migration, merge, or PR Ready transition occurs in this preparation story. Disposable CI PostgreSQL only.
