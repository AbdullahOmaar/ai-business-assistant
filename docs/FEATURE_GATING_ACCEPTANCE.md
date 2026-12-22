# AIBA — Feature-gating acceptance matrix

Checkpoint: 2026-12-19
PR: #563
Branch: `aiba/platform-tenant-identity-theme`

This checklist verifies server-side tenant entitlements and the user-facing disabled state. Use synthetic tenants and records only.

## Scenario matrix

| Scenario | Catalog | Inventory | Invoices | Expected result |
|---|---:|---:|---:|---|
| New tenant, no plan | OFF | OFF | OFF | Core workspace works; optional modules remain closed. |
| Catalogue-only tenant | ON | OFF | OFF | Product metadata CRUD works; stock controls/data remain unavailable. |
| Inventory grant without catalogue | OFF | ON | OFF | Effective inventory remains OFF; suppliers, purchases and stock routes stay closed. |
| Stock-enabled tenant | ON | ON | OFF | Product catalogue plus stock movements/counts/transfers work. |
| Invoice-only tenant | OFF | OFF | ON | Manual invoice lines work; product-linked lines are refused. |
| Catalogue + invoices | ON | OFF | ON | Non-stock product lines work; tracked product lines are refused. |
| Two tenants with different grants | ON / OFF | Any | Any | Tenant A's grant never changes Tenant B's resolved state or records. |

## Server checks

- Membership authorization runs before feature resolution on every protected route.
- Unknown feature keys raise a programming error; they never default to ON.
- New tenants cannot grant themselves features with generic `BusinessSetting` writes.
- Published plan assignments and Platform Admin overrides are tenant-scoped.
- Missing feature rows in an assigned plan resolve OFF.
- Operator kill switches override all grants.
- Stock-tracked product creation, stock-only PATCH fields, inventory APIs and tracked invoice lines require both `catalog` and `inventory`; inventory resolves OFF without catalog.
- Product list/detail responses mask stock-only fields when inventory is OFF.
- CSV preview/import requires `catalog`; rows requesting stock tracking additionally require `inventory`.
- CSV export includes stock-tracking state only when inventory is ON.
- A disabled feature returns HTTP 422 with its designed feature-specific detail; non-members receive 403 first.

## Frontend checks

- Product navigation and product data loading depend on `catalog`, not `inventory`.
- Stock creation fields, movement ledger and stock count UI render only when both `catalog` and `inventory` are ON.
- Product profile stock quantities/status, catalogue stock filters/sorts and stock columns are hidden when `inventory` is OFF; stale stock filter/sort state resets closed.
- Missing entitlement snapshots or missing feature entries fail closed to OFF; optional chaining in templates must handle absent per-feature state safely.
- Even if an admin plan/override stores `inventory=ON` while `catalog=OFF`, the resolved inventory entitlement is OFF; backend and UI cannot treat the raw stored flag as effective access.
- Disabled module navigation and direct routes render the shared localized “قريبًا / Coming soon” information state.
- No raw API exception or deferred-chunk error is exposed as the disabled-module UX.

## Release proof

- Run exact-head GitHub Actions and require `all-checks-passed`.
- Branch preview is not stable-main proof.
- Stable demo proof requires authenticated screenshots from the stable demo itself at 390×844 and 1440×900, with the deployed UI/API versions checked.
- Keep #242 open until those stable-demo artifacts are inspected.
