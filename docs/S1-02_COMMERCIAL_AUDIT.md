# S1-02 — Commercial policy audit

Date: 2026-12-26  
Audit baseline: baae3f41b5c9e4c5966ef5ad9cced0f8d6cc1d70  
PR: #568, aiba/plat-02-trial-01 (Open / Draft / Unmerged)  
Verify: run 4874 / 51886451012, exact baseline SHA, 13/13 SUCCESS including all-checks-passed.

## Executive verdict

| Policy | Source/CI verdict | Evidence and boundary |
|---|---|---|
| Trial | PASS — implementation contract | 14-day default; dynamic tenant override → published plan value → 14-day fallback; 10-day value rejected. Assignment stores the resolved end timestamp. |
| WhatsApp service | PASS — defaults and isolation | Basic/Growth/Pro monthly caps 300 / 1,000 / 2,000; plan and tenant overrides remain dynamic. |
| WhatsApp offers | PASS — separate allowance | Basic/Growth/Pro monthly allowances 10 / 30 / 60; separate counter from service. |
| Top-up reference | PASS — dormant ledger contract only | 100 units; EGP 490 / SAR 30. A credit requires a verified provider event and exact configured quantity/amount, with idempotency. No sale/collection is authorized. |
| Marketing/offer overflow | PASS — prepaid, not unlimited | Included offer allowance is consumed first; only offer traffic may fall back to prepaid credit. Service traffic cannot spend that credit. No trusted offer dispatch event exists, so campaign sending remains blocked. |
| Platform free/no-card | PARTIAL — source inspected, runtime not proven | Platform-plan API declares no checkout/provider/collection/automatic paid conversion; demo default plan has null price. No card collection path was established here. Authenticated onboarding was not browser-verified. |
| Published plan price metadata | CONTROLLED RISK / OWNER-RESERVED | Platform Admin can set a draft plan price/currency and publish the version. This is admin metadata, not a checkout, but it must remain unset for the no-charge/no-card experience. No final price or publication decision is made here. |

## Evidence inspected

### Trial

- backend/app/whatsapp_billing.py:34-38: TRIAL_DAYS = 14 and approved WhatsApp defaults.
- backend/app/platform_plan_resolution.py:123-152: tenant override takes precedence over plan duration, then 14-day fallback; rejects 10.
- backend/app/platform_plans_api.py:130-141,420-439: rejects 10-day plan values and computes the effective trial end during assignment.
- backend/tests/test_whatsapp_billing.py:107-110,206-209: 14-day default and explicit 10-day rejection.
- backend/tests/test_platform_plans_api.py:655-691: 14-day default assignment and dynamic 21-day published-plan example.

### WhatsApp caps and prepaid behavior

- backend/app/whatsapp_billing.py:34-38: service 300/1,000/2,000; offers 10/30/60; top-up 100; EGP 49,000 minor units; SAR 3,000 minor units.
- backend/app/whatsapp_billing.py:106-150: plan/tenant limit resolution and fail-closed plan-tier resolution.
- backend/app/whatsapp_billing.py:208-239: top-up requires signature_verified, exact configured quantity and amount, and an idempotent provider event.
- backend/app/whatsapp_billing.py:241-319: included allowance is reserved first; prepaid-credit fallback is restricted to category == offer; no unlimited path.
- backend/tests/test_whatsapp_billing.py:28-90,96-119,160-209: exact constants, caps, separate counters, verified/idempotent top-up, offer-only credit, service exclusion, tenant isolation, default trial and 10-day rejection.
- backend/tests/test_whatsapp_plan_limits.py:103-166,167-257: default parity, plan/tenant override precedence, tenant isolation, dynamic offer/top-up/trial overrides.
- backend/migrations/versions/0044_demo_default_trial_plan.py:23-43,111-130: isolated Demo Preview seed values; guarded to exact isolated Demo Preview and seeds a null-price default plan.
- backend/app/whatsapp_api.py:211-245,315-321,358-370,417-509: current send call sites omit category and therefore use the service default; no trusted offer/campaign dispatch call site is present in this module.

### Free/no-card and pricing boundary

- backend/app/platform_plans_api.py:1-5: explicitly documents no checkout, billing provider, payment collection, or automatic paid conversion.
- backend/app/models/platform_plans.py:1-4,30-35: plan price/currency are nullable; no commercial price is forced by the model.
- backend/migrations/versions/0044_demo_default_trial_plan.py:91-110: seeded demo plan is published with price_amount=None and currency_code=None.
- frontend/src/app/platform-plans-admin.component.spec.ts:44-61: tests that price starts unset and the Platform Admin UI exposes no payment/checkout action.
- backend/tests/test_platform_plans_api.py:703-732: explicitly tests draft price editing and published-version immutability. The corresponding admin editor exists; this is metadata, not proof of customer payment collection.
- No authenticated live signup/browser session was run. Therefore no-card onboarding is a source-level product boundary, not a live onboarding acceptance PASS.

## Risks and unresolved decisions

1. A Platform Super Admin can configure a draft plan price and publish that plan version. Keep price and currency unset for the no-charge experience. Do not disable or repurpose the metadata fields without an explicit decision about future commercial configuration.
2. No platform checkout/card collection/provider integration is established by the inspected plan API. Do not interpret top-up price constants or the verified-credit primitive as authorization to sell or collect.
3. Top-up values are retained as defaults for a possible future owner-approved prepaid mechanism; no wallet crediting or money movement is initiated by this audit.
4. CAPS-01B-OFFER-DISPATCH-EVENT remains blocked: no trusted server-side campaign/offer event exists. Do not accept client relabeling of ordinary assistant service messages as offers.
5. No-card onboarding and customer-facing plan display require authenticated browser evidence before runtime acceptance.

## Execution plan

1. Preserve approved constants and dynamic override precedence exactly.
2. Keep all platform plan price/currency values unset while the no-charge/no-card policy is in force; do not publish paid price metadata or expose it to tenant workspaces.
3. Keep top-up reference values dormant: no checkout, card capture, payment provider, provider activation, or money movement. Future top-up crediting requires separate owner approval and a verified provider adapter.
4. Keep offer allowances separate from service traffic and prepaid-credit fallback offer-only. Do not add an offer sender until the trusted dispatch event is specified and authorized.
5. Add/retain focused contract tests for defaults, dynamic overrides, 10-day rejection, tenant isolation, service/offer separation, offer-only prepaid fallback, and no platform checkout/card collection.
6. Verify no-card onboarding through an authorized authenticated browser run before claiming live acceptance; CI alone is insufficient.

## Batch boundary and status

This checkpoint adds the audit record only. No application source, test, migration, database, provider setting, secret, payment, or deployment is changed. Final paid prices, taxes, payment provider/credentials, wallet allocation/financial ledger policy, trial grace/extension, and public launch remain owner-reserved. PR #568 stays Draft; PR #563 remains untouched and frozen.

Conclusion: commercial defaults are source/test aligned; no-charge/no-card platform payment flow is not present in the inspected plan API; no-card live onboarding remains NOT VERIFIED; published price metadata and future top-up sales remain dormant/owner-reserved.