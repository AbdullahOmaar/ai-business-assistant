# AIBA — Platform feature entitlement matrix

Checkpoint: 2026-12-19
Branch: `aiba/platform-tenant-identity-theme`
PR: #563
Base: `main` at `8ca100e394bdfcecd7991cbe249ce349340cc40a`

## Design rules

1. Feature keys are registered in `backend/app/feature_switches.py`; unknown keys raise rather than defaulting open.
2. Every optional/paid feature is OFF at every company-size tier unless a published active plan or an explicit Platform Admin tenant override grants it.
3. Resolution order is operator kill switch (always wins), Platform Admin tenant override, current plan assignment (missing feature row means OFF), grandfathered legacy setting, then registry default.
4. New tenants cannot self-grant core/paid features through generic `BusinessSetting` writes.
5. Every protected HTTP route authenticates and authorizes membership before calling `require_feature`. Disabled features return the shared designed 422 detail; the frontend renders the bilingual “Coming soon” state rather than raw API text.
6. Entitlement snapshots are server-resolved per business. Frontend mappings are presentation only and never replace backend enforcement.

## Current module map

| Workspace surface | Required entitlement(s) | Notes |
|---|---|---|
| Products / product catalogue | `catalog` | Product metadata and CRUD remain usable without stock controls. |
| Stock tracking, movements, counts, transfers, low-stock and reorder points | `catalog` + `inventory` | Inventory is ineffective unless catalog is also ON. |
| Suppliers and purchase orders | `catalog` + `inventory` | Procurement currently shares the inventory entitlement and requires product catalogue access. |
| Invoices and recurring invoices | `invoices` | Existing server gates remain authoritative. |
| Payments | `accounting` + `invoices` | Both entitlements are required. |
| Expenses | `accounting` | Existing server gate remains authoritative. |
| Reports, taxes and integrity | `accounting` + `invoices` | Aggregate surfaces require every source entitlement. |
| HR, ledger, BYOK, durable engine, transport and MCP | Their matching registered key | Existing independent default-closed switches remain in place. |
| Overview, customers, assistant and core workspace shell | None | Core navigation remains available while optional entitlements are unresolved. |

## Catalog / inventory separation

- `catalog` is a new independent, default-closed key for product metadata.
- `inventory` separately protects stock-tracked product creation, stock flags, reorder points, stock movement, counts and transfers; its effective state is OFF unless `catalog` is also ON.
- For grandfathered tenants only, an absent `catalog.enabled` setting temporarily inherits their historical `inventory.enabled` grant. An explicit catalog setting wins. New tenants cannot self-grant either key.
- Product list/detail responses mask stock-only values when inventory is OFF.
- Product-linked invoice/order lines require `catalog`; a stock-tracked product line additionally requires `inventory`. Manual invoice lines do not require the catalogue.
- Product CSV export includes stock-tracking state only when inventory is enabled; product CSV import requires inventory only when a row requests stock tracking.

## Required regression coverage

- New tenant defaults OFF at every size tier and cannot self-enable through legacy settings.
- Plan/tenant overrides remain scoped to one business; another tenant remains denied.
- Kill switches beat plan and tenant overrides.
- Product catalog works when catalog is ON and inventory is OFF.
- Stock fields, stock-tracked product creation, and inventory routes remain denied when inventory is OFF.
- The UI hides stock-only controls and keeps the product catalogue usable.
- Disabled feature routes return a designed refusal, not an unhandled exception.

## Release gates

- Exact-head GitHub Actions `all-checks-passed` must be green.
- Branch-preview acceptance is separate from stable-main proof.
- Stable demo acceptance requires authenticated screenshots at 390×844 and 1440×900 from the stable demo itself.
- Vercel daily build-rate limits, Cloudflare Access/CORS configuration and demo credentials are owner/operator prerequisites. No wildcard CORS, secrets in chat, paid upgrade or security bypass.
- No merge or deployment claim is made until the relevant gate is verified.
