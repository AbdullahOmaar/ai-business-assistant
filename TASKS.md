## C5 inventory count, transfers & reorder points (3A-255, T46) — Line A of the parallel-lines activation, 2026-11-29 (branch aiba/c5-inventory-count from main 00098b2a)

- **Activation:** the manager's 2026-11-29 ~01:23 EET ruling (round 89 proposal «خطان متوازيان بعقود», approved + activated): Line A = the financial sequence (C5 ← C6/C7 when their gates clear); Line B = the dated checks + polish (A4 + post-launch queue 2.1 entry #1). Contract: a separate branch per line + no shared files ever + QA merges FIFO + neither line publishes alone. Design + decisions: `~/workspace/aiba-phase2-plan/c5-prep.md`.
- **Decisions (recorded on 3A-255):** (1) Transfer endpoints are free-text names (`from_name`/`to_name`) — NO locations table: no location/branch/center model exists anywhere in the backend, and the owner's simplicity condition applies. (2) A transfer = a `StockTransfer` header + TWO `transfer` movements (out −q, then in +q) with the same `reference_type='stock_transfer'` + `reference_id` — net zero, total preserved and verifiable in the ledger; the source-must-have-quantity rule is enforced by `record_stock_movement`'s negative-stock check on the out leg. (3) Migration 0024 (down_revision `0023`); C1's planned 0024 renumbers to 0025 when its slice opens. (4) `Product.reorder_point` nullable Numeric(14,3); the low-stock list is read-only COMPUTED (current stock ≤ reorder_point); the morning brief falls back to its global threshold (10) when a product has no threshold.
- **Step 1 (DONE):** `StockCountSession` + `StockCountLine` + `StockTransfer` in `models/catalog.py` (exported in `models/__init__.py` `__all__`) + `Product.reorder_point` + `'transfer'` in the `stock_movements` CHECK; migration `0024_inventory_count_transfers` (down_revision `0023`; downgrade drops the three tables + the column + restores the CHECK). Verified: metadata snapshot = 47 tables (44 → 47), single alembic head 0024, offline SQL reviewed (three CREATE TABLEs + ADD COLUMN + CHECK drop/recreate, all additive), Ruff clean. Ruff format drift in `catalog.py` is PRE-EXISTING (the file was already not ruff-format clean before this change) — no `ruff format` run.
- **Step 2 (DONE):** `inventory_api.py` (9 routes: count-sessions open/list/get/count/close, transfers create/list/get, low-stock list; own router, registered in `main.py`) + `record_stock_transfer` in `services.py` (`'transfer'` added to `record_stock_movement`'s allowed set; new `_current_stock` helper) + `reorder_point` in `ProductPatch`/`sensitive_fields` (owner-only, extra `product.reorder_point_set` audit) + per-product thresholds in `assistant_brief.py`/`assistant_reads.py` (the reads line appends ` (threshold X)` only when a threshold is set — byte-identical otherwise). Open freezes the system-quantity snapshot (SUM of movements per product); count is owner-only (409 unless open, 422 for an unknown product or a duplicate in one request); close is owner-only (422 while any line is uncounted; posts one `adjustment` per non-zero variance with reason + `reference_type='stock_count'`; lines whose product was deactivated/untracked since open are reported `skipped` instead of blocking the close) and returns the count report; a second open session → 409. Transfers are NOT addable through the manual `POST /stock-movements` endpoint (its pattern still excludes `transfer`), so a transfer can only ever exist as a pair. Route matrix +9 rows (placed after the transport-entitlement rows, before the platform-admin rows — the documented placement keeps the assistant cluster firing at its pre-C5 time); write-policy tripwire verified unaffected (it enumerates only assistant + whatsapp routers). Tests: `test_inventory_count.py` (9), `test_inventory_transfers.py` (6), `test_inventory_acceptance.py` (3) — **18 passed**; write-policy + brief + reads green. One fix on the way: the API returns `str(Decimal)` which drops trailing zeros — tests compare quantities via `Decimal(...)`, never exact strings.
- **Step 2b — proposal check order (DONE, fix found by the matrix test):** the denial test failed twice on `staff POST .../assistant/proposals/{proposal_id}/execute: expected 403, got 410` — the 5-minute proposal TTL elapsed mid-loop (the three new tables slow every `snapshot()`). Root cause: `execute_proposal`/`cancel_proposal` checked expiry (410) BEFORE the requester/approver identity (403), leaking an expired proposal's state to a stranger; `approve_proposal` already checks the owner role first. Fix: the identity check now runs before expiry in both functions (a non-requester gets 403 on an expired proposal; the requester still sees 410), pinned by `test_expired_proposal_denies_stranger_before_revealing_expiry`. Matrix denial re-run: **passed** (462s). No existing test pinned the old order.
- **Step 3 (DONE):** frontend — `inventory-count.component.ts` (data-owning workspace, taxes pattern) rendered as a «جرد المخزون» section INSIDE the products tab (no new tab), right after the movement-ledger defer block; `api.service.ts` gains the 9 inventory methods + `StockCountSession`/`StockCountLine`/`StockTransfer`/`LowStockItem` + `reorder_point` on `Product` (+ `'transfer'` in `StockMovementType`, the ledger `transfer` label + `referenceTypes.stock_transfer`, and `reorder_point` in `updateProduct`'s body type); `ui.inventory` namespace (46 keys, ar/en parity); the counted quantity is entered per line and the variance shown is display-only (the server computes the authoritative one at close); reorder editor, new session, count/close and the transfer form are owner-gated, the low-stock signal loads for every member. Release guide: one catalog feature in the products section (`release.catalog.m_cb27f7` / `m_1f5326`, ar+en) — no version bump (ships under 1.17.0). Validation: frontend spec `inventory-count.spec.ts` (6 tests: workspace seam, nine API methods, computed-variance rule, owner gates, shell wiring, i18n parity) — **6/6**; 375px gate (`capture-inventory-count.cjs` in `~/workspace/aiba-phase2-plan/c5-batch-2026-11-29/`): list (رمل running low at 100 ≤ 105 + the open session + 1 transfer), count editor filled (98 vs 100 → variance −2 shown), close report (1 variance posted, total −2.000), transfer form filled (10 رمل المخزن الرئيسي → فرع المعادي) + the new row, reorder point set (أسمنت 50 → the low-stock list gains a second row). Screenshots: `inventory-list-375.png`, `inventory-count-375.png`, `inventory-close-375.png`, `inventory-transfer-375.png`, `inventory-reorder-375.png`.
- **Step 4 (DONE):** acceptance cycle `test_inventory_acceptance.py` (3 tests, counted in step 2): (a) full cycle count 100→98 → transfer 10 → reorder 100 → issue 5 → stock 93, low-stock still lists it, all five audit actions present; (b) transfer-before-count gives variance 0; (c) positive variance +3 feeds the next sale. **Rider — post-launch queue 2.1 entry #1 (the #504 QA note) rides this batch**: 3 tests appended to `test_customer_orders_acceptance.py` — (e1) switch OFF after creating an order with delivery, before converting → clean 422, order stays draft, no invoice, stock 100, no entitlement; (e2) the fix path — PATCH the order to remove the delivery block (switch still OFF) → converts cleanly, issues, stock 98, no entitlement; (e3) switch back ON → converts with the delivery block intact (driver + 2 trips), issues, stock 98, 1 entitlement. Rider run: **7 passed** (4 original + 3 new). **This closes catalog gap AB-T-ORD-019**; the 2.1 queue is now empty.
- **Step 5 (closeout):** full validation — backend **974 passed / 15 skipped** (baseline 953/14; +22 new tests: 18 inventory + 3 rider + 1 proposal-order regression; the 1 failure is the KNOWN flaky `test_demo_rate_limit_window_expiry_resets_counter` timing test, documented 2026-11-26 — unrelated to this batch; 1 deselected = the known sqlite case in `test_financial_report_tenant_privacy.py`; the +1 skip is pre-existing variance — none of the new tests skip); frontend **904/904** (898 + 6 new spec tests); production build green. Ruff: my new/edited lines clean (28 auto-fixes + 1 manual unused-variable removal in the three new test files; the import-order fix in `main.py`); the 11 remaining findings on touched files are pre-existing on untouched lines (incl. the documented `p2` F841 in the matrix test); whole-tree count unchanged at the 105 report-only baseline. Gitleaks clean. PR body: `~/workspace/aiba-phase2-plan/pr-c5-body.md` (keeps the standing deploy → test-round loop section: this batch's grouped publish triggers a full test round on the new build, coordinated by Hasso's 480-case catalog, findings recorded in the Owais testing unit, not in chat).
- **Status:** implementation COMPLETE on branch `aiba/c5-inventory-count` — step 1 `087b0ed` (models + migration 0024), step 2 `e41ca28` (API + services + matrix + proposal-order fix + 18 tests), step 3 `6f23eea` (frontend section + 6 spec tests + 375px gate), step 4 `e92609a` (rider tests + this record). **PR NOT opened, nothing merged, nothing published** — grouped publishing only; the PR opens when the manager orders it.


## C4 customer orders & delivery (3A-923, T45) — activated 2026-11-27 by direct owner order (branch aiba/c4-customer-orders from main)

- **Activation:** the owner's 2026-11-27 ~20:31 EET order ("never stall on my decisions — decide and execute") via the manager: activate the next Phase 2 execution batch; priority order is the track's call. C4 chosen as the head of the remaining Stage C chain (C4 → C5); its gate was the delivery-model decision (plan decision point 8), an in-app decision under the standing delegation. Design + decisions: `~/workspace/aiba-phase2-plan/c4-prep.md`.
- **Decisions (recorded on 3A-923):** (1) delivery model INTERNAL — fulfilled by the company's own drivers via the transport package (3A-920); no third party, no spend. (2) An order is a pre-invoice document — never moves stock, never posts financially; conversion is one-to-one into a DRAFT invoice through the existing `create_invoice`; stock moves only at invoice ISSUE. (3) No inventory events at order time in v1 (no reservation). (4) Optional delivery fields on the order, gated by the transport master switch, copied into the converted invoice's transport block.
- **Step 1 (DONE):** `CustomerOrder` + `CustomerOrderLine` models in `models/sales.py` (mirroring Invoice/InvoiceLine: composite business FKs, snapshot totals + rates, sold-unit/conversion snapshots on lines, one-to-one `converted_invoice_id` unique) + re-exports in `models/__init__.py`; migration `0023_customer_orders` (additive, two tables). Verified: metadata snapshot = 44 tables (42 + 2 new), `alembic heads` single head 0023, offline upgrade SQL reviewed (both CREATE TABLEs + every constraint), Ruff clean.
- **Step 2 (DONE):** `orders_api.py` (7 routes: create/list/get/replace/confirm/cancel/convert) + router registration in `main.py` + `_apply_transport_block` generalized in `services.py` to `Invoice | CustomerOrder` (one validation path for the transport block). Pricing reuses `_prepare_invoice_lines` (zero duplicated pricing logic — the design fork is settled: reuse). Roles mirror invoices: create/read/replace/convert member-level, confirm/cancel owner-only. Route matrix +7 rows (`{customer_order_id}` — the param name avoids the purchase-order `{order_id}` collision); `test_customer_orders.py` (10 tests: totals, second-unit pricing, transport gates, delivery → convert → issue raises the 450.00 entitlement exactly like 3A-920, replace/clear-block, state machine + staff 403s, convert without moving stock (100 → 88 only at issue), duplicate number per business, tenant isolation, audit events). Full backend suite **949 passed / 14 skipped** (baseline 939 + 10 new, zero regressions).
- **Step 3 (DONE):** frontend — `customer-orders.component.ts` (data-owning workspace, taxes pattern: signal inputs `businessId`/`userId`/`role`/`signedIn` + `WorkspaceLoadGuard` + `runTenantScopedRequest`; list loads for every member) rendered as a «طلبات العملاء» section INSIDE the invoices tab (no new tab), right after the credit-note block; `api.service.ts` gains `CustomerOrder`/`CustomerOrderLine` + 6 order methods; `ui.customerOrders` namespace (51 keys, ar/en parity); shell handler `openConvertedInvoice` opens the converted draft in the invoice editor (list lookup first, minimal draft stub fallback — `editInvoice` only reads id + draft status before fetching the detail). Editor: customer + product lines with the unit select (only while transport is on AND the product has a second unit — same rule as the invoice editor; catalog price = `unit_price × factor`) + live subtotal estimate + optional delivery block (driver/trips/from/to, only while on) + discount/tax rates; row actions in one horizontal row (edit/confirm/convert/cancel; confirm/cancel owner-only). Validation: frontend **898/898** (892 + 6 new spec tests in `customer-orders.spec.ts`: workspace seam, six API methods, transport gate, horizontal actions + owner gates, convert wiring, i18n parity); production build green (one fix on the way: the interface insert had landed inside `InvoiceDetail`'s `lines` field — repaired to a clean close; one Arabic comment removed for the no-inline-Arabic scan); 375px gate (`capture-customer-orders.cjs` in `~/workspace/aiba-phase2-plan/c4-batch-2026-11-27/`): ON — 2 order cards with per-status actions, editor fills the delivery order (نقلة × 3, subtotal estimate 120.00 EGP), create adds ORD-003, convert opens the invoice draft editor with `INV-ORD-001`; OFF — orders still list and work, no delivery block, no unit selector. Screenshots: `orders-list-375.png`, `orders-editor-375.png`, `orders-convert-375.png`, `orders-off-375.png`.
- **Step 4 (DONE):** acceptance cycle `backend/tests/test_customer_orders_acceptance.py` (4 tests, self-contained fixture mirroring the Shouna acceptance file): (a) store delivery — second-unit line (3 trips × factor 4) + delivery data → confirm → convert → issue: stock 100 → 88 in the BASE unit only at issue, driver entitlement 450.00 proposed exactly like 3A-920, audit holds order.created/confirmed/converted; (b) cancelled order moves nothing (convert 409, stock 100, no entitlement, no invoice); (c) switch OFF — delivery fields and second-unit lines refused 422, plain order still works end to end (stock 97, no entitlement); (d) plain order with the switch on — convert → issue deducts stock, no entitlement. One test-setup fix on the way: the second unit must be configured while the switch is ON (setting a new one while OFF is itself refused — correct app behavior). Release guide: one catalog feature in the invoices section (`release.catalog.m_cqt8jk` / `m_szprfk`, ar+en) — no version bump (ships under 1.17.0, same as the Shouna precedent). Validation: backend **953 passed / 14 skipped** (949 + 4 new, zero regressions); frontend **898/898**; production build green; Ruff clean on touched files; gitleaks clean.
- **Status:** PR #504 **MERGED** (merge commit `a54d2aa`, 2026-11-27 23:31:40 EET; main CI success on the merge commit); branch deleted after verification; 3A-923 **Done** (closing comment `a61eae17`, «فعلي: ≈5 ساعات»). **No production publish** — grouped releases only.
- **QA note (non-blocking, recorded on 3A-923):** switch off after creating a delivery order and before converting → convert refuses a clean 422, no partial state; fix = replace the order to drop the delivery block. No test covers it yet — candidate for a later batch if the manager orders it.


## Clean Code program (3A-921) — B2: models.py converted to a models package — program's file splits COMPLETE — 2026-11-27 (branch aiba/clean-code-b2 from main)

- **B2a (DONE):** `backend/app/models.py` (1,510 lines, 42 model classes) is now the package `backend/app/models/`: `base.py` (Base + MembershipRole + the enum type), `identity.py` (7), `catalog.py` (4), `sales.py` (8), `finance.py` (8), `people.py` (3), `system.py` (5), `assistant.py` (7) — every class moved verbatim (all foreign keys are table-name strings and both relationship pairs live inside one domain each, so no cross-module imports were needed beyond Base). `models/__init__.py` re-exports all 45 names under `__all__`, so every `from app.models import X` site and Alembic's env are untouched.
- **B2b verification (DONE):** a metadata snapshot (every table's columns/types/nullability/PKs, foreign keys and constraints) is **byte-identical before/after across all 42 tables**; `alembic heads` still resolves the single head 0022; full backend suite **939 passed / 14 skipped** (baseline); Ruff clean on the package.
- **Program status:** the three registered file splits are complete — F1 (app.component.ts, PR #501 merged), B1 (extended_api.py, PR #502 in QA), B2 (this PR). Remaining program work is the standing rule only: Clean Code principles on all new code.



## Clean Code program (3A-921) — B1c: catalog + reports extracted — B1 COMPLETE, extended_api.py is a pure aggregator — 2026-11-27 (branch aiba/clean-code-b1 from main)

- **B1c (DONE):** the last two verbatim extractions: `extended_catalog_api.py` (customers, products, payments list, expenses list, invoices) and `extended_reports_api.py` (receivables/payables aging, assistant insights, customer statement, audit events, data integrity). `extended_api.py` is now a **187-line pure aggregator**: docstring + the domain-module imports + an explicit `__all__` re-export surface (79 names) — no endpoints, no helpers of its own.
- **B1 COMPLETE:** `extended_api.py` went 2,787 → 187 lines across B1a–B1c; the endpoints now live in `extended_common.py` (shared router/helpers/models) + seven domain modules (cashbox, purchasing, returns, engagement, import/export, catalog, reports), every move verbatim.
- **Validation:** route set identical (49 routes: method + path + handler name, diffed empty at every step; B1a's order was byte-identical, B1b/B1c carry the documented method-only overlap note); full backend suite **939 passed / 14 skipped** at every step (the pre-split baseline); Ruff clean on all nine touched files and the whole-tree count unchanged at the 105 report-only baseline. Next stage: B2 (models.py → models package).
## Clean Code program (3A-921) — B1b: returns + engagement + import/export modules extracted — 2026-11-27 (IN PROGRESS, branch aiba/clean-code-b1 from main; PR at stage end)

- **B1b (DONE):** three more verbatim extractions from `extended_api.py` on the B1a pattern: `extended_returns_api.py` (sales returns + credit notes), `extended_engagement_api.py` (recurring invoices, pricing rules, notifications, settings), `extended_import_export_api.py` (summary report, CSV exports, CSV imports). Same shared-router registration + `__all__` re-export surface (now 61 names). `extended_api.py`: ~1,950 → ~1,220 lines; only the catalog + reports endpoints remain in it.
- **Registration-order note (documented deviation from B1a's byte-identical order):** the aggregator's imports are lint-sorted, which registers the engagement/import-export groups before purchasing/returns. That reordering is provably inert: the only path shared across those groups is `/recurring-invoices` (GET in purchasing vs POST in engagement — different methods), and every other pattern is a distinct literal. The proof standard for this step is therefore route-SET identity (method + path + handler, diffed empty) + the full suite + the route matrix, all green.
- **Validation:** route set identical; full backend suite **939 passed / 14 skipped** (baseline); Ruff clean on all seven touched files. Next: B1c (catalog + reports) leaving extended_api.py as a pure aggregator.
## Clean Code program (3A-921) — B1a: extended_api.py split begins — shared common + cashbox + purchasing modules — 2026-11-27 (IN PROGRESS, branch aiba/clean-code-b1 from main; PR at stage end)

- **B1a (DONE):** `backend/app/extended_common.py` (new) holds the single shared `APIRouter` (same prefix/tags), the helpers, the input models and `ZERO` that used to head `extended_api.py`. `extended_cashbox_api.py` (expense creation + cashbox) and `extended_purchasing_api.py` (suppliers + purchase orders) were extracted verbatim; their endpoints register on the shared router when `extended_api.py` imports the modules in the original registration order, and `extended_api.py` re-exports every moved name under an explicit `__all__` so existing import sites (assistant_execution, bulk_api, tests) are untouched. Two traps documented: FastAPI's `include_router` would double the prefix and change the `router.routes` shape, so the shared-router pattern is used instead; and a naive unused-import prune deletes re-export imports — the `__all__` surface is the guard. `extended_api.py`: 2,787 → ~1,950 lines.
- **Validation:** the router's ordered route table (49 routes: method + path + handler name) is byte-identical before/after; full backend suite **939 passed / 14 skipped** (the pre-split baseline); Ruff clean on all four touched files. Next: B1b (returns + engagement + import/export), then B1c (catalog + reports) leaving extended_api.py as a pure aggregator.
## Clean Code program (3A-921) — F1d: signed-out region extracted from the app shell — F1 COMPLETE — 2026-11-27 (branch aiba/clean-code-f1a stacked on aiba/shouna-transport; PR opens after #500 merges)

- **F1d (DONE):** `frontend/src/app/auth-screen.component.ts` — the signed-out region (splash overlay, startup-failure card, setup notice, sign-in/sign-up card) extracted as a presentational component. The shell's `@if/@else-if` chain became `@if (!initialized || startupFailed || setupNeeded || !signedIn) { <aba-auth-screen/> } @else { …app… }`, and the component reproduces the same four branches in the same priority order internally (its last branch is a plain `@else` — the shell only renders it while signed out). The shell keeps the whole auth/session flow and state; the component two-way-binds email/password/installHelp, and the mode switch emits `signingUpChange`, which the shell binds to `toggleAuthMode()` so the flip still clears a stale error exactly as before. Auth-only styles moved verbatim; `.version-pill` and `.mobile-install-card` rules are copies (the shell keeps its own for the signed-in chrome — the F1b badge arrangement); the dead `.shell.auth-shell>.auth-card` margin rule was replaced by the same zero-margin rule scoped inside the component. Shell: 4,130 → 4,068 lines.
- **Validation:** frontend 892/892 (auth assertions across 7 spec files repointed with dated 3A-921 notes); production build green (two template-brace fixes during closeout: the last branch's `@else if (!signedIn)` became `@else`, and its closing brace — formerly the shell's `} @else {` — was added); 375px gate: the sign-in card renders centered (345px) with identity, form, demo entry and install card, and the demo login still flows through the extracted screen into the app — `capture-auth-screen.cjs` + `auth-screen-375.png` in `~/workspace/aiba-phase2-plan/clean-code-2026-11-27/`.
- **F1 COMPLETE:** app.component.ts went 4,344 → 4,068 lines across F1a–F1d (taxes workspace, invoice detail drawer, payments workspace, auth screen), every step zero-behavior-change with the full suite green before and after. Next stage: B1 (extended_api.py).

## Clean Code program (3A-921) — F1c: payments tab region extracted from the app shell — 2026-11-27 (IN PROGRESS, branch aiba/clean-code-f1a stacked on aiba/shouna-transport; PR opens after #500 merges)

- **F1c (DONE):** `frontend/src/app/payments-workspace.component.ts` — the payments section extracted as a presentational component (the F1b drawer pattern, chosen deliberately: the payment mutation core is woven into the shell's tenant guards, the retry vault and the post-payment refresh of dashboard + invoices, so a data-owning move would have been a redesign, not a reorganization). The shell keeps ALL payment state, `createPayment`, `payInvoice`, `syncPaymentCustomer`, the bootstrap and paging; the component receives them as inputs, two-way-binds the six form fields + form visibility + the list search back to the shell fields, and emits `createRequest` / `loadMorePaymentsRequest` / `loadMoreInvoicesRequest` / `invoiceSelectionChange`. Moved inside: the section markup (owner branch + non-owner notice), `filteredPayments`, the table columns/rows, `exportPaymentsCsv`, `paymentMethodLabel`, and the `.payment-form` grid rule. Shell: 4,182 → 4,130 lines.
- **Validation:** frontend 892/892 (26 payment assertions across 11 spec files repointed to the workspace source with dated 3A-921 notes, following the specs' own moved-searches/moved-filters precedent); production build green; 375px gate: the payments tab renders the count, export and toggle, the list row, and the record-payment form opens through the two-way binding — `capture-payments-workspace.cjs` + `payments-workspace-375.png` in `~/workspace/aiba-phase2-plan/clean-code-2026-11-27/`.

## Clean Code program (3A-921) — F1b: invoice detail drawer extracted from the app shell — 2026-11-27 (IN PROGRESS, branch aiba/clean-code-f1a stacked on aiba/shouna-transport; PR opens after #500 merges)

- **F1b (DONE):** `frontend/src/app/invoice-detail-drawer.component.ts` — the invoice detail slide-over extracted as a presentational component. The shell keeps the detail state, the tenant-guarded load (`openInvoiceDetails`), and every action (the `*FromDetails` wrappers now bind to the drawer's outputs: close/edit/issue/pay/print/duplicate/voidRequest). The drawer renders the verbatim markup, receives invoice/detail/loading/error + the shell-computed status tone/label, customer name, outstanding flag and transport unit name as inputs, owns the Tab focus trap and the close-button focus (`focusClose()`, called by the shell on open at the same tick as before), and carries its own styles: the full `.invoice-detail-*` block + keyframes + the drawer rules split out of the shared ≤760/≤380/≤480/reduced-motion media queries (relative order preserved) + a verbatim copy of the shared `.invoice-status-badge` rules (the shell keeps its copy for the invoice cards). `transportStatusLabel` moved with the drawer (its only caller). Shell: −92 lines net (4,274 → 4,182).
- **Validation:** frontend 892/892 (invoice-ui, template-safety, invoice-second-unit, invoice-transport-block specs repointed to the drawer source with dated 3A-921 notes; slice-h-headings allow-list updated — the drawer's dialog h2 + note-box h3s are no longer shell headings, count 6 → 3); production build green; 375px gate: the drawer opens full-width with meta, status badge, stacked line labels, sold unit and totals rendering identically — `capture-detail-drawer.cjs` + `invoice-detail-drawer-375.png` in `~/workspace/aiba-phase2-plan/clean-code-2026-11-27/`.

## Clean Code program (3A-921) — F1a: taxes tab extracted from the app shell — 2026-11-27 (IN PROGRESS, branch aiba/clean-code-f1a stacked on aiba/shouna-transport; PR opens after #500 merges)

- **F1 staging corrected against the current structure (registered on 3A-921):** the invoice draft editor and the module catalog were already extracted by earlier work, so F1 proceeds by remaining regions, smallest clean boundary first: F1a taxes (DONE, this commit) → F1b invoices list + detail region → F1c payments region → F1d auth/session slimming. Zero behavior change per step; tests green before and after.
- **F1a (DONE):** `frontend/src/app/taxes-workspace.component.ts` — the taxes tab extracted verbatim from `app.component.ts` following the 3A-351/3A-376 workspace pattern (data-owning component, signal inputs businessId/userId/role/signedIn, loads on init, business change invalidates + clears + reloads). Moved: the template section, the 5 state fields, `taxSummaryLoadGuard`, `taxTableColumns`/`taxTableRows`, `loadTaxSummary` (owner gate + tenant-scoped guard + invalid-range invalidation unchanged), `reportLimitationLabel` (its only remaining caller; the shell's now-dead copy and the `report-labels` import were removed), and the `.tax-form` wide-screen rule (now the component's own styles). The shell hosts `<aba-taxes-workspace ... />` behind the same `@if (tab === 'taxes' && business.role === 'owner')` gate and no longer fetches on tab switch. `app.component.ts`: 4,344 → 4,274 lines.
- **Validation:** frontend 892/892 (taxes-ui, aba-date-range, workspace-data-access and template-safety specs repointed to the workspace source with dated 3A-921 notes, following the 3A-351/3A-376 precedent; one new shell-wiring test); production build green; 375px gate: the extracted tab renders identically (form + operational note + per-currency table with the mocked 1250.00 total) — `capture-taxes-workspace.cjs` + `taxes-workspace-375.png` in `~/workspace/aiba-phase2-plan/clean-code-2026-11-27/`.


## Transport/delivery capability — general (3A-920): the Shouna package — 2026-11-27 (IN PROGRESS, branch aiba/shouna-transport; one consolidated PR at step 7)

- **Owner order (2026-11-27 ~02:00 EET, via the manager) + amendments:** implement the «الشونة» package inside Hasso as ONE coherent batch (~9–14 days), generalized to a transport/delivery capability for any company with transport movement (a shop delivering orders, a distributor, a warehouse) — Shouna is only the first applied example. Governing rules: NO new tab, NO new screen, NO activity-specific name anywhere in the UI or settings, every default = today's behavior, Hasso's simplicity principle. Master switch per company «النقل والتوصيل» (DEFAULT OFF); OFF = zero effect (pieces not rendered at all, not a «قريبًا» state); turning off after use is safe (data stays stored + hidden, past payroll periods unchanged, re-enable restores everything). The transport unit name is a company setting; the conversion factor is product data; the trip wage is employee data — all editable in-app, nothing a code constant. NO automatic financial posting, ever. Full design + 3 mockups in the «الشونة — من ستاتيك لديناميك» side chat.
- **Step 0 — foundation (DONE, commit 1e885c4):** `transport.enabled` + `transport.unit_name` as BusinessSetting rows on the existing owner-only PUT /settings/{key} — no new endpoint, no migration. Backend `app/transport_settings.py` (read-only helpers, default OFF); frontend switch + unit-name field in the assistant settings panel (the app's only settings surface — placement is a manager-delegated in-app decision, flagged to the manager). Validation: backend 20/20 + Ruff clean; frontend 851/851; 375px gate (OFF: unchecked, no unit field; ON: checked, unit «نقلة» saved). Screenshots + harness: `~/workspace/aiba-phase2-plan/shouna-batch-2026-11-27/`.
- **Step 1 — driver tag (DONE, this commit):** `employees.is_driver` (migration 0018, `ALTER TABLE employees ADD COLUMN is_driver BOOLEAN DEFAULT false NOT NULL`, downgrade drops it; exact SQL reviewed, disposable-PostgreSQL validation in CI). The flag — never a free-text job title — enrolls an employee in the invoice drivers list (step 4). Endpoints: POST/PATCH accept `is_driver`; setting it true while transport is off is a 422 (clearing stays allowed; stored flags are never cleared by the gate). Frontend: checkbox in the employee profile form + «سائقون فقط» filter chip + driver column (status pill) in the employee table — all rendered only while the switch is on. Shared `frontend/src/app/transport-settings.ts` now holds the keys + derivation helpers (moved out of assistant-persistence.ts — same behavior). Validation: backend 7 new tests + 27 employee/matrix/policy tests pass, Ruff clean; frontend 858/858; 375px gate (ON: chip + tag pill + form checkbox, filter narrows 2 → 1 «نتيجة»; OFF: no chip, no column, no checkbox). Screenshots: `driver-tag-on-375.png`, `driver-form-on-375.png`, `driver-filter-on-375.png`, `driver-tag-off-375.png` in the same batch folder.
- **Step 2 — wage basis (DONE, this commit):** `employees.wage_basis` (migration 0019, `monthly` default / `daily` / `per_trip` + CHECK) + `employees.trip_wage` (nullable) + `payroll_records.trips` / `work_days` (nullable, >= 0 checks — the record stays self-explanatory after the basis changes later). The net formula never changes and the base is always server-computed: monthly = `monthly_salary` (unchanged); daily = `monthly_salary / divisor x work_days` (divisor = the company's `payroll.daily_divisor` setting, default 30 — manager ruling 2026-11-27, applied in the divisor commit below); per-trip = `trip_wage x trips` (manual entry now; step 4 derives the count from invoices). Units must match the basis (422 otherwise) and are creation-time facts only — `updatePayroll` never touches them, and only drafts are editable, so closed periods never change. **Gate fix found by this step (also fixes step 1):** the update gate now blocks only NEW enrolments — keeping the stored flag/basis while off is allowed (the form re-sends stored values on every save, so editing a driver/per-trip employee while off used to 422); the per-trip option renders disabled for a stored per-trip employee while off so the value stays visible. Frontend: basis select + trip-wage field in the employee card, trips/work-days inputs + rate hints in the payroll form, units shown on the payslip detail. Validation: backend 12 new tests + 35 employee/matrix/policy tests pass, Ruff clean; migration SQL reviewed (4 additive columns + 3 checks, single head 0019); frontend 864/864; 375px gate (per-trip: 3 options + wage 150.00, payroll trips input + hint; daily: work-days + hint 200.00 EGP; monthly: neither; OFF: monthly/daily only, no wage field). Screenshots: `wage-basis-form-375.png`, `wage-basis-payroll-375.png`, `wage-basis-daily-375.png`, `wage-basis-off-375.png` in the same batch folder.
- **Step 3 — second selling unit (DONE, this commit):** `products.second_unit_name` + `conversion_factor` (migration 0020, nullable pair enforced by a CHECK + a positive-factor CHECK; downgrade drops constraints then columns; exact SQL reviewed, single head 0020) + `invoice_lines.sold_unit` / `conversion_factor` snapshotted at line creation, so issue/void/sales-return math stays exact even if the product's factor changes later (the factor is never a code constant — the «trip = 4 meters» example is company data). Selling by the second unit: price = `unit_price × factor`, server-computed (the client never supplies product-line prices); inventory is deducted in the BASE unit in the current movements ledger (issue/void/return all convert through the line's snapshot). Guards: unknown unit → 422; a unit on a manual (service) line → 422; selling in the second unit while transport is off → 422 (base-unit sales while off work exactly as today); PATCH product validates the MERGED pair and is transition-aware (keeping/renaming/clearing a stored unit while off is allowed, setting a new one is not). Clean Code: the duplicated line-preparation loop in `create_invoice` + `replace_draft_invoice` is now one helper `_prepare_invoice_lines` used by both (zero behavior change for existing lines) + `_line_base_quantity`. Duplicate invoice passes the source line's `sold_unit` through and re-derives the factor from the current product config. Frontend: the second-unit name + factor live ONLY on the product EDIT form (the quick-create form stays base-only); the invoice line offers a unit select only while the switch is on and the product has a second unit, and the catalog price becomes `unit_price × factor`; the invoice detail drawer shows the sold unit next to the quantity. No new routes → no route-matrix/write-policy changes. Validation: backend 13 new tests (product + invoice second unit) pass, Ruff clean; frontend 876/876; production build green (one TS fix on the way: `InvoiceDraftProduct.unit` now accepts `null` like `Product.unit`); migration SQL reviewed (4 additive columns + 3 checks, single head 0020); 375px gate (ON: editor shows trip / 4.000, invoice line offers meter/trip and prices the trip at 40.00; OFF: no second-unit fields, no unit select, price stays 10.00). Screenshots + harness: `capture-second-unit.cjs`, `second-unit-editor-375.png`, `second-unit-invoice-375.png`, `second-unit-editor-off-375.png` in the same batch folder. Note for the harness: Angular's bound `[name]` on a select with `[(ngModel)]` is consumed by the NgModel directive and never lands in the DOM — locate selects by their field class (`.product-picker select`, `.line-unit-field select`), not by `name^=`.
- **Step 2 ruling — daily divisor as a company setting (DONE, this commit):** manager ruling 2026-11-27: daily = monthly ÷ 30 is the DEFAULT rule, and the day count itself is editable company data (dynamic like the rest of the package). Backend: `daily_divisor()` in `app/transport_settings.py` reads `payroll.daily_divisor` (whole number 1–31 honored; anything else falls back to 30, so a bad row can never break payroll); `create_payroll` reads it at creation time only — a stored record keeps its base, so changing the divisor never rewrites a period. Frontend: the divisor row lives in the assistant settings panel's transport section and is ALWAYS visible (daily payroll works while the transport switch is off); choosing 30 deletes the stored row; the payroll form's daily-rate hint divides by the same loaded value. Validation: backend 45 passed across `test_transport_settings.py` (divisor default/parse/fallback/round-trip/tenant isolation) + `test_employee_wage_basis.py` (divisor 26: 6000/26×13 = 3000.00; after switching back to 30 a new period computes 2600.00 and the old record still reads 3000.00); Ruff: touched files clean, whole-tree findings 105 = baseline 105 (report-only baseline, not a gate); frontend 877/877; production build green; 375px gate (default: 30 with the switch OFF; stored 26: shows 26). Screenshots + harness: `capture-divisor.cjs`, `daily-divisor-default-375.png`, `daily-divisor-custom-375.png` in the same batch folder.
- **Step 4 — invoice transport block + proposed entitlement (DONE, this commit):** migration 0021 adds 7 additive columns to `invoices` (`driver_employee_id`, `transport_trips`, `transport_from`/`transport_to`, `transport_trip_wage` snapshot, `transport_entitlement_status`, `transport_entitlement_payroll_id`) with tenant composite FKs + non-negative/status CHECKs, plus the `uq_payroll_records_id_business` unique the composite FK needs (exact SQL reviewed, single head 0021). The block is written through the existing create/replace-draft paths: any block value while the switch is off → error; driver + trips travel together (trips >= 1); the driver must be a flagged driver of the same business. **The proposal is born at ISSUE time** — the driver's current trip wage is snapshotted onto the invoice and the status becomes `proposed`; the wage is never exposed to non-owners (list/create responses carry only the operational fields; the detail endpoint adds wage/amount/payroll-link for the OWNER only). Payroll gains an owner-only queue: `GET /transport-entitlements` (proposed only, amount = snapshot wage × trips, trips dressed with the company's unit name), `POST .../{invoice_id}/confirm` (creates an ordinary DRAFT payroll record from the SNAPSHOT — never the driver's current wage, never auto-posted; period defaults to the invoice's issue month; duplicate (employee, period) → 409), `POST .../{invoice_id}/dismiss`. Voiding a proposed invoice cancels its proposal; voiding after confirmation leaves the payroll record untouched. **Interpretations flagged to the manager on 3A-920:** (a) duplicate invoice does NOT carry the block (a new delivery needs fresh data); (b) the backend queue keeps working while the switch is off (it is the pay that follows recorded deliveries — the step-2 precedent), while the frontend queue section renders only while the switch is on. Frontend: collapsed optional block at the end of the invoice editor (driver select from flagged active drivers only, trips input dressed with the company's unit name, from/to free text), the block shown in the invoice detail drawer with its entitlement status (+ amount for owners), and the queue section in payroll with period input + Confirm/Dismiss side by side. Full-replacement draft semantics: saving a draft without the block clears it. Validation: backend 12 new tests + route matrix (3 new owner-only rows) + full suite 929 passed / 14 skipped (4 pre-existing assistant exact-shape assertions updated for the step-2/3 payload keys — verified pre-existing by stash); Ruff: touched files clean, whole-tree 105 = baseline; frontend 883/883; production build green; 375px gate (DELIVERY scenario in the editor: driver options = flagged drivers only, trips label «عدد توصيلة»; SHOUNA scenario in the queue: 3 نقلة × 150.00 = 450.00, period prefilled to the issue month; OFF: no editor card, no queue). Harness lesson: the sales-returns workspace shares the invoices tab and needs paged mock shapes (`{items: []}`), a bare `[]` leaves its lists undefined and breaks shell change detection. Screenshots + harness: `capture-transport-block.cjs`, `transport-block-collapsed-375.png`, `transport-block-editor-375.png`, `transport-entitlements-375.png` in the same batch folder.
- **Step 5 — partial salary payment (DONE, this commit):** new `payroll_payments` ledger (migration 0022; one row per payment event, composite tenant FKs to the record and to its own Payroll expense, amount > 0 CHECK; exact SQL reviewed, single head 0022). `POST /payroll/{id}/payments` (owner-only) records a partial payment against an APPROVED record: it writes a Payroll expense in the exact shape the full-pay path has always written plus the ledger row; overpayment → 422, draft/paid → 409. The record stays 'approved' with a remainder due and flips to 'paid' only when the payments sum reaches the net pay (`payroll_records.expense_id` keeps its meaning: the completing payment's expense, NULL while partially paid). The full-pay endpoint now settles the REMAINDER through the same ledger — for a record with no partial payments its behavior is byte-identical to before (one expense for the full net). Payroll responses carry `paid_amount` / `remaining_amount` (list = one grouped sum per page). Frontend: the payslip shows المدفوع حتى الآن / المتبقي once money has moved, and an approved record's payslip carries the «دفع جزء» form prefilled with the remainder (a partial payment is core payroll — NOT transport-gated). Validation: backend 6 new tests + route matrix (1 new owner-only row, ordered approve → payments → pay so the positive pass exercises a real partial then settles the rest) pass, Ruff touched files clean (whole-tree 105 = baseline); frontend 887/887; production build green; 375px gate (switch OFF: payslip shows 400.00 paid / 600.00 remaining, form prefilled 600.00). Screenshots + harness: `capture-partial-pay.cjs`, `partial-pay-payslip-375.png` in the same batch folder.
- **Step 6 — driver trips table in the employee profile (DONE, this commit):** `GET /employees/{id}/driver-trips` (owner-only) returns one row per ISSUED invoice that carried a transport block for the driver — date, customer, trips, and the money trail: due from the issue-time wage snapshot, paid from the confirmed payroll record's step-5 payment ledger (one grouped sum), remaining. Drafts never appear; dismissed/cancelled rows carry their statuses. Like the entitlement queue, the endpoint reads stored facts and keeps answering while the switch is off — the UI section renders only while the switch is on (same flagged split as step 4). Frontend: opening a flagged driver's profile (edit form) loads the table beneath it with from/to date filters over the rows and a derived status label (proposed / confirmed / partially paid / fully paid / dismissed / cancelled, reusing the step-4 labels). Validation: backend 3 new tests + route matrix (1 new owner-only row) pass, Ruff clean (whole-tree 105 = baseline); frontend 891/891; production build green; 375px gate (ON: Shouna row 3 trips due 450.00 / paid 200.00 / remaining 250.00 «مدفوع جزئيًا» + a proposed delivery row; OFF: no section). Screenshots + harness: `capture-driver-trips.cjs`, `driver-trips-375.png` in the same batch folder.
- **Step 7 — user-guide documentation (DONE, this commit):** zero implementation, as registered — the transaction methods already exist (cash / transfer / card / wallet, credit via partial invoice payments, the «نقل» transport expense category). The in-app feature catalogue (`release-guide.ts`) gains five entries with new bilingual keys: «وسائل التعامل والدفع» in payments (the step-7 line itself), «بيانات النقل والتوصيل» in invoices, «وحدة بيع ثانية بمعامل تحويل» in products, and «الأجر بالمشوار ومستحقات السائقين» + «دفع جزء من المرتب» in employees-payroll — the catalogue stays at 16 sections and the release-guide spec validates every key bilingually. This is also the package's Phase-2-exit-gate reference-pack update.
- **Acceptance (DONE, this commit):** `backend/tests/test_transport_acceptance_cycle.py` runs the registered scenarios end to end in one cycle: (a) Shouna — 3 trips of sand (second unit ×4) on an invoice carrying the driver's block: issue deducts 12 base meters (100 → 88) and raises the 450.00 proposal; confirm → four-eyes approve → partial pay 200.00 → trips row reads 450/200/250; (b) the delivery dressing was proven at the 375px gate in step 4 (unit name «توصيلة», flagged drivers only); (c)+(d) switch OFF after real use — the invoice keeps its block + confirmed status, the trips row and the payroll record read identically (200 paid / 250 remaining, still approved), new transport enrolments are refused 422 while plain invoices still create, and re-enabling restores everything with no duplicate proposal and the remainder still settleable to 450/0.

## Owner UI fixes on live (3A-919): bottom dock + splash + centered loading — 2026-11-27 (CLOSED Done, PR #499 merged 2c8f46b 05:06 EET, QA PASS 7208714103, branch deleted)

- **Owner order (2026-11-27 ~01:57 EET, via the manager):** three defects on the live build — (1) the bottom dock is too tall / the active-tab color is wrong; (2) the splash card jumps when the sign-in form takes over; (3) the loading indicator shows as a strip above the app bar instead of centered. Fix required; documented 375px screenshot per fix before approval; grouped publishing only.
- **Fix 1 — dock restored to the pre-repair (week-ago) geometry:** token `--aba-layout-mobile-nav` 52px → 61px (`styles.css`), T18 padding 7px, icon 29px/18px, active state back to the teal gradient `#5eead455` ring (reverting the 2026-11-25 slimming, itself owner-ordered — the tension is flagged to the manager), narrow (≤380px) tab 56px, More-menu bottoms recomputed 94px/85px, `--aba-dock-offset` 94px. **Cascade found by measurement:** the restore did NOT render — three leaks beat the T18 block: (a) the global desktop `:root body .shell .nav-item{min-height:44px}` rule (design-system.css:187) — now scoped to `@media(min-width:761px)`; (b) the desktop leak `.sidebar{padding-block:20px}` (app.component.css:331) — now scoped to desktop; (c) the mobile 44px button floor `:root body .shell :is(button,...){min-height:44px}` — the dock tabs are `<button>`s, so it beat the token at (0,3,1) vs (0,2,0) — `.nav-item` is now excluded (the control-height button rule already carries the same exclusion). Plus the pale-teal active leak: `.shell .nav-item.active{background:#ccfbf1}` (line 456) beat the T18 dark gradient at equal specificity — the T18 active selector is now `.shell .sidebar .nav-item.active`. The two main-padding edits (128px/100px) were reverted to 132px: the design-system «Mobile dock clearance» block forces 132px on `.main` anyway. **Measured after the cascade fix (local build + Playwright harness, 375×812): dock 71px, tabs 56px, teal gradient + ring, menu clear at 85px; at 500px dock 78px, tabs 61px.**
- **Fix 2 — splash:** the splash branch in `app.component.ts` is now `<main class="splash-overlay">` (fixed, inset 0, flex-centered, shell-matching background) wrapping the reordered auth card — logo → app title → version pill + release line → muted loading line last. The overlay never participates in layout, so nothing repositions when the form takes over. **Measured:** splash card {top:220, h:373} constant during the splash phase; the {top:34, h:743} samples are the subsequent sign-in form at its final position (a state change, not a repositioning). New spec pins the overlay + content order.
- **Fix 3 — loading:** `<aba-loading-logo [compact]="true">` → non-compact `[announce]="false"`; the mobile-only `.global-loading` top-strip rule is deleted and replaced by a base rule — fixed, inset 0, centered, translucent backdrop. **Measured:** `.global-loading` rect {0,0,375,812} — full-screen centered overlay.
- **Validation:** frontend full suite **847 passed / 0 failed** (specs updated: mobile-navigation, design-tokens, aba-loading-logo, design-system). 375px gate: local build + Playwright harness (`~/workspace/aiba-phase2-plan/ui3-batch-2026-11-27/`, `measure-ui3.cjs`) — screenshots `measure-dock-375.png`, `measure-splash-375.png`, `measure-more-menu-375.png`. No migration, no calculation/permission changes, no AI-tools-registry tool used. Phase-2 exit gate: reference pack (this entry) + version line (already live from PR #485) + 375px checks + no dormant-feature raw error; permission checks unchanged (no new endpoint/function).
- **NOT deployed:** no release markers; production follows the grouped-release/freeze rules.

## Dormant surfaces (3A-906): WhatsApp linking renders the designed «coming soon» state while the channel is off — 2026-11-26 (CLOSED Done, PR #498 merged 8db0331 19:06 EET, branch aiba/dormant-surfaces-handled-state)

- **Owner rule (2026-11-26 ~18:06 EET, via the manager):** an unlaunched feature must never surface a raw error or a live-looking dead end — it shows a designed dormant state / polite handled message instead. The rule is a QA gate.
- **Audit (from source):** voice (STT) is compliant by design — no in-app voice surface exists, and the WhatsApp voice path fails closed (`transcribe_voice` never raises; an unconfigured provider keeps the standard text-only behavior; a failed or low-confidence transcription gets the polite ask-to-type reply). No change. The WhatsApp linking block in the assistant settings was NOT compliant: the per-business kill switch is DEFAULT OFF (and the number/route decisions sit with the owner), yet the block offered a working "create link code" action — the code issues, the user sends it on WhatsApp, and the webhook silently ignores it, so linking never completes. The two revoke error details (`WhatsApp link not found.` / the revoke-forbidden text) also leaked verbatim through the workspace `message()` fallback.
- **Fix:** backend `GET /businesses/{id}/assistant/whatsapp/status` returns `channel_enabled` from the same kill switch (member-gated; route-matrix row added with the registry-match test green). The settings load carries the flag; with the channel off, the block renders the localized `ui.assistantWhatsapp.comingSoon` dormant message instead of the link button/code — existing links stay listed and revocable (managing an existing link is not activation). `message()` maps the two revoke details to localized handled messages (`linkNotFound`, `revokeForbidden`). The link-code endpoint is deliberately NOT gated: issuing a code while off is existing tested behavior (`test_channel_disabled_ignores_inbound_completely` issues one to prove inbound is ignored), and a code completes only when the channel is on at arrival time.
- **Validation:** backend `test_whatsapp_channel.py` + `test_route_role_tenant_matrix.py` = 23 passed (new: status defaults off, reflects the switch, 403 for non-members). Frontend full suite 846 passed / 0 failed (spec pins the dormant rendering, the status wiring, and the error mappings; i18n parity covers the three new keys). Ruff on the changed backend files: the same 12 pre-existing findings as origin/main, none introduced. 375px gate: local build + Playwright harness (`~/workspace/aiba-phase2-plan/dormant-batch-2026-11-26/`) with the status endpoint mocked off — the block shows «قناة واتساب لسه مش مفعّلة — الربط جاي قريبًا» and no link button (assertions in the harness + screenshot `gate-whatsapp-settings-375.png`). No migration, no calculation/permission changes, no AI-tools-registry tool used.
- **NOT deployed:** no release markers; production follows the grouped-release/freeze rules.

## T53 (3A-262): failed sign-in must not create a workspace — regression evidence — 2026-11-26 (IN PROGRESS, branch aiba/t53-failed-login-no-workspace)

- **Finding:** the current implementation already satisfies T53 — no code fix needed. Verified path end to end: frontend `submitAuth()` awaits the Firebase sign-in and calls `loadBusinesses()` only after success; `createWorkspace()` is a separate explicit signed-in action, never reached on an auth failure. On the backend, workspace creation exists only as `POST /api/v1/businesses` behind the verified-principal dependency; the production Firebase resolver rejects missing/invalid/expired/revoked tokens with 401 before any route code runs, and principal resolution is read-only — there is no auto-provisioning anywhere in the sign-in path.
- **Deliverable:** `backend/tests/test_failed_login_no_workspace.py` — end-to-end regression through the REAL `firebase_principal_resolver` with a rejecting verifier: failed token → 401 with Business/BusinessMembership counts staying (0, 0); missing token → 401 + (0, 0); unconfigured auth → 503 + (0, 0); control with a verified principal → 201 + (1, 1), proving the counting path does observe legitimate creation.
- **Validation:** new file 4/4; run together with `test_firebase_auth.py` + `test_core_features_api.py` = 32 passed. Ruff clean on the new file. No behavior change, no migration, no frontend change, no AI-tools-registry tool used.
- **NOT deployed:** no release markers; production follows the grouped-release/freeze rules.

## Assistant capabilities — Phase ق-3: deterministic intent producers for the 🟡 second-approval actions + §٩ inventory-coverage test (FULL-PLAN §٩/§١٢ phase ق) — 2026-11-26 (VERIFIED, branch aiba/assistant-intents-3 pushed — PR pending coordinator review)

- **Base:** origin/main `e73b044` (slices 1–4 + WhatsApp W-foundation #492 + voice foundation #493 merged). New worktree `~/workspace/aiba-intents-3`; the main working copy is driven by another chat and is never edited. ق-1 (reads, PR #494) and ق-2 (🟢 producers, branch `aiba/assistant-intents-2`) are NOT merged yet — this batch builds on Slice 3 (merged) only.
- **Scope A — producers** in `backend/app/assistant_intent.py` (EN + AR, Slice 3 no-guessing discipline, payloads exactly matching the Slice 1 validators in `assistant_execution.PAYLOAD_MODELS`, proposals via the same `create_proposal` path): `invoice.issue`, `invoice.void` (optional explicit reason), `purchase_order.approve`, `purchase_order.receive` (full receipt of remaining quantities only), `purchase_order.cancel`, `sales_return.approve` (return resolved via its invoice number), `credit_note.issue` (approved return via its invoice number, with the standing §٩.٨ caveat), `recurring_invoice.create` (named customer + interval + optional start date), `pricing_rule.create` (tax/discount + rate), `payroll.create` / `payroll.approve` / `payroll.pay` / `payroll.update` (employee name + period), `notification.create` (title — body grammar, system kind `assistant`, generated deduplication key). Status honesty mirrors the service guards (issue = draft only; void blocked by allocated payments; PO approve/cancel = draft only; receive = approved/partially_received with remaining > 0; return approve needs a reason; credit note needs an approved return with a reason and no existing note; payroll approve = draft, pay = approved).
- **Dispositions:** `invoice.update` — NO chat producer in this batch: an honest full replacement payload needs the draft-edit clause grammar delivered in ق-2 (not yet merged), and Slice 1's dispatch fails closed on issued invoices with an honest `execution_note` (documented Slice 1 limit); the proposal stays creatable app-side = execution-layer coverage. `data_import.create` — NO chat producer: its payload is an uploaded CSV file (`csv_text`), no honest text-only build exists; execution-layer coverage only. Both are recorded in the coverage test's explicit disposition set with these reasons. The six ق-2 actions (`customer.update`, `invoice.update_draft`, `invoice.duplicate`, `purchase_order.create`, `purchase_order.duplicate`, `sales_return.create`) are likewise dispositioned in the coverage test as "producer delivered in ق-2 batch, pending merge" — when that batch merges, they move to the phrasing table.
- **Scope B — coverage test** `backend/tests/test_assistant_inventory_coverage.py`: enumerates the inventory from `assistant_write_policy` itself (ASSISTANT_WRITABLE + NEEDS_SECOND_APPROVAL); every action must either produce a proposal from its canonical chat phrasing (through the real chat endpoint) or sit in the explicit disposition set with a written reason — a future policy action with neither FAILS the test. Forbidden-by-design families (final deletes, membership/role change, treasury write, supplier.update, product.update, payment/expense edit/delete) are asserted to yield NO proposal.
- **Behavior change (intended):** "Issue invoice X" / "Void invoice X" stop being blanket-refused and become 🟡 proposal drafts (the §٩ design); the pre-existing tests that pinned the refusal (`test_assistant_intent.py::test_refusals_preserved`, the void/coordinator/language cases in `test_assistant_action_refusal.py`, `test_assistant_execution.py`'s chat test) are updated with dated ق-3 notes — their invariant (a chat call never mutates business data) is preserved and still asserted via unchanged snapshots.
- **payroll.update shape (verified end-to-end):** the producer sends the COMPLETE effective update — stated components from the message, unstated ones at the record's current values (the ق-2 `invoice.update_draft` precedent; the confirmation card shows all three). Reason, proven by a direct `validate_payload` probe: a partial update canonicalizes with explicit null components, `update_payroll`'s `exclude_unset` then returns the nulls and the route 422s ("Payroll components cannot be null") — a partial proposal could never execute, for app-created proposals too (pre-existing execution-layer behavior, unchanged here). An approve→execute test pins the executable shape (allowances 750 applied, net_pay recomputed 8750.00).
- **Validation (closeout 2026-11-26):** new `backend/tests/test_assistant_intents3.py` + `backend/tests/test_assistant_inventory_coverage.py` = **88 new tests** (per-producer EN+AR for every family; status honesty mirroring the service guards; ambiguity → one clarification incl. two-draft-returns resolved by a date qualifier; missing-target honesty; staff → owner-needed answer with zero proposals for OWNER-only actions; exploding-provider still green; payroll.update end-to-end execution; coverage completeness + 21 canonical phrasings through the real chat endpoint + 8 forbidden phrasings proposal-free). **Full backend suite 760 passed, 15 skipped, 0 failed** (672 base at `e73b044` + 88 new; proxy env vars unset). No policy changes, no migrations, no frontend changes, no build-generated files touched. No AI-tools-registry (3A-380) tool used.
- **NOT deployed:** no release markers.


## Assistant capabilities — batch ق-2: deterministic intent producers for the remaining 🟢 ALLOW-list actions (FULL-PLAN-complete-assistant.md §٩) — 2026-11-26 (VERIFIED, branch aiba/assistant-intents-2 pushed — PR pending coordinator review)

- **Base:** origin/main `e73b044` (slices 1–4 + WhatsApp W-foundation #492 + voice foundation #493 merged). New worktree `~/workspace/aiba-intents-2`; the main working copy is driven by another chat and is never edited.
- **Scope:** extend `backend/app/assistant_intent.py` (Slice 3's extractor — same `create_proposal` path, same no-guessing discipline, EN + AR) with producers for the 🟢 actions Slice 3 does not cover: `customer.update`, `invoice.duplicate`, `purchase_order.create`, `purchase_order.duplicate`, `sales_return.create`, `invoice.update_draft`. The write policy (`assistant_write_policy.py`) is NOT touched — producers only for actions already in `ASSISTANT_WRITABLE`. No wiring change in `assistant_api.py` (ق-1 reads stay after Slice 3).
- **Validation (closeout 2026-11-26):** 40 new tests in `backend/tests/test_assistant_intent.py` (per producer: ≥1 EN + ≥1 AR phrasing asserting action + key payload fields; ambiguity → ONE clarification; missing data → honest ask with zero proposals; missing target → honest miss; staff `customer.update` allowed; exploding-provider test covering ق-2 families). Intent file **74/74** (34 base + 40 new). **Full backend suite 712 passed, 15 skipped, 0 failed** (672 base at `e73b044` + 40 new; proxy env vars unset). No migration, no frontend, no release markers, no build-generated files.
- **Dispositions (honest limits, by construction):** (1) PO `unit_cost` is REQUIRED by the payload model with no default — a missing price asks a clarification; the catalogue `unit_price` is a SALE price and is never substituted as a cost. (2) PO `order_number` is required — absent → clarification; currency follows the business default (currency statements are outside the covered grammar). (3) Draft-edit DATES are not coverable: `InvoiceDraftUpdate` has no date fields. (4) Draft-edit notes changes are outside the clause grammar. (5) An unstated discount/tax RATE is carried into the merged payload only when its stored total is exactly 0 — the Invoice row stores totals, not rates, so a nonzero stored total makes the rate unrecoverable and the producer answers honestly (edit in the app). (6) Lines ADDED to a draft price at the product's catalogue `unit_price` when unstated (a stored fact, visible on the proposal card). (7) Issued-invoice edits stay out of the intent layer (honest answer; the 🟡 `invoice.update` proposal path exists via API/UI only). (8) Rebuilt draft lines follow `InvoiceLine.id` order — no position column exists. (9) `invoice.duplicate` on a line-less invoice answers honestly (the service requires ≥1 line); `sales_return.create` mirrors the route's remainder rule (approved returns only) and refuses quantities above the remaining returnable amount with the exact remainder stated. No AI-tools-registry (3A-380) tool used.
- **NOT deployed:** no release markers.

## Assistant capabilities — Phase ق-1: deterministic READ/REPORT tools for the chat (FULL-PLAN §٩ ⚪ rows / §١٢ phase ق) — 2026-11-26 (VERIFIED, branch aiba/assistant-read-tools pushed — PR pending coordinator review)

- **Base:** origin/main `6177e3d` (slices 1–4 + WhatsApp W-foundation merged). New worktree `~/workspace/aiba-read-tools`; the main working copy is driven by another chat and is never edited.
- **Scope:** new module `backend/app/assistant_reads.py` (~2,460 lines) — deterministic read/report tools wired into `_answer_chat` on the QUESTION path only (Slice 3's non-question intent block untouched), before the provider/fallback path, EN + AR. Each answer uses the existing chat answer shape with record/section `sources`; figures mirror the app's own report rules (receivables-aging same-currency allocation rule, profit-loss operating-result rule, customer-statement rule, cashbox signed-entry rule). Role discipline mirrors the underlying surfaces: payroll (§٩.٧), audit log, data integrity and operations health are OWNER-only (staff gets the honest role refusal); expense figures pass through `apply_expense_visibility`. Currencies are never combined; empty data gets an honest no-data answer.
- **Tools shipped (mapped to §٩):** §٩.١ invoice detail/lines by number; outstanding + overdue with aging buckets (not-due / no-due-date / 1–30 / 31–60 / 61–90 / 90+); paid ratio per currency; this-month vs last-month sales comparison; windowed sales summary (approved returns shown separately, never netted). §٩.٢ customer statement + balances + name search (credit notes named separately, NEVER deducted, standing caveat every time); supplier purchase totals (named or ranked report). §٩.٣ stock balances, low stock (threshold 10 stated, reuses the brief's constant), coverage days from the last-30-days sales rate (stated as not computable when there are no recent sales), movement history for a named product. §٩.٤ purchase-order status summary (generic or per supplier). §٩.٥ collections today/week/month/last-30-days; a payment's allocations by reference (currency mismatches flagged, never netted); expense summary by category/period. §٩.٦ treasury balance + today's in/out + latest closing (signed-entry rule, «not a bank balance» stated) — READ ONLY, the write policy is untouched. §٩.٧ payroll report (latest or named period) — OWNER-only. §٩.٨ returns + credit-notes status with the standing caveat; recurring-schedule status with the «scheduling settings only — worker not deployed» caveat; notifications queue status with the «stored queue only» caveat. §٩.٩ operating result with the pre-COGS preliminary caveat; tax summary with the not-a-return caveat; audit-log query (latest events, actor + business-local time; action shown as the STORED CODE — see disposition below); data-integrity results (unlinked issued invoices, currency-mismatched allocations, customer-mismatched allocations — display only, never repaired); system-status summary (DB connectivity, migration revision, provider configured or not, both workers honestly not configured). §٩.١٠ per-currency separation everywhere; period comparison shipped (§٩.١); every figure traceable via record sources + one section source per tool.
- **Wiring:** `_answer_chat` offers a message to the reads only when `_read_eligible` (the existing `_is_question` guards OR the narrow Egyptian/report shapes — leading مين/ايه/فين/كام, a كام anywhere, a leading كشف/قائمة, or a trailing ؟ — none of which an action request can take after Slice 3 + the refusal have run). A matched read NEVER calls the provider (proven by an exploding-provider test); an unmatched question falls through byte-identical. Name ambiguity follows Slice 3's discipline (exact > unique token > ONE clarification); a name matching neither customer nor product returns ONE neutral honest miss instead of falling to the provider. A read failure is logged and falls through — never a 500.
- **Dispositions for §٩ ⚪ rows not honestly servable from backend data:** (1) **Guide/help explainers** («ازاي أعمل…» how-to content) — DEFERRED: the content lives in the frontend (`release-guide.ts` / help surfaces), there is no backend copy to ground an answer on; faking it would violate the honesty rule. The existing provider/fallback path keeps serving those questions as before. (2) **Audit action labels** — the localized action names exist only in the frontend audit surface (U16 labels); the backend stores codes, so the chat shows the stored code verbatim rather than inventing a translation. (3) **Free-form report combinations** (§٩.١٠ «any combination on demand») — the named combinations are covered by the tools above; arbitrary ad-hoc combinations remain provider territory when a key is configured. (4) **Payables aging** (§٩.٢/§٩.٤ supplier-side aging) — NOT served: the backend has no supplier-payment records to age payables against (the payables report itself is PO/receipt-derived); supplier reads are limited to PO totals/status, which the data honestly supports.
- **Findings recorded en route:** (a) `assistant_intent._fold_light`'s alef/ة folding is a no-op in practice — it looks the `str.maketrans` table up by character (`.get`) instead of translating, so folded text keeps أ/إ/آ/ة; Slice 3 is unaffected because `_fold_name` translates properly. `assistant_reads` applies `.translate(_ALEF_NORMALIZE)` to its own folded copy (character-for-character, index map stays valid) instead of touching Slice 3's helper. Worth a coordinator decision whether to fix `_fold_light` itself in a later slice. (b) One pinned assertion updated with rationale: `test_assistant_action_refusal.py::test_read_questions_are_not_refused` — «Show me invoice ISS-1» is now served by the §٩.١ detail tool, so the expected figure is ISS-1's own total 100.00 instead of the fallback's 600.00 aggregate; the not-refused intent is unchanged (dated comment in the test).
- **Validation (closeout 2026-11-26):** new `backend/tests/test_assistant_reads.py` **41/41** (per-tool seeded figures hand-computed in the file header: aging buckets, paid ratio 57.1%, comparison +150.0%, statement 2200/400/1800 with the 150 credit note NOT deducted, coverage 45.0 days, treasury 1300 = 1000+500−200, operating result −200 with caveat, tax 420 with caveat; payroll + audit staff→role-refusal tests; ambiguity clarification test; empty-business honesty tests; currency-mismatch never netted; wiring tests incl. exploding provider and fall-through). **Full backend suite 700 passed, 15 skipped, 0 failed** (659 baseline + 41 new; proxy env vars unset), re-confirmed on the final tree with the 234 assistant-focused tests. No frontend changes; no build-generated files touched. No AI-tools-registry (3A-380) tool used.

## Voice foundation — phase ص: STT interface + Fake + transcription pipeline structure (FULL-PLAN-complete-assistant.md §١٠/§١٢) — 2026-11-26 (VERIFIED, branch aiba/voice-foundation pushed — PR pending coordinator review)

- **Base:** origin/main `6177e3d` (slices 1–4 + WhatsApp W-foundation #492 merged). New worktree `~/workspace/aiba-voice-foundation`; the main working copy is driven by another chat and is never edited.
- **Scope:** design + structure ONLY, NO live activation — (1) `docs/VOICE_TRANSCRIPTION.md`: unified transcription contract for both channels (WhatsApp voice notes + the Slice 2 in-app mic), the «فهمت: …» transcript-display rule, the no-voice-shortcut confirmation rule, Egyptian-dialect provider-selection criteria (accuracy measured on the test set BEFORE any provider is fixed; per-minute cost recorded/reported, never silently incurred), graceful fallback, and the activation boundary; (2) `backend/app/voice_transcription.py`: STT provider Protocol + fixture-driven `FakeSTTProvider` + fail-closed factory (`VOICE_STT_PROVIDER`) mirroring the WhatsApp transport factory + `transcribe_voice` pipeline helper (empty/low-confidence → typed fallback outcome, never a guess); (3) WhatsApp wiring in `whatsapp_api.py`: an audio message from a linked number WITH media bytes (resolver seam) AND a configured STT provider (factory seam) → transcribe → existing pipeline with the transcript, reply prefixed «فهمت: «النص»»; fallback outcome → polite ask-to-type; with no provider configured (the shipped default) behavior is EXACTLY the pre-voice text-only reply; (4) Egyptian test set `backend/tests/fixtures/voice_ar_eg.json` + harness in `backend/tests/test_voice_transcription.py` (the accuracy gate a future real provider must pass).
- **Forbidden territory:** NO real STT client, NO API keys, NO live activation, NO media-download implementation (bytes arrive via the resolver seam — real media fetch is W2 territory), NO change to the policy gate or confirmation rules, NO frontend changes.
- **Validation (closeout 2026-11-26):** new `backend/tests/test_voice_transcription.py` **12/12** (factory Fake-only + fail-closed incl. env-configured names; `configured_stt_provider()` None-when-unset; Fake round-trip + unknown audio; clear transcript accepted; low-confidence/empty/provider-explosion → fallback; WhatsApp audio with both seams → reply is EXACTLY `فهمت: «النص»` + the typed-text reply and the created proposal is identical (action + payload + payload_hash) to the typed command's, with the persisted turn recording the transcript and the exact sent body; low confidence via webhook → ask-to-type + zero proposals; no provider → `_TEXT_ONLY` byte-identical; unimplemented env provider → warning + `_TEXT_ONLY` byte-identical; the 28-phrase Egyptian harness passes end-to-end). Focused (voice + whatsapp + intent) **64/64**. **Full backend suite 671 passed, 15 skipped, 0 failed** (659 base + 12 new; proxy env vars unset). No frontend changes, no migrations, no build-generated files touched.
- **Gate finding (documented in the doc + fixture header) — FIXED by the coordinator's review fix on this branch:** the harness caught that the shipped Slice 3 matcher folded NOTHING (`assistant_intent._fold_light` did `.get()` on `str.maketrans` dicts whose keys are ordinals), so a natural ة-spelled message («فاتورة مسودة») extracted no invoice intent and Arabic-Indic digits never folded — for typed messages too, not just voice. The review fix applies the tables with `translate()` (all mappings 1:1, index map unchanged), adds a fold regression test (`test_fold_light_normalizes_taa_digits_and_alef`), extends the test set to 30 phrases gating BOTH spellings (v29 ة + v30 Arabic-Indic digits), and hardens one flaky proposal-link assertion in the voice webhook test (created_at tie + UUID ordering — compare by id, not list position).
- **Honest limits (by design — activation is an owner decision):** no real STT provider exists (factory fails closed for any non-Fake name, so nothing can transcribe or bill until the owner picks a provider on the accuracy + per-minute-cost report); no media download (bytes arrive only via the resolver seam — real media fetch needs the real WhatsApp transport, W2); with the shipped defaults an audio message gets exactly the pre-voice text-only reply; TTS/voice replies are out of scope (FULL-PLAN §١٠). No AI-tools-registry (3A-380) tool used.
- **NOT deployed:** no release markers.

## WhatsApp channel — W-foundation: transport + linking (WHATSAPP-CHANNEL-DESIGN.md §7/§9 W1) — 2026-11-26 (VERIFIED, branch aiba/whatsapp-channel-foundation pushed — PR pending coordinator review)

- **Base:** origin/main `4f2ceab` (assistant slices 1–4 all merged: #487/#488/#489/#490). New worktree `~/workspace/aiba-whatsapp-foundation`; the main working copy is driven by another chat and is never edited.
- **Scope:** the provider-agnostic foundation ONLY — (1) `backend/app/whatsapp_transport.py`: provider interface (`send_text`/`send_template`/`send_interactive`/`parse_webhook`/`verify_signature`) + `FakeWhatsAppProvider` (in-memory outbox, Meta-shaped webhook parsing, HMAC-SHA256 signature check) + a factory that returns Fake and FAILS CLOSED for any unimplemented configured provider; (2) migration `0017_whatsapp_channel` + models: `whatsapp_links`, `whatsapp_messages` (wamid UNIQUE = dedupe), `whatsapp_link_codes` (hash stored, 10-minute expiry); (3) `backend/app/whatsapp_linking.py`: link codes, link completion/conflicts, revoke, masked list, channel config helpers (kill switch `whatsapp.channel.enabled`, default OFF; receiving-number mapping `whatsapp.channel.phone_number_id`); (4) `backend/app/whatsapp_api.py`: public signature-verified webhook (fail-closed 503 when unconfigured, wamid dedupe insert-first, unlinked number → exactly one polite intro then silence, linked number → the EXISTING chat pipeline with the linked user's identity + turn persisted via Slice 4 persistence, non-text → polite text-only reply) + app-side link-code/links/revoke endpoints on the business-scoped assistant path; (5) frontend: a compact WhatsApp linking block inside the existing Slice 4 settings panel (state, generate-code, revoke) + i18n parity + source-assertion spec; (6) route matrix + tripwire extended with the named WhatsApp route set (Slice 4 pattern).
- **Forbidden territory (owner-reserved, §8):** NO WhatsApp number, NO Meta/WABA route choice, NO display name, NO spend-cap value, NO real provider implementation (no Meta Cloud API client, no BSP client) — interface + Fake only, so any owner choice drops in as configuration later.
- **Additive only:** no contract of slices 1–4 changes; the webhook reuses `assistant_api._answer_chat` + `assistant_persistence.record_turn` as-is. The channel of a WhatsApp turn is marked by its `whatsapp_messages` ledger rows (which carry the conversation id) — no new column on Slice 4 tables.
- **Validation (closeout 2026-11-26):** new `backend/tests/test_whatsapp_channel.py` **19/19** (Fake parse/signature/send, factory fail-closed, code create→complete→masked list→revoke, expired code, code reuse denied, superseded code, number-taken keeps the code alive, one-user-one-number, revoke permissions incl. staff→owner 403 / owner→staff 204, bad signature → 403 with zero ledger rows, no secret → 503, unimplemented provider → 503, kill switch off → ignored with nothing sent/recorded, exactly one intro for a stranger, duplicate wamid processed once, linked message runs the pipeline with the LINKED user's identity and persists the turn + continues the same conversation, non-text → text-only reply, revoked number → unlinked again); tripwire +1 test (named WhatsApp route sets; handlers delegate to `whatsapp_linking`, webhook into the existing pipeline); route matrix +3 rows (link-codes/links `allow`, DELETE link `deny` for staff on the owner's seeded link; owner pass revokes it last). **Full backend suite 659 passed, 15 skipped, 0 failed** (proxy env vars unset). **Migration 0017 validated on disposable PostgreSQL 16.2 (UTF8)** — pgserver wheel binaries run as `nobody` in /tmp (wheel `pgserver.libs` copied + `LD_LIBRARY_PATH`): single head `0017_whatsapp_channel`, upgrade to head, `alembic check` clean, downgrade to 0016 leaves **0** `whatsapp_%` tables with the 0016 tables intact, re-upgrade to head, CHECK constraints + `uq_whatsapp_messages_wamid` + 6 indexes verified in the catalog. **Frontend suite 845/845** (841 base + 4 new `assistant-whatsapp.spec.ts`) + production build passes (only the pre-existing NG8107 warning in untouched `app.component.ts`); build-generated `build-info.ts`/`sw.js` reverted.
- **Honest limits (by design — the owner's §8 decisions gate the rest):** no real provider exists — the factory serves only the Fake and FAILS CLOSED for any other configured name, so nothing can send until the owner picks the route (W2) and a provider is implemented; no voice transcription (non-text inbound gets the polite text-only reply); `send_template`/`send_interactive` exist on the interface + Fake only — no template/proactive sends are wired (W3/W4); delivery-status callbacks are parsed out (statuses are not returned as inbound messages) and not processed; the app-side link list returns the caller's OWN links (an owner can revoke any link in the business by id, but discovers other members' ids only via the API, not the settings list); no per-number rate limit yet. No AI-tools-registry (3A-380) tool used.
- **NOT deployed:** no release markers — migration 0017 joins the grouped-API-release queue (Phase 2 freeze + QA gate) with 0012–0016.

## Assistant execution — Slice 2: frontend execution UI — 2026-11-25 ~09:45 EET (VERIFIED, branch pushed — PR pending coordinator review)

- **Base:** origin/main `7014aa5` (Slice 1 merged as #487, QA PASS). Frontend only — no backend, no migrations, no shell (`app.component.ts`/css untouched; the version line in the assistant footer is DROPPED as redundant — #485's sidebar line already covers the assistant tab).
- **Scope (plan §Slice 2):** proposal card (full payload preview + execute/edit-as-new/cancel) + second-confirmation card (badge, live 5-minute countdown from `expires_at`, opt-out checkbox, «أنا المالك — أكّد») + execution result card with a record link (tab navigation via the existing `workspaceUrlFor` + `popstate` shell listener — no per-record URLs exist by design) + polite refusal card + fixed «⛔ وقف» button + stop words («وقف»/«استنى»/«إلغاء») + B7 suggestion cards (old → new, apply/rollback, financial = explicit confirm) + mic button (Web Speech API, hidden when unsupported).
- **Honest scope note:** the proposal *producer* (chat intent → proposal draft) is Slice 3 — Slice 2 delivers the cards + ApiService client + message-attachment rendering pipeline, driven by `reply.proposal` when present (forward-compatible) and fully exercised in specs through injected attachments. B7 suggestions ARE produced by chat today (generative mode) and render live.
- **Rules:** i18n keys first (nested `ui.assistantExecution.*`, ar/en parity enforced by `localization.spec.ts`); NO Arabic literals in TS source (the guard scans for Arabic runs — stop words are Unicode escapes); buttons horizontal per the owner rule; 375px clean. No release markers; NOT deployed.
- **What shipped (branch `aiba/assistant-execution-ui`, one commit, pushed — no PR opened, no merge, no deploy):** pure helper `frontend/src/app/assistant-execution-ui.ts` (stop words as Unicode escapes, 5-minute countdown, payload flatten/get/set/coerce, target→tab map, refusal classification) + `api.service.ts` (ChatReply gains `suggestions?`/`proposal?`; types `AssistantProposalView`/`AssistantExecutionResult`/`SettingSuggestion`/`AssistantOptOut`; 10 methods: create/get/approve/execute/cancel proposal, create/delete/list opt-outs, update/delete setting) + `assistant-workspace.component.ts` (message attachments: proposal card with full payload preview + edit-as-new + cancel, confirmation card with live countdown + opt-out checkbox + hash-bound approve, result card with record-tab link via `workspaceUrlFor` + `popstate`, refusal card with lawful alternative, stopped card with resume/review/clear, fixed «⛔ وقف» button + stop-word interception during execution, B7 suggestion cards with apply/rollback + financial confirm step, mic button via Web Speech API `ar-EG`, 1s countdown timer cleared on destroy/business change) + `frontend/public/i18n/ar.json` + `en.json` (new nested `ui.assistantExecution.*`: 29 action labels, 32 field labels, ~50 UI strings; ar/en parity passes) + spec `assistant-execution-ui.spec.ts` (21 tests).
- **Validation:** focused spec **21/21**; full frontend suite **831/831, 0 failed** (re-run on the final code after the template fix); production build passes (only the pre-existing NG8107 warning in untouched `app.component.ts:860`); build-generated `build-info.ts`/`sw.js` reverted after the build. One full-suite failure on the way: the localization guard collects the literal `'ui.assistantExecution.stopped'` as a reference — fixed by using full key literals for the stopped/refusal texts instead of a shared prefix.
- **Honest limits (same class as the producer note):** (1) the cross-owner approval path is implemented and tested but only reachable when the proposal card reaches a second owner — today cards live in the requester's in-memory chat, so a staff requester's proposal needs Slice 4's persistence/restore (or a shared proposal view) for the owner to click «أنا المالك — أكّد» in their own session; the server remains authoritative (self-approval 409). (2) The approve button is disabled with a note when the viewer is the requester or staff. (3) No 375px browser screenshots this round — the cards reuse the existing 375px-verified chat layout and the spec pins the ≤480px rules; visual check belongs to the PR preview.
- **Visual gate (QA CHANGES REQUESTED 2026-11-25 ~10:22 EET — answered same day):** QA passed content, held merge on the visual gate only — «التحقق على معاينة الـPR» is wrong for this repo (no Vercel preview exists), so 375px screenshots from a LOCAL build were required. Delivered: 5 shots in `~/workspace/hasso-assistant-design/audit-375/slice2/` (README + measurements JSON there): proposal card (buttons one row), confirmation card top (badge «موافقة تانية») + countdown frame («الصلاحية: 4:57» live, opt-out checkbox, «أنا المالك — أكّد»), composer mid-send («⛔ وقف» + mic) and at rest («إرسال» + mic). No horizontal overflow (docScrollWidth 375). Cards are fixtures through the REAL render path (exact Slice 1 `proposal_view` shape — the Slice 1 API is undeployed, so no live proposal exists); the composer shot is a real send. Capture harness: local dev build + demo login + Puppeteer (script `audit-375/work/capture-slice2.mjs`); env notes in the slice2 README (egress-proxy forwarder on 8888, `--disable-web-security` because the deployed API's CORS allowlist covers the Vercel origin only). First capture round caught 4 missing field labels (`phone`/`address`/`incurred_at`/`vendor_name` rendering as raw Latin keys) — FIXED in-branch (commit below, 4 keys × ar/en, suite still 831/831) and the shots are from the fixed head. Honest remainder: `incurred_at` VALUE renders as raw ISO (exact payload value, by design); approve/execute not clicked (no Slice 1 endpoints on the deployed API yet).
- **NOT deployed:** no release markers — merges to main are preview-only; production stays on `release/phase-1`; zero extra deploys on 2026-11-25 (Vercel cap reserved for the Owais deploy 2026-11-26 07:15). No AI-tools-registry (3A-380) tool used.

## Assistant execution — Slice 3: deterministic intent -> proposal draft (owner order 2026-11-25 ~03:30 EET, via the manager) — 2026-11-25 ~10:05 EET (VERIFIED, branch aiba/assistant-intent)

- **Base:** origin/main `7014aa5` (Slice 1 merged as #487, QA PASS). Backend only — no frontend, no migrations, no shell. Slice 2 (PR #488) is open at QA; this slice depends only on the Slice 1 API contract (`ChatReply.proposal`), not on the Slice 2 branch.
- **Scope (plan §Slice 3):** rewire the chat refusal path in `assistant_api.py` — when the action matcher sees a request whose payload is DETERMINISTICALLY extractable, return a proposal draft (via the same `create_proposal` path: validation, hash binding, `verdict()`, 5-minute expiry) instead of a refusal. New module `backend/app/assistant_intent.py` (pure extraction + DB name resolution, unit-testable): customer/supplier/product create (named, required fields present), draft invoice for a named customer (customer resolved from the DB; invoice number must be in the message, unique per business; one neutral line labelled from the number), payment record (amount + currency + invoice-by-number or customer; idempotency key generated server-side), expense create (amount + currency + category phrase; `incurred_at` = now), stock movement (product by name + explicit quantity; add = receipt, remove = adjustment). Ambiguous name -> ONE short clarification question with options (DESIGN.md example 8: two Ahmeds); missing target -> honest no-guess answer; missing required field -> not extractable -> existing refusal/fallback behaviour preserved. Questions/reports still answered (question guard runs before extraction); the provider path is untouched code-wise and is never called for deterministic intents (extraction runs before it, with or without a key).
- **Deliberate boundaries:** the pinned refusal cases stay refused (void/issue/pay/refund invoice, "Create a new invoice for 250 EGP" — no customer, no number); only the listed intent families convert. A staff caller asking for an OWNER-min-role action (payment, stock) gets an honest owner-needed answer, not a 403 — `create_proposal` raises RoleDenied for those. A validation failure inside `create_proposal` falls through to the existing refusal/fallback flow (logged), never a 500. No guessing: exact full-name match wins, else single-token match; two or more token matches = ambiguity, never a pick.
- **Tests:** new `backend/tests/test_assistant_intent.py` — each intent returns a proposal (right action + payload + hash binding, nothing executed yet), ambiguous name -> clarification (no proposal), missing target -> honest answer, questions still answered, refusals preserved, provider never called for deterministic intents. Full backend suite at closeout (proxy env vars unset — the known httpx/NO_PROXY harness quirk). No disposable-PostgreSQL validation: no migration in this slice.
- **Evidence (closeout 2026-11-25 ~10:49 EET):** new file `backend/tests/test_assistant_intent.py` **33/33**; focused (intent + refusal + execution) **126/126**; **full backend suite 630 passed, 15 skipped, 0 failed** (77.89s, proxy env vars unset). Two bugs found by the tests and fixed: (1) lazy amount regex let the AR expense category swallow digits ("سجل مصروف 300 جنيه كهربا" parsed amount 3 + category "00 جنيه كهربا") — amount/qty groups are now greedy maximal digit runs; (2) test payload assertions vs the canonical model dumps (full defaults included; amounts as typed, e.g. "150" not "150.00"). Provider path untouched (no code change) and proven never called for deterministic intents (exploding-provider test with a key set). No PR opened — the coordinator opens it after review.
- **NOT deployed:** no release markers.

## Assistant execution — Slice 4: persistence + morning brief + conversation settings (owner order 2026-11-25 ~03:30 EET, via the manager) — 2026-11-25 ~11:0x EET (COMPLETE — awaiting coordinator review + PR)

- **Scope (ASSISTANT-BUILD-PLAN.md Slice 4):** (1) persistence — migration `0016` (conversations + messages) + list/create/resume endpoints + chat-endpoint persistence of each turn + GET one conversation with each attached proposal re-read from the DB (5-minute expiry derived on read, shown as EXPIRED honestly); (2) morning brief — `GET /assistant/brief` from real data only (overdue invoices, low stock, recurring due tomorrow, 7-day sales growth vs the previous 7 days) + the `assistant.morning_brief.enabled` off switch (B7 apply flow, default ON); (3) conversation settings surface in the assistant tab — dialect choice (`assistant.dialect`: egyptian/formal/english, default egyptian), brief on/off toggle, owner opt-out review/revoke (Slice 1 API) + history list with a clock button to resume (messages + proposal cards with honest current state); (4) tests — backend endpoints + migration (disposable-PG upgrade/downgrade), frontend specs, both full suites at closeout.
- **Design decisions:** conversations are business-scoped (any member lists/resumes any conversation in the business — the cross-owner approval path needs the owner to open a staff requester's conversation); the chat endpoint creates the conversation on the first turn when no `conversation_id` is given and returns it in the reply; persistence is one atomic transaction per turn (never half-saved) and a persistence failure is logged and the answer is still returned unpersisted (no conversation id) — never a lost answer; the dialect setting drives the brief greeting today (full dialect-aware chat follows with the provider path); low stock = calculated stock ≤ 10 (threshold stated in the brief response; ≤ 0 is the existing stock-attention rule reused from `assistant_insights`); sales growth windows are 7 days vs the previous 7 days, per currency, never combined. Slice 2's PR #488 is NOT merged — UI changes build on the current-main component and keep a clear seam for the rebase (a one-line proposal-state chip on resumed messages; the full Slice 2 cards replace/augment it at rebase — no Slice 2 code copied in).
- **NOT deployed:** no release markers — migration 0016 joins 0015 in the grouped-API-release queue (Phase 2 freeze + QA gate). No Linear issue yet (assistant build still recorded on 3A-392; registration requested from بوس).
- **Validation (closeout 2026-11-25 ~11:xx EET):** focused backend 22/22 (persistence 6/6, brief 3/3, policy tripwire 10/10, route matrix 3/3); route matrix now **124 routes** (118 on this base + 6 here: 5 assistant + 1 settings list); **full backend suite 606 passed, 15 skipped, 0 failed** (63.74s, proxy env vars unset). **Migration 0016 validated on disposable PostgreSQL 16.2 (UTF8)** — pgserver wheel binaries run as `nobody` in /tmp (home tree blocks nobody; the wheel's external `pgserver.libs` also had to be copied + `LD_LIBRARY_PATH` set): exact generated SQL reviewed (matches the models exactly — 2 tables, role CHECK, 3 indexes, 4 FKs incl. proposal SET NULL), `alembic upgrade head` → head = `0016_assistant_persistence`, `alembic check` clean, downgrade to 0015 leaves 0 conversation/message tables with the 0015 tables intact, re-upgrade to head, single head. **Frontend suite 820/820** (base 810 + 10 new Slice 4 specs) + production build passes (build-generated `sw.js`/`build-info.ts` reverted, per convention). **Two real findings, both fixed in-branch:** (1) message ordering — the DB server default timestamp has only second precision, so two messages of one turn tied on `created_at` and ordered randomly; timestamps are now set explicitly in Python (microsecond) on create/append. (2) the full suite caught that chat is no longer read-only — `test_financial_report_tenant_privacy.py`'s `read_without_side_effects` helper failed because a chat turn now persists its thread; the helper now excludes the two persistence tables (with an explicit assertion that each chat persisted exactly 1 conversation + 2 messages and nothing else). Existing-test updates for the new contract: the chat-send source pin (4th arg = thread id), the new-chat slice (sliced to the method body; asserts `currentConversationId = null`), the U14/G4 skeleton search (scoped from the sending block — the new panels reuse the same skeleton). **Honest limits:** the dialect setting drives the brief greeting today (full dialect-aware chat follows with the provider path); the resumed proposal chip is a one-line state chip — Slice 2's full cards replace/augment it at rebase (no Slice 2 code copied; `updateSetting` + opt-out client methods overlap Slice 2's branch and need a one-copy resolution at rebase); a persistence failure returns the answer unpersisted (logged server-side, no conversation id) instead of failing the chat.

## C8 Part 2 — bulk operations endpoints (3A-686) — 2026-11-25 ~07:05 EET (PR pending QA review)

- **What Part 2 ships:** 4 owner-only endpoints in new module `backend/app/bulk_api.py` — `POST /invoices/bulk-void`, `POST /purchase-orders/bulk-cancel`, `POST /customers/bulk-deactivate`, `POST /products/bulk-deactivate` — plus an optional `?ids=` filter on the existing CSV export for bulk export. Each endpoint **orchestrates the existing single-item operation per id** (no financial/lifecycle logic duplicated) and returns per-item results (`succeeded`/`failed` with reasons) instead of failing the batch; cap 100 ids, empty list 422, duplicates de-duplicated. One summary audit event per call (`*.bulk_*`) on top of the per-item events. No bulk financial deletion (3A-686's explicit limit).
- **Sequencing note:** built from main under the owner's no-blocker rule while Part 1 (PR #483) sits at QA (the C3 precedent); the two branches touch the matrix/inventory additively and rebase-union cleanly (Part 1: 106 routes, Part 2: 102 routes, union 110).
- **Validation:** `test_bulk_operations.py` 4/4 (partial failure, limits, staff 403s, export filter); matrix 102 routes; docs in `docs/BULK_OPERATIONS.md`. UI (multi-select in lists) deferred to coordination via بوس with the assistant-execution chat, same as Part 1's screens.

## C8 Part 1 — org structure backend (departments/teams/assignment) — 2026-11-25 ~05:20 EET (PR pending QA review)

- **Source:** Phase 2 plan, Stage C — C8 (org structure + bulk operations, 12h; round 17 + 3A-686). Recorded as a comment on **3A-392** (Linear free-issue cap full — no dedicated issue possible). تقدير: 12 ساعة (whole C8).
- **Inspection:** `Employee.department` is free text only — no Department/Team model existed; memberships had no org assignment either. The org model is greenfield on top of the existing employee/membership tables.
- **What Part 1 ships:** `Department` (nesting via parent_id, cycle rejected 422) + `Team` (exactly one department) + nullable assignment FKs on `Employee` and `BusinessMembership` (legacy free-text department column untouched) + migration `0014_org_structure` (single Alembic head verified) + 8 endpoints in new module `backend/app/org_api.py` (writes owner-only, reads any member; assignment is full-replace: a team implies its department, nulls clear) + audit events (`department.created/updated`, `org_team.created/updated`, `employee.assigned`, `membership.assigned`) + i18n + filter options + export now 28 entities + matrix 106 routes + `docs/ORG_STRUCTURE.md`.
- **Also in this PR:** the C3 follow-up — the cashbox item in `docs/FINANCIAL_DEPTH_AUDIT.md` flipped from planned to shipped (C3 merged).
- **Deferred explicitly (owner redistribution 2026-11-25 ~03:31):** the UI (multi-select in lists + org screens) follows coordination via بوس with the assistant-execution chat; the API is complete and proven, same pattern as B3's deferred settings screen. Part 2 (bulk endpoints per 3A-686) follows after Part 1 merges.
- **NOT deployed:** no release markers — migration 0014 applies with the next grouped API release (manager-side build command, same as 0012/0013).

## Version + publish-time line (owner rule, 2026-11-25 ~06:19 EET) — 2026-11-25 ~06:25 EET (PR pending QA review)

- **Rule:** the version number and publish time appear prominently as one line — «الإصدار X — نُشر [date & time]» — inside the app AND on the splash, built from the build metadata itself, never hand-written. No release passes review without it.
- **What shipped:** one computed label (`releaseLineLabel` in `app.component.ts`) from `APP_BUILD_INFO` (version + `builtAt`, Cairo-formatted via the existing `buildTimeLabel`), rendered via the new i18n key `ui.m_c8v101` (en: "Version {{version}} — Published {{publishedAt}}"; ar: «الإصدار {{version}} — نُشر {{publishedAt}}») in three places: the splash (replacing the 11px "Build date & time" small print — now 13.5px/600 primary), the desktop sidebar bottom, and the mobile More menu footer.
- **Note:** the team audit actions in C8 Part 1 are named `org_team.*` because `team.*` collides with the `team` translation namespace — same class of collision avoided here by using a `ui.` key.
- **Validation:** frontend suite 810/810 (the splash spec updated to pin the new line + both shell placements); production build + 375px screenshots of the splash and the More menu taken locally. No release markers — ships with the next grouped web release.
## Assistant execution — Slice 1: backend execution foundation (owner order 2026-11-25 ~03:30 EET, via the manager) — 2026-11-25 ~07:xx EET (PR pending coordinator review, then QA)

- **First slice of the executing-assistant build** (design `~/workspace/hasso-assistant-design/DESIGN.md` §5/§7 + `ASSISTANT-BUILD-PLAN.md`): the assistant now executes — but only through proposals. A proposal binds a closed-list action to its exact payload (validated, canonicalized, sha256-hashed, stored server-side, never changed); a sensitive action needs a second approval by a *different* owner, bound to the payload hash, one use, 5 minutes after creation; execution runs through `verdict()` in the executor's own role and dispatches to the existing service/route functions directly (never an HTTP self-call); every execution writes `assistant.action_executed` naming the requester, the approver (or «opt-out waived by owner») and حسو as the channel. Only the requester or the approver may execute. Expiry is derived on read, never lazily written. A failed dispatch does not burn the approval.
- **Models + migration `0015_assistant_execution` (additive, single head):** `AssistantProposal` (business, requester, action, payload JSON, payload_hash, status proposed/approved/executing/executed/expired/rejected, approver, approved_action, approved_at, executed_at, result target, expires_at, created_at) + `AssistantConfirmationOptOut` (business, user, action; unique per triple). Generated SQL reviewed literally (matches the models exactly). **Validated on disposable PostgreSQL 16.2 (UTF8)** — the VM was replaced mid-task (system PG binaries gone, /tmp cleared), so the cluster was built from the `pgserver` wheel's bundled binaries run as `nobody` in `/tmp` (root cannot run postgres; the first cluster defaulted to SQL_ASCII, which made psycopg return text as bytes — recreated UTF8): `alembic upgrade head` (head = `0015_assistant_execution`), `alembic check` clean («No new upgrade operations detected»), both tables + FKs (ON DELETE CASCADE) + indexes + unique constraint + status check constraint verified by `\d`/`pg_constraint`, `alembic downgrade 0013_cashbox` (0 `assistant_%` tables left), re-upgrade to head. Cluster stopped and all scratch removed. Rollback: downgrade drops both tables.
- **Endpoints (8 new on the assistant router, matrix now 114 routes — corrected 2026-11-25 ~08:20 EET after QA's note: 98 on the pre-rebase base + 8 org endpoints from merged C8 Part 1 + 8 here; the "106" written at build time was true only on the pre-rebase branch):** `POST /proposals`, `GET /proposals/{id}`, `POST /proposals/{id}/approve`, `POST /proposals/{id}/execute`, `POST /proposals/{id}/cancel`, `POST /confirmation-opt-outs`, `DELETE /confirmation-opt-outs/{action}`, `GET /confirmation-opt-outs`. All tenant-scoped via `authorize_membership`; new `ASSISTANT_EXECUTION` rate-limit scope (60/min, per business; ceiling raised in `tests/conftest.py`).
- **Two formal B6 amendments, each with a test:** (a) `invoice.update_draft` joins ALLOWED — the execution path maps `invoice.update` to it only when the target invoice is a draft; an issued invoice stays in the 19. (b) «Don't ask again» opt-out — an owner's stored per-action waiver of the second-approval *question* only, for their own requests; a staff member's money action always needs a live owner approval. Opt-out changes are audited.
- **Dispatch:** every action in the closed list (10 ALLOWED + 19 NEEDS_SECOND_APPROVAL) maps to its existing function, with payload validation per action from the existing Pydantic models. Service-layer targets commit together with the assistant audit + proposal status; route-handler targets commit their own transaction first, then the proposal + audit commit follows. If the second commit fails, the response says the action may already have executed.
- **Honest limits found by the tests:** the invoice PATCH route edits drafts only, so an approved issued-invoice edit fails closed at dispatch with the route's own 422 — the proposal response carries an `execution_note` warning instead of pretending it will succeed. The policy lists `invoice.void` as STAFF, but the void route/service require owner — a staff executor is denied 403 at dispatch (the existing API's own rule, reproduced faithfully); the approval is not consumed.
- **Tests:** policy tests 10/10 (tripwire rewritten: the router exposes exactly chat + the 8 execution routes, each delegating to `app.assistant_execution`, and the module calls `verdict()` in both create and execute paths) + execution lifecycle tests 28/28 (incl. the new direct execution-claim test) + route matrix 3/3. **Full backend suite at closeout, after the rebase + review fix: 593 passed, 15 skipped, 0 failed** (63.01s). Two closeout findings, both fixed/documented honestly: (1) one full-suite run failed `test_payroll_expense_visibility_…` — NOT this slice: httpx 0.28.1 parses the runtime's `NO_PROXY` IPv6 entries when the chat endpoint constructs `AsyncClient`; the test passes with the proxy env vars unset, and the chat code is untouched by this slice. (2) my own hash test flaked once under full-suite load (SQLite `now()` second-granularity vs the Python-computed expiry landing in the next second) — the assertion window is now ±1s around 5 minutes, and the suite passes twice after the fix. Chat endpoint behavior unchanged (refusal test still passes).
- **NOT deployed:** no release markers — migration 0014 applies with the next grouped API release (manager-side build command, same as 0012/0013). Production application additionally waits on the Phase 2 freeze + QA gate per the owner's 2026-11-25 phase-freeze rule. No Linear issue — the free-issue cap is full; recorded on **3A-392** + this ledger.
- **Coordinator review fix (2026-11-25 ~07:25 EET, before the PR):** two findings, both fixed in this branch. (1) **Double-execution race:** two concurrent `/execute` calls could both pass the status check and dispatch (route-handler targets commit their own transaction, so a row lock alone does not hold) — an expense/notification/stock action could post twice. Fixed with an atomic execution claim: `UPDATE ... SET status='executing' WHERE status IN ('proposed','approved')` committed before dispatch (a second claimer gets 409); a failed dispatch rolls back partial service writes first, then releases the claim back to the pre-execution status, so the approval is still not burned. Status list gains `executing` (model + migration check constraint). Covered by the existing `test_failed_dispatch_does_not_burn_approval` (GET must show `approved` after failure) + a new direct claim test. (2) **Migration re-chain on rebase:** C8 Part 1 (merged as #483) took revision `0014` first with the same `down_revision` (`0013_cashbox`), so this branch had a second Alembic head. Re-chained to `0015_assistant_execution` ← `0014_org_structure`; single head re-verified after the rebase.
- **Next in the queue:** Slice 2 — frontend execution UI (proposal card, second-confirmation card with 5-minute countdown + «متعرضش تاني», execution result with record link, refusal card, fixed «⛔ وقف» button, B7 suggestions, mic, version line in the assistant footer).

## UI repair round — production global-CSS outage + full 375px sweep (owner order via the manager) — 2026-11-25 ~05:20 EET (PR pending manager + QA review)

- **Root cause (proven, supersedes the hotfix section's stale-cache theory below):** the ENTIRE global CSS bundle (`styles.css` + `design-system.css`) never applied in production in any modern browser. Angular's `inlineCritical` pattern delivered it as `<link rel="stylesheet" media="print" onload="this.media='all'">`; the CSP in `frontend/vercel.json` allowlists that inline handler by a single `'unsafe-hashes'` hash written 2026-11-22 (3A-364) for the handler string generated then. The current build's handler hashes differently (verified arithmetically), so browsers block the handler, the link stays `media="print"` forever, and only component-scoped styles (injected inline) ever applied — the "half-dressed" app the owner saw on every screen. A fresh-profile vs service-worker-active Puppeteer comparison was byte-identical, which kills the stale-SW-cache theory recorded in the hotfix section below; that section's four hardening fixes are kept (cherry-picked from PR #481) as defense-in-depth.
- **Fix:** production `optimization.styles.inlineCritical` is now `false` in `frontend/angular.json` (scripts + minify + fonts optimization unchanged) — the bundle ships as a plain stylesheet link, a delivery path no CSP hash pairing can break. A regression spec (`global-css-delivery.spec.ts`) pins this so the failure class cannot silently return.
- **Full 375px audit first (19 sections, before/after screenshots in the design workspace):** every screen re-checked on the fixed build. Results: skip link hidden on all 19 (absolute + clip); home action cards uniform, staircase gone; all record tables render as labeled cards on phones (suppliers/payments/expenses/tax/employees/operating result); Employees off-viewport shift (document 730px wide) gone; Tax report button stretch gone; Notifications form label overlap gone; Data Integrity heading overlap gone.
- **Dock slimming (owner: dock too tall):** 94px live → **68px** measured (52px tab + 5px padding, geometry pinned in the design-system layer so component rules cannot re-inflate it; the old 20px mystery padding came from cascade layers now overridden decisively). More-menu bottom offset re-derived: 68 + 8 lift + 5 gap = **81px** at both widths (spec pins updated with the arithmetic).
- **Owner's horizontal-buttons rule applied:** products + customers toolbars — add/export/import now sit side by side in one row (`.record-tools-row`); when the row cannot fit all three at 375px the import disclosure wraps as a compact button (never a full-width vertical stack), and its panel opens as a full-row overlay. Invoices: export CSV + compact-table toggle now share one row (they are flex children of `.invoice-list-actions` — the two stacked full-width rows came from `width:100%` pins in two later ≤760 blocks, both corrected). Suppliers: the filter toggle is back to its 44px square (a global `.list-tools button{width:100%}` rule was stretching it; filter-bar buttons are now excluded).
- **Search placeholders (owner: full sentence visible):** at ≤760px the shared search field uses a 12.5px placeholder and only spends the 42px clear-button end-padding while text is actually present (`:placeholder-shown`), so long placeholders (e.g. suppliers «ابحث بالاسم أو البريد أو الهاتف أو العنوان») fit; the customers bespoke search placeholder is 12px with a tighter search button.
- **Assistant composer (was covered ~26px by the dock):** the sticky chat form now offsets by `--aba-dock-offset` (84px at ≤760, 8px while the keyboard is open and the dock is hidden) — spec pin updated to the new expression.
- **Validation:** frontend suite **809/809** (plus the new guard spec; two design-pin specs updated deliberately — menu offset arithmetic and the chat-form offset expression). Local 375px verification of the production build across all 19 screens: no horizontal overflow anywhere, dock 68px on every screen. Known harness artifact: under the local request-interception harness a few lazy defer chunks intermittently fail with module-MIME errors (no matching network failure; the same screens render on the live site and rendered in earlier local rounds) — the assistant composer clearance is therefore to be confirmed on this PR's Vercel preview before merge.
- **NOT deployed:** no `[release-web]`/`[release-api]` markers — merging is held for the manager + QA quality gate (375px before/after per screen), and the batched re-deploy (this round + B7/C2) is the manager's call. Recorded on **3A-392** (Linear free-issue cap full).

## Hotfix — home-screen mobile layout defects (owner order via the manager) — 2026-11-25 ~03:22 EET (PR pending QA review)

- **Owner saw the live home screen himself and objected** to three display defects (not design choices): (1) the dashboard quick-action cards render broken — text overflowing/clipped, cards stacking outside their bounds; (2) the "skip to main content" link is visible at the top of the page — it must be visually hidden and appear only on focus; (3) the "notes on the indicators" (dashboard trust note) heading is clipped above the bottom navigation dock. Recorded as a comment on **3A-392** (a dedicated issue could not be created — the Linear free-issue cap is full again; flagged to the manager). تقدير: 2 ساعة.
- **Investigation:** the live build (1.17.0) and HEAD carry identical CSS for all three areas, and a local production build rendered correctly at 375px and 360px in a modern Chromium (measured: skip link hidden above the viewport, action cards 65–81px with no overlap, trust note clear of the dock) — the rendering on the owner's device degrades the current techniques (transform + logical-property hiding for the skip link; grid/flex card layout; the design-system runway). A second, independent check of the LIVE site in a fresh cloud browser (desktop width) reproduced the same three breakages, while the live styles bundle itself was verified byte-intact (same hash as a local build, all rules present) — the pattern points to already-installed clients being served stale styles by their service-worker caches rather than to the shipped CSS. The fix therefore hardens the three spots to techniques that hold even when those features are dropped, rather than changing any design; the grouped release's version bump also rotates the SW CACHE_NAME, which forces installed clients onto the fresh shell.
- **Fixes:** skip link — the hidden state is now the clip-based visually-hidden pattern (1px box + overflow hidden + clip-path) with a physical `top` fallback, and the pill is restored on `:focus` (design-system.css). Dashboard actions — `width: 100%` is explicit on `.dashboard-action` and the copy title/description are `display: block`, so the card stacks correctly even if the grid/flex treatment is lost (styles.css). `text-size-adjust: 100%` on `body` stops mobile font boosting from inflating card text (styles.css). The mobile `.main` bottom padding in app.component.css now matches the design-system runway (132px + safe-area) so the final content clears the dock even without the design-system layer.
- **Validation:** frontend suite 809/809; production build verified in a real browser at 375px (and 360px) with demo data — skip link measures 2x2px (hidden) and appears as a 188x44 pill on focus; the four action cards stack full-width with no overlap or clipped text; the trust note renders complete and clears the dock at the scroll bottom.
- **NOT deployed:** no release markers — the fix reaches production with the next grouped batch, per the owner's grouped-publish rule.

## Phase 2 — C3: cashbox for centres (Linear 3A-727) — 2026-11-25 ~02:20 EET (PR pending QA review)

- **Eleventh Phase 2 execution task — second in Stage C** («فيز 2 — C3: الخزنة (صندوق النقدية للمراكز)», تقدير: 10 ساعات, In Progress). **Started while C2's PR #479 waits on QA review, per the owner's no-standing-on-a-blocker rule (2026-11-25 ~02:17 EET): a task blocked on an external step continues with the next task in the sequence.** This branch is therefore based on main `6b803be` (pre-C2); the C2/C3 overlap was limited to additive rows in the matrix, the route inventory and TASKS.md, and reconciled by rebasing onto C2's merge (only TASKS.md conflicted; the code files unioned cleanly).
- **Inspection (prep file `~/workspace/aiba-phase2-plan/c3-prep.md`):** zero cashbox code existed — a greenfield build on verified pieces (Expense/Payment money patterns, audit events, the B3 export).
- **Model + migration `0013_cashbox` (additive, single Alembic head verified):** `CashboxEntry` (kind opening/deposit/withdrawal, amount > 0, currency, reason, recorded_by) + `CashboxClosing` (closed_date, expected/counted/variance, handed_by/received_by handover receipt, unique per business+currency+day). **The balance is computed from signed entries, never stored.**
- **Endpoints (5 new, matrix now 98 routes after the union with C2):** `POST /cashbox/entries` (any member — the expenses/payments pattern; a withdrawal larger than the balance is rejected 422), `GET /cashbox/balance`, `GET /cashbox/entries`, `POST /cashbox/close` (**owner-only** — the close is the control point; variance = counted − expected, recorded never hidden), `GET /cashbox/closings`. Every movement + the close writes an audit event (`cashbox.opened/deposit/withdrawal/closed`, labels + filters added). Entries are append-only — a mistake is corrected by a counter-entry, never an edit.
- **Export:** cashbox entries + closings join the B3 full export (24 → 26 entities); the purge derives its order from metadata, so the new tables are covered by construction.
- **Docs:** `docs/CASHBOX.md` (semantics, roles, the daily close). The cashbox row in `docs/FINANCIAL_DEPTH_AUDIT.md` flips to shipped when C2 merges (that file lives on the C2 branch — deliberately untouched here).
- **Two bugs found by the new tests and fixed:** AuditEvent.target_id is a string column (raw UUID → SQLite binding 500); WorkflowError has no global handler (raised directly → 500; the endpoints now raise HTTPException 422 directly, the module's direct-endpoint pattern).
- **NOT deployed:** no release markers — migration 0013 applies with the next grouped API release (manager-side build command, same as 0012).
- **Next in the queue:** C4 (T45 customer orders/delivery — 14h) is **gated on the delivery-model decision (plan decision point 8, manager/owner)**; C5 depends on C4. A3/A4 (Stage A leftovers) remain pending plan tasks without issues.

## Phase 2 — C2: financial depth with evidence (Linear 3A-726) — 2026-11-25 ~00:40 EET (PR #479 MERGED `4ab03ab`, 3A-726 CLOSED Done «فعلي: 1 ساعة»)

- **Tenth Phase 2 execution task — first in Stage C, started immediately after B7 closed per the sequencing rule** («فيز 2 — C2: العمق المالي بالأدلة (سد فجوات المشتريات والمبيعات)», تقدير: 14 ساعة, In Progress). C1 stays gated on the owner's T37 decision.
- **Source honesty:** the round-16 audit text itself is not recoverable locally (rounds 1–18 payloads are not on disk; the 3A-694 window covers only the newest 200 comments) — so the audit was rebuilt from the code itself, which is what the task requires: every verdict carries its file/route as evidence.
- **The evidence guide `docs/FINANCIAL_DEPTH_AUDIT.md`:** purchases + sales, column by column, against the NMS anchor (1,200 EGP/month/centre). **Shipped:** PO lifecycle + receipt idempotency, supplier directory, invoice cycle, payments + allocations, credit notes, sales returns, receivables aging, tax summary, data integrity. **Partial:** recurring schedules (stored, never executed — `next_run_at` only orders the list), pricing rules (stored, never applied — zero references outside creation + export), profit-loss (revenue − expenses; purchases/COGS absent). **Missing:** supplier bills, supplier payments, purchase returns, inventory valuation/COGS — the purchasing module's own docstring states the first four (`purchasing_api.py:4`).
- **Gap closed in C2:** payables visibility — new `GET /reports/payables-aging` (per supplier + currency: ordered/received/outstanding; outstanding equals received totals until supplier payments exist, stated in the response). Matrix now 93 routes.
- **Gaps NOT closed (documented with owners, not hidden):** supplier bills + payments (financial semantics — owner-gated like T37); purchase returns (C5/C4 by the stock-movement contract); recurring execution (D2 — needs a scheduler); pricing-rule application (changes invoice totals — owner decision under the batch constants); valuation/COGS (needs a valuation policy first); cashbox (C3, next in the queue).
- **NOT deployed:** no release markers — the report reaches production with the next grouped API release.
- **Next in the queue (prepared):** C3 (cashbox — 10h) — issue **3A-727**; it started under the owner's no-standing-on-a-blocker rule while C2 was in QA review — its checkpoint is the section above.

## Phase 2 — B7: conversational setup with financial-numbers guard (Linear 3A-725) — 2026-11-24 ~23:40 EET (PR #478 MERGED `6b803be`, 3A-725 CLOSED Done «فعلي: 1 ساعة»)

- **Ninth Phase 2 execution task, started immediately after B6 closed per the sequencing rule** («فيز 2 — B7: إعداد حسو بالمحادثة مع حارس الأرقام المالية», تقدير: 10 ساعات, In Progress).
- **Honest starting point (verified from the code):** settings are a free-form key/value store (`BusinessSetting`); no code consumes setting values today, and there is no settings screen in the app yet (the B3 deferral to Stage E stands). B7 builds the proposal + guard + rollback contract on the backend.
- **Proposals `backend/app/assistant_settings.py`:** the chat endpoint may return up to 3 validated setting suggestions (`setting_key`, `current_value`, `proposed_value`, `is_financial`, `requires_confirmation`, `reason`). Keys validated with the PUT endpoint's rule (secret-like keys dropped); duplicates and extras dropped; the answer is never failed by a bad suggestion. The assistant never applies anything — application stays the user's explicit act through the owner-only PUT.
- **Financial-numbers guard:** keys naming a financial number (tax/VAT/rate/price/discount/currency/amount/fee/commission/salary/payroll/charge/cost) are flagged `requires_confirmation: true` — they never change without explicit confirmation, enforced on the backend, not by the model's goodwill.
- **One-tap rollback:** every proposal carries its previous value; restoring is a PUT, and removing a key a proposal created is the new owner-only `DELETE /settings/{setting_key}` (audited `setting.deleted`, key only) — matrix now 92 routes.
- **Docs:** `docs/CONVERSATIONAL_SETUP.md` (the flow, the guard, what the assistant cannot do, the settings surface honestly).
- **NOT deployed:** no release markers — the settings screen itself is still deferred to Stage E; the DELETE endpoint reaches production with the next grouped API release.
- **Next in the queue:** Stage C opens after Stage B closes — C1 (double-entry T44) is **gated on the owner's T37 decision** (plan decision point 1); C2 (financial-depth build-out — 14h) — **3A-726** started immediately after B7 closed per the sequencing rule; its checkpoint is the section above.

## Phase 2 — B6: assistant write-governance + second approval + role-bounded execution + computer-use policy (Linear 3A-724) — 2026-11-24 ~23:10 EET (PR #477 MERGED `c1a05b1`, 3A-724 CLOSED Done «فعلي: 1 ساعة»)

- **Eighth Phase 2 execution task, started immediately after B5 closed per the sequencing rule** («فيز 2 — B6: حوكمة تنفيذ المساعد + موافقة ثانية + تنفيذ محكوم بالدور + سياسة computer-use», تقدير: 14 ساعة, In Progress).
- **Honest starting point (verified from the code):** the assistant executes NOTHING today — one endpoint (`POST …/assistant/chat`, Q&A only), no tool calls, no write path. The API as a whole has 50 write endpoints (34 POST + 8 PATCH + 2 PUT + 6 DELETE), all classified in the governance doc.
- **Policy as code `backend/app/assistant_write_policy.py`:** the closed list — 9 ALLOWED actions (drafts + directory records, caller's role, no second approval) + 19 NEEDS_SECOND_APPROVAL actions (money-posting / commitment / blast-radius; the approval flow does not exist yet, so they cannot execute today either) + everything else FORBIDDEN by default (every DELETE, membership/role/platform, settings, business/account deletion, employees). `verdict()` enforces the caller's role (STAFF can never execute an OWNER-only write) and the second approval; `is_forbidden()` / `requires_second_approval()` classify any action.
- **Tripwire test:** the assistant router exposes only `POST /chat` — adding an execution endpoint fails the suite until it is routed through the policy.
- **Docs `docs/ASSISTANT_WRITE_GOVERNANCE.md`:** the full matrix (all 50 write endpoints classified), the second-approval design (propose → owner confirms an approval token bound to the exact payload → execute with an audit event naming asker + approver; payroll SoD is the precedent), and the computer-use policy — NOT permitted (no browser/OS control, no screenshots, no credential access; zero footprint in the code today; any future proposal is an owner decision).
- **NOT deployed:** no release markers — policy + tests + docs only; no execution path exists or is built in this task.
- **Next in the queue:** B7 (conversational setup with financial-numbers guard — 10h) — **3A-725** started immediately after B6 closed per the sequencing rule; its checkpoint is the section above.

## Phase 2 — B5: page integrity + audit-log anomaly (Linear 3A-723) — 2026-11-24 ~22:05 EET (PR #476 MERGED `5a870ed`, 3A-723 CLOSED Done «فعلي: 1 ساعة»)

- **Seventh Phase 2 execution task, started immediately after B4 closed per the sequencing rule** («فيز 2 — B5: سلامة الصفحة + كشف الشذوذ في سجل التدقيق», تقدير: 10 ساعات, In Progress).
- **Page integrity:** the live page's script inventory read from production (web 1.17.0): 2 same-origin hashed bundles + 1 inline bootstrap script pinned by a CSP sha256 hash, zero third-party scripts. The smoke gains flow `web-scripts` (11 flows now): fails on any third-party script, any unhashed bundle, any inline script not pinned by the CSP, a missing CSP, or `'unsafe-inline'`/wildcard in script-src; fetches each script src (HTTP 200 required); orphan CSP hashes are informational notes, not failures.
- **Finding — one stale CSP hash:** the served CSP carried a second sha256 token matching no inline script on the page (leftover from a removed script). Harmless, removed from `frontend/vercel.json` in this PR; the tightening lands with the next grouped web release.
- **Anomaly detection:** pure rules in `backend/app/audit_anomaly.py` (R1 destructive burst ≥3/10min, R2 mass export ≥3/60min, R3 off-hours per business timezone, R4 one actor in ≥3 businesses/60min, R5 settings churn ≥10/60min) + `scripts/audit_anomaly_report.py` (DATABASE_URL, never production directly; exit 0 on a produced report). Honest limit documented: denied requests write no AuditEvent, so repeated denials are invisible to the detector (platform security logs only).
- **Docs:** `docs/PAGE_INTEGRITY_AND_ANOMALY.md` (live inventory + CSP finding + smoke flow + rules + weekly / pre-release review cadence).
- **NOT deployed:** no release markers — the vercel.json tightening reaches production with the next grouped web release; the anomaly report is a manager-side weekly run.
- **Next in the queue:** B6 (assistant write-governance + role-bounded execution + computer-use policy — 14h) — **3A-724** started immediately after B5 closed per the sequencing rule; its checkpoint is the section above.

## Phase 2 — B4: privacy promise + who-sees-what review + ZDR/sovereignty (Linear 3A-722) — 2026-11-24 ~21:17 EET (PR #475 MERGED `61ffb76`, 3A-722 CLOSED Done «فعلي: 1 ساعة»)

- **Sixth Phase 2 execution task, started immediately after B3 closed per the sequencing rule** («فيز 2 — B4: وعد الخصوصية + مراجعة «من يرى ماذا» + عدم الاحتفاظ وسيادة البيانات», تقدير: 12 ساعة, In Progress).
- **Promise `docs/PRIVACY_PROMISE.md`:** final publishable text (Arabic + English) — only claims the code proves: never sold/shared/used to train; platform team sees workspace metadata only; the assistant reads at most 20 issued invoices + 20 expenses per question and stores nothing; full export + real deletion; the demo account stated as a public-by-design exception. Publication itself is the owner's «انشر» decision — this task prepares text + proof, it does not publish.
- **Review `docs/PRIVACY_REVIEW.md`:** the who-sees-what map read from the code (roles × data classes) + the assistant's per-question data flow (bounded 20+20, role-filtered expenses, client-supplied history, nothing persisted server-side) + the third-party table (Firebase identity only; Neon is the DB; Vercel hosts; Sentry no-PII; provider gets per-question records only; demo limiter stores a hash, not the raw IP) + the ZDR/sovereignty position (no copies outside the business DB; sovereignty partial — third-party managed services) + the promise-vs-code check table.
- **Gaps tracked, not hidden:** GAP-1 provider retention terms unverified (manager — verify before any marketing ZDR claim); GAP-2 data residency not pinned (manager — Neon + Vercel regions into ENVIRONMENT_PARITY.md); GAP-3 demo boundary (already handled in the promise text).
- **NOT deployed:** no release markers — docs only; no production deploy in this task.
- **Next in the queue:** B5 (Page Integrity + audit-log anomaly — 10h) — **3A-723** started immediately after B4 closed per the sequencing rule; its checkpoint is the section above.

## Phase 2 — B3: account/business deletion + verifiable full export (Linear 3A-721) — 2026-11-24 ~20:35 EET (PR #474 MERGED `74840de`, 3A-721 CLOSED Done «فعلي: 1 ساعة»)

- **Fifth Phase 2 execution task, started immediately after B2 closed per the sequencing rule** («فيز 2 — B3: حذف الحساب/النشاط + تصدير البيانات الكامل القابل للتحقق», تقدير: 14 ساعة, In Progress).
- **Business deletion (soft, immediate, audited):** `DELETE /businesses/{id}` — owner only + typed name confirmation (422 on mismatch); flips `is_active=False` + stamps the new `deleted_at` column (migration `0012_business_deleted_at`, single Alembic head) and writes `business.deleted`. Access ends at once everywhere because `authorize_membership` already requires an active business (workspace, API, extended routes, assistant).
- **Verifiable full export («بياناتك ليك»):** `GET /businesses/{id}/export` — owner only; `app/business_export.py` returns every business-scoped entity + a manifest (per-entity counts + SHA-256 over the canonical data section, recomputable by the owner); audited `business.exported`. Excluded deliberately: idempotency tables, demo counters, platform tables (documented).
- **Account deletion:** `DELETE /me` — 409 while the caller is the only owner of an active business (blocking businesses named); identity-provider user deleted FIRST (provider failure = 502, nothing changes), then memberships removed with an `account.deleted` audit event per business.
- **Purge:** `scripts/purge_deleted_businesses.py` — hard-deletes businesses past the retention window (default 30 days, `PURGE_RETENTION_DAYS`), children first in FK order derived from the model metadata, one business per transaction, `--dry-run`, fails closed without DATABASE_URL. Policy in `docs/RETENTION_AND_DELETION.md` (incl. the operator restore path inside the window).
- **Proof:** new `test_business_deletion_export.py` (5 tests) + purge tests (3) + matrix rows for both business routes (91 routes; `/me` excluded as non-business-scoped with dedicated coverage). Backend 518 passed locally, frontend green, Ruff zero. Audit labels + filters added for the three new actions.
- **Deferred, explicitly:** the settings-screen UI for export/delete (buttons + confirm dialog in the app shell) — the API is complete; the UI hook belongs with the experience-stage work and is flagged to the manager rather than rushed into the shell.
- **NOT deployed:** no release markers — reaches production with the next grouped API release, which must apply migration 0012 (manager's build command) as part of that release.
- **Next in the queue:** B4 (privacy promise + review + zero-data-retention/sovereignty — 12h) — **3A-722** started immediately after B3 closed per the sequencing rule; its checkpoint is the section above.

## Phase 2 — B2: pen-test program (Linear 3A-704) — 2026-11-24 ~20:16 EET (PR #473 MERGED `fe874af`, 3A-704 CLOSED Done «فعلي: 1 ساعة»)

- **Fourth Phase 2 execution task, started immediately after B1 closed per the sequencing rule (manager decision 2026-11-24 ~19:26 EET)** («فيز 2 — B2: برنامج اختبار الاختراق (نطاق + تحضير + تنفيذ داخلي أول)», تقدير: 12 ساعة, In Progress). External execution is an OWNER decision (spend) — not started, not quoted.
- **Program doc `docs/PENTEST_PROGRAM.md`:** scope = B1's 11 threats; rules of engagement (disposable targets only, no production data/accounts, stop conditions, evidence-before-claims, findings become tracked work); internal-round definition + cadence (before each grouped release / after security-relevant changes / at least monthly in Phase 2); external decision pack (scope + what internal rounds cover + quotes missing — manager obtains 2–3 before public launch).
- **Round 1 executed `docs/PENTEST_ROUND_2026-11-24.md`:** gitleaks working tree + full history (2,010 commits) 0 findings + positive control (realistic fake GitHub PAT caught, rule `github-pat`); pip-audit no known vulnerabilities; npm audit SKIP (sandbox registry policy — CI job is the enforcement); security tests 87 passed / 2 skipped; frontend 809/809; live smoke 10/10 (web 1.17.0 @ `2529a70`, API 1.13.0 divergence stands). **Findings: none.** Working-tree scan first flagged 3 strings in gitignored scratch (stale `frontend/dist` build output + compiled `.pyc` of the fake-token test) — deleted, re-scan 0, config NOT widened for them.
- **Repeatable script `scripts/internal_security_round.sh`:** gitleaks + pip-audit + npm audit + security tests + smoke (--live optional); per-check PASS/FAIL/SKIP, exit non-zero on any FAIL. Validated end-to-end: 4 PASS, 1 SKIP, 0 failures.
- **NOT deployed:** no release markers — docs + a script; no production deploy in this task.
- **Next in the queue:** B3 (account deletion + full export — 14h) — **3A-721** started immediately after B2 closed per the sequencing rule; its checkpoint is the section above.

## Phase 2 — B1: independent security verification + 3A-417 (Linear 3A-703) — 2026-11-24 ~19:40 EET (PR #472 MERGED `2529a70`, 3A-703 CLOSED Done «فعلي: 1 ساعة»)

- **Third Phase 2 execution task, started by manager decision 2026-11-24 ~19:26 EET** («فيز 2 — B1: حملة التحقق الأمني المستقل + خطة اكتمال التحقق الأمني (3A-417)», تقدير: 12 ساعة, In Progress). The manager's sequencing rule from the same decision: sequential Phase 2 tasks now start immediately one after another without waiting for a signal (owner-reserved / irreversible-production steps still stop and ask).
- **3A-417 item 1 — settings audit gap FIXED:** `PUT /settings/{setting_key}` now writes `setting.created`/`setting.updated` AuditEvents in the same transaction (key named, value never copied); frontend labels + audit-workspace filters added; `backend/tests/test_settings_audit_events.py` (2 tests).
- **3A-417 item 2 — owner-positive proof set CONSOLIDATED:** new `test_owner_positive_matrix` fires **every registry route (89/89)** as its owner (platform routes as a configured super admin) requiring 2xx — authorization now proven symmetric with the denial matrix. Findings surfaced: payroll separation of duties is real (409 "approved by a different owner than its creator"); Idempotency-Key headers enforced on stock movements + PO receipts; sales-return approval requires a recorded reason.
- **Campaign record:** `docs/SECURITY_VERIFICATION.md` (11-threat matrix with controls/verification/evidence/verifier per row; live smoke 2026-11-24 ~19:36 EET — security flows PASS, one transient demo-reads transport drop; backend 513 passed locally, frontend 809/809, Ruff zero). Inventory doc updated: both named open items struck through as closed by B1.
- **Still open (honest):** authenticated production smoke with a real account (never run — manager/owner side); external pen test → B2 (owner decision on spend); physical-device/PWA/screen-reader acceptance.
- **NOT deployed:** no release markers — one backend audit-behaviour change + tests + labels + docs; the audit change reaches production with the next grouped release.
- **Next in the queue:** B2 (pen-test program — 12h) — **3A-704** started immediately after B1 closed per the sequencing rule (manager decision 2026-11-24 ~19:26 EET); its checkpoint is the section above.

## Phase 2 — A2: backup/restore/rollback (Linear 3A-702) — 2026-11-24 ~18:56 EET (PR #471 MERGED `7a396a3`, 3A-702 CLOSED Done «فعلي: 1 ساعة»)

- **Second Phase 2 execution task, started by manager decision 2026-11-24 ~18:51 EET** («فيز 2 — A2: النسخ والاسترداد والتراجع», تقدير: 12 ساعة, In Progress). Scope: a backup/restore drill program with RTO/RPO targets + a full rollback runbook + a zero-downtime (expand-only) migration policy.
- **Drill script hardened `scripts/backup-restore-drill.sh`:** prints `DRILL TABLES` (source vs restored user-table count — a mismatch fails the drill) and `DRILL TIMING` (dump/restore/total seconds — the RTO evidence). Test file extended with a stubbed happy path (all 6 drill tests pass: 4 guards + happy path + mismatch case).
- **New docs:** `docs/ROLLBACK_RUNBOOK.md` (triggers, decision + comms, Vercel instant rollback vs revert-merge PR, migration-rollback rule — a code rollback never needs a schema rollback) + `docs/MIGRATION_POLICY.md` (expand → deploy → contract in a later release; no destructive ops; data backfills are separate idempotent migrations; every migration ships with a downgrade script + a rollback note).
- **Drill program `docs/BACKUP_RESTORE_DRILL.md`:** initial targets **RTO 4h / RPO 24h** (stated to be proven by measuring the first drills, not claimed achieved); cadence monthly (disposable) / quarterly (production source, manager-side) / annually (full restore + smoke); pass criteria incl. table-count parity + smoke against the restored DB.
- **Register:** standing rules 6–7 added (rollback recorded the same day; every migration's applied revision recorded with the deploy).
- **Hard boundary, stated honestly:** a production-source drill cannot run from this chat — the production `DATABASE_URL` is a Vercel Sensitive variable, write-only and never readable; the quarterly production drill is a manager-side step with its prerequisites listed in the drill doc. No CI job may receive production secrets.
- **NOT deployed:** no release markers on this PR — tooling + docs only; no production deploy is part of A2.
- **Next in the queue:** B1 (independent security verification + 3A-417 — 12h) — **3A-703** started by manager decision 2026-11-24 ~19:26 EET; its checkpoint is the section above.

## Phase 2 — A1: release-loop closure (Linear 3A-701) — 2026-11-24 ~17:45 EET (PR #470 MERGED `59f57e5`, 3A-701 CLOSED Done «فعلي: 1 ساعة»)

- **First Phase 2 execution task, started by manager decision 2026-11-24 ~16:53 EET** («فيز 2 — A1: إغلاق حلقة الإصدار», تقدير: 12 ساعة, In Progress). Scope: a runnable production smoke procedure + version-chain verification + environment-parity automation.
- **New script `scripts/production_smoke.py`** (stdlib only, no secrets): 10 live flows (web shell + security headers; live web version from served `sw.js`; API `/health`, `/version`, `/readyz`; API docs gated 404; demo session; demo token exchange + demo business read; authenticated customers + invoices reads; synthetic write cycle inside the demo business only — create → read back → delete). Exit 0 only when every flow passes AND repo chain, live web and live API agree; divergence is printed, never hidden.
- **First live run 2026-11-24 ~17:45 EET: 10/10 flows PASS in 17.5s** — web live **1.17.0** at commit `162f7aba920f` (exact main HEAD), API live **1.13.0** (commit unknown). **Verdict FAIL (exit 1) by design: the divergence is real** — the API release is the pending manager step; A1's job is to surface it on every run, not to close it. Customers read back 17 rows; the throwaway was created (201) and deleted (204) — demo data left as found.
- **Transport hardening learned from the run itself:** the first two live attempts crashed on dropped connections (`RemoteDisconnected` on `/version`, `IncompleteRead` on the web shell) — the script now retries transport failures twice and returns status 0 instead of raising, so a smoke run always reaches its verdict. The first demo-session call once took ~116s on a cold serverless instance; that call gets a 180s timeout + retry (recorded in the script header).
- **CI:** new `release-chain` job runs `scripts/production_smoke.py --repo-only` + the 12 smoke unit tests on every PR, gated by `all-checks-passed` (same always-required treatment as `secrets-scan`).
- **Docs:** `docs/RELEASE_EVIDENCE_REGISTER.md` gains the smoke procedure + standing rules 4–5 + a row recording the observed 1.15.0–1.17.0 web deploy and the API divergence; `docs/ENVIRONMENT_PARITY.md` gains the automated-parity section (what the script can and cannot see).
- **Local evidence:** smoke unit tests **12/12** (`tests/test_production_smoke.py`); Ruff clean on the new files; `--repo-only` PASS (chain 1.17.0, 8/8 fields); workflow YAML parses and the new job is in `all-checks-passed`'s needs.
- **NOT deployed:** no release markers on this PR — tooling + docs only; no production deploy is part of A1.
- **Next in the queue:** A2 (backup/restore/rollback — 12h) — **3A-702** started by manager decision 2026-11-24 ~18:51 EET; its checkpoint is the section above.

## Phase 1 closure complete — U12–U23 execution merged (2026-11-24 ~10:25 EET; paperwork PR pending QA review)

- QA (independent review line) merged the full closure stack in order, each verified MERGED with its mergeCommit before closing anything: **PR #466 → `4189fc6`** (batch 1, 3A-698, U21+U22, 1.15.0), **PR #467 → `24779e7`** (batch 2, 3A-699, U12+U16+U14, 1.16.0), **PR #468 → `6b9a696`** (batch 3, 3A-700, U13+U15+U17+U20+U18+U19+U23, 1.17.0). Main head = `6b9a696`. Frontend tests 809/809 at the head; production build succeeds (689.97 kB).
- **The Phase 1 exit criterion's inventory part is now complete**: U00–U24 fully executed. Issues 3A-698/699/700 closed Done, each «فعلي: 1 ساعة» (vs تقدير 5/14/21h — verification found most of the derivation already conforming).
- Closure paperwork (this branch): the manager's criterion-correction section (restored verbatim from the worktree edit — it was lost in a reset during branch setup and re-applied from the captured diff, no wording change) + **Addendum 5** in `docs/PHASE1_CLOSURE_AUDIT.md` (blocker 1 fully resolved; follow-ups recorded, not blockers: U15 mark-read needs a backend batch; U20 structured summary needs a backend change; platform-account / new-account / device / screen-reader acceptance never run).
- **NOT deployed**: no release markers were on any batch PR, so production still serves 1.14.0 web / 1.13.0 API as last verified. The grouped production release of 1.15.0–1.17.0 and the Phase 1 closure announcement are manager decisions.

## Version 1.17.0 candidate — Phase 1 closure batch 3 of 3: U13 team + U17 integrity + U20 platform admin + U18 health + U23 workspace creation (Linear 3A-700) — 2026-11-24 (NOT merged, NOT deployed)

- **Stacked on batch 2** (branch `aiba/closure-u13-u23` on `aiba/closure-u12-u16-u14` / PR #467, candidate 1.16.0); this batch bumps the chain to 1.17.0. Verification-first: U19 needs nothing (all copy via the catalog); U15's search already rides the shared pattern and its read/unread concept needs a backend read flag — out of this presentation batch, recorded on the issue; U23's form was conforming except a missing in-flight guard.
- **U13:** the team view gains the workspace member list (owner-only memberships endpoint, read-only: identity in `<bdi>`, role, join date) beside the invitations; invitations show list-row skeletons during the first load instead of flashing the empty text; invitation emails are bdi-wrapped. New `team.*` keys: members / owner / members_load_error (ar + en).
- **U17:** both integrity tables receive `[loading]` (gated on empty rows) plus a pre-report skeleton pair — the first load no longer shows only a button label swap. Still read-only, no repair action.
- **U18:** the health tab renders two list-row skeletons during its first load.
- **U20:** the platform activity log no longer renders the backend's raw free-text `change_summary` (the U08 anti-pattern) — localized action/target labels only; the structured backend summary is a recorded follow-up, not frontend-fixable. All three admin filter forms adopt the shared filter bar (fold + active-filter summary + clear) while keeping submit-to-server behaviour; the audit submit is renamed Filter → Apply (the bar toggle owns Filter), mirroring U16. The businesses/activity/users tables show list-row skeletons on first load. Role grant/revoke was verified root-only with a required reason — untouched.
- **U23:** `createWorkspace()` gains an in-flight re-entry guard behind the disabled submit.
- **Local evidence:** frontend **809/809** (800 + 9 new in `closure-3a700.spec.ts`; one pre-existing date-range assertion retargeted with a dated 3A-700 comment, no coverage deleted); production build succeeds — Initial total **689.97 kB** (under the ≤690 kB line, margin now thin). NOT RUN: platform admin against a real platform account (the demo account does not expose it), U23 with a genuinely new account, physical device, screen reader.
- **Next:** PR for the QA/review line against the batch-2 branch (stacked). When the whole stack (466 → 467 → this) merges, the Phase 1 exit criterion "the U00–U24 inventory fully executed" is met; the closure paperwork PR (audit addendum + the manager's criterion-correction section) follows.

## Version 1.16.0 candidate — Phase 1 closure batch 2 of 3: U12 payroll + U16 audit log + U14 assistant (Linear 3A-699) — 2026-11-24 (NOT merged, NOT deployed)

- **Stacked on batch 1** (branch `aiba/closure-u12-u16-u14` on `aiba/closure-u21-u22` / PR #466, candidate 1.15.0); this batch bumps the chain to 1.16.0. Scope and verdicts come from the 3A-408 derivation plus a read-only verification pass (`~/workspace/aiba-closure-batch/batch2-verification.md`) — everything already conforming is recorded there and was NOT reworked (U12 currency gluing + bdi wrap + states; U16 localized labels + states; U14 empty/error/duplicate-submit/handoff).
- **U12:** employee search now rides the shared filter bar + search field (the shell pattern); the payroll period filter folds behind the filter button (`foldExtras`) with the active period as the visible summary and a clear that reloads; every payroll row gains a **payslip** action opening a read-only payslip detail (all amounts glued to the currency; the list stays mounted, so filter/scroll survive by construction). Zero payroll calculation/approval/payout change.
- **U16:** the filter panel adopts the shared filter bar in fold mode **keeping submit-to-server behaviour** (the PR #426 design flag is respected — no instant-filter conversion); the apply action is a distinct check button; the bar's details row names the active filter with the same localized labels as the rows; the selects now offer **all 36 mapped actions and 18 targets** (was 23/13) reusing the `audit.*` label keys. The unknown-code raw fallback stays — deliberate, spec-pinned design.
- **U14:** while a reply is on its way, the chat log itself shows a skeleton message bubble (the G4 remainder); the under-log loading state message is removed, its text kept as the bubble's accessible name.
- **Local evidence:** frontend **800/800** (794 + 6 new in `closure-3a699.spec.ts`); production build succeeds; version chain aligned at 1.16.0. NOT RUN: physical device, screen reader.
- **Flag for batch 3 (from the verification pass):** `platform-admin.component.ts` renders `event.change_summary` RAW (the U08 anti-pattern) — U20 scope, batch 3 (3A-700).
- **Next:** PR for the QA/review line against the batch-1 branch (stacked); batch 3 follows.

## Version 1.15.0 candidate — Phase 1 closure batch 1 of 3: U21 sign-in gate + U22 sign-up (Linear 3A-698) — 2026-11-24 (NOT merged, NOT deployed)

- **Order:** manager decision 2026-11-24 ~09:47 EET — the U12–U23 batches execute as AIBA's final Phase 1 closure batches (corrected exit criterion: the U00–U24 register fully implemented), in the 3A-408 derivation order. Batch 1 = U21 + U22 («تقدير: 5 ساعة»). The criterion correction itself is already recorded (3A-367 + a manager addendum to `docs/PHASE1_CLOSURE_AUDIT.md`, carried uncommitted in this worktree for the closure paperwork PR).
- **Board cleanup (same order):** 3A-409 closed Done with evidence (Sentry API sighting 2026-11-23; live security-header set verified by curl 2026-11-24; version chain verified — API 1.13.0, web serving the 1.14.0 build `6c57958`; authenticated production smoke passed: demo login → overview with real content → customers, 17 rows; NOT RUN: physical device, screen reader, staff-role screen). 3A-382 NOT closed — evidence comment posted: Part A executed (same evidence), Part B (T52–T57, 3A-261–266) still all Todo, Part C verified still open in code (`patch_business`, `backend/app/core_features_api.py`, commits with no audit event). Remainder already scoped as Phase 2 plan task A3.
- **U21/U22 changes (presentation only — zero auth-logic change):** the auth card carries the app identity (approved character `identity/loader-character.png` + app title, like the U24 boot card) instead of the lone letter mark; the demo entry is restyled from a teal-blue gradient to a clear outline secondary under the primary submit; an auth failure now renders directly under the form (before the demo entry and mode switch); switching modes goes through `toggleAuthMode()` and clears a stale error from the other mode. Verified already-conforming in the derivation pass: inline field errors beside fields with aria wiring, submit disabled while loading, sign-up as a mode of the same card.
- **Local evidence:** frontend 794/794 (790 + 4 new in `closure-3a698.spec.ts`); production build succeeds. Version chain aligned at 1.15.0 (package.json/lock, pyproject, main.py, release history + ar/en keys, build-info + sw.js regenerated).
- **Next:** PR for the QA/review line (no release markers — production release stays grouped, manager's call). Batches 2 and 3 follow on merge.

## 3A-267 CI failure notifications to Slack — DELIVERY PROVEN (Linear 3A-267) — 2026-11-24 (proof recorded; QA verified and closed Done 2026-11-24 ~04:47 EET, completedAt 2026-11-24T02:47:34Z; closure-audit blocker 6 resolved — see Addendum 4)

- **Proven end to end 2026-11-24 ~04:18 EET.** Controlled failure PR #463 (one intentionally failing frontend spec, closed unmerged, branch deleted): CI run 45311294333 failed (frontend-unit-tests + all-checks-passed); notifier run 45311364833 completed success with «Slack failure notification delivered.» in its log; the alert from bot «3A CI Alerts» is visible in **#ci-alerts** (message 1795486704.759459, https://3a-automation.slack.com/archives/C0CLH2M4MAQ/p1795486704759459) with repo, workflow, branch, failed jobs and run link.
- **What made it work:** Slack app «3A CI Alerts» (A0CL74YFJ75), bot scope `chat:write` only, installed on 3A Automation and a member of #ci-alerts; repo secret `SLACK_BOT_TOKEN` set (value entered only into the GitHub secret field); PR #462 (merged `8848ddf`) pointed `SLACK_CHANNEL_ID` at `C0CLH2M4MAQ` in the workflow and the script fallback. The earlier diagnosis (PR #461) stands: the workflow always ran; it was the missing secret + nonexistent channel that blocked delivery.
- **Status:** proof recorded on 3A-267; the issue itself is left for the QA/review line to verify independently and close.

## Version 1.14.0 candidate — 3A-696 Phase 1 closure batch CLOSED (Linear 3A-696) — 2026-11-24 (merged, NOT deployed)

- **Closed Done 2026-11-24 ~03:00 EET, «فعلي: 1 ساعة»** (vs «تقدير: 10 ساعة»). All three stacked PRs merged by the independent QA/review line and verified via `gh pr view` (state + mergeCommit) before closing: **#457** G1 `29b47c6`, **#458** U03/G5/G2 `5f417c7`, **#459** G7 `9157d37`. Main head `9157d37`, candidate version 1.14.0. Blocker 3 of the Phase 1 closure audit is resolved (Addendum 3 in `docs/PHASE1_CLOSURE_AUDIT.md`).
- **Final evidence:** frontend 790/790; production build Initial total 689.31 kB; no backend changes.
- **Phase 1 still NOT closable** — remaining blockers are decisions, not code: U12–U23 (owner), criterion correction (follows U12–U23), 3A-267 delivery proof (manager), G3 font files (owner, 3A-416).
- **Next:** production release of 1.14.0 stays a manager decision (grouped release discipline); this closeout PR (audit Addendum 3 + this checkpoint) is docs-only, no release markers.

## Version 1.14.0 candidate — 3A-696 Phase 1 closure batch, part 3: G7 scroll preservation (Linear 3A-696) — 2026-11-24 (NOT merged, NOT deployed)

- **Candidate:** branch `aiba/closure-g7-3a-696` stacked on part 2 (`aiba/closure-u03-g2-3a-696`); same 1.14.0 unit, no further version bump. PR #459.
- **G7 remainder (verified):** purchasing and products detail views are separate modes — the list unmounts and back-navigation landed at the top. Customers solved this in T18 Slice U02; this part copies that pattern verbatim (`listScrollY` + save on leaving the list + `requestAnimationFrame` restore on return). Purchasing: `openOrder` saves only under a `mode() === 'list'` guard (save-draft reopen and detail retry do not overwrite), `startCreate` saves, `backToList` restores, `cancelEditor` restores only when landing on the list. Products: `openProduct` saves under the same guard, `backToCatalog` restores. Invoices needed no change — the detail drawer never unmounts the list and restores focus, so preservation holds by construction.
- **Local evidence:** frontend 790/790 (789 + 1 new G7 test in `closure-3a696.spec.ts`); production build Initial total 689.31 kB.
- **Batch state:** all three parts are open as stacked PRs #457 → #458 → #459 for the QA/review line. Closures (issue «فعلي», audit-doc addendum, manager report) follow merge verification per PR, per the review-line lesson.

## Version 1.14.0 candidate — 3A-696 Phase 1 closure batch, part 2: U03 tools + G5 cohesion + G2 icons (Linear 3A-696) — 2026-11-24 (NOT merged, NOT deployed)

- **Candidate:** branch `aiba/closure-u03-g2-3a-696` stacked on part 1 (`aiba/closure-g1-3a-696`); same 1.14.0 unit, no further version bump. PR #458. (Also carries the part-1 class fix: the controls actions row is `.invoice-list-actions`, not `.invoice-actions` — the latter is the invoice-card rule.)
- **U03:** products tools unified on the customers pattern — create disclosure leads with the shared `add` icon + label (new `.products-tool` treatment mirroring `.customers-tool` in the design system), the owner export follows as `secondary products-tool` (it sat before the add, plain), and the import summary gains the shared `import` icon exactly like customers. The inline create form is unchanged.
- **G5:** invoice card amounts (total / allocated / outstanding) now render glued to `currency_code` inside their `<bdi>`, like the drawer and compact table already did; the currency is no longer stranded in the card header meta. Display only.
- **G2:** payments export, reports aging export and platform-admin audit export gain the shared `export` icon (reports workspace imports `AbaIconComponent` now); purchasing's six `pw__primary` actions gain icons from the existing 13-icon set (`add`/`document`/`check`) and become inline-flex icon+label units at 16px. Recorded scoping boundary: form submits elsewhere and record-table row actions stay text (form convention; the table-action API has no icon field).
- **U04 export — closed by evidence, no change:** all three list exports are icon+label secondaries and invoices additionally carries the `.invoice-export` trim (40px vs 44px base) — that trim is the register's «تصغير», applied earlier; icon-only would diverge from the other two exports.
- **Local evidence:** frontend 789/789 (785 + 4 new in `closure-3a696.spec.ts`); production build Initial total 689.31 kB. Three existing assertions retargeted with dated comments (export class alternation, purchasing action regexes); no coverage removed.

## Version 1.14.0 candidate — 3A-696 Phase 1 closure batch, part 1: G1 foldable filter panels (Linear 3A-696) — 2026-11-24 (NOT merged, NOT deployed)

- **Order:** manager's order 2026-11-24 ~02:06 EET (owner noticed the standstill): pull the approved final Phase 1 closure batch and execute now. The batch is blocker 3 of `docs/PHASE1_CLOSURE_AUDIT.md` — the 7 partial register screens (U00/U03/U04/U07/U08/U09/U11) + partial rules G1/G2/G4/G5/G7. One consolidated issue: **3A-696** (estimate 10h, In Progress). Remaining closure blockers are decisions, reported to the manager with evidence: U12–U23 definition (owner), criterion correction U00–U42→U00–U24 (follows that decision), 3A-267 delivery proof (manager's call: authorized test post or a real CI failure), G3 font files (owner, 3A-416 — does not block the batch).
- **Verification first (against main `3a38900`):** DONE with evidence, untouched — U04 compact table + title, U08 detail reorganization + localized activity, U09 warnings/currency separation, G4 loading everywhere named, G5 in purchasing, U07 email wrap, U11 field-width rule, G7 invoices (drawer preserves the list by construction). Confirmed GAPs are the batch scope; the verified table is a comment on 3A-696.
- **Part 1 (this PR, branch `aiba/closure-g1-3a-696`):** `aba-filter-bar` gains opt-in `foldExtras` — the projected filter controls fold behind the icon button (`panelOpen`; `aria-expanded`/`aria-controls` point at the panel via `toggleExpanded()`/`toggleControlsId()`), while the details row keeps auto-revealing so the current filter stays visible; default off = zero behaviour change for existing callers. Applied: invoices (status chips + customer select move into one `.invoice-filter-panel` inside the bar; export/density/load-more move into a trailing `.invoice-list-actions` row), inventory movement ledger (`[foldExtras]="true"` — the 3-select grid folds), purchasing (no filter bar existed: the workspace adopts the bar with structured status + supplier filters folded behind the toggle; `filteredOrders` applies them over the free-text search; new i18n keys `purchasingWorkspace.allStatuses/allSuppliers`). Version chain to **1.14.0** (package/lock/pyproject/main.py/release-guide + `v1140` i18n keys + regenerated build-info/sw.js).
- **Next:** part 2 (U03 toolbar unification, U04 export shrink, G5 invoice-card currency cohesion, G2 icons) and part 3 (G7 scroll save/restore for purchasing + products), stacked on this branch's PR.

## Version 1.13.0 DEPLOYED — 3A-650 part B + Phase 1 closure audit (Linear 3A-650 / 3A-367) — 2026-11-23 (MERGED to main, DEPLOYED live)

- **Part B (release):** PR #451 (`[release-api]`, merge `b721905`) merged 2026-11-23 ~17:50 EET; Vercel deployed API **and** web from the same merge (the web's Ignore Build Step also built it). Live verification ~17:56–18:00 EET: API `/version` **1.13.0** / commit `b721905`; `/docs`, `/openapi.json`, `/redoc` all **404** (docs gating live for the first time); `/health` 200, `/readyz` 200; web `sw.js` `CACHE_NAME = 'aba-shell-v1.13.0-b721905132bc'`, 200, full security headers live. Before the deploy the API reported 1.7.1 / `adbb4cd` with `/docs` 200. Register row updated in PR #452.
- **Still pending (manager steps):** `SENTRY_DSN` on the Vercel API project (Muse's Vercel connection has no team scope — 403, no authorize tool, no CLI auth) and migration 0011 (needs production `DATABASE_URL`). Both reported to the manager 2026-11-23 17:42 EET with the exact actions.
- **Closure batch (approved 17:42 EET, 8h estimate; actual ~2h):** (1) post-release verification — done above, plus the web-correction (the earlier "web not deployed" note was disproven by the live `sw.js` check and corrected in PR #452); (2) 3A-267 — configuration verified sound, delivery **unproven** (last 40 CI runs: 38 success / 2 cancelled / 0 failures, so the notifier legitimately skipped every time; closing it needs a real failure or an authorized test post); (3) 3A-367 exit-criteria audit — `docs/PHASE1_CLOSURE_AUDIT.md` (PR #453): **Phase 1 NOT closable yet** — criterion 1 unmet (register covers U00–U24, not U00–U42; 7 screens partial; U12–U23 undefined), criterion 2 partial (web Sentry + UptimeRobot live; API Sentry not activated), criterion 3 unmet (round-2 items 5/8/9/10-partial + 3A-267). Complete blockers list (6 items) is in the audit doc.
- **Next:** the 6 blockers are manager/owner items (U12–U23 definition, criterion correction, 7 partial screens batch, SENTRY_DSN, migration 0011, 3A-267 proof). No new execution starts from this chat until the manager distributes.
- **Closure (2026-11-23 ~19:23 EET):** the closure batch's three PRs are all merged and verified — #452 register (98e00cb), #453 closure audit (412157f), #454 release-time migration step (1d5e0ca); main head is 1d5e0ca. The fetch-depth fix in #454 also repaired a real CI defect (backend-accounting's shallow checkout couldn't diff the PR base after update-branch — `fatal: bad object 412157f`). **Still open, manager's step:** the one-time Vercel dashboard change (prepend `python scripts/apply_migrations.py &&` to the API project's Build Command) — until then migration 0011 is unapplied and the next deploy won't apply it. Sentry test event confirmation (dashboard check) is also still the manager's. Phase 2 thinking round of 2026-11-23 ~19:20 posted 5 new planning items as comments on 3A-694 (model cost routing; provider sovereignty + ZDR canary; durable execution Workflow SDK 5 vs Aureon; long video + Reels sequences; model lifecycle policy) — planning only, manager distributes.
- **Part B closeout (2026-11-23 ~20:55 EET):** the manager executed his Vercel step — the API project's Build Command now runs `python scripts/apply_migrations.py`, and production was redeployed from main head `bb4553c` via a clean CLI deploy (deployment `d3i34s2zg`). **Migration 0011 is APPLIED** (build log: upgrade `0010 -> 0011`, `0011_report_indexes (head)`, "database is at head"; 0010 applied in the same run). Discovery: GitHub-triggered deployments after merges #452–#455 were being cancelled seconds after starting — that is why production had stayed at `b721905`. Re-verified live ~20:57 EET: API `/version` 1.13.0/production (commit field "unknown" — CLI deploy without Git metadata; code is exactly `bb4553c`), `/health` 200, `/readyz` ready, `/docs` 404 (intended); web `sw.js` fingerprint `aba-shell-v1.13.0-bb4553cb2894`. **Part B fully closed ~20:56 EET:** the Sentry dashboard sighting is confirmed — test event `a9b3e95e98dc4330bd2d4d20f857ef4b` is the latest event of aiba-api issue **AIBA-API-1** (2026-11-23T16:05:03Z, environment production, exact ID match; Sentry grouped it with the 3A-327 test event under the same issue). Of the closure audit's 6 blockers, #4 (Sentry) and #5 (migration 0011) are now resolved; remaining: #1 U12–U23 owner definition, #2 criterion correction, #3 the 7-partial-screens batch, #6 3A-267 delivery proof. A second Phase 2 thinking round (~20:35 EET) posted 5 more planning items on 3A-694 (selling to accounting offices; Egyptian e-invoicing path; "your data is never read" privacy promise; 3A community on Threads; launch-content readiness bank) — planning only.

## Version 1.13.0 candidate — 3A-650 section 1, part E: SW update flow + visual-regression harness + environment parity (Linear 3A-650 / 3A-445) — 2026-11-23 (same candidate as part A, NOT merged, NOT deployed)

- **Candidate:** branch `aiba/fix-e-sw-visual-parity-3a-650` stacked on part D (`aiba/fix-d-report-indexes-3a-650`); same 1.13.0 unit, no further version bump.
- **SW update flow:** the update notice (shown on `controllerchange` after the new worker claims the page) had no dismissal — it sat for the whole session, and on a day of grouped merges it reappeared at every visit, which is what the review observed as "persistent". The flow itself (skipWaiting + clients.claim + network-first navigations) is sound. Fix: a «Review later» dismiss action (existing i18n key `ui.m_1gc2kb4`) hiding the notice for the session — safe because the new worker already controls the page, so dismissing only defers the reload — plus a `registration.update()` check whenever the tab becomes visible again, so long-lived tabs learn about newer workers without a full load. Pinned by `frontend/src/app/sw-update-3a650.spec.ts` (2 tests).
- **Visual-regression harness:** `frontend/tools/visual-regression/` — `capture.mjs` serves the production build with the exact vercel.json headers and screenshots login (ar/en × mobile, ar × desktop); `compare.mjs` diffs two runs with a built-in PNG decoder (no new dependencies; playwright-core is a documented `--no-save` tooling install, never a runtime dep). Proven live in this part: two captures of the same build compare at 0.000% changed on all three surfaces (exit 0), and a deliberately swapped screenshot compares at 15.06% (exit 1). Baselines are reviewer-kept, not committed (root .gitignore covers `runs/`); the harness is deliberately not a CI gate — see its README for the policy and limits (unauthenticated surfaces only).
- **Environment parity:** `docs/ENVIRONMENT_PARITY.md` — the standing checklist born from the review's web/API divergence finding: version-chain agreement (web vs API, not just repo-internal), live header check, docs gating, monitoring evidence, migration application state, and rate-limit configuration — plus the legitimate differences that are not drift.
- **Local evidence:** frontend 784/784 (782 + 2 new); backend 508 passed / 14 skipped (unchanged); production build Initial total 687.92 kB.

## Version 1.13.0 candidate — 3A-650 section 1, part D: report aggregation indexes (Linear 3A-650 / 3A-445) — 2026-11-23 (same candidate as part A, NOT merged, NOT deployed)

- **Candidate:** branch `aiba/fix-d-report-indexes-3a-650` stacked on part C (`aiba/fix-c-rate-limit-3a-650`); same 1.13.0 unit, no further version bump.
- **Investigation verdict (honest):** the profit-loss and tax-summary endpoints already aggregate in SQL (three GROUP BY queries; the frontend makes one call) — there is no Python row-iteration to fix. What was missing is index support: **expenses had no business index at all**, so every report aggregation scanned all tenants' expenses; invoices were reachable only via the (business_id, invoice_number) unique index; sales returns had no (business, status) index. At today's demo data volume the queries are milliseconds even unindexed — the ~10 s observed on the live demo during the review is consistent with serverless cold start + database compute resume after idle, which is platform behaviour, not the calculation. These indexes fix the growth curve, not the cold start; nobody should claim the 10 s is "fixed" by this part.
- **Change (calculation-neutral):** three indexes in the models + Alembic migration `0011_report_indexes` (down_revision `0010_stock_movement_idem`): `ix_invoices_business_status_issue_date` (business_id, status, issue_date), `ix_expenses_business_incurred_at` (business_id, incurred_at), `ix_sales_returns_business_status` (business_id, status). The app does not auto-run migrations at startup; 0011 applies with the 1.13.0 API release process.
- **Local evidence:** `tests/test_report_indexes.py` 2/2 (index metadata pinned; P&L stays exact at volume — 300+300 expenses and 150 invoices across two businesses, totals 1500.00/600.00/900.00). Full backend suite 508 passed / 14 skipped (506 + 2 new); frontend 782/782 (unchanged); Ruff clean on the enforced scope (app + tests).

## Version 1.13.0 candidate — 3A-650 section 1, part C: API rate limiting (Linear 3A-650 / 3A-445) — 2026-11-23 (same candidate as part A, NOT merged, NOT deployed)

- **Candidate:** branch `aiba/fix-c-rate-limit-3a-650` stacked on part A (`aiba/fix-a-assistant-kpi-3a-650`); same 1.13.0 unit, no further version bump.
- **The gap (round-2 review finding):** the main API had no rate limiting at all — only the demo-session endpoint was limited (PostgreSQL-backed, in `demo_auth_api.py`).
- **What was added:** `backend/app/rate_limit.py` — a thread-safe in-process fixed-window limiter exposed as a FastAPI dependency factory, limits read from the environment per request (`RATE_LIMIT_<scope>_PER_MINUTE`; ≤0 disables), 429 with `Retry-After`. Wired onto the four abuse-sensitive surfaces: business creation (30/min per address), invitation acceptance (30/min per address), assistant chat (60/min per address+business), CSV import commits (20/min per address+business). Keys use the first X-Forwarded-For hop (how Vercel reaches the app) with the socket peer as fallback.
- **Stated honestly:** the store is in-process, so on a multi-instance serverless deployment the effective ceiling is limit × instances — a real control against single-source floods and token-guessing loops, not a distributed quota. Generalising the demo endpoint's PostgreSQL-backed approach is the documented follow-up.
- **Suite safety:** a new `backend/tests/conftest.py` raises the ceilings for the suite's synthetic bulk traffic (documented in the file); the limiter's own tests override with tight limits via monkeypatch and a unique forwarded address for key isolation.
- **Local evidence:** `tests/test_rate_limiting.py` 3/3 (window unit behaviour with injected time; 429 + Retry-After after the configured limit; disabled-by-configuration). Full backend suite 506 passed / 14 skipped (503 + 3 new), zero failures; frontend 782/782 (unchanged); Ruff clean. The route matrix is unaffected (dependencies add no routes; the registry still matches at 95).

## Version 1.13.0 candidate — 3A-650 section 1, part A: assistant guard + overview KPI grid (Linear 3A-650 / 3A-445) — 2026-11-23 (NOT merged, NOT deployed)

- **Candidate:** branch `aiba/fix-a-assistant-kpi-3a-650` from main `bcdc895`; the 3A-650 section-1 batch ships as one 1.13.0 unit, so parts B–E carry no further bump.
- **Root causes (from the 3A-445 round-2 review, owner-confirmed on his phone):** (1) the assistant `@defer (when tab === 'assistant')` block in `app.component.ts` was the only tab block without an `@if` guard — with a `when` trigger Angular renders the `@placeholder` until the condition first turns true, so a 3-row skeleton card sat under every screen, and after the first assistant visit the fully rendered assistant panel stayed inline on every screen. The overview block had the same latent shape (masked in practice because the app always starts on overview). (2) The overview KPI `.metric-grid` rules lived only in the shell's `app.component.css`, which cannot cross the extracted overview component's view encapsulation — the four KPI cards stacked one per row at every width, stretching the home page.
- **Fix:** both blocks wrapped in `@if (tab === ...)` guards matching every sibling; `.metric-grid` rules defined in `overview-workspace.component.ts` styles mirroring the shell values (4 per row; 2 per row at ≤1050px and ≤760px with gap 9px; gap 7px at ≤380px) — two per row on mobile is the owner's explicit direction. The shell keeps its own copy for the grids still rendered inside the shell template. Reports workspace audited: it has no KPI grid of its own (tables/forms only), so nothing to repair there.
- **Regression coverage:** new `frontend/src/app/overview-layout-3a650.spec.ts` (4 tests): both guards present, every simple tab defer sits directly inside its guard, and the component-local grid rules exist.
- **Local evidence:** frontend 782/782 (778 + 4 new); backend 503 passed / 14 skipped (unchanged — no backend behaviour change); Ruff clean; production build Initial total 687.58 kB.
- **NOT RUN:** physical Android, installed PWA, screen reader, real-account authenticated smoke — never claimed as passed.

## Version 1.11.0 candidate — 3A-435 part 1 (T38): invoice duplication «إعادة الطلب» (Linear 3A-247) — 2026-11-23 (NOT merged, NOT deployed)

- **Candidate:** branch `aiba/t38-invoice-duplicate-3a-435` from main `5b1211b`; the 3A-435 batch (T38+T39+T40) ships as one 1.11.0 unit, so parts 2–3 carry no further bump.
- **Verification first:** sales returns, credit-note issuance + reason-required, and invoice lifecycle edges were verified on current main — 18/18 green in `test_sales_return_regressions.py`, `test_credit_note_issuance.py`, `test_credit_note_reason_required.py`, `test_invoice_lifecycle_edges.py`. Return approvals exist (status `approved` feeding the operating result); invoice approval is the owner-only issue action itself.
- **The gap found:** «إعادة الطلب» existed nowhere — no endpoint, no UI action, no test. This part adds it: `POST /api/v1/businesses/{id}/invoices/{invoice_id}/duplicate` (201) via `services.duplicate_invoice`, which reuses the trusted `create_invoice` path: same lines (product linkage kept, priced at current catalogue prices — a re-order at today's prices), customer, currency, notes, and rates re-derived from the source's stored totals (percentages, 0–100) so totals match when prices are unchanged. New draft, number `<source>-COPY` (suffixed on collision, 64-char cap); payments/returns/credit notes stay on the source; stock is deducted only when the new draft is issued. UI: «تكرار الفاتورة» button in the invoice-details footer (membership-level, like create) opening the new draft in the editor; i18n `app.invoiceList.duplicateInvoice` ar+en.
- **Matrix:** the new route is registered in `test_route_role_tenant_matrix.py` as membership surface (`allow`) — 93 → 94 live routes; the registry test fails CI if a route is ever added without a matrix entry.
- **Local evidence:** backend `test_invoice_duplicate.py` 2/2 (issued → matching draft + `-COPY-2` on repeat; void → draft; cross-tenant 403; unauthenticated 401) + matrix 2/2; frontend 774/774; Ruff clean; production build Initial total 686.83 kB (was 685.97). Full backend suite: 492 passed / 14 skipped / 1 failed — the failure is `test_demo_rate_limit_window_expiry_resets_counter`, a timing-sensitive window-expiry test that passes in isolation with AND without this change (verified by stashing); pre-existing flakiness under full-suite load, unrelated to this change.
- **NOT RUN:** physical Android, installed PWA, screen reader, real-account authenticated smoke — never claimed as passed.

## Version 1.11.0 candidate — 3A-435 part 2 (T39): purchase-order duplication «إعادة الطلب» (Linear 3A-248) — 2026-11-23 (same candidate as part 1, NOT merged, NOT deployed)

- **Candidate:** branch `aiba/t39-po-duplicate-3a-435` stacked on part 1 (`aiba/t38-invoice-duplicate-3a-435`); same 1.11.0 unit, no further version bump.
- **Verification first:** the purchasing cycle was checked against current main — workflow + receiving + approval (incl. foreign-tenant) + stock-movement idempotency suites = 25 passed / 1 skipped. PO lifecycle draft → approved → partially_received → received / cancelled exists; over-receipt prevention is tested (duplicate-line cumulative overreceive); supplier financial semantics are explicitly NOT auto-derived per the issue's own boundary — no change there.
- **The gap found:** «إعادة الطلب» for purchase orders existed nowhere — no endpoint, no UI action, no test. This part adds it: `POST /api/v1/businesses/{id}/purchase-orders/{order_id}/duplicate` (201) in `extended_api.py`, mirroring the create path: same supplier, currency and lines (unit-cost snapshots kept, so the total matches exactly), new draft, number `<source>-COPY` (suffixed on collision, 64-char cap). Receipts stay on the source — the copy starts with zero received quantities and needs its own owner approval. UI: «تكرار أمر الشراء» button in the purchasing detail actions opening the new draft's detail; i18n `purchasingWorkspace.duplicateOrder` ar+en. Route registered in the matrix as membership surface — 94 → 95 live routes.
- **Local evidence:** backend `test_purchase_order_duplicate.py` 2/2 (approved → matching draft, total preserved, received 0 / remaining full; cancelled → draft; cross-tenant 403; unauthenticated 401) + matrix 2/2 (with the part-1 invoice duplicate); frontend 774/774; Ruff clean.
- **NOT RUN:** physical Android, installed PWA, screen reader, real-account authenticated smoke — never claimed as passed.

## Version 1.12.0 candidate — Phase 1 completion batch (3) part 4 (#402): the 19-destination acceptance matrix as a living registry (Linear 3A-276) — 2026-11-23 (same candidate as parts 1–3, NOT merged, NOT deployed)

- **Candidate:** branch `aiba/t402-acceptance-matrix` stacked on part 3 (`aiba/t43-memberships`); same 1.12.0 unit, no further version bump. This part closes the batch.
- **What was built:** `docs/ACCEPTANCE_MATRIX_402.md` — the #402 matrix itself. The shell's `Tab` union has 20 values; `health` is an operational surface, leaving the **19 user destinations** the matrix covers. Each row records its access rule (from `module-access.ts`: 7 owner-only, platform-admin gated, 12 any-member) and its destination-specific evidence; shared evidence sections cover roles, two businesses, ar/en languages, states, and browsers; device evidence is kept in a separate NOT RUN section (physical Android, installed PWA, screen reader, real-account smoke) exactly as 3A-276 requires.
- **Living registry:** new `frontend/src/app/acceptance-matrix.spec.ts` (3 tests) fails CI if the shell's destination list changes or the matrix's access column drifts from `module-access.ts` — a destination cannot ship without an acceptance row, the same pattern as the backend route matrix.
- **Local evidence:** frontend 778/778 (775 + 3 new); backend 503 passed / 14 skipped (unchanged — no backend change in this part); Ruff clean.
- **NOT RUN:** physical Android, installed PWA, screen reader, real-account authenticated smoke — recorded as open acceptance debt in the matrix itself, never claimed as passed.

## Version 1.12.0 candidate — Phase 1 completion batch (3) part 3 (T43): access-after-removal pinned (Linear 3A-252) — 2026-11-23 (same candidate as parts 1–2, NOT merged, NOT deployed)

- **Candidate:** branch `aiba/t43-memberships` stacked on part 2 (`aiba/t42-customers-products`); same 1.12.0 unit, no further version bump.
- **Verification first:** the invitation lifecycle is fully covered (create/accept, verified matching email, revoked/expired cannot be accepted, single-use, token never exposed, inviter-loses-owner blocks acceptance, cross-workspace denial, duplicate pending, no role escalation, limits, concurrent single-use on Postgres) and membership management too (role change + audit, at-least-one-owner, extra-field rejection, fresh-membership rechecks, removal fails closed). Suites: invitations + tenant boundaries + foreign workflows 33 passed / 1 skipped; membership management 8 passed.
- **The gap found:** no test asserted the two end-to-end T43 points — that a removed member actually loses access, and that removal from one of two businesses leaves the other intact. New `backend/tests/test_membership_access_after_removal.py` pins both: after removal the member's reads return 403 and the business disappears from their `GET /businesses` list; with two memberships, removal from one keeps the other fully readable and listed. **2/2 passed** on current code, no behaviour change needed.
- **Local evidence:** backend full suite 503 passed / 14 skipped (501 + 2 new); frontend 775/775; Ruff clean.
- **NOT RUN:** physical Android, installed PWA, screen reader, real-account authenticated smoke — never claimed as passed.

## Version 1.12.0 candidate — Phase 1 completion batch (3) part 2 (T42): invoice reference states pinned (Linear 3A-251) — 2026-11-23 (same candidate as part 1, NOT merged, NOT deployed)

- **Candidate:** branch `aiba/t42-customers-products` stacked on part 1 (`aiba/t41-payroll-failure-states`); same 1.12.0 unit, no further version bump.
- **Verification first:** customer/product/import suites = 61 passed (incl. customer CSV import, statement queries, recurring-schedule customer state). Cross-tenant invoice references (foreign customer/product → 422, no writes, no audit events) are covered by `test_foreign_invoice_references.py`; customer search/update/soft-deactivation and product update/soft-deactivation are covered in `test_core_features_api.py`.
- **The gap found:** the SAME-business state rules on the invoice path had no invoice-level tests — a deactivated own customer or own product, and catalogue pricing. New `backend/tests/test_invoice_reference_states.py` pins all three: deactivated customer → 422 «Active customer not found in this business» with zero invoice rows; deactivated product → 422 «Invoice product not found in this business» with zero rows; a product line is priced from the catalogue (`product.unit_price`) and described by the product name even when the client sends a different unit price. **3/3 passed** on current code, no behaviour change needed.
- **Local evidence:** backend full suite 501 passed / 14 skipped (498 + 3 new); frontend 775/775; Ruff clean.
- **NOT RUN:** physical Android, installed PWA, screen reader, real-account authenticated smoke — never claimed as passed.

## Version 1.12.0 candidate — Phase 1 completion batch (3) part 1 (T41): payroll failure states pinned (Linear 3A-250) — 2026-11-23 (NOT merged, NOT deployed)

- **Candidate:** branch `aiba/t41-payroll-failure-states` from main `94f6685`; the batch (T41+T42+T43 + #402 acceptance matrix, manager-approved 2026-11-23, تقدير 16h) ships as one 1.12.0 unit; this part carries the version bump.
- **Verification first:** the employee/payroll cycle was already broadly covered — employee CRUD + audited deactivation, duplicate code/email 409, STAFF and non-member denials with no rows written, cross-business isolation, payroll math, self-approval rejected (a different owner must approve), pay-before-approval 409, duplicate period 409 (unique constraint + IntegrityError translation), pay-twice 409 with exactly one linked expense, deductions-cannot-exceed-earnings 422. Suites: employee payroll + tenant payroll snapshots 10 passed.
- **The gap found:** three failure states existed in code but had NO regression tests — payroll for a deactivated employee (404 via the is_active filter), editing an approved payroll (409, values unchanged), re-approving an approved payroll (409), and editing a paid payroll (409). New `backend/tests/test_payroll_failure_states.py` pins all of them: **3/3 passed** on current code, no behaviour change needed.
- **Local evidence:** backend full suite 498 passed / 14 skipped (495 + 3 new); frontend 775/775; Ruff clean.
- **NOT RUN:** physical Android, installed PWA, screen reader, real-account authenticated smoke — never claimed as passed.

## Version 1.11.0 candidate — 3A-435 part 3 (T40): reports hand their context to the assistant (Linear 3A-249) — 2026-11-23 (same candidate as parts 1–2, NOT merged, NOT deployed)

- **Candidate:** branch `aiba/t40-reports-assistant-3a-435` stacked on part 2 (`aiba/t39-po-duplicate-3a-435`); same 1.11.0 unit, no further version bump.
- **Verification first:** reports/timezone, CSV-export formula-injection, employee payroll API, receivables ageing, tenant payroll snapshots and platform-admin export suites = 25 passed. Filters, timing (timezone-aware periods), network-error behaviour (import-timeout spec, verified in 3A-407) and report-route permissions (matrix) all check out. Payroll privacy: `test_payroll_expense_visibility_is_scoped_to_its_business_across_reports_and_ai[sqlite]` still fails locally with the known 3.12.3-environment failure and passes in CI (standing record) — the payroll-before-aggregation guard is covered by that test, not by local runs.
- **The gap found:** «إرسال السياق للمساعد» existed nowhere — no path from a report to the assistant. This part adds it, client-side only: a «Ask the assistant about this report / اسأل المساعد عن هذا التقرير» button in the P&L section builds a question from the loaded report's figures (per-currency revenue/expenses/operating result + period, via i18n templates `reports.askAssistantQuestion*`) and emits it; the shell switches to the assistant tab and hands the question through a `pendingQuestion` input, which the assistant sends on mount (and clears via `questionConsumed`, so a repeated identical question still fires). No new API, route, or data flow — the assistant re-loads its own tenant-scoped context server-side when it answers.
- **Local evidence:** frontend 775/775 (774 + 1 new spec pinning the handoff wiring end to end); the inline-Arabic localization spec caught the first draft's hardcoded question strings and forced them into i18n templates. Production build Initial total 687.41 kB.
- **NOT RUN:** physical Android, installed PWA, screen reader, real-account authenticated smoke — never claimed as passed. This closes 3A-435 with parts 1–3.

## Version 1.10.0 candidate — 3A-407 part 2: P2.1–P2.3 verification (Linear 3A-271/272/273) — 2026-11-23 (same candidate as part 1, NOT merged, NOT deployed)

- **Candidate:** branch `aiba/p2-verification-3a-407` stacked on part 1 (`aiba/secrets-scan-3a-407`); the batch ships as one 1.10.0 unit, so no further version bump.
- **Verification verdicts (checked against current main, not assumed):** all three defects from 2026-11-20 are already fixed in the code — the old reviewed local batch evidently landed piecemeal. **P2.1** — `extended_api.post_recurring_schedule` checks `Customer.is_active` regardless of invoice history (its comment states the rule verbatim), but had **no regression test** → this part adds `backend/tests/test_recurring_schedule_customer_state.py` (inactive customer with invoice history rejected 422 with no schedule row; active customer with history accepted 201). **P2.2** — the 15 s AbortController timeouts are in `api.service.ts` and the unknown-outcome/no-blind-retry behaviour is exercised behaviourally by `app.component-import-timeout.spec.ts` → verified, no change. **P2.3** — the count-vs-total disambiguation is implemented in `assistant_api.py` (explicit count phrase required; count questions answered with counts) and covered ar+en by `tests/test_assistant_fallback_count.py` → verified, no change.
- **Local evidence:** recorded on the PR (full backend suite + frontend suite + Ruff).

## Version 1.10.0 candidate — 3A-407 part 3: T07 release-evidence register (Linear 3A-241) — 2026-11-23 (same candidate, NOT merged, NOT deployed)

- **Candidate:** branch `aiba/t07-register-3a-407` stacked on part 2; the batch ships as one 1.10.0 unit, so no version bump.
- **What lands:** `docs/RELEASE_EVIDENCE_REGISTER.md` — the per-release operational evidence register T07 asked for: exact head, live evidence with its time, and the rollback plan (Vercel redeploy of the previous deployment; migrations are additive-only, so no schema rollback). Rows recorded only for what was actually observed: 1.6.5 and 1.7.1 live-verified, the 1.9.3-era line as the manager reported it, 1.10.0 as candidate-only. The register enforces three rules: nothing is called live without a live check of the exact head; every deploy gets a row in the same change; backup restore ≠ PITR, and neither is claimed from the other's evidence.
- **Local evidence:** backend suite and frontend suite recorded on the PR (docs-only change: no application code touched). This closes the T07 remainder and, with parts 1–2, completes 3A-407.

## Version 1.10.0 candidate — 3A-407 part 1: secrets-scan CI gate re-derived (closes the 3A-328 remainder) — 2026-11-23 (NOT merged, NOT deployed)

- **Candidate:** branch `aiba/secrets-scan-3a-407` from main `f2ae207` (1.9.9). One PR against main; the review/merge line merges on green CI; no release markers.
- **What lands:** the `secrets-scan` CI job from the closed PR #424, re-derived onto current main (gitleaks-action pinned `ff98106e… # v2`, checkout `3d3c42e5… # v7.0.1`, fetch-depth 0, exact-SHA verification, wired fail-closed into `all-checks-passed`), the `.gitleaks.toml` allowlist (the 13 verified false positives from the 2026-11-22 full-history baseline), and `docs/SECURITY_NEGATIVE_PROOF_2026-11-22.md` (the 3A-328 evidence record, which never landed).
- **Correction found by re-verification (important):** the #424 `.gitleaks.toml` was missing `[extend] useDefault = true` — without it a custom config replaces the default rule set, so the scan runs with zero rules and "no leaks found" is vacuous. The re-derivation's planted-secret trial caught it: a planted GitHub token passed the #424 config undetected; with the extend block it is caught, and the full-history scan on the current tree (1,971 commits) is genuinely clean. The config file records the correction in its header.
- **Versions:** aligned at 1.10.0 (the owner's phase versioning rule: Phase 1 continues 1.10 after 1.9.9).
- **Local evidence:** gitleaks 8.30.0 full-history scan "no leaks found" (with active default rules + allowlists); planted-secret trial detected (1 leak); frontend unit and backend suite recorded on the PR. GitHub secret scanning + push protection remain enabled (set 2026-11-22). No behaviour changed anywhere.

## Version 1.9.9 candidate — 3A-376 part 3: route × role × tenant matrix completed (Linear 3A-376; GitHub issue #276) — 2026-11-23 (branch stacked on part 2, NOT merged, NOT deployed)

- **Candidate:** branch `aiba/security-matrix-3a-376` stacked on `aiba/bundle-3a-376` (candidate 1.9.8). One PR against the stack base; manager review before merge; no release markers.
- **Result: the route × role × tenant matrix is now executable and complete.** New `backend/tests/test_route_role_tenant_matrix.py`: the live route table is **93 routes** (enumerated from all nine routers — the first enumeration missed `purchasing_api.py` + `demo_auth_api.py`; the registry test now guards the enumeration itself). **87 routes** are fired as four actors against a two-business fixture seeded with real records: unauthenticated → **401 everywhere**; non-member → **403 everywhere**; cross-tenant owner → **403 everywhere**; STAFF → 403 on every owner-only/platform route and success on exactly the documented membership-level surface. Every denial asserts **full-row snapshot equality across all business-scoped tables of both businesses**. One designed exception is pinned as a scoping property instead of a denial: `GET /api/v1/businesses` returns exactly the caller's own memberships. Six routes are excluded with named reasons and their own suites (public ops ×3, business creation, invitation accept, the intentionally public demo session).
- **Docs:** `docs/SECURITY_ROUTE_INVENTORY.md` gained the completion section (verdicts, exception, exclusions, honest remainders) and the three route rows its main tables missed (`GET /sales-returns`, `POST /sales-returns/{id}/credit-note`, `GET /credit-notes`).
- **Honest remainders (unchanged):** authenticated production smoke, per-route OWNER-positive cases beyond the targeted suites, and the settings audit-event gap. **No authorization policy, permission or route behaviour changed** — verification and documentation only.
- **Versions:** aligned at 1.9.9 (frontend package/lockfile + stamps, backend pyproject + FastAPI, bilingual notes `v199_security`).
- **Local evidence:** backend suite **490 passed / 14 skipped** (488 baseline + the 2 matrix tests); `ruff check app tests` clean; frontend unit **774/774**.

## Version 1.9.8 candidate — 3A-376 part 2: bundle reduction — suppliers, recurring and data-integrity tabs load on demand (Linear 3A-376) — 2026-11-23 (branch stacked on part 1d, NOT merged, NOT deployed)

- **Candidate:** branch `aiba/bundle-3a-376` stacked on `aiba/ruff-furb157-3a-376` (candidate 1.9.7). One PR against the stack base; manager review before merge; no release markers.
- **Result: production build Initial total 705.54 kB → 685.97 kB (−19.57 kB), under the ≤690 kB target.** Three more shell tabs were extracted verbatim into deferred data-owning workspace components, following the 3A-351 pattern: **Suppliers** (−5.91 kB), **Recurring schedules** (−8.28 kB) and **Data integrity** (−5.38 kB). Each workspace loads its own data tenant-scoped on open and on business change, owns its form/search/notices, and preserves every behaviour: owner gates, stale-response guards, validation, filters and table contracts are unchanged (source-pinning specs retargeted to the new homes with dated 3A-376 notes; no coverage deleted). The U11 `.recurring-form` width rule moved with its component (shell CSS no longer reaches it). The shell keeps a slim read-only supplier-name cache for the purchase surfaces that resolve supplier names (the purchasing workspace loads its own list, as before).
- **Judgment calls recorded:** the payments tab extraction was NOT attempted — its retry-uncertainty machinery is the most entangled surface in the shell and the target was met without it. The shell's purchase-order residue (rows/actions whose only callers left with the 3A-351 purchasing extraction) was deliberately left untouched — a separate cleanup decision, not bundle work.
- **Versions:** aligned at 1.9.8 (frontend package/lockfile + stamps, backend pyproject + FastAPI, bilingual notes `v198_bundle`).
- **Local evidence:** frontend unit **774/774**; backend suite **488 passed / 14 skipped** (baseline-identical; the backend diff is the version literal only). No calculation, tax, discount, allocation, payroll or permission behaviour changed; no production financial data used.

## Version 1.9.7 candidate — 3A-376 part 1d: FURB157 Decimal constructors — RUFF BASELINE AT ZERO (Linear 3A-376) — 2026-11-23 (branch stacked on 1c, NOT merged, NOT deployed)

- **Candidate:** branch `aiba/ruff-furb157-3a-376` stacked on `aiba/ruff-ble001-3a-376`. One PR against the stack base; manager review before merge; no release markers.
- **Semantic review (the manager's condition for this class):** every one of the 94 fixes is the single pattern `Decimal("<integer>")` → `Decimal(<integer>)`. Fractional literals (`"3.000"`, `"75.00"`, `"497.55"`, `"0.99"`) are NOT touched — ruff leaves them, and they stay. Tuple-identity `Decimal("N").as_tuple() == Decimal(N).as_tuple()` was proven programmatically for every integer literal involved before applying anything, and a post-fix diff scan confirmed no changed line deviates from the pattern. Value, exponent and representation are identical at every site — including Pydantic `Field` defaults and `sum(...)` seeds in financial code.
- **Result: `ruff check app tests` reports "All checks passed!" — the full 407-rule report-only baseline from 3A-298 is at ZERO findings.** Part 1 of 3A-376 is complete with this PR.
- **Versions:** aligned at 1.9.7 (frontend package/lockfile + stamps, backend pyproject + FastAPI, bilingual notes `v197_standards`).
- **Local evidence:** backend suite **488 passed / 14 skipped** (baseline-identical regression proof); frontend unit **774/774**. No calculation, tax, discount, allocation, payroll or permission behaviour changed.

## Version 1.9.6 candidate — 3A-376 part 1c: BLE001 blind-except judged site by site (Linear 3A-376) — 2026-11-23 (branch stacked on 1b, NOT merged, NOT deployed)

- **Candidate:** branch `aiba/ruff-ble001-3a-376` stacked on `aiba/ruff-plr0402-3a-376`. One PR against the stack base; manager review before merge; no release markers.
- **Judgments (10 sites):** (1) the two CSV-import validators in `app/extended_api.py` are **narrowed** to `(InvalidOperation, TypeError, ValueError)` — provably exhaustive for those blocks (Decimal-from-string, Decimal-of-None for short CSV rows, the deliberate constraint raises) and behaviour-identical on malformed input; (2) the platform-admin DB health probe keeps its blind catch with a justified `# noqa: BLE001` — any failure at all must read "unavailable", the exception set is open by design; (3) the seven catches in `tests/test_postgres_financial_concurrency.py` keep theirs with a justified noqa each — the test classifies whatever the database raises under concurrency, the exception type is the data (several already have a specific first catch).
- **Remaining Ruff debt: 94** — FURB157 Decimal constructors only, next and last, per-conversion semantic review.
- **Versions:** aligned at 1.9.6 (frontend package/lockfile + stamps, backend pyproject + FastAPI, bilingual notes `v196_standards`).
- **Local evidence:** backend suite **488 passed / 14 skipped** (baseline-identical); frontend unit **774/774**; `ruff check --select BLE001` clean. The concurrency test file runs in CI (Postgres) — its change is comment-only. No behaviour changed.

## Version 1.9.5 candidate — 3A-376 part 1b: PLR0402 module-import style unified (Linear 3A-376) — 2026-11-23 (branch stacked on 1a, NOT merged, NOT deployed)

- **Candidate:** branch `aiba/ruff-plr0402-3a-376` stacked on `aiba/ruff-tail-3a-376`. One PR against the stack base; manager review before merge; no release markers.
- **Change:** all 21 PLR0402 findings were the single pattern `import app.<module> as <module>` → `from app import <module>` in backend tests (6 files). Both forms bind the identical module object, so the monkeypatching these imports exist for behaves exactly as before — verified by the affected files (68 tests) plus the full suite.
- **Remaining Ruff debt: 104** — BLE001 blind-except (10, next) and FURB157 Decimal constructors (94, last with per-conversion semantic review).
- **Versions:** aligned at 1.9.5 (frontend package/lockfile + stamps, backend pyproject + FastAPI, bilingual notes `v195_standards`).
- **Local evidence:** backend suite **488 passed / 14 skipped** (baseline-identical regression proof); frontend unit **774/774**; `ruff check --select PLR0402` clean. No behaviour changed anywhere.

## Version 1.9.4 candidate — 3A-376 part 1a: Ruff small classes closed (Linear 3A-376) — 2026-11-23 (branch stacked on the consolidated 3A-364 branch, NOT merged, NOT deployed)

- **Candidate:** branch `aiba/ruff-tail-3a-376` stacked on `aiba/security-headers-docs-3a-364` (the consolidated stack head `53206a2`, candidate 1.9.3 content). One PR against the stack base; manager review before merge; no release markers.
- **Scope (the approved 3A-376 order — small classes first):** all ten small classes from the 3A-298 remainder are now at zero under the report-only Ruff baseline: RUF059 ×3 (unused unpacked names underscored), F841 ×2 (dead assignments removed — one dead audit-count read in a denial test, one scenario variable in a domain-rules test), FURB162 ×1 (native `fromisoformat` Z handling on Python 3.12; validation-only call), PLW1510 ×1 (`check=False` made explicit in the 3A-364 docs-gating probe), RUF012 ×1 (test double's class attribute annotated `ClassVar`), B023 ×1 (loop variable bound as a lambda default in the tenant-privacy suite — invoked immediately, so behaviour is unchanged and now robust), RET501+PLR1711 ×1 (useless `return None` removed), SIM117 ×3 (nested `with` merged), F811 ×3 (pytest fixture parameters in `test_platform_admin_export.py` — justified `# noqa: F811` on the three signatures; the pattern is how pytest injects the imported fixture).
- **Remaining Ruff debt: 125** — FURB157 Decimal constructors (94, last by the approved order, semantic review per conversion), PLR0402 (21), BLE001 blind-except (10). Each is its own follow-up PR under 3A-376.
- **Versions:** aligned at 1.9.4 — frontend package/lockfile + build-info/sw stamps regenerated, backend pyproject + FastAPI; bilingual release notes (`v194_standards`) stating no user-visible change.
- **Local evidence:** backend suite **488 passed / 14 skipped** — identical to the pre-change baseline (the manager's required regression proof), excluding the documented pre-existing environment-failure file (its B023 fix is included but the file itself only runs green in CI's Python 3.12.16); frontend unit **774/774**; `ruff check --select <the ten classes>` reports "All checks passed!". No calculation, tax, discount, payroll, permission or route behaviour changed.

## Version 1.9.3 candidate — standards gap closure: report-only Ruff baseline + semantics-preserving import/UTC cleanup (Linear 3A-298) — 2026-11-22 (branch stacked on 3A-329, NOT merged, NOT deployed)

- **Candidate:** branch `aiba/standards-ruff-3a-298` stacked on `aiba/accessibility-3a-329`; merges after 3A-329. One PR against the stack base; manager review before merge; no release markers. This re-derives the cleanup of the closed draft PR #417 on the current tree, exactly as the manager's 2026-11-22 closing decision prescribed («re-derived in reviewed batches under the in-house standards track (Linear 3A-298) by the AIBA builder chat»).
- **Config:** `backend/pyproject.toml` gains the report-only Ruff baseline from #417 verbatim — `required-version ==0.17.6`, target py312, the explicit 407-rule select list (the ruff 0.17.6 default set written out so a future default change cannot silently alter results), FastAPI DI callables declared immutable for B008 via `extend-immutable-calls`, **no ignore list, no CI gate** (report-only, per the standards proposal).
- **Cleanup applied (ruff `--fix`, safe classes only):** F401 unused imports, I001 import order, UP017 `timezone.utc` → `datetime.UTC` (the same object on Python 3.12), UP035 deprecated typing imports — across `backend/app` + `backend/tests` (53 files). Baseline on the current tree was 320 findings; the four classes cleared 181 net, leaving **139 findings as documented debt** in judgment-required classes (FURB157 Decimal constructors 94 — deliberately untouched in financial code text; PLR0402 21; BLE001 blind-except 10; F811/RUF059/F841/SIM117 and singles ~14).
- **One manual repair:** F401 removed `platform_admin_environment` from `test_platform_admin_export.py`, but that import is how pytest discovers the fixture in that module — restored with a justified `# noqa: F401`; the file's 3 remaining F811 notes are the known fixture-pattern false positives, part of the 139.
- **Versions:** aligned at 1.9.3 — frontend package/lockfile + build-info/sw stamps regenerated, backend pyproject + FastAPI; bilingual release notes (`v193_standards`) stating plainly that no user-visible behaviour changes.
- **Local evidence:** backend suite **488 passed / 14 skipped** — identical to the pre-cleanup baseline, excluding the documented pre-existing environment-failure file; frontend unit **774/774**. Diff review confirmed the only non-import edits are the UP017 conversions. No calculation, tax, discount, payroll, permission or route behaviour changed.

## Version 1.9.2 candidate — accessibility audit + SKU contrast fix (Linear 3A-329) — 2026-11-22 (branch stacked on 3A-364, NOT merged, NOT deployed)

- **Candidate:** branch `aiba/accessibility-3a-329` stacked on `aiba/security-headers-docs-3a-364` (head `4e9fe0e`); merges after 3A-364. One PR against the stack base; manager review before merge; no release markers.
- **Audit (local only, per the owner's 2026-11-17 CI decision):** axe-core + headless Chromium against the production build — login and sign-up in Arabic and English, at desktop width and at the 640px (200% zoom) proxy: **zero violations on every surface** (including a WCAG 2.2 AA tag run on login). Keyboard walks: logical order, solid 3px focus outline on every stop; the confirm dialog traps focus, handles Escape and restores focus. Static sweeps of all templates: no unlabelled fields, no unnamed icon buttons, no images without alt, no positive tabindex, no anchor-buttons. Token contrast computed: muted/tertiary/success/warning text all pass AA. Full record: `docs/ACCESSIBILITY_AUDIT_2026-11-22.md`.
- **One fix:** the product-catalog SKU label was content text at 2.56:1 (`--aiba-muted-soft` #94a3b8); it now uses `--aiba-muted` (#5f6e83, 5.19:1). Regression-pinned in `accessibility-colors.spec.ts`. No other code change.
- **Versions:** aligned at 1.9.2 — frontend package/lockfile + build-info/sw stamps regenerated, backend pyproject + FastAPI; bilingual release notes (`v192_a11y`).
- **Local evidence:** frontend unit **774/774** (one new contrast test); backend focused set 14 passed (docs gating + monitoring + health — the backend diff is the version literal only); production build re-verified through the frontend CI job on the PR.
- **NOT RUN (documented follow-ups in the audit doc):** authenticated-workspace dynamic axe (demo login mints Firebase custom tokens server-side — no local authenticated harness), physical iPhone, screen readers, physical Android, installed PWA. No calculation, tax, discount, payroll or permission behaviour changed.

## Version 1.9.1 candidate — web security headers + API docs restricted to local (Linear 3A-364, execution of the 3A-348 owner decision) — 2026-11-22 (branch, NOT merged, NOT deployed)

- **Candidate:** branch `aiba/security-headers-docs-3a-364` from main `5a7aa98` (merge of PR #426). One PR; manager review before merge; no release markers (review only, no deploy). Renumbered from the planned 1.8.2 to **1.9.1** because 1.9.0 merged first (stack order changed when the manager merged #425 and auto-merged #426).
- **Decision basis:** 3A-348 package + owner decision 2026-11-22 («اعمل الصح»): both reserved items accepted — (A) web security headers, (B) restrict the API docs in production.
- **Changes (A) — `frontend/vercel.json` gains a `headers` block for `/(.*)`:** Content-Security-Policy tuned to the origins the app actually uses (self + the API origin + Firebase Auth endpoints and authDomain + Google Fonts + the Sentry ingest origin, so 3A-327 monitoring keeps working); `script-src 'self'` plus a SHA-256 hash allowlist entry for the one inline boot script in `index.html` (the language/dir pre-paint script — no `'unsafe-inline'` for scripts); `style-src` keeps `'unsafe-inline'` (Angular component styles + the boot fallback style block); `frame-ancestors 'none'` + `X-Frame-Options: DENY`; `X-Content-Type-Options: nosniff`; `Referrer-Policy: strict-origin-when-cross-origin`; `Permissions-Policy: camera=(), microphone=(), geolocation=(), payment=(), usb=()` (verified: the app uses no camera/microphone/geolocation APIs anywhere). HSTS is NOT duplicated — Vercel already sends it (3A-348 live evidence).
- **Changes (B) — `backend/app/main.py`:** new `_interactive_docs_enabled()` helper keyed on the existing `VERCEL_ENV` signal; the FastAPI app is constructed with `docs_url`/`redoc_url`/`openapi_url` set to `None` unless the environment is local (unset or `development`), so deployed preview/production serve all three as 404 while local development keeps them. No route, permission or behaviour change otherwise.
- **Tests:** new `backend/tests/test_api_docs_gating.py` (9 tests): the helper across env values, plus subprocess integration probes — under `VERCEL_ENV=production` the app has all three URLs unset and /docs, /redoc, /openapi.json answer 404 while /health stays 200; under `development` the docs serve 200. Subprocess isolation keeps the shared test app import untouched.
- **Versions:** aligned at 1.9.1 — frontend package/lockfile + build-info/sw stamps regenerated, backend pyproject + FastAPI; bilingual release notes (`v191_security`).
- **Local evidence:** frontend unit **773/773**; backend **488 passed / 14 skipped** excluding the documented pre-existing environment-failure file.
- **CSP verification (2026-11-22):** this repo's Vercel setup creates no PR Preview deployments, so the acceptance was run as a local equivalent: the production build served by a static server applying the exact headers parsed from the shipped `vercel.json`, loaded in headless Chromium with console monitoring. The first probe caught one real violation — Angular's build inlines a stylesheet `onload="this.media='all'"` handler, which would have blocked the font stylesheet swap; the policy now also allowlists that exact handler by SHA-256 hash with `'unsafe-hashes'` (no general `'unsafe-inline'` for scripts). Re-probe: **zero CSP violations**, the app boots to the full login screen (screenshot verified), fonts/styles apply. Residual: the `vercel.json` header delivery itself is declarative Vercel configuration and gets a live curl re-check when the release deploy lands.
- **Open acceptance:** exact-head GitHub Actions `all-checks-passed`; physical Android, installed-PWA, screen-reader and authenticated real-account journeys remain NOT RUN. No calculation, tax, discount, payroll or permission behaviour changed.

## Version 1.9.0 candidate — screens-remainder batch: skeleton loading everywhere, purchasing activity labels, tax summary polish (Linear 3A-371) — 2026-11-22 (branch, NOT merged, NOT deployed)

- **Candidate:** branch `aiba/screens-remainder-3a-371` stacked on `aiba/monitoring-3a-327` (the 1.8.1 candidate, PR #425) so the version chain stays sequential (1.8.1 → 1.8.2 [3A-364] → 1.9.0); the PR base is the monitoring branch and retargets to main as the stack merges. One PR; manager review before merge; no release markers (review only, no deploy).
- **Origin:** owner instruction via the manager 2026-11-22 ~20:43 EET («فيه شاشات وتحسينات كتير لسه»). A full evidence-based inventory of the screens register was posted on Linear 3A-371: the register file itself covers **U00–U24 + G1–G7** (not U00–U42); detailed owner requirements exist only for U00–U11 + U24, while U12–U23 are explicitly «لسه ما اتحددش» (shared rules only). Counts: 5 screens fully done, 7 partial with implementable remainder, 1 not started (U10 display), 12 without detailed requirements; G6 done, the other six rules partial.
- **Changes:** (1) G4 skeleton loading completed — `aba-record-table` renders skeleton list-rows while loading (new `skeletonRows` input; covers payroll, notifications, audit, expenses, reports, invoices, tax and supplier tables), all 16 shell `@defer` placeholders use one shared `aba-defer-placeholder` component, the customer/product profiles load with skeletons, and the invoices list loading state is skeleton rows (the assistant's loading state is a chat send indicator, deliberately unchanged); (2) U08 — purchasing activity history shows localized labels mapped from the audit action (`purchase_order.created/approved/received`) instead of the raw technical key, a structured `change_summary` is never rendered as raw JSON, and the order-detail loading state uses skeletons (the detail layout already followed the register's summary → lines → receipts/activity order); (3) U10 — tax summary: the period range is capped at 540px on wide screens (mirrors the 3A-354 ageing fix), a standing operational-summary note (`ui.taxOperationalNote`, ar+en) states it is not an official tax filing, and the table now shows skeleton loading on rerun (display only — no tax calculation change); (4) G2 — the products and invoices export buttons carry the export icon, matching the customers export from 3A-354; (5) U07 — long unbroken record-table cell values (supplier emails) wrap instead of overflowing (numeric cells keep their nowrap rule); (6) U11 — recurring-schedule form fields are capped to their meaning on wide screens.
- **Verified already-implemented during the inventory (no churn):** the G1 filter pattern is the shared `aba-filter-bar` (icon-only toggle + current-filter summary + clear) already used by invoices (chips), the stock ledger (selects), payments, expenses, notifications and the shell lists; purchasing has search only (no multi-field filters to panel); the invoice compact density mode and the single-line delete rule already exist; reports period parameters are correctly NOT unified filters per the register itself. The audit/platform-admin submit-based server filters do not fit the instant filter-bar without behaviour change — flagged to the manager as a design decision, not forced.
- **Excluded by the constants / prior rulings:** register §3.4 (invoice tax/discount editability + pre-save local total) stays escalated; font-file embedding stays blocked (no font files exist in the project or the handover bundle — an owner upload step); the U03/U09 tab proposals are undecided in the register itself and were not imposed.
- **Versions:** aligned at 1.9.0 — frontend package/lockfile + build-info/sw stamps regenerated by the build script, backend pyproject + FastAPI (version literals only); bilingual release notes (`v190_title`, `v190_skeletons`, `v190_purchasing`, `v190_tax`).
- **Specs:** source-text specs retargeted with dated `3A-371:` comments (aba-record-table, app.component-template-safety ×2, employee-payroll-ui, customer-module); one new spec added (purchasing activity labels); no coverage deleted.
- **Local evidence:** frontend unit **773/773**; production build succeeds — Initial total **705.54 kB** (above the 700 kB warning line, below the 1 MB error budget; +6.26 kB vs the 1.8.1 candidate, from the shell skeleton/placeholder templates now in the initial bundle — disclosed, not hidden); backend **479 passed / 14 skipped** excluding the documented pre-existing environment-failure file (version literals only on the backend).
- **Open acceptance:** exact-head GitHub Actions `all-checks-passed`; physical Android, installed-PWA, screen-reader and authenticated real-account journeys remain NOT RUN. No calculation, tax, discount, allocation, payroll or permission behaviour changed.

## Version 1.8.1 candidate — production monitoring: Sentry error reporting (web + API) + UptimeRobot health check (Linear 3A-327) — 2026-11-22 (branch, NOT merged, NOT deployed)

- **Candidate:** branch `aiba/monitoring-3a-327` from main `6e9f5c8` (merge of PR #423). One PR; manager review before merge; no release markers in the PR title (review only, no deploy).
- **Accounts (created 2026-11-22 with the company Google account, free plans, no payment details):** Sentry organization «3A Automation» (slug `3a-automation`, EU data location) with projects `aiba-web` (Angular) and `aiba-api` (FastAPI); alerts go to the org owner's mailbox (the company account). UptimeRobot monitor «AIBA API health» (id `804771958`) probes `https://ai-business-assistant-api.vercel.app/health` every 5 minutes, alert contact = company mailbox; status at creation: Up (~174 ms). Full details: `docs/MONITORING_RUNBOOK.md`.
- **Changes:** backend — new `app/monitoring.py` (`configure_sentry()`, called at startup in `main.py`): initializes Sentry **only when `SENTRY_DSN` is set**, `send_default_pii=False`, `traces_sample_rate=0.0`, environment from the existing `VERCEL_ENV` signal; new dependency `sentry-sdk[fastapi]>=2.0,<3.0`; 4 new tests in `tests/test_monitoring.py` (off without DSN, off with blank DSN, init kwargs incl. no-default-PII, environment fallback). Frontend — the runtime config gains an optional `sentry` section (validator + specs extended, incl. rejection cases); the public DSN of `aiba-web` ships in `frontend/public/runtime-config.json` (a DSN is a public client key, like the Firebase web key); new `sentry-monitoring.ts` starts the SDK via a **dynamic import** after config validation (hooked in `AuthService.getRuntimeConfig`, fire-and-forget so it can never break config loading), `sendDefaultPii: false`, `tracesSampleRate: 0`; guard specs cover the no-DSN paths. Dependency choice: `@sentry/browser` (not `@sentry/angular`, whose v11 peer range would drag `@angular/router@22` into an Angular-20 app that does not use the router; no Angular-specific Sentry feature is used).
- **Privacy / log hygiene:** both SDKs send no default PII (no headers, cookies, bodies or user identity); tracing off; backend security-event logging was already payload-free (see `docs/SECURITY_NEGATIVE_PROOF_2026-11-22.md`).
- **Versions:** aligned at 1.8.1 — frontend package/lockfile + build-info fallback + sw cache stamp (regenerated by the build script), backend pyproject + FastAPI; bilingual release notes (`v181_monitoring`); `docs/RELEASE_HISTORY.md` entry; runbook added.
- **Local evidence:** frontend unit **772/772**; production build succeeds — Initial total **699.28 kB** (Sentry lands in a lazy chunk, ~23 kB raw, loaded only when a DSN is configured); backend **479 passed / 14 skipped** plus the one documented pre-existing environment failure (`test_financial_report_tenant_privacy` sqlite case, identical on unmodified main in the Python 3.12.3 venv; CI uses the locked 3.12.16). Test errors sent in a non-production `development` environment: API event `909e85ecf379473eb5f4636645f78027` captured through the SDK; web envelope accepted by ingest with id `e986c355fa18451990c7b83503ed75be`.
- **Activation:** web monitoring activates with the release deploy (public DSN in the runtime config). API monitoring needs the one-time operator step of setting `SENTRY_DSN` on the Vercel API project at release time (runbook) — until then the API runs with monitoring off, by design.
- **Open acceptance:** exact-head GitHub Actions `all-checks-passed`; physical Android, installed-PWA, screen-reader and authenticated real-account journeys remain NOT RUN. No calculation, tax, discount, payroll or permission behaviour changed.

## Version 1.8.0 candidate — screens-agreements batch: on-demand expense form, unified customer tools + standalone statement, skeleton list loading, icon-only audit filters, invoice price+quantity row, product price currency join, reports date width, identity startup card (Linear 3A-354) — 2026-11-22 (branch, NOT merged, NOT deployed)

- **Candidate:** branch `aiba/screens-agreements-3a-354` from `2394150` (head of `aiba/bundle-under-700kb`, PR #422 — the 1.7.1 candidate). Stacked on #422 because this batch touches the extracted expenses workspace; the PR base is the bundle branch and retargets to main when #422 merges. One PR; manager review before merge; no release markers in the PR title (manager instruction 2026-11-22: review only, no deploy).
- **Audit:** the full G1–G7 + U00–U11/U24 matrix against the owner-approved screens register (2026-11-21) is recorded as a comment on Linear 3A-354. Much of the register was already implemented by the 2026-11-21 T18 slices; this batch implements the eight remaining UI gaps. No calculation, tax, discount, allocation, payroll or permission behaviour changed.
- **Changes:** (1) the expenses create form is on-demand behind a header toggle (mirrors payments; it also stays open while a submission outcome is uncertain so the retry check remains reachable); (2) customers: the shell gains a unified tools cluster (add + owner-only export + owner-only import) above the workspace — the add button bumps a new `createRequest` input on the workspace, which opens its create form (never yanking the user out of an in-progress editor); while the account statement is open the list side is hidden (not unmounted — search state survives) so the statement is a standalone view from the top of the panel; the customer directory loading state renders skeleton rows; (3) the audit filter submits in the audit-events workspace and platform-admin are icon-only with their accessible names kept; (4) invoice line rows on ≤760px put price and quantity on one row (product picker and description span the full width); (5) product prices join amount and currency with a non-breaking space in the table and the mobile card; (6) the reports ageing date field is capped at 230px on wide screens; (7) the startup card shows the approved loading character and the app title instead of the «جارٍ تشغيل التطبيق» phrase, keeping the session-check line and demoting the version data below it; (8) the product-catalog and purchasing list loading states render skeleton rows. New i18n key `expenseWorkspace.addExpense` (ar+en).
- **Escalated, not implemented:** invoice tax/discount editability and a pre-save local total (register §3.4) change calculation rules — raised to the manager as a separate decision. Font-file embedding stays blocked (the font files are not in the project). The dedicated tax-summary card design is deferred (no approved design in the register).
- **Versions:** aligned at 1.8.0 (minor: user-visible behaviour changes) — frontend package/lockfile root fields/build-info fallback, backend pyproject, FastAPI (import smoke prints 1.8.0); bilingual release notes (`v180_screens`). The committed `frontend/public/sw.js` cache name stays at its 1.6.5 release stamp, as in the 1.7.0/1.7.1 candidates.
- **Specs:** three source-text specs retargeted with dated `3A-354:` comments (aba-date-range, customer-directory, customer-module); no coverage deleted; the dead `.customer-workspace__create` CSS was removed with the moved button.
- **Local evidence:** the frontend unit suite was run directly with node (npm itself is blocked by the disk-write fault): 758 passed / 1 failed of 759 — the single failure is `loading-counter-overlap.spec.ts`, which transpiles into a temp directory and fails only with EPERM on write under the current disk fault (environment, not code; it passes where writes work). `ng build` NOT RUN locally — the build's stamp step writes generated files and the fault blocks content writes; exact-head GitHub Actions (unit tests + production build + all-checks-passed) is the build gate for this candidate. Backend suite NOT RUN — the only backend changes are the two version literals (import smoke verified); the CI backend job covers it.
- **Environment note:** local git writes are blocked by the recurring EPERM disk fault; this branch and its commit were created through the GitHub git-data API per the manager's workaround (branch ref created 2026-11-22 from `2394150`). Before/after screenshots are pending the same fault (headless Chromium cannot write PNG files locally right now); the capture harness is ready to run when writes return.
- **Open acceptance:** exact-head GitHub Actions `all-checks-passed`, before/after screenshots, physical Android, installed-PWA, screen-reader and authenticated real-account journeys remain NOT RUN.

## Version 1.7.1 candidate — bundle under 700 kB: reports, assistant, overview, expenses and notifications load on demand (Linear 3A-351) — 2026-11-22 (branch, NOT merged, NOT deployed)

- **Candidate:** branch `aiba/bundle-under-700kb` from main `7e741b3` (merge of PR #421, 1.7.0 candidate). One PR; manager review before merge; release timing decided at PR review.
- **Change (pure performance refactor, no behaviour change):** the five remaining shell tabs are extracted into standalone workspace components rendered behind `@defer (when tab === 'x')` with the standard loading placeholder and the `ui.m_deferr1` error fallback, so their code loads only when the tab is opened. Slice 1 reports (`aba-reports-workspace`, P&L + receivables ageing, data-owning), slice 2 assistant (`aba-assistant-workspace`, chat, data-owning with its own tenant context), slice 3 overview (`aba-overview-workspace`, presentation-only — the shell keeps owning the dashboard data), slice 4 expenses (`aba-expenses-workspace`, data-owning: loads expenses itself, owns the create form + uncertain-submission retry + search + table; validation/uncertain errors are emitted to the shell so the page-level error banner still shows them; after a create or a retry check it refreshes expenses + dashboard itself and emits the fresh dashboard to the shell; `refreshAfterPayrollPayment` now fetches only the dashboard and bumps `expensesRefreshTick`, which the workspace watches to reload), slice 5 notifications (`aba-notifications-workspace`, data-owning: loads on init and on business change and reloads whenever the active tab becomes 'notifications', mirroring the old setTab trigger; leaving the tab clears its success message and warning as setTab cleared the shell's; its operations message/error/warning state is a per-component copy while the shell keeps its own for suppliers/purchases/recurring; the create form stays owner-gated through the role input). The shell keeps Default change detection for the ports (the employee-payroll precedent: OnPush + plain fields leaves the view stale). The 146.83 kB Angular-core chunk, the zone.js polyfills and the already-lazy Firebase Auth / platform-admin / workspaces were deliberately NOT touched (framework cost; zoneless migration is a separate proposal).
- **Measurements (`npx ng build`, Initial total):** baseline on main `7e741b3` 774.96 kB → slice 1 762.32 kB → slice 2 746.69 kB → slice 3 717.21 kB → slice 4 706.30 kB → slice 5 **697.23 kB**. Batch target met (under 700 kB) — extraction stopped at the first slice that proved it, per the batch rule; no over-extraction. Lazy chunks on the final tree: expenses 16.96 kB, notifications ~15 kB (both load only on first tab visit).
- **Versions:** aligned at 1.7.1 (patch: no behaviour change) — frontend package/lockfile root fields/build-info fallback, backend pyproject, FastAPI; bilingual release notes (`v171_bundle`). The committed `frontend/public/sw.js` cache name is deliberately left at its 1.6.5 release stamp (`aba-shell-v1.6.5-04e9f7fe68d3`): the production build regenerates it from the frontend package version at deploy time, and the committed value is aligned at release time (the 1.6.5 precedent, commit `b79d4b0`); the 1.7.0 candidate left it the same way.
- **Specs:** retargeted with dated `3A-351:` comments; no coverage deleted. Two fidelity gaps found by specs during the slices and fixed in the components: the expenses workspace now resets `expenseSearch` on business change (the shell's former clearWorkspaceData did), and the notifications workspace mirrors setTab's tab-entry reload + tab-exit message clear via its `activeTab` input.
- **Local evidence:** frontend unit 769/769 on the exact candidate tree (commit `680f91d`); `ng build` succeeds, Initial total 697.23 kB; backend suite 475 passed / 15 skipped / 1 failed, the failure being the documented pre-existing environment failure that fails identically on unmodified main in this Python 3.12.3 venv — no backend code changed in this candidate.
- **Open acceptance:** exact-head GitHub Actions `all-checks-passed`, physical Android, installed-PWA, screen-reader and authenticated real-account journeys remain NOT RUN.

## Version 1.7.0 candidate — handover absorption: approved loading character + U12 payroll patch + November test commit (Linear 3A-346) — 2026-11-22 (branch, NOT merged, NOT deployed)

- **Candidate:** branch `aiba/handover-absorption` from main `0fbd60450bc9` (live 1.6.5, verified 2026-11-22: API `/version` 1.6.5 at that commit, `/readyz` ready — the dated live correction for 1.6.5 is recorded in `docs/RELEASE_HISTORY.md` in this candidate). Manager review before merge; release timing decided at PR review.
- **Identity (owner decision 2026-11-22):** the handover bundle identity — character + loader prototype v3 — is approved as-is (practical approval, revisable; refinements are a later batch). `aba-loading-logo` now renders the approved transparent cutout (bundle `identity/` cutout B, downscaled 1024 -> 384 px, 123 KB, served from `public/identity/loader-character.png`) as one flat decorative image with the prototype's whole-character motion: 1.44 s bob (translateY -7 px, rotate -1 deg) + synced CSS shadow ellipse at the full 96 px size; the compact size (44 px, both call sites) bobs 2 px with no shadow. The reference-counted loading state, the hidden locale label and `prefers-reduced-motion` static frame are unchanged; the provisional identity-draft name still ships nowhere. Loader source contracts were replaced one-for-one in `aba-loading-logo.spec.ts` (character/bob/shadow for disc/star/bar); the `index.html` boot fallback keeps the static SVG mark deliberately. Real-Chromium captures of the shipped component CSS + asset (light/dark x en/ar + compact + a mid-bob frame) are held with the private handover material.
- **Payroll patch evaluation (handover `u12-payroll-patch-3257f47.patch`):** read line-by-line (2 files, +36/-8: money cells join amount to currency with U+00A0; five `overflow-wrap:anywhere` become `normal`; 2 new source tests). Dry-checked: applies cleanly on its declared base `299c0939` AND on current main — the payroll component had not drifted. Decision: absorbed as-is; its spec passes 18/18.
- **November branch commit:** `299c0939` (loading-counter overlap regression spec, test-only, 344 lines) cherry-picked from `master/nov-2026-phase-1-runtime-qa`; its 11 tests pass on this tree.
- **Payroll evidence (manager decision: regenerate, do not chase the sandbox copies):** the original 80 before/after files exist only in the previous writer's sandbox (appendix via the operations manager) and are not on this machine. Regenerated set held with the private handover material: 16 real-Chromium PNGs (before/after x en/ar x 320/390/1280/1440) from a harness whose CSS is copied verbatim from the component and whose money strings are built exactly as `payrollTableRows` builds them, plus a `manifest.json` with hashes and a Range-API measurement — before: the stressed stacked net cell strands its currency in en and ar; after: no cell strands its currency anywhere (the additions expression still wraps after the plus with amount+currency joined, the patch's documented accepted behaviour). The harness models the patched surface; it is not the full authenticated app.
- **Private clause audit (handover, sensitive):** read inside the project only; nothing from it is copied into tickets, PRs or logs. Its two owner-gated security-configuration items are tracked at a safe general level in Linear 3A-348 (owner decision only); its tooling proposals overlap the existing standards track (3A-298 / PR #417) and are not duplicated.
- **Versions:** aligned at 1.7.0 (minor: additive user-facing identity feature) — frontend package/lockfile/build-info/sw fallback, backend pyproject, FastAPI; bilingual release notes (`v170_identity_loader`, `v170_payroll_currency`). No backend code, migration, dependency or workflow change.
- **Local evidence:** frontend unit 769/769 (755 baseline + 11 overlap + 2 payroll + 1 loader shadow contract); `ng build` succeeds, initial bundle 774.99 kB (the pre-existing 700 kB target remains unmet — a separate later batch); backend suite 475 passed / 15 skipped / 1 failed, the failure being the documented pre-existing environment failure that fails identically on unmodified main in this Python 3.12.3 venv (PR #417) — no backend code changed in this candidate.
- **Open acceptance:** exact-head GitHub Actions `all-checks-passed`, physical Android, installed-PWA, screen-reader and authenticated real-account journeys remain NOT RUN.

## Version 1.6.5 candidate — stock-movement idempotency (Linear 3A-342) — 2026-11-22 (branch, NOT merged, NOT deployed)

- **Candidate:** branch `aiba/stock-movement-idempotency` from main `04e9f7fe68d33e79085243b8dbbd33e1344a2468` (live 1.6.4). One PR; manager review before merge; release timing decided at PR review.
- **Change:** `POST /businesses/{id}/stock-movements` now follows the purchase-receipt idempotency precedent — a canonical UUID `Idempotency-Key` header is required (missing/malformed = 422, checked after owner authorization and the scoped product check so existing denial messages are unchanged); the canonical payload hash (product, type, normalized quantity, reason) is stored with the response snapshot in the new `stock_movement_idempotency` table (unique per business); a same-key/same-payload retry replays the original response with no second movement or audit event; same-key/different-payload = 409; a movement rejected by validation rolls its claim back, so the key stays reusable. Internal `record_stock_movement` callers (product opening, invoice issue, sales returns, purchasing) are unchanged and take no key.
- **Migration:** `0010_stock_movement_idem` (down_revision `0009_demo_rate_limit_counters`), additive only — one CREATE TABLE + one CREATE INDEX, generated SQL reviewed literally; downgrade drops both. It must be applied through the provider migration workflow before an API deploy of this version can serve stock movements; app startup does not auto-run Alembic.
- **Frontend:** no caller posts stock movements today (the inventory ledger is read-only by design and its specs forbid create/adjust actions), so there is no UI change; versions aligned at 1.6.5 (frontend package/lockfile/build-info/sw fallback, backend pyproject, FastAPI) with bilingual release notes (`v165_stock_retry`).
- **Docs correction in the same candidate:** `docs/RELEASE_HISTORY.md` gains a dated correction recording that 1.6.4 is live (API `/version` 1.6.4 @ `04e9f7fe68d3`, `/readyz` ready, web cache `aba-shell-v1.6.4-04e9f7fe68d3`, live check 2026-11-22), superseding its stale "NOT deployed" entry — the same correction pattern used for 1.5.0/1.6.1/1.6.2.
- **Local evidence:** the reproduction test is inverted (retry replays, one movement, total counted once); new `test_stock_movement_idempotency_api.py` (required/canonical key with zero side effects, replay + canonical quantity formatting, payload-conflict 409s, per-business key scope, rejected movement does not burn its key, STAFF 403 with/without key) and `test_stock_movement_idempotency_postgres_schema.py` (CI-only, skipped locally) pass; existing foreign-tenant/staff denial suites pass unchanged. Full-suite and exact-head CI results are recorded on the PR.
- **Open acceptance:** exact-head GitHub Actions `all-checks-passed` (including disposable-PostgreSQL migration + schema tests), physical Android, installed-PWA, screen-reader and authenticated real-account journeys remain NOT RUN.

## Version 1.6.2 candidate — 2026-11-21 (local prep, NOT pushed, NOT deployed)

- **Candidate:** branch `master/p2-verified-1.6.2` cut from main `a150cc230ebb9b67a8dd7bee7f2cedc14edb80b6`. Not pushed; no PR; no SHA assigned yet.
- **Change:** customers and products workspaces load on demand (#242 bundle reduction, initial bundle 952.04 kB to 749.94 kB on the combined tree; the 700 kB target is NOT met and stays open); assistant refuses explicit invoice action requests and answers read-only questions (heuristic matcher, invoice-scoped; pronoun, passive and compound requests are answered, not refused); #402 mocked-API journey and route-matrix e2e specs and starter-prompt text; shared CSV formula-prefix helper (behavior-preserving refactor); void-invoice dialog regression test; version 1.6.2 aligned in frontend/package.json, package-lock.json (root fields), build-info.ts fallback, backend/pyproject.toml, backend/app/main.py and sw.js fallback cache name; release notes in release-guide.ts and en/ar i18n.
- **Local evidence:** on the pre-version combined tree: backend assistant tests 132 passed, frontend unit 601/601, `ng build` exit 0 (749.94 kB), mocked-API Playwright 46/46. On the 1.6.2 version tree: frontend unit 601/601, backend assistant 132 passed, `ng build` exit 0 (749.94 kB), Playwright startup, invoice-payment and workspace-routing 25/25. CI must re-run everything on the exact PR head (`all-checks-passed`).
- **Open acceptance:** 700 kB bundle target; real-backend, physical Android, installed-PWA update, screen-reader and authenticated real-account journeys (G7) are NOT RUN. Playwright coverage uses mocked APIs only.

## Version 1.6.1 post-merge record — 2026-11-21

- **Merged:** PR #413 squash-merged as `a150cc230ebb9b67a8dd7bee7f2cedc14edb80b6` (single parent `35caf299`); head merged was `c2f229a36b375ce2607e63e0dd8975ea58d2c4d0`. Title carries `[release-web] [release-api]`.
- **CI:** required `all-checks-passed` green at the exact head before and after marking Ready, and green on the merge commit; `authenticated-api-smoke` was skipped (not a pass); the non-required Semaphore status was failing with an unreadable cause.
- **Deployment:** web and API production deployments Ready at `a150cc2`; API `/version` 1.6.1 at `a150cc230ebb`; `/readyz` ready; web cache `aba-shell-v1.6.1-a150cc230ebb`.
- **Smoke:** partial demo-session page and list checks plus assistant queries (the assistant POST may persist conversation state). Not a real-account authentication test.
- **Open acceptance:** physical Android and PWA install, screen reader, authenticated real-account journeys. The entry below titled "Version/docs candidate 1.6.1" is historical and is kept as written.

## Version/docs candidate 1.6.1 — 2026-11-21 (local prep, NOT pushed, NOT approved)

- **Candidate:** PR #413 head `578c0b4a` plus the version/docs commit (local only, unpushed; no SHA assigned). Branch `master/p2-copilot-repairs`, base main `35caf299`. Base/source head stays `578c0b4a`.
- **Change:** version 1.6.1 aligned in frontend/package.json, package-lock.json (root fields only), build-info.ts fallback, backend/pyproject.toml and backend/app/main.py; `frontend/public/sw.js` fallback cache name `aba-shell-v1.6.1-unknown-v3`; new RELEASE_HISTORY 1.6.1 entry (reliability fixes: recurring schedules, CSV transport, assistant counts) under a distinct title key; docs/RELEASE_HISTORY.md 1.6.1 entry (release candidate; NOT deployed) plus a dated 1.5.0 correction.
- **i18n keys:** already existed, left unchanged — `release.catalog.v161_title` (November-branch text), `release.changes.v161_purchasing`, `v161_inventory`, `v161_credit_notes`. New in this commit (en+ar) — `release.catalog.v161_reliability_title`, `release.changes.v161_schedule`, `v161_transport`, `v161_assistant`.
- **Checks (Muse-local):** focused i18n/release-guide specs 152/152; full frontend unit 600/600; production build reads 1.6.1; backend `/version` via TestClient returns 1.6.1. CI: pending.
- **Merge state:** open draft (PR #413). **Deployment state:** not deployed. **Approval state:** not approved.

---

## MASTER CI selector audit — 2026-11-19

- **Active candidate:** `master/nov-2026-phase-1-runtime-qa`, PR #401, head `d37b66b68421e0db0fd1cceaefbaa06381a544f3`; no new branch or PR.
- **Classification matrix:** frontend-only mapped component changes select impacted specs + build; frontend spec-only changes select focused specs; high-risk frontend shared/core/auth/tenant/routes/API/runtime/security/permissions/localization/accounting/inventory/audit/payroll changes select full frontend regression; backend-only independent test modules select targeted tests; backend app/security/tenant/data-integrity/models/migrations/shared fixtures/helpers select full backend regression; docs-only under `docs/` and approved root knowledge files select project-knowledge validation; dependency/lockfile changes retain full relevant tests/build/container/audits; unknown paths (including Markdown outside recognized roots), deleted/renamed/type-changed paths and missing base/diff force full regression.
- **Fail-closed controls:** selector and every selected test/build/audit/smoke job verify the exact PR candidate SHA. The backend dependency-audit job now has the missing exact-SHA assertion. `all-checks-passed` requires every selected job to succeed and every unselected job to be explicitly skipped. Disposable PostgreSQL only.
- **Regression cases:** focused frontend/backend; docs-only; high-risk frontend auth; backend security; migrations; frontend/backend dependencies; CI meta-tests; shared backend test helpers; unknown ordinary and Markdown paths; deleted/renamed paths; unavailable merge-base; selector/backend-audit exact-SHA guards.
- **Gap fixes:** shared pytest helper modules `backend/tests/test_api.py`, `test_t39_purchase_receiving_api.py`, `test_platform_admin_api.py` now force full backend regression. Arbitrary `.md` paths are no longer implicitly trusted. Exact checkout SHA is verified in `detect-changes` and `backend-dependency-audit`.
- **Exact-head CI:** run [#44528796996](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/44528796996) SUCCESS on `d37b66b68421e0db0fd1cceaefbaa06381a544f3`. `detect-changes`, `project-knowledge`, frontend regression/build/audit, full backend regression (324 passed; 23 warnings), backend container, backend dependency audit, authenticated API smoke and `all-checks-passed` all SUCCESS. Selector regression suite ran 20 tests successfully; project-knowledge validator and Slack workflow tests ran 17 and 15 tests successfully.
- **Ruleset:** active repository ruleset `26009350` applies to the default branch, requires strict `all-checks-passed` from GitHub Actions integration `15368`, blocks deletion and non-fast-forward updates, and has no bypass actors. The legacy branch-protection endpoint is unavailable to this integration (403); no protection settings were changed.
- **Outstanding separate acceptance:** #402 rendered/device/accessibility and physical Android / installed-PWA checks remain NOT RUN / BLOCKED; #403 code-level receipt and purchasing tests are present, with exact-head full backend regression green. PR #401 remains Draft / unmerged pending product acceptance. T37 remains DRAFT / NOT APPROVED.

---
## MASTER CI selector hardening follow-up — 2026-11-19

- Reopened [issue #406](https://github.com/AbdullahOmaar/ai-business-assistant/issues/406) after exact source review found that `backend/tests/test_api.py`, `test_t39_purchase_receiving_api.py`, and `test_platform_admin_api.py` are shared helper/fixture modules imported by sibling test files. Treating them as isolated changed test modules could miss dependent regressions.
- Updated `.github/workflows/ci.yml` so changes to those three shared modules run the full backend suite while retaining focused execution for independent `test_*.py` modules.
- Added a selector regression that checks all three shared modules and keeps the ordinary independent inventory-ledger test module on the targeted path.
- Current implementation commit: `71a62bbc8851d5b307fe9237625528abe16003d4`. Exact-head CI is pending; do not close #406 or reuse the previous run as evidence for this follow-up.
- Scope remains CI/governance only; no feature-owned application code, production secrets, runtime databases, or live data changed.

## MASTER execution checkpoint — Risk-based CI implementation — final closeout 2026-11-19

- **Owner decision / branch:** `master/nov-2026-phase-1-runtime-qa` remains the sole active November branch. No branch created, renamed or deleted. `main@560f3b402bfd265f8509dcbbdd1ed5988e72efbe`; active candidate is PR #401.
- **Candidate before this documentation closeout:** `d509dcab4cd61bd526769f496e010f72b45cf7a7`; PR #401 remains DRAFT / OPEN / UNMERGED and owns the Inventory Ledger + mobile UX product changes. MASTER edits were restricted to shared CI/governance paths; no feature-owned frontend/backend source was touched.
- **Change-aware selection:** ordinary mapped frontend source runs its related spec plus build; frontend spec-only changes run only impacted specs and skip build; CI meta-test-only changes run the project-knowledge job only. Backend test-only changes run changed test modules only when safely mapped. Docs/governance-only changes run focused project-knowledge validation.
- **Fail-closed broad triggers:** frontend shared/core, auth/session, tenant, routes/guards, API/runtime config, service worker, security/permissions, localization, accounting/invoice/payment, stock/inventory, audit and payroll paths run full frontend regression; locale dictionary changes also build. Backend application/security/tenant/data-integrity, model/schema/migration, fixture/conftest/helper, dependency/config and unknown paths run full backend regression. Migration checks, disposable PostgreSQL, container and dependency audits remain selected when relevant. Unknown/deleted/renamed/type-changed paths or missing merge-base/diff data force full regression.
- **CI economy:** CI meta-test-only paths `tests/test_ci_validation_scope.py`, `tests/test_project_knowledge_validator.py`, and `tests/test_github_actions_slack_failure.py` are excluded from application regression and validated by project-knowledge; all other `tests/` paths retain full fallback. Active November branch was removed from `push` triggers because PR `synchronize` is authoritative; `main` push and scheduled/manual full regression remain enabled, preventing duplicate push + PR suites.
- **Exact-head evidence on the pre-documentation candidate:** GitHub Actions run [#44525524749](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/44525524749) SUCCESS on `d509dcab4cd61bd526769f496e010f72b45cf7a7`. detect-changes, project-knowledge, frontend unit tests/build/audit, backend dependency audit/container, full backend regression with disposable PostgreSQL, authenticated API smoke and aggregate `all-checks-passed` all SUCCESS. GitGuardian Security Checks SUCCESS.
- **Correction history:** run #44463937666 SUCCESS on `21d32059eca51086e109a29df6c8d0f915d50135`. A later selector fixture attempt failed; its cumulative temp-git fixture and output-file collision were corrected in `012171e1facb2f0564b96eaf0e874ecfdd99ab80`. The final high-risk frontend selector refinement then passed run #44525524749. No failure was waived.
- **Issues:** #404 frontend map, #405 backend map and #406 MASTER integration task are CLOSED / COMPLETED by MASTER. Source-backed matrices, commands, limitations and exact-head evidence are recorded in their GitHub issue comments.
- **Governance:** canonical test-economy principles remain in `AGENTS.md`; detailed selector implementation is in `.github/workflows/ci.yml`; this checkpoint records its evidence. CI uses disposable PostgreSQL only; no runtime secrets, live DB, application records, financial semantics, provider security settings or branch protections changed. T37 remains DRAFT / NOT APPROVED.
- **Documentation follow-up:** this TASKS-only closeout advances the candidate SHA; a new exact-head GitHub Actions run is required before any merge decision. PR #401 remains Draft because MUX-07 rendered/device/accessibility/authenticated acceptance remains BLOCKED / NOT RUN.

---

## Current execution checkpoint — 2026-11-17

- **Active branch:** `master/nov-2026-phase-1-runtime-qa`.
- **Branch reconciliation:** completed. Current main `560f3b402bfd265f8509dcbbdd1ed5988e72efbe` was merged into the active November branch while preserving both branch-only commits. Merge commit: `0462f16f99dd5c2a4997fa5e2a8b7df49c7b1629` (parents: main + previous runtime-qa head `d08d5eae6f5a6291fae08ad056862f77516dd3af`). The merge resolution retained current main content and reconciled the canonical active-branch line in `AGENTS.md` to runtime-qa.
- **Current branch parity:** active branch is based on current main; only the deliberate active-branch policy line differs from main. No new branch created; no branch deleted.
- **PR #400:** closed unmerged after GitHub reported a dirty reverse-direction synchronization PR. It was not merged; reconciliation was completed as a two-parent merge commit on the existing active branch.
- **Inventory Movement Ledger:** Chat 1/Chat 2 work packages remain READY. Backend endpoint already exists; do not duplicate it. Chat 1 owns feature-local UI; Chat 2 owns focused API/tenant/idempotency tests; MASTER owns shared API client, app shell, localization and this ledger.
- **Validation:** merge ancestry and branch parity verified via GitHub compare. No application tests/build/CI run for this history/documentation-only reconciliation. Exact-head CI for the eventual integrated product candidate remains mandatory. No application code, database, migration, runtime or deployment changed.
- **Next action:** authorize Chat 2 and Chat 1 to start on the reconciled active branch with their existing path ownership; MASTER keeps shared files reserved until explicit integration handoff.

---
## Owner decision — November execution model — 2026-11-12

- **Product objective:** prioritize real product capability and end-to-end workflows; do not optimize for cosmetic changes or isolated small fixes.
- **One active November branch:** `master/nov-2026-phase-1-ux-foundation`. Continue sequentially on this branch across November phases; no new phase/task/commit branches. `docs/contributing-ci-single-source` is frozen. Existing branches/commits are preserved.
- **PR policy:** no PR for minor/cosmetic, docs-only, refactor-only, trivial fix or test-only changes. Open a PR only after a substantial coherent product outcome is complete with acceptance evidence.
- **Testing policy:** defer routine unit/browser/build/CI validation until a major outcome is assembled, then validate once on the exact candidate SHA. Run only the smallest focused check early for directly evidenced critical security/authorization/tenant/data-integrity/production-safety risks. Never bypass exact-head checks required by repository protection.
- **PR closeout:** PR #388 (docs branch) and #389 (November product branch) were closed without merge; both branches and their commits remain preserved. #389's Arabic typography refinement is retained on the single active product branch and is not a standalone release.
- **No merge/deployment/production DB write/migration authorization is implied.**

---

## November Phase 1 — Workspace URL routing — 2026-11-15

- **Branch:** `master/nov-2026-phase-1-ux-foundation`.
- **Outcome:** add stable, shareable URLs for all 20 existing workspace tab identifiers without changing business-module contracts.
- **Implementation:** `/workspace` resolves to Overview; `/workspace/{tab}` resolves to the selected destination. Interactive tab changes push browser history, Back/Forward restores the matching tab, and query/hash context is preserved. Initial deep links are applied only after authentication and workspace membership load.
- **Access behavior:** direct URLs reuse the existing `canAccessTab` policy; owner-only/team and Platform Admin destinations fail closed to Overview when unavailable. Non-Platform-Admin workspace destinations require an active business context. Backend authorization remains authoritative.
- **Refresh behavior:** `frontend/vercel.json` rewrites workspace paths to the Angular shell; the existing service worker's navigation fallback continues to return only the cached public shell offline.
- **Files:** `frontend/src/app/core/navigation/workspace-route.ts`, `frontend/src/app/workspace-route.spec.ts`, `frontend/src/app/app.component.ts`, `frontend/vercel.json`.
- **Focused validation:** six route-map tests passed in a local Node 22 `--experimental-strip-types` run using the committed helper/test logic. This is not an exact repository CI result.
- **NOT RUN:** exact-head GitHub Actions workflow, full Angular unit suite, production build, Playwright browser smoke, physical Android/PWA, and authenticated OWNER/STAFF/two-tenant journeys. The only status returned for the candidate SHA was a Semaphore push failure; Semaphore is non-authoritative under `AGENTS.md` and is not treated as a product-test failure or PASS.
- **Disposition:** implementation committed; keep Phase 1 routing acceptance **IN PROGRESS** until exact-head GitHub Actions and rendered browser navigation checks pass. No API, auth-provider, database, schema, migration, financial or production-data changes.

---

## November Phase 1 — HR mobile workspaces — 2026-11-12

- **Branch:** `master/nov-2026-phase-1-ux-foundation` (continue on the one Owner-selected November branch).
- **Work:** restructure the owner-only Employees & Payroll phone experience into Employees, Prepare pay and Payroll history workspaces. Collapse the employee profile form by default on mobile and open it on demand; route existing Edit employee / Prepare payroll / Edit draft actions to their relevant mobile workspace.
- **Desktop:** retain the existing full workflow and simultaneous employee/preparation/history surfaces.
- **Preserved contracts:** no backend/API/schema/data/financial/payroll-rule or authorization changes; server-side net pay, second-owner draft approval, one linked in-app Payroll expense on payout, no bank transfer, and owner-only salary data remain unchanged. Directory and employee selector do not expose base salary.
- **Regression coverage:** structural HR UI assertions plus rendered mobile route checks for section navigation, pane visibility and collapsed/open employee form in Arabic RTL and English LTR at existing phone widths.
- **Validation:** GitHub Actions run [43168710539](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/43168710539) completed SUCCESS on exact code candidate `0f0f6801deb969009c4e7ac39eec887888f19a9e`: frontend unit tests, production build, dependency audit, backend container, backend accounting, frontend browser smoke and aggregate `all-checks-passed` all PASS; authenticated API smoke SKIPPED by workflow condition. Browser JUnit: 22/22 PASS, 0 failures/errors/skips. The rendered route sweep captured all 18 OWNER workspace destinations at 195/360/390/430/768/1280px in RTL/LTR (216 route screenshots), plus Platform Admin Overview/Users at 360/390/430/768/1280px in both directions (20 screenshots). The 195×422 CSS viewport approximates the available layout at 200% zoom on 390×844; it is not a substitute for actual browser/device zoom acceptance. HR now also has keyboard-only section navigation, natural Tab order through all three sections, keyboard disclosure open/close, and 44px minimum tab targets. Artifact: [phase1-browser-smoke](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/43168710539/artifacts/13921421297). This remains mocked/rendered browser evidence, not live STAFF provisioning or direct authenticated cross-tenant API denial. Physical Android/PWA install/update/offline, full-product keyboard-only and screen-reader acceptance, high-contrast/actual 200% zoom, and live STAFF/second-tenant acceptance remain separate open gates.
- **Disposition:** Phase 1 remains PARTIALLY COMPLETE until all full-product acceptance evidence is available. This is bundled on the active branch; do not open a docs-only or isolated small PR.

---

## November Phase 1 — Arabic mobile heading typography — 2026-11-12

- **Branch:** `master/nov-2026-phase-1-ux-foundation` (same Phase 1 branch name restored from merged main; no parallel Phase 1 branch).
- **Base:** `main@0d28a6680a76800cdec90247cfa735ea87d3c2a9`.
- **PR disposition:** [#389](https://github.com/AbdullahOmaar/ai-business-assistant/pull/389) — CLOSED / UNMERGED on 2026-11-12 under the Owner's no-small-PR policy. The branch and all commits are preserved; this incremental typography refinement is retained for bundling with a future substantial product outcome.
- **Change:** the shared mobile page title previously applied negative Latin-style letter spacing in both locales. Arabic RTL now explicitly uses natural letter spacing for semantic h1/h2/h3 headings and eyebrow/navigation captions across the workspace, including nested Platform Admin. English/LTR tracking, title sizing and existing narrow-phone layout are unchanged.
- **Regression:** added focused source assertions for the RTL mobile-header rule and shared design-system heading overrides.
- **Files:** `frontend/src/app/shared/ui/aba-mobile-app-header.component.css`, `frontend/src/design-system.css`, `frontend/src/app/mobile-app-header.spec.ts`, `frontend/src/app/design-tokens.spec.ts`, `docs/UX_NESTED_SURFACE_INVENTORY.md`, `TASKS.md`.
- **Validation checkpoint:** run [43125325728](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/43125325728) on `2786af1c28f9b3fb967a9197397e540713092914` exposed one over-escaped test regex (419/420 unit tests passed); the matcher was corrected. Run [43125561663](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/43125561663) on `bb0a7ceec8d090122e46d8349ea399ac8e3b19bc` then passed: frontend unit tests 420/420, browser smoke 21/21, production build, dependency audit, backend accounting, backend container and aggregate `all-checks-passed` all SUCCESS; authenticated API smoke SKIPPED by workflow condition. The Owner closed PR #389 without merge on 2026-11-12. Do not rerun the suite for this standalone minor change; preserve the validated historical result above, retain the branch, and bundle the change into the next substantial product outcome.
- **Scope:** presentation CSS, regression assertion and UX evidence only. No API/backend/auth/tenant, database/schema/migration, financial, inventory/payroll semantics, production data, merge or deployment changes.
- **Phase 1 remains PARTIALLY COMPLETE:** full rendered 19-destination RTL/LTR acceptance, physical Android/PWA, keyboard/screen-reader, high-contrast/200% zoom and authenticated second-tenant acceptance remain separate NOT RUN/BLOCKED items.

---

## November Phase 1 — mobile page-title responsive polish — 2026-11-12

- **Branch:** `master/nov-2026-phase-1-ux-foundation`
- **Base:** `main@c508e918749f7eef7358023afcd92285ddae7601`
- **Work order:** Owner-approved November Phase 1 implementation. One Phase branch; changes limited to evidenced responsive UX corrections, matching regression coverage and UX evidence.
- **Confirmed finding:** PR #384 exact-head review of 144 screenshots identified the 390px English Customers page title wrapping its final character beside the fixed mobile header controls.
- **Batch:** reduce the shared mobile page-title size to 16px through 420px; retain all existing 44px touch targets; add one source-level CSS regression and one rendered Playwright assertion for the affected 390px English Customers case; record evidence in `docs/UX_NESTED_SURFACE_INVENTORY.md`.
- **Reuse / test economy:** reuse the existing 18-destination OWNER route sweep and current screenshot matrix; do not repeat unrelated tests during implementation. Final candidate must still pass the required exact-SHA GitHub Actions `all-checks-passed` aggregate and applicable security/repository gates.
- **Safety:** no API/backend/auth/tenant/DB/schema/migration, business, financial, inventory, payroll or production behavior changes. API/DB changes remain conditional on a directly evidenced necessity and separate risk-specific approvals where applicable.
- **Acceptance:** the 390px English Customers mobile heading renders on one line; 44px interactive targets remain intact; RTL/LTR and existing destination behavior are preserved. Physical Android/PWA, authenticated second-tenant, full keyboard/screen-reader, high-contrast and 200% zoom remain separate NOT RUN/BLOCKED evidence items.
- **Delivery:** implementation commit and milestone PR are tracked on this branch; merge and Production deployment are not authorized by this work order and remain separate gates.

---

## UX/UI mobile-first redesign — active Master work package — 2026-11-11 (continuation)

- **Branch:** `master/t18-mobile-ux-acceptance-20261111`
- **Base:** `main@f452ed516cac62512b08a6b1ff1a0d7e30a04498` (verified current main at branch creation).
- **Canonical task:** T18 — EPIC: MVP Frontend, Mobile & Arabic RTL UX. Status remains **PARTIALLY COMPLETE**; this branch does not claim T18 acceptance or release completion.
- **Scope:** frontend presentation and UX regression coverage only; mobile/tablet layouts, Arabic RTL / English LTR, navigation affordances, keyboard/accessibility presentation, browser tests and task evidence. Preserve the existing 19 destinations and all current feature contracts.
- **Out of scope:** API/backend, authentication/authorization semantics, tenant isolation, database/schema/migrations, invoice/payment/accounting/tax/stock/payroll behavior, external notifications, CI/provider configuration, merge and deployment.
- **Baseline:** PR #378 mobile/tablet UX and PR #382/#383 Platform Admin visual-audit coverage are already merged. The existing OWNER workspace route sweep covers 18 destinations; Platform Admin is a separate platform identity and has its own visual E2E spec. Do not duplicate these changes or infer physical-device acceptance from screenshots.
- **Acceptance checklist:**
  1. Reconfirm the 18 OWNER workspace destinations and separate Platform Admin route against current main; do not add/remove routes.
  2. Extend the rendered workspace route sweep across representative phone/tablet widths (360/390/430/768px) and Arabic RTL / English LTR, retaining desktop 1280px coverage.
  3. Inspect exact-head screenshot artifacts for clipping, horizontal overflow, unreadable labels, touch-target issues and fixed-dock/keyboard overlap; record concrete findings.
  4. Implement only evidenced presentation fixes, with regression tests; no business/API/auth/tenant/data behavior changes.
  5. Run focused checks, full frontend tests/build, security checks and exact-SHA GitHub Actions aggregate; record every NOT RUN gate honestly.
  6. Keep physical Android Chrome / installed-PWA install-update-offline, authenticated OWNER/STAFF/second-tenant, full keyboard-only, screen reader, high-contrast and 200% zoom acceptance open until directly evidenced.
- **Current checkpoint:** branch created from the verified main SHA above. First milestone extends `frontend/e2e/mobile-chat.spec.ts` route-sweep coverage with 360px, 430px and 768px RTL runs plus a 768px LTR run; 390px and 1280px remain in both directions. The route-sweep timeout is raised to 300 seconds to account for the additional rendered checks. Exact-head CI and screenshot review are pending.
- **Test-order correction:** the route sweep visits 768px and 1280px before the language toggle, so the test explicitly restores the 390px phone viewport before opening the mobile-only More menu. The earlier in-flight run is for the previous SHA and cannot validate this correction; rerun the full workflow on the new exact head.
- **Figma:** canonical Design Foundations file remains View-only / read-limit blocked; no Figma edits or replacement file are authorized or claimed.
- **Release:** no PR, merge, deployment, API/DB/schema/migration, production-data or external side effect has been performed by this continuation. Merge and deployment remain separate gates.

---

## Owner-approved GitHub Actions CI transition — effective 2026-11-10

The Owner explicitly supersedes the 2026-11-08 CircleCI-only provider directive and the earlier GitLab Free selection. GitHub remains canonical for code, branches, pull requests and release SHAs. GitHub Actions using standard GitHub-hosted `ubuntu-latest` runners is now the primary test/build/security CI provider.

- The repository is Public. Standard GitHub-hosted runner usage is free for public repositories; no self-hosted runner, paid larger runner or separate server is required.
- The single authoritative workflow is `.github/workflows/ci.yml`: backend pytest + disposable PostgreSQL migration/schema checks + project-knowledge validator, frontend unit tests, production build, npm dependency audit, Playwright browser smoke, backend container + backup/restore safety checks, and fail-closed `all-checks-passed` aggregate.
- Every substantive job verifies the checkout matches the exact workflow event SHA. Workflow permissions are read-only; test/build/security jobs require no repository secrets. No production DB or production deployment is accessed.
- CircleCI's GitHub webhook is disabled (hook 703878632); no CircleCI project schedules exist. `.circleci/config.yml` is removed in the current cleanup branch.
- GitLab CI is inactive and no longer an approved target. Do not create GitLab runners, triggers, webhooks or CI variables for this migration.
- Main is protected by active ruleset 26009350. It now strictly requires GitHub Actions App 15368 check `all-checks-passed`; Copilot review and deletion/non-fast-forward rules remain active. No separate PR-approval count is configured.
- Owner explicitly authorized CircleCI retirement and normal PR-based integration of eligible branches. Production deployment, production DB writes/migrations and gate bypasses remain separately restricted.

Implementation remains IN_PROGRESS. Existing PR #367 is repurposed from the GitLab candidate to this GitHub Actions transition. The full suite has passed on checkpoint SHA `a9f386cd40cb4c955035e97d05aee9dbd32d08d1`; this next documentation cleanup creates a new head and requires fresh exact-SHA validation. PR #367 remains Draft and unmerged pending required-check readback, maintainer self-review and remaining release gates.

## T18 mobile UX — consolidated PR #374 exact-head checkpoint — 2026-11-11

- **Candidate before this ledger update:** PR [#374](https://github.com/AbdullahOmaar/ai-business-assistant/pull/374), branch \`master/t18-mobile-ux-20261111\`, head \`c19ba411ab3385036420d42585777ea5cf18a0f8\`, base \`main@827f220da14139605294923cc5550e088c2589e3\`; 18 commits ahead / 0 behind; 9 changed paths (+453 / -44).
- **Implementation:** mobile install guidance and app header stay in normal document flow; responsive shared section headers, filters, state messages and data-preserving touch-scroll tables are aligned; mobile dock clearance uses document-level scroll padding through the full 760px mobile-shell breakpoint; state-message actions wrap at 600px; focus/scroll and footer clearance are covered in RTL/LTR browser smoke at 320/360/390/412/430/700/768/1280px. Synthetic dashboard KPI response is test-route-only and non-persistent.
- **Exact-head CI:** GitHub Actions run [42970494019](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/42970494019) on \`c19ba411...\`: frontend-unit-tests, backend-container, frontend-dependency-audit, frontend-browser-smoke, backend-accounting, frontend-production-build and fail-closed \`all-checks-passed\` all SUCCESS. The legacy Semaphore combined-status context remains FAILURE but is retired/non-authoritative under the approved GitHub Actions transition.
- **Review:** full Master maintainer diff self-review completed on the exact candidate; Greptile submitted APPROVED; all four review threads are resolved. Active ruleset requires GitHub Actions \`all-checks-passed\`; no separate PR-approval count is configured. Manual Copilot reviewer request was unavailable because the browser session was unauthenticated; no Copilot approval is claimed.
- **Scope:** nine frontend/docs/test paths only. No API/backend, authentication/tenant, DB/schema/migration, financial, inventory, payroll, production data, or dependency changes. No database/Firebase writes, Vercel setting changes, merge or deployment.
- **Release profile:** PR title includes \`[release-web]\`; merge triggers Web Production, and the Owner has explicitly authorized merge + Web Production. Current Web Production remains on main SHA \`827f220...\`; no deployment of this candidate exists. Exact branch Preview lookup returns zero deployments; Preview is disabled by project policy. API project latest Production attempt is CANCELED and \`live=false\`, but current Vercel readback does not expose the Ignore Build Step configuration/reason; API deployment isolation is therefore UNKNOWN.
- **Neon recovery/target gate:** read-only inventory identifies project \`flat-meadow-20571697\`, default main branch \`br-winter-boat-b99zgtx4\`, one manual snapshot \`snap-delicate-sky-b969hs4k\` from 2026-11-09, and historical restored branch \`br-sparkling-shape-b9hzqu3a\`. No automatic snapshot schedule exists; the restored branch is not a fresh recovery point for current main. Vercel Production \`DATABASE_URL\` metadata was read with \`decrypt=false\`; its comment records a prior endpoint mismatch/refresh request. The secret value was not decrypted. Production API → exact Neon project/branch mapping remains UNKNOWN and recovery proof remains insufficient.
- **Remaining NOT RUN:** physical Android Chrome / installed-PWA, 19-route rendered audit, screen reader, high contrast and 200% zoom. T18 remains PARTIALLY COMPLETE.
- **Disposition:** PR is code/CI/review-ready but remains OPEN / UNMERGED. Do not merge while API deployment isolation, exact Production Neon target and sufficient recovery evidence remain unproven. No production data writes or paid actions.
- **Next:** obtain non-secret authoritative API runtime/console metadata for the exact Neon project/branch; verify a current recovery point and isolated restore; verify API Ignore Build Step/project isolation. Keep secrets undecrypted and all DB/Firebase writes blocked. Once these release gates pass, proceed under the existing Owner approval and verify the exact Web Production SHA/alias.

---

## GitHub Actions exact-SHA validation checkpoint — 2026-11-10 20:24 UTC

- **PR:** [#367](https://github.com/AbdullahOmaar/ai-business-assistant/pull/367), OPEN / DRAFT / UNMERGED. Exact head: `2e63d4ade65a4ddb8289e7a5df0e59fd8f1f2552`; base: `e018c56640cc63573cdaec590fa5018148d5f662`. Ten changed paths (+414 / -257).
- **GitHub Actions:** run [42894557772](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/42894557772) completed SUCCESS on the exact head. All six substantive jobs passed: backend-accounting, frontend-unit-tests, frontend-production-build, frontend-dependency-audit, frontend-browser-smoke and backend-container. Fail-closed `all-checks-passed` aggregate also passed.
- **Backend evidence:** pytest **278 passed, 21 warnings**. Disposable PostgreSQL startup, Alembic upgrade/current/schema-drift checks, project-knowledge validator, offline migration SQL generation and `pip-audit` all passed.
- **Frontend evidence:** Playwright Chromium browser smoke **21 passed**. Frontend unit tests, production build and `npm audit --audit-level=high` passed.
- **Container/safety evidence:** backend image build/import and backup/restore safety-guard tests passed.
- **Secrets scan:** GitGuardian SUCCESS; no secrets detected across 73 commits.
- **Fallback evidence:** CircleCI reported all six substantive contexts plus its aggregate SUCCESS on the same SHA. The legacy Semaphore context reports FAILURE; Semaphore is retired/non-authoritative and must not be mistaken for a GitHub Actions failure. The combined legacy commit status remains failure because that retired context is still present.
- **Merge protection:** main is marked protected. Classic branch-protection endpoint returns 403 to this integration. Ruleset readback shows the Copilot code-review rule active and the former `main-protection-and-gitlab-sync` PR-approval ruleset disabled. Required status checks and PR/approval enforcement remain UNKNOWN until Owner/Admin UI readback.
- **Review:** no PR review submissions or inline review threads are recorded. Independent non-author review and authorized approval of this controlled CI policy change remain outstanding. Do not mark the migration VERIFIED COMPLETE, merge, or retire CircleCI.
- **Runtime warning:** the initial candidate used action major versions that emitted Node.js 20 deprecation warnings on the current runner. The next candidate updates checkout/setup-python/setup-node/upload-artifact to current Node.js 24 releases, pinned by verified full commit SHAs; it requires a fresh full exact-head run.
- **Next:** verify required-check/PR enforcement via Owner/Admin UI readback; record maintainer self-review; then reassess merge readiness. No production deployment or database operation occurred.


---

# Owner policy decision — independent reviewer requirement removed — 2026-11-10

The Owner explicitly removes the project-level separate independent-reviewer requirement for **all changes**: routine PRs, Security/Architecture changes, and canonical controlled Project Knowledge publication/update.

- Required replacement: the accountable maintainer / Project Master performs and records a full diff self-review against the exact candidate SHA.
- No separate independent reviewer is required by project policy.
- Any formal approval actually enforced by GitHub branch protection remains mandatory and must never be bypassed. This decision does not alter provider-enforced settings.
- Exact-SHA CI/security checks, Owner merge authorization, security/data-integrity controls, and separate production-deployment authorization remain unchanged.
- Governance candidate: [PR #368](https://github.com/AbdullahOmaar/ai-business-assistant/pull/368), branch `governance/remove-independent-review-gate-20261110`, live PR head (must be refreshed before action), base `e018c56640cc63573cdaec590fa5018148d5f662`. Do not rely on a copied head SHA in this ledger.
- Updated repository guidance and domain documentation: `AGENTS.md`, `CONTRIBUTING.md`, `docs/PRODUCTION_DEPLOYMENT.md`, `.github/pull_request_template.md`, `TASKS.md`, `docs/ACCOUNTING_LEDGER_DESIGN.md`, `docs/AUDIT_MASTER_PLAN.md`, `docs/SECURITY_ROUTE_INVENTORY.md`, `docs/TEAM_MONTH_ONE_PLAN.md`, and ABA-KNOW-00..04 under `docs/project-knowledge/`.
- Updated and read back canonical Notion pages: Product & Agent Operating Model, Universal Work Execution Standard, Work Package & Handoff Standard, Master Task Plan, Agent Prompt Registry, and E2E Operating Model.
- ABA-KNOW-00..04 remain DRAFT. Project Sources publication and Project Instructions UI save/readback are NOT VERIFIED.
- GitHub effective branch-protection approval requirements remain UNKNOWN pending Owner/Admin UI readback. Never bypass them.
- Documentation-only candidate. CircleCI exact-head validation on prior SHA `430afb1f2020f123371a306b5a8a1f79faffd9f1` passed all six substantive jobs and aggregate `verify-non-main/all-checks-passed`; Semaphore failure is retired/non-authoritative. Subsequent documentation-only commits advanced the candidate, so prior-SHA evidence does not transfer. Refresh exact-head CircleCI status before any merge decision. No merge, deployment, production DB write/migration, or branch-protection change.


# Historical policy conflict sweep — 2026-11-08 (superseded by Owner policy effective 2026-11-10)

- Corrected legacy wording in `AGENTS.md`, `CONTRIBUTING.md` and `docs/PRODUCTION_DEPLOYMENT.md` that could be read as (a) waiving independent review for canonical Knowledge publication or (b) allowing unapproved alternate CI runners.
- Effective rule as of 2026-11-08: CircleCI remained the sole approved CI provider; unavailable/frozen CircleCI meant NOT RUN/BLOCKED, not provider substitution. This dated rule is superseded by the explicit Owner decision effective 2026-11-10 selecting GitHub Actions as primary CI with CircleCI as transition fallback. Ordinary PR merge has no default second-reviewer gate unless required by provider/explicit security policy; canonical controlled Project Knowledge publication separately requires a non-author independent reviewer.
- This is a consistency correction to governance candidate [PR #349](https://github.com/AbdullahOmaar/ai-business-assistant/pull/349). Refresh exact head before consuming check evidence. No CI trigger/retry, tests, merge or deployment was performed.

---

# Historical canonical knowledge review gate clarification — 2026-11-08 (superseded by Owner policy effective 2026-11-10)

- Clarified that the 2026-11-06 no-default-independent-review Owner Policy applies to **ordinary PR merge**. It does not remove the separate requirement for a reviewer who did not author the content before canonical controlled Project Knowledge is published/updated.
- Mirrored the exception into `AGENTS.md`, the original `CONTRIBUTING.md` role boundary and `.github/pull_request_template.md`.
- This checkpoint is part of governance candidate [PR #349](https://github.com/AbdullahOmaar/ai-business-assistant/pull/349), branch `master/integration-operating-rules-20261108`. Base `8f2e326fce39fe45f4aebe0f1820576e45b75483`. Opening candidate head before this clarification: `ab88cc515f796a677d5c6d29c2dd3140a4b77b33`; refresh the live PR for the exact new head before using check evidence.
- Existing PR #348 remains untouched, OPEN / DRAFT / UNMERGED. No merge/deployment or CI trigger/retry. Independent knowledge review remains PENDING.

---

# Owner-authorized integration operating rules — 2026-11-08

- **Decision:** the Owner authorized Master to apply the process corrections from the integration-delay audit. Canonical operational rules are recorded in Notion Universal Work Execution Standard and Work Package & Handoff Standard; this commit mirrors them to repository guidance.
- **Governance branch:** `master/integration-operating-rules-20261108`, based on main `8f2e326fce39fe45f4aebe0f1820576e45b75483`; this is a separate documentation/policy review boundary. Existing PR #348 is intentionally untouched and frozen from additional writes while this policy branch is active.
- **PR #348 live baseline at audit:** OPEN / DRAFT / UNMERGED, branch `master/t18-uiux-hardening-20261107`, head `3ed5f7a35b771253fb94f95a46ce4c7c827ab5e5`, 277 commits, 44 paths, +5,091 / -504. Exact-head CircleCI 7/7 SUCCESS. Semaphore is retired/non-authoritative.
- **Disposition:** keep #348 DRAFT. Its review surface exceeds the new review-planning targets; full maintainer review plus rendered RTL/LTR/responsive, accessibility and Android/PWA acceptance remain outstanding/NOT RUN. Current comparison had 0 commits behind and mergeable=true; no active merge conflict was evidenced.
- **New policy:** PR review target 15 changed paths OR 800 non-generated lines (planning thresholds, not hard caps); larger candidates need genuine splitting or a staged-review plan. Shared files require a named primary writer/path boundary. CircleCI exact-SHA only, full maintainer self-review for every change, no separate project-level independent reviewer, and separate Owner merge/deployment approvals. Any formal GitHub branch-protection approval actually enforced remains mandatory.
- **Safety:** no CI trigger/retry, merge, deployment, branch rewrite, production DB action, migration or business-rule change was made in this governance change.
- **Known enforcement gap:** last recorded `main.protected=false`; ruleset API readback 403. Effective protection remains UNKNOWN until Owner/Admin UI readback.
- **Project Sources / Instructions:** uploaded Project Sources are still v1.0.0 DRAFT and were not replaced by GitHub/Notion writes. ChatGPT Project Instructions also require separate UI update/readback; no sync claim is made.
- **Next:** verify the policy documentation PR and exact-head evidence without touching #348. No separate independent knowledge review is required under the Owner policy effective 2026-11-10; canonical publication still requires authorized Owner decision and verified Project Sources UI readback. Owner/Admin to verify GitHub branch protection via UI.

---

# Release preflight fast-path — operating improvement — 2026-11-07

- **Purpose:** remove late discovery of production deployment coupling, repeated read-only verification and fragmented release handoffs across Master, Chat 1–5, QA and external agents.
- **Canonical workflow:** Notion [MWOS v1.0](https://app.notion.com/p/4099320b90fb8158bc86d8e105cfc3ea) → “Release fast path — mandatory for every workstream”; GitHub [AGENTS.md](https://github.com/AbdullahOmaar/ai-business-assistant/blob/main/AGENTS.md) → “Release fast path — mandatory for every contributor and agent”; [Production Deployment Runbook](https://github.com/AbdullahOmaar/ai-business-assistant/blob/main/docs/PRODUCTION_DEPLOYMENT.md) → “Release Preflight & Fast-Path Procedure”.
- **Implementation PR:** [#347](https://github.com/AbdullahOmaar/ai-business-assistant/pull/347), branch `master/release-preflight-fast-path-20261107`, base main `c5fe115daa72e92b4f814ee502405225e1b3dc79`. Refresh the live PR for the current head SHA before using any check evidence.
- **Files changed:** `AGENTS.md` (mandatory contributor/agent contract); `docs/PRODUCTION_DEPLOYMENT.md` (preflight, evidence packet, reuse/invalidation, owner decision, merge/deploy/live verification and role contract); `TASKS.md` (this handoff).
- **Behavioral change:** deployment coupling and affected projects must be discovered before implementation; one exact-SHA evidence packet is maintained; unchanged evidence is reused; independent reads are parallelized; dependent writes remain serialized; owner authorization is requested once with merge/deployment impact disclosed.
- **Notion:** MWOS page update and readback VERIFIED on 2026-11-07; the six-step procedure and readiness labels are present.
- **Maintainer review:** read the complete three-file PR diff. Documentation-only; no application/API/database/schema/migration/production-data/financial/payroll changes. No new permissions or bypasses.
- **CI at prior head `d2dfdfe10856226d92b7edf2e0f12ecae33dab17`:** CircleCI frontend unit tests, dependency audit, production build and backend container SUCCESS; browser smoke and backend accounting PENDING at last read. Semaphore failure is retired/non-authoritative. A new TASKS commit changes the exact head; re-check CircleCI on the latest PR SHA.
- **Status:** IN_PROGRESS — PR #347 open, not merged; no deployment. Required CircleCI checks incomplete and repository ruleset/protection enforcement is UNKNOWN from current access. No owner merge authorization requested for this documentation PR.
- **Historical note:** T18 checkpoints below are preserved as dated history, not live status. PR #346 and current main/deployment state must be refreshed from GitHub/Vercel; do not infer current state from those old snapshots.
- **Next:** verify exact-head CircleCI on the latest PR SHA, determine applicable provider/repository protection, then present one READY/BLOCKED decision packet. Merge only after explicit owner authorization and all gates.


---

# T18 merge-readiness checkpoint — 2026-11-06

- **Single active branch:** `master/t18-chat-mobile-ux-20261106`. GitHub branch inventory contains only `main` and this work branch. Implementation/test head before this documentation checkpoint: `eaf274f083139771d33ffed1ed436ed8b3411ace` (143 commits ahead / 0 behind main; 14 changed files). Main/base: `e5a765083860a9141f2f2fe366858234873120e9`. Both branches are reported unprotected; ruleset details remain UNKNOWN because the API is unavailable. No open PR exists.
- **Role/permission alignment (frontend only):** verified backend route/service contracts before gating controls. Workspace members retain customer/product create, invoice draft create/edit, purchase-order draft creation, and permitted list viewing. Owner-only actions now fail closed and are hidden from staff: invoice issue/void/payment, purchase receiving, notification queue creation, recurring-schedule creation, customer/product CSV import and CSV exports. Notification/recurring lists remain viewable where the API allows. No backend auth or product rules changed.
- **Accessible form submission:** auth, first-workspace, customer, product, payment and expense forms guard mutation handlers with Angular form validity. Product name, unit price and conditional opening quantity expose localized inline errors. Optional customer email validation and phone max length align to the existing backend contract.
- **Mutation and refresh recovery:** customer/product create, invoice draft create/issue/void, payment, expense, notification, supplier, purchase/receiving and recurring operations distinguish confirmed server mutation from a later list-refresh failure. UI warnings say not to repeat an already-confirmed operation. Workspace IDs are captured and stale completions cannot update another selected workspace or clear its loading state.
- **CSV tenant/retry safety:** product/customer file reads, previews and import confirmations are owner-only and workspace-scoped. A confirmed import clears its pending file/preview before list refresh; refresh failure becomes a warning that explicitly says not to import the file again. Stale file-read/preview completions cannot populate the next workspace.
- **Invoice view isolation:** invoice print and draft-edit requests capture the originating workspace. A print window closes if the user switches workspaces before invoice details arrive; printed business name/currency come from the captured workspace.
- **UX foundation preserved:** role-filtered 19-destination navigation; five shared UI primitives; 93 semantic design tokens; shared loading/empty/error/success states; responsive Home/module launcher; mobile More keyboard/focus/pointer behavior; session-expiry and permission-denied recovery; chat request fencing and visualViewport-aware composer. Fixed one malformed product-section close while reviewing the Angular template.
- **Regression coverage:** 65 app-template, 9 design-token, 13 workspace-load-guard and 7 module-catalog source tests (94 test declarations total). Exact-blob static source assertions passed 18/18 for permission alignment, form guards, mutation recovery, CSV safety, invoice workspace isolation and token uniqueness. Spec presence/static assertions are not test execution evidence.
- **Validation:** frontend Node tests, Angular template/production build, browser/mobile/RTL-LTR, keyboard and screen-reader checks are **NOT RUN**. Exact branch-head GitHub status is pending with zero status contexts and zero check-runs; no exact-head CircleCI pipeline evidence is available.
- **Merge gate:** user explicitly authorized merge. Merge remains **BLOCKED** by mandatory exact-candidate CircleCI validation and normal PR review. CircleCI trigger/retry freeze remains active; no replacement CI or TinyFish is allowed. The Master Task Plan says not to create a PR if it triggers prohibited CI. No PR was opened, no direct merge/bypass attempted, and no deployment performed.
- **Scope safety:** frontend/UI and task documentation only. No backend/API/database/schema/migration, production data, financial semantics, payroll rules or deployment changes.
- **Next action:** continue source-level UI review on this same branch. Resolve the CI freeze through an authorized policy decision or explicitly authorized exact-SHA CircleCI run; then create/update the PR, complete maintainer diff review, verify required checks and merge normally.

---

---

# T18 continuation checkpoint — 2026-11-06 17:45 UTC

- **Single branch:** `master/t18-chat-mobile-ux-20261106`; no second branch, no open PR. Main/base: `e5a765083860a9141f2f2fe366858234873120e9`. Exact implementation/test head before this documentation checkpoint: `bf8657c77e48ad1ab6331db91ff3ebcb5911d64a` (95 commits ahead / 0 behind main; 14 changed files in branch diff).
- **Existing UX foundation preserved:** role-filtered 19-destination navigation catalogue; five shared UI primitives; 93 semantic design tokens; shared loading/empty/error/success state feedback; responsive Home/module launcher; mobile More navigation with keyboard/focus behavior; chat request fencing and visualViewport-aware composer.
- **New P0 recovery/accessibility slice:** sign-in and first-workspace forms now expose localized inline errors with `aria-invalid`, `aria-describedby`, and polite live announcements. Touched/submitted invalid controls receive shared semantic error styling. Workspace/API permission denials are localized; denied navigation returns safely to Home; expired sessions offer sign-out/re-authentication rather than retrying a forbidden request. Workspace role changes reset a now-restricted destination to Home. Operation feedback distinguishes a successful mutation from a subsequent failed list refresh, and stale-workspace recovery is covered by source-level regression specs.
- **Source inventory:** `frontend/src/app/app.component.ts`, `frontend/src/app/app.component-template-safety.spec.ts`, `frontend/src/app/design-tokens.spec.ts`, `frontend/src/app/workspace-load-guard.ts`, `frontend/src/app/workspace-load-guard.spec.ts`, `frontend/src/app/workspace-module-catalog.ts`, `frontend/src/app/workspace-module-catalog.spec.ts`, five files under `frontend/src/app/shared/ui/`, `frontend/src/styles.css`, and this ledger.
- **Tests/evidence:** the source test files now contain 42 app-template safety tests and 8 design-token tests. Their presence is verified from exact branch blobs; **execution is NOT RUN**. Full frontend test suite, Angular template/production build, browser viewport/RTL-LTR, Android Chrome keyboard/PWA, keyboard-only and screen-reader acceptance are **NOT RUN**. No authorized local runner/browser is available. Do not infer test pass from added specs.
- **CI/release:** exact latest head `bf8657c77e48ad1ab6331db91ff3ebcb5911d64a` has no GitHub check-runs; combined status is pending with zero contexts. CI trigger/retry freeze remains active; no manual trigger/retry or replacement CI was used. Vercel preview lookup for this branch returned zero deployments. No PR, merge, deployment, backend/API/DB/schema/migration or financial/payroll change.
- **Figma:** connected Design Foundations access remains View-only; screenshot/visual verification is BLOCKED / NOT RUN.
- **Next:** continue source-level review on this same branch, reconcile the complete diff and edge cases, and keep release gates closed until an authorized non-CI validation runner/browser is available and exact-head acceptance is evidenced.

---

# T18 continuation checkpoint — 2026-11-06 17:36 UTC

- **Single branch:** `master/t18-chat-mobile-ux-20261106`; no second branch or parallel PR. Base/current main SHA: `e5a765083860a9141f2f2fe366858234873120e9`. Source-code/test head before this docs-only checkpoint: `646080f71c8c24cb3915d0d8818a6ad1ec01792a` (78 commits ahead, 0 behind main).
- **New UI recovery fixes:** authentication errors no longer show an incorrect “Retry startup” action; the existing sign-in/create-account form remains the retry path and retains its values. Switching workspaces now re-evaluates the selected destination against the newly selected workspace role and returns to Home if the previous destination is not allowed. No backend authorization behavior changed.
- **Form validation UX:** added shared visual feedback for Angular template-driven controls after touch/invalid state and for invalid controls on submitted forms. Checkboxes, radios and file inputs are excluded. No new business validation rules or API constraints were introduced.
- **Regression coverage added:** source tests cover authentication retry behavior, role-safe workspace switching, and touched/submitted form-validation styles. Static source assertions on the exact fetched blobs passed 9/9. This is not execution of the repository test suite.
- **Validation:** full frontend Node tests, Angular template/production build, browser/device, keyboard and screen-reader checks remain **NOT RUN**. No authorized local checkout/runner is available in this session. Figma remains View-only; visual/structural verification remains BLOCKED / NOT RUN.
- **CI freeze incident/evidence:** GitHub Contents API commits automatically started CircleCI for source head `646080f71c8c24cb3915d0d8818a6ad1ec01792a`; at the last read (2026-11-06 17:35:04 UTC), five CircleCI contexts were PENDING: frontend-unit-tests, frontend-browser-smoke, frontend-production-build, backend-accounting, and frontend-dependency-audit. No manual CircleCI trigger/retry was issued. Semaphore reported FAILURE but is retired/non-authoritative. Do not trigger/retry or use a replacement CI. This documentation-only commit uses `[skip ci]`.
- **Notion reconciliation:** the T18 database row still referenced prior head `c098dac2e053390d7845b19e62360b663c95f3e5` and 1 commit ahead; that snapshot conflicts with the live GitHub branch inventory/compare. Update the canonical row to the current verified GitHub head after this checkpoint. GitHub remains authoritative for branch/head.
- **Delivery:** no PR, merge, deployment, production/API/DB changes, migrations, financial semantics or payroll changes.
- **Next action:** continue source-level P0 field-validation, denied-state, success/recovery and workspace-context audit on this same branch; keep all executable and rendered checks NOT RUN until a permitted runner/browser and the CI freeze status allow them.

---

# T18 — UI/UX implementation checkpoint — 2026-11-06

- **Owner directive:** The user explicitly instructed this execution to continue UI/UX work on one existing branch. This authorizes bounded frontend-only implementation on the existing Master-owned branch and supersedes the older design-only/no-code restriction for this workstream. It does not authorize CI triggers/retries, PR creation, merge, production deployment, backend/API/database/schema/migration changes, or changes to financial/payroll semantics.
- **Single branch:** `master/t18-chat-mobile-ux-20261106`; no second branch created. Base/current main SHA: `e5a765083860a9141f2f2fe366858234873120e9`. Source implementation head before this ledger update: `6eff594e706b8d4b1f6d62f824379ad6edea0a61` (71 commits ahead, 0 behind main).
- **Existing work preserved:** the branch already contained the shared app shell, 19-destination role-filtered catalogue, grouped mobile More navigation, five shared UI primitives, and shared interaction-state migration. No parallel branch or PR exists.
- **Design-system slice implemented:**
  - Expanded `frontend/src/styles.css` into a semantic foundation for colors/status, text, typography, spacing, radii, elevation, motion, focus, layout, navigation, hero surfaces and layering (93 unique token definitions).
  - Migrated `AbaCardComponent`, `AbaMetricCardComponent`, `AbaQuickAccessCardComponent`, `AbaSectionHeaderComponent`, and `AbaStateMessageComponent` to consume the shared tokens while preserving their existing APIs and behavior.
  - Applied semantic palette/elevation/layout tokens to the workspace sidebar, navigation states, mobile dock/menu, workspace context bar, dashboard hero, sidebar width, content max width, and mobile dock height without changing the existing brand direction.
  - Unified app-wide focus rings with the shared focus-width/color/offset tokens.
  - Extended `AbaSectionHeaderComponent` to support semantic h2/h3 hierarchy and migrated nested receivables-aging and customer-statement headings plus the expense page header to the shared component.
  - Added a dedicated mobile page heading so the active destination remains visible when the desktop topbar is hidden. The title is dynamic and politely announced on navigation; platform-admin retains its own page header. The home module launcher now uses two balanced columns when viewport width allows, falling back to one column on narrow phones.
  - Added `frontend/src/app/design-tokens.spec.ts` to guard token uniqueness/coverage, shared primitive and app-shell token usage, focus visibility, reduced motion, local Arabic font fallback, and nested heading hierarchy.
- **P0 navigation defect found and fixed:** five owner-only sidebar entries (taxes, employees, audit, payments, operational health) had malformed/incomplete button markup. Repaired all five with complete `nav-item mobile-extra` structure, accessible labels/titles, active state, `aria-current`, and existing `canAccessTab` guards. Added a source regression test.
- **P0 state consistency improved:** payment feedback now uses `AbaStateMessageComponent` and explicit `info/success/warning/error` states. A confirmed payment remains success if only the subsequent list refresh fails (with a warning not to repeat the payment); failed/uncertain mutation uses error. Added source regression coverage; no API or payment semantics changed.
- **P0 workspace recovery defect found and fixed:** a failed workspace data load cleared/invalidate its request generation before the guarded `finally`, which could leave the global loading state stuck. The current-request failure path now explicitly releases loading after clearing stale workspace data and setting the error. Added a source regression test.
- **P0 mobile keyboard/pointer recovery improved:** the More menu restores focus to its persistent trigger after a secondary destination is selected or Escape dismisses it; outside pointer interaction closes it without stealing focus from the clicked target. Its `aria-controls` reference is emitted only while the controlled menu exists.
- **P0 RTL/LTR alignment corrected:** mobile More menu placement now uses logical inline offsets at both the base and responsive refinement layers. Removed later physical left/right overrides that had defeated the logical direction behavior. Added source regression coverage.
- **Static consistency review:** all 93 token names are unique; every token referenced by the app shell and five migrated components is defined (excluding the existing runtime keyboard-inset variable); all required token names in the new spec are present. Key foreground/background pairs exceed WCAG AA 4.5:1 for normal text (primary 5.47:1, secondary 4.76:1, tertiary 4.83:1; semantic states 6.84:1–8.01:1; nav/hero text pairs 4.89:1–11.95:1). Static app-source readback confirms zero malformed `<button ?` bindings, all five owner links have complete accessible markup, payment feedback ordering matches API confirmation, workspace load failure releases loading, mobile More focus/control/outside-dismissal/RTL alignment rules are wired, shell layout and focus styles consume shared tokens, nested section heading hierarchy is preserved, and the mobile active page title remains available. This is source-level/static evidence, not rendered visual QA.
- **Validation:** the new specs, full frontend Node suite, Angular template/production build, browser/device, keyboard and screen-reader checks are **NOT RUN**. CircleCI is the canonical provider, but this session must not trigger/retry it and no CircleCI connector/local runner is available. Desktop Commander device is offline. No CI result is claimed.
- **Figma:** existing AIBA Design Foundations file remains a DRAFT; Phase 2/3 Figma acceptance is not complete. Connected Figma edit/visual verification remains blocked by the previously recorded View-only seat/read limits. No replacement Figma file was created.
- **Delivery:** no PR; no merge; no deployment; no production/API/DB side effects. Open PR inventory is empty on latest refresh.
- **Next action:** continue remaining P0 app-shell/workspace-context and global validation/denied/success/recovery audit on this same branch; add focused source tests for uncovered behavior. Keep rendered visual QA and full test/build gates explicitly NOT RUN until an authorized runner/browser becomes available.

---

# Frontend release 1.3.9 — preparation checkpoint (2026-11-06)

- Base main SHA: `4ee7901250c7bfe9bcfec24fe112ce32d565d355`.
- Release implementation commit: `dd7be7eed90ebc2ef4dc023b412a81b7d8cba252` on temporary branch `release/web-1.3.9-standalone-preview-removal`; PR and final exact-head validation pending.
- Scope: frontend-only patch to ship the removal of the standalone fictional-data preview already removed from main. Frontend version `1.3.9`; API remains `1.3.5`.
- Files changed: `frontend/package.json`, `frontend/package-lock.json`, `frontend/src/app/build-info.ts`, `frontend/public/sw.js`, `frontend/src/app/release-guide.ts`, and `docs/RELEASE_HISTORY.md`.
- Metadata check: package.json and both root package-lock version fields are `1.3.9`; build-info fallback and PWA cache fallback are `1.3.9`; bilingual in-app release notes identify unchanged API `1.3.5`. Full npm tests, production build and CircleCI on the final PR head: PENDING.
- No backend code, API contract, database/schema/migration, authentication, financial semantics, payroll, production data, or Neon changes are included.
- Production deployment remains PENDING until final exact-head CircleCI, self-review, owner-authorized merge, and Vercel Web READY/SHA/version/alias verification. API must not be deployed.
- Repository target state remains only `main`; temporary release branch must be auto-deleted after merge and final inventory rechecked.
- T50 authenticated synthetic OWNER/STAFF two-tenant journeys and device/accessibility acceptance remain NOT RUN/BLOCKED pending a dedicated synthetic-only environment and identities.

---

# Demo browser acceptance closeout — 2026-11-06

## Merge and CI
- PR #342 merged at main SHA `27c670dc8572c72569ab2e67dabc2f8d9c83360f`; PR branch `test/demo-live-route-browser-acceptance-20261106` was auto-deleted by GitHub.
- Exact PR #342 head `99f074067dc6eb3fd150a83c68a735b891eca6dd`: CircleCI 7/7 PASS. Chromium job #12148 reported all four new demo tests PASS: actual `/demo/` route/local-only boundary, workspace/invoice/payment reset, isolated print popup/status, and 360px mobile no-horizontal-overflow.
- Post-merge main SHA `27c670dc8572c72569ab2e67dabc2f8d9c83360f`: CircleCI 7/7 PASS (pipeline #2330; all six jobs plus `verify-all-changes` success). SemaphoreCI remains retired/non-canonical and is not a release gate.
- Vercel Web and API records for this test-only commit were both CANCELED by their Ignored Build Step (verified from deployment events); production runtime was not redeployed.

## Build efficiency
- Web Vercel ignore rule now watches runtime paths but excludes `frontend/e2e`, `frontend/src/**/*.spec.ts`, and `frontend/src/**/*.test.ts`.
- Local Git pathspec check verified test-only changes are ignored while a real `frontend/src/app/app.component.ts` or `frontend/public/demo/index.html` change still triggers a build.
- Actual Vercel events for main SHA `27c670d` show the updated ignore command returning exit code 0 and correctly canceling the Web build. API ignore behavior also correctly canceled the test-only deployment.

## Production demo
- Web 1.3.8 remains READY at `https://ai-business-assistant-web.vercel.app`; deployed code SHA `65e431d8fa7e77aa136fca91f8cfba234c03ec08`, deployment `dpl_8QKr85KdFWMUj6tV3tbF7piF2aPK`.
- `https://ai-business-assistant-web.vercel.app/demo/` returned HTTP 200; Arabic RTL, local-only notice, reset, print status and T37 tax guard were read back.
- API remains 1.3.5 at SHA `45924b5b37da9171e0981ed727b63ba2e5e5d91802`; `/health`, `/readyz`, and `/version` return HTTP 200.
- No production DB writes, migrations, API changes, financial posting or payroll changes.

## Remaining demo scope
- The page is a fictional local-only preview, not a connected/authenticated ERP demo. No real API/DB persistence, auth, OWNER/STAFF enforcement, tenant isolation, payments, stock movements, payroll or AI model calls are exercised.
- T50 remains PARTIALLY COMPLETE. Authenticated two-tenant browser journeys, restored-DB application smoke and full device/PWA/keyboard/screen-reader acceptance remain NOT RUN.
- Existing Neon staging branch `release-staging-api-20261030` descends from the restored snapshot branch and is not verified synthetic-only; it must not be used for demo writes. No dedicated demo project/tenant or Owner/Staff test identities were provisioned.
- Open feature PRs remain #305, #306, #308 and #323. PR #323 is diverged 117 ahead / 162 behind and contains substantial unique work; do not merge wholesale. PR #305/#306/#308 retain feature or approval/migration constraints.
- Current branch inventory is 14 refs (main + 13 non-main). Merged PR branches auto-delete. Remaining closed/orphan branches retain unique feature, test, migration, or audit evidence; no additional branch was proven safe to delete. In particular, the 33-file Notion migration archive and T37-gated financial/tax work are preserved.
- Next: build a truly isolated synthetic-only demo environment with dedicated Owner/Staff identities, two tenants, deterministic fixtures and reset/rollback evidence. Do not use production or restored-snapshot customer/employee data.


---

# Historical master demo delivery checkpoint — 2026-11-06 (verified 04:06 UTC)

## Overall
- Standalone feature-preview demo: **VERIFIED COMPLETE** as a static, fictional-data showcase only. It is NOT a connected/authenticated ERP demo.
- Main at that historical checkpoint after PR #341: `342d51fac546f96626944e6dc365e615f8bdbb41`. Production Web deployment code SHA: `65e431d8fa7e77aa136fca91f8cfba234c03ec08`.
- PR #338 hardened the demo source; PR #339 published the correct asset under `frontend/public/demo/index.html`; PR #340 released Web 1.3.8. All three are merged.
- CircleCI exact candidate head for PR #340: 7/7 PASS (`ef9f4b1a97dae81284e7b9b5dc2d21246809e123`). Post-merge main SHA: 7/7 PASS. SemaphoreCI failure is a retired/non-canonical provider and is not used as a release gate.
- Production Web deployment: `dpl_8QKr85KdFWMUj6tV3tbF7piF2aPK`, state READY, alias `https://ai-business-assistant-web.vercel.app`, deployed SHA `65e431d8fa7e77aa136fca91f8cfba234c03ec08`, frontend version 1.3.8.
- Production `/demo/` readback: HTTP 200; confirmed Arabic RTL, fictional local-only notice, reset control, invoice print status, and T37 DRAFT / NOT APPROVED notice; default tax calculator and partial English toggle are absent.
- Production API remains 1.3.5 at SHA `45924b5b37da9171e0981ed727b63ba2e5e5d91802`; `/health`, `/readyz`, and `/version` return HTTP 200. API deployment was correctly skipped/canceled for the frontend-only release.
- No API behavior, production database data, schema, migration, financial posting, or payroll behavior changed in this demo release.

## What the live demo demonstrates
- Two fictional workspaces and local switching/search.
- Local invoice line editing and totals; mock payment status only.
- Stock alert, CSV validation preview and CSV export of fictional data.
- Mock assistant/source explanation, mock PWA update status, mock roles, audit display, recurring invoice preview, supplier receipt preview, JSON backup download, and invoice print preview.
- Reset restores the initial local mock state.
- Tax is deliberately disabled until T37 is approved.

## What it does NOT demonstrate
- No login, API calls, database persistence, real authorization, OWNER/STAFF enforcement, tenant isolation, real payment, stock movement, purchasing, payroll, AI model call, service-worker update, or monitoring. These cards are explicitly illustrative and must not be treated as accepted ERP workflows.
- T50 remains PARTIALLY COMPLETE: authenticated synthetic OWNER/STAFF/two-tenant journeys, restored-DB application smoke, and full mobile/PWA/keyboard/screen-reader acceptance remain NOT RUN.
- T37 remains DRAFT / NOT APPROVED. No tax, GL, AP, COGS, FX, payroll, or other unapproved financial semantics are enabled.

## Remaining engineering work
- PR #323 remains OPEN and is not mergeable: its branch is 117 commits ahead / 162 behind main, with 26 files and substantial unique work. Do not merge wholesale. Selectively salvage only after reviewing each feature against current main, acceptance criteria and gates.
- PRs #305, #306 and #308 remain open because they contain distinct feature work or approval/migration constraints; do not delete or bulk-merge them.
- Closed archival refs such as #307 are preserved because the connected GitHub integration does not expose a safe remote branch deletion operation. Merged branches are auto-deleted by GitHub.
- Next highest-value task: create a dedicated isolated demo environment with synthetic Owner/Staff identities and fixtures, then run authenticated browser journeys against the staging API/DB. No production data. Creating identities/records or changing the staging DB has not been performed; require explicit environment/identity authorization and rollback/reset evidence first.

---


# Demo production asset correction — 2026-11-06

## Production build failure diagnosis
- PR #338 was merged to main at `9c46d95cb60da86e75019a13836c23bee727de50` and main CircleCI passed 7/7.
- Its first manual Web production build failed only in the Node source suite: 106 passed, 1 failed with `ENOENT /vercel/demo/index.html`.
- Root cause: Vercel Web project root is `frontend`; the actual URL `/demo/` is served from `frontend/public/demo/index.html`. The similarly named root `demo/index.html` is not part of this project’s build root.
- Current candidate branch copies the corrected, resettable preview from root into the deployed asset `frontend/public/demo/index.html` and points the Node source regression to `../../public/demo/index.html`.
- It keeps the frontend static route in the deployed asset tree; no backend/API/database/schema/migration changes.

## Delivery
- Branch: `fix/demo-publish-asset-and-source-test-20261106`.
- PR pending exact-head CircleCI.
- Vercel Web ignore rule now watches `frontend demo`; it has been restored after the one-off build override. API ignore rule unchanged.
- The previous production deployment attempt `dpl_BUCWw3zSbpTamH86teRmY9LXseW8` failed due to the wrong test path and did NOT replace the production alias. Current Production Web remains on v1.3.7 / prior deployed SHA until a successful deployment is verified.
- No API deployment, production DB write or migration.

---

# Master demo-preview checkpoint — 2026-11-06

## Latest verified base
- Base/main before this isolated demo-preview change: `5d75fb7247d60571a004db091a1ca32a5da2eb51`.
- PR #337 merged on that base and post-merge CircleCI passed 7/7.
- Production remains Web 1.3.7 (deployed SHA `ac31d3d38f727ce24eb1b748d44a33c76344e0fd`) and API 1.3.5 (deployed SHA `45924b5b37da9171e0981ed727b63ba2e5e5d91802`). This tests/demo-preview branch is not deployed.

## Demo preview corrections in progress
- Branch: `fix/demo-preview-truth-and-recovery-20261106`.
- PR #338 is OPEN against main. Latest head after removing the unverified additional browser spec: `e63d6751b8e63b2bf8c654348b38b24a5df8adf5`. Two automatic exact-head CircleCI runs showed frontend unit tests, dependency audit, production build, backend-accounting and backend-container PASS, while `frontend-browser-smoke` FAILED inside `npx playwright test`. The connected CircleCI metadata did not expose the failing assertion/output; therefore the new standalone Playwright spec was removed rather than keeping an unverified test in the PR. The Node source regression test remains; this latest head is awaiting its automatic CircleCI run. Semaphore FAILURE is retired/non-authoritative.
- `demo/index.html` now removes the partial English switch (content remains Arabic RTL), adds a complete reset action for the mutable mock state, fixes the print popup flow by not combining `window.open` with `noopener`, and reports popup-blocked/success states in a dedicated print status element.
- The unapproved tax calculator and default percentage are removed. The demo now explicitly states that tax behavior is unavailable while T37 is DRAFT / NOT APPROVED.
- Added `frontend/src/app/demo-preview.spec.ts` source regression tests for local-only fictional data, Arabic RTL truthfulness, popup printing, T37 tax guard and reset behavior.
- Local Node suite / Angular build / browser E2E have NOT RUN in this connector session. CI will provide exact-head execution evidence.
- The standalone demo remains a fictional static preview; it does not call the real API/DB or prove authenticated OWNER/STAFF or tenant-isolation workflows.

## Current blockers / boundaries
- T50 remains PARTIALLY COMPLETE. Authenticated synthetic OWNER/STAFF/two-tenant journeys, production device/PWA, keyboard/screen-reader, and restored-DB app smoke remain NOT RUN/BLOCKED.
- No production database write or migration. No T37 financial/tax semantics enabled.
- Open feature PRs #305/#306/#308/#323 retain unique work and remain gated; no wholesale merge or destructive branch cleanup.
- PR #307 was closed as out-of-scope for this demo cycle; its branch is preserved as archival evidence because the connected GitHub action set exposes no remote branch deletion operation.

---

# Current execution checkpoint — 2026-11-06 (Master)

## Latest verified delivery
- Current main SHA: `ac31d3d38f727ce24eb1b748d44a33c76344e0fd`.
- PR #333 merged at `45924b5b37da917d98085487f091779317988966`: malformed AI-provider responses fail closed with safe 502 and no provider diagnostic/secret leakage. Exact PR-head and post-merge main CircleCI: 7/7 SUCCESS.
- PR #334 merged at `ac31d3d38f727ce24eb1b748d44a33c76344e0fd`: frontend-only accessibility patch 1.3.7. Exact PR-head CircleCI: 7/7 SUCCESS; post-merge main CircleCI: 7/7 SUCCESS.
- Web production deployment `dpl_9fFHJ45QxzMBuuoEhLkCUDwBXPDy` is READY on exact main SHA `ac31d3d38f727ce24eb1b748d44a33c76344e0fd`; alias `ai-business-assistant-web.vercel.app`; UI version 1.3.7; PWA shell cache `aba-shell-v1.3.7-ac31d3d38f72`. Root, JS, CSS, manifest and SW return HTTP 200; deployed JS contains 1.3.7 and CSS contains `#6b7280`. Frontend Node suite: 106 passed, 0 failed.
- API remains unchanged at production deployment `dpl_F6C6sZGa8HaeTuo4oBbR94NDw9NM`, SHA `45924b5b37da917d98085487f091779317988966`, version 1.3.5. `/health`=200, `/readyz`=200, `/version` confirms 1.3.5.
- Vercel auto-triggered an API production deployment for the frontend-only 1.3.7 commit despite the `[release-web]` marker. It was canceled before completion: `dpl_DJ4Z6rpgAnu1EcKukcyhRfe5r5rt`. API production remains on the prior healthy deployment.
- Updated Vercel Ignore Build Step settings: Web uses `git diff --quiet "$VERCEL_GIT_PREVIOUS_SHA" HEAD -- frontend`; API uses `git diff --quiet "$VERCEL_GIT_PREVIOUS_SHA" HEAD -- backend`. Update calls succeeded and domains were read back intact. The project-details read endpoint does not expose this field, so persisted command readback is not independently visible yet; verify on the next docs-only push that neither project deploys.

## Completed work
- T18 accessibility contrast: VERIFIED COMPLETE for source change, exact CircleCI, production Web deployment, alias/version/PWA asset checks. `#6b7280` is >=4.5:1 on target light backgrounds; dark sidebar selectors remain untouched.
- PR #333 branch `test/assistant-malformed-provider-response-20261106` was auto-deleted after merge; GitHub ref lookup returned 404.
- T03 route inventory revalidated on main: 79 route decorators / 79 unique full method+path pairs after router-prefix resolution; inventory contains 79 rows. T03 remains PARTIALLY COMPLETE because route × role × tenant E2E matrix and restored-DB smoke are incomplete.

## Branch cleanup
- The connected GitHub toolset exposes no branch/ref deletion operation. Do not emulate deletion by moving refs. PR #333 branch auto-deletion is verified.
- Remaining diverged branches are preserved where they contain unique implementation, docs, migration, or audit evidence. T37 financial semantics and competing `0006` migration branches remain blocked.

## Next actions
1. Continue T03: close remaining OWNER-positive, STAFF-denial, non-member and cross-tenant no-side-effect route/action gaps with synthetic tests; do not claim exhaustive matrix coverage until evidence exists.
2. Complete authenticated OWNER/STAFF/two-tenant browser E2E and restored-DB app smoke only with an approved safe test environment; no production DB writes.
3. Review/salvage PR #323/#305 unique features individually; do not merge divergent PRs wholesale.
4. Reconcile Vercel ignore-step behavior by observing the next docs-only commit; API must remain unchanged unless backend files change.
5. Continue to preserve T37 and payroll/migration approval boundaries.


# Master execution checkpoint — 2026-11-04 (CircleCI active / GitLab inactive)

## Owner CI directive
- The owner directed the project to use CircleCI and leave GitLab out of current CI validation.
- CircleCI is the sole active test/build/security validation provider. CircleCI execution is authorized; the previous quota freeze is superseded by the owner's later direction to resume CircleCI.
- Do not trigger, retry, or rely on GitLab pipelines or GitLab mirror status. Do not introduce GitHub Actions or Semaphore as replacement CI.
- This provider change does not waive exact-SHA validation, independent review, tenant/security checks, financial-policy approvals, merge authorization, or separate production deployment authorization.

## Verified CircleCI state
- CircleCI project: `gh/AbdullahOmaar/ai-business-assistant`; connected account ACTIVE.
- PR #318 branch: `infra/github-gitlab-safe-sync-20261030`.
- Latest previously validated candidate head: `0d9838cd484a9e4c4db88942794a8e81b1363f66`; 9 commits ahead / 0 behind current main `b16d9809f3b3d9b154581c60efcc6b9629e3bce6`; merge base equals current main; normal non-force ancestry only.
- CircleCI pipeline #2220: `6a5601c3-fb7e-445e-bce1-7e88fcdd63a6`; workflow `verify-all-changes` (`8aed5444-c609-447f-b043-e56da8732efd`) SUCCESS at 2026-11-04T14:53:56Z on exact candidate head `0d9838cd484a9e4c4db88942794a8e81b1363f66`.
- All six substantive jobs plus aggregate passed: frontend-production-build #11381; frontend-browser-smoke #11382; backend-container #11383; backend-accounting #11384; frontend-unit-tests #11385; frontend-dependency-audit #11386; aggregate `verify-all-changes/all-checks-passed`.
- Backend metadata: 253/253 tests SUCCESS. Browser smoke metadata: 14 successful test cases plus one system-output trace attachment; job SUCCESS. Artifacts: `backend-pytest.xml`, `alembic-upgrade.sql`, `pip-audit.txt`, `frontend-e2e-junit.xml`.
- PR #318 diff against current main contains only `.circleci/config.yml` (268 lines), `AGENTS.md`, and `TASKS.md`. No feature/runtime files changed. The CircleCI config validates against disposable PostgreSQL only; no production deploy or production DB write.
- This TASKS checkpoint is a documentation-only refresh. Its resulting commit must receive its own exact-head CircleCI run; PR #318 description and Notion T01 hold the latest branch SHA and status readback.
- Current main SHA remains `b16d9809f3b3d9b154581c60efcc6b9629e3bce6`; main does not contain `.circleci/config.yml` until PR #318 is approved and merged.

## Current delivery and safety state
- PR #318 is OPEN/DRAFT/UNMERGED. Pipeline #2220 is green on the immediately preceding candidate head; no independent APPROVED review exists on the current branch. Prior formal review submissions are COMMENTED on older head `99ab2f24485f9ae16e20841c066f65ced4842adb`.
- GitHub branch API reports `main.protected=false`; effective ruleset enforcement remains UNKNOWN/NOT VERIFIED. Do not merge until documented maintainer self-review and repository gates are evidenced.
- PR #315 remains OPEN/DRAFT and is not the config-delivery vehicle; do not merge its diverged ERP test scope or T37-unapproved discount/tax/return assertions wholesale.
- No GitLab pipeline was triggered. No production deployment, production database write, migration, or branch-protection change was performed.

## Next actions
1. Obtain independent Chat 5 review on the exact current PR #318 head; inspect config safety and provider-policy consistency.
2. Owner/admin verifies/configures main branch protection and required CircleCI checks; branch API currently reports `protected=false`, ruleset enforcement unverified.
3. After independent approval and authorized merge, verify resulting main SHA and run CircleCI on that exact main SHA.
4. Continue remaining prioritized project tasks in Notion order; preserve T37 and all production release/data gates.
---

# Historical prioritized work queue — 2026-10-29 (live checkpoint after PR #299; CSV OWNER-positive regression candidate)

> This opening section is the canonical live queue. Historical sections below are retained as history and must not override current evidence. Repository-wide PR/branch totals are point-in-time snapshots unless a fresh paginated inventory is recorded.

## Current verified repository state

- **Current main SHA before the CSV OWNER-positive candidate:** `072f2eb0fb91c92b577859c4ba874a5c113c2628`. It includes PR #276's STAFF-denied invoice-void no-side-effect regression (`bf0bcdaf08353f15a532e692522730f42d2258e1`), PR #297's CSV denial/no-side-effect matrix (`3c560a0f425c8a97bcbe9384c5eefb580c936025`), and PR #299's AI suggestions layout improvement (`072f2eb0fb91c92b577859c4ba874a5c113c2628`).
- **PR #276 — invoice-void STAFF denial:** MERGED at `bf0bcdaf08353f15a532e692522730f42d2258e1`; exact pre-merge CircleCI passed six substantive checks plus aggregate (7/7). It asserts denied requests cause no business-state or audit side effects.
- **PR #297 — CSV role-denial matrix:** MERGED at `3c560a0f425c8a97bcbe9384c5eefb580c936025`; exact pre-merge CircleCI and later merge-SHA CircleCI passed 7/7. STAFF and non-members are denied CSV exports/imports and protected-state/audit snapshots remain unchanged.
- **PR #299 — AI assistant suggestions layout:** MERGED at `072f2eb0fb91c92b577859c4ba874a5c113c2628`; exact merge-SHA CircleCI passed 7/7 and Vercel Web/API status contexts succeeded. Quick prompts are outside the chat panel in a compact responsive rail. No manual production deployment was initiated by this workflow.
- **CSV OWNER-positive candidate:** branch `test/security-csv-owner-positive-current-main-20261029`, based on the current main SHA above. Adds an authenticated OWNER success test for CSV exports of customers/products/expenses and valid, read-only customer/product import previews. It snapshots Customer, Product, Expense, ImportJob, and AuditEvent counts before/after. The fixture now configures/restores OWNER identity and uses actual newline escapes in CSV payloads. Exact-head CircleCI is required before merge. Local pytest/build: **NOT RUN** in this connector-only session.
- **Previous candidate CI:** the older PR #298 head failed `backend-accounting`. Source inspection found missing OWNER identity setup and double-escaped CSV newline fixtures; both are corrected in the current-main-based replacement. This is not considered verified until the replacement's exact-head checks pass.
- **Closed-unmerged branch audit:** the reconciliation ledger documents **120/120** dispositions at the last complete snapshot, including the eight subsequent closures #280, #283, #285, #286, #289, #291, #293, and #295. PR #298 was later closed without merge because it diverged from main; its intended work is preserved in current-main-based PR #301 and its disposition is recorded in `docs/BRANCH_RECONCILIATION_2026-10-28.md`. Fresh full pagination has **NOT RUN**, so the current closed-unmerged total is **NOT VERIFIED**. No stale branch was merged wholesale or deleted.
- **PR/branch inventory:** last complete paginated snapshot at main SHA `c644d8a0dd0540a68653dfa16844e2b51f51e230`: 254 PR records (134 merged, 120 closed-unmerged, 0 open) and 253 branches. Since then #297 and #299 merged, #298 closed without merge as superseded, and replacement PR #301 remains open; a fresh full pagination has **NOT RUN**, so current repository-wide totals are **NOT VERIFIED**.
- **Security tracking issue #276:** **OPEN / IN PROGRESS**. The targeted regressions do not complete the full route × role × tenant matrix. Authenticated production smoke remains **NOT RUN**; physical Android/mobile visual and screen-reader QA remain **NOT RUN**.
- **Branch cleanup:** **NOT RUN / BLOCKED** because the connected GitHub integration does not expose an authorized remote-branch delete operation. Preserve remote branches; do not emulate deletion by moving refs.
- **Production / release:** no manual production deployment was initiated by this work. PostgreSQL restore drill remains **BLOCKED** pending an approved isolated non-production target. Do not claim production readiness.

## Next actions

1. Run and inspect exact-head CircleCI on `test/security-csv-owner-positive-current-main-20261029`; investigate any failure without weakening assertions.
2. Merge only after all required checks pass, then verify the resulting main SHA and its post-merge checks.
3. Continue issue #276's remaining route × role × tenant no-write/no-audit coverage on one dedicated branch.
4. Keep authenticated production smoke, physical mobile/accessibility QA, and isolated PostgreSQL restore explicitly **NOT RUN / BLOCKED** until performed with approved access.


## Master parallel staff assignments — 2026-10-29

These are execution assignments on existing Notion tasks, not new duplicate tasks. Notion comments on the linked task pages contain the detailed work orders and must be kept in sync with this section.

1. **Staff 1 — Security & tenant isolation (Notion T03):** Continue the missing route × role × tenant coverage. Start by reviewing `docs/SECURITY_ROUTE_INVENTORY.md`, `backend/tests/test_business_tenant_boundaries.py`, and draft [PR #302](https://github.com/AbdullahOmaar/ai-business-assistant/pull/302) at head `bfda274696dc20305d5a770bb4c994770ffad6e8`. Do not duplicate PR #302 or modify its branch without coordination. Add focused regressions for uncovered routes, role/tenant denial, and no-read/no-write/no-audit side effects. Update the same T03 Notion page with exact evidence.

2. **Staff 2 — Functional regression & automation (Notion T22):** Map the critical MVP workflows to existing tests, inspect scripts and CircleCI, run targeted tests then the full available regression suite, and add only missing coverage. Include success/failure paths and duplicate/retry/idempotency cases only where current contracts are unambiguous. Coordinate with Staff 1 to avoid overlapping security tests and do not invent financial behavior while T37 contracts are open. Update the same T22 Notion page with exact commands, SHA, results, and blockers.

3. **Staff 3 — Repository / PR / CI reconciliation (Notion T01; T07 when relevant):** Re-verify current main SHA, open PR heads/bases/checks, branch inventory, and CI failures. Reconcile existing branch ledgers instead of creating duplicate reports. The totals in historical snapshots are not current counts; full pagination was last marked NOT RUN. Classify code failures vs infrastructure/provider failures and update the same T01 page; update T07 only where its CI-gate acceptance criteria were actually verified.

**Shared controls:** Isolate changes by branch and coordinate shared files. Keep Notion task pages and this ledger aligned. Record exact SHAs and test/CI links; use VERIFIED COMPLETE / PARTIALLY COMPLETE / NOT RUN / BLOCKED accurately. No branch deletion, merge, or production deployment is authorized by these assignments.


## Notion-first inter-agent communication — @n

The canonical communication contract lives in the Notion [Agent Prompt Registry](https://app.notion.com/p/407bbf2bc2c58160be0cefe4f6374d05), section **Mandatory Notion-to-Notion Agent Communication Protocol — @n**. Master and specialist chats must read and reply on existing task-page discussions; the user is not a relay. Each operational comment must identify sender/receiver, canonical task, checkpoint, exact status, evidence, next action/owner, and conflicts/dependencies. A specialist's acknowledgement is not assumed until posted by that chat. Notion is not a guaranteed push channel: resumed chats must poll/read comments; never claim a separate chat was notified or woke up automatically. Notion task pages remain canonical for assignments/status, while GitHub remains canonical for code/CI/release evidence. No merge/deploy authorization is implied.


## Current evidence baseline

- **Last fully verified main SHA:** `b84966db294c87338385508b35e98f2b2287e13e`; all six substantive CircleCI contexts plus `ci/circleci: verify-all-changes/all-checks-passed` passed **7/7** on this exact SHA. Vercel Web/API contexts still fail with `build-rate-limit`; no deployment was performed.
- **Exact-main CircleCI:** all six substantive contexts plus aggregate **7/7 PASS** on `b84966db294c87338385508b35e98f2b2287e13e`. Current Vercel Web/API contexts fail with `build-rate-limit`.
- **Production:** latest READY Web deployment remains on SHA `ecb518cf4b67b27cb82ec32c26fe6deae8bcc72a`; isolated initial bundle is 656.24 kB. API remains READY on older SHA `7e6e5847141d8f83c4045e2c927dca9a6e9e2448` (health/readiness/version returned HTTP 200 on that SHA). PR #262's backend guard is **merged but NOT DEPLOYED**. Current-main Vercel Web/API contexts fail with `build-rate-limit`; a preview attempt was rejected with HTTP 402 `api-deployments-free-per-day` (`retryAfter=86400`). No deployment was created and no paid plan was changed. Authenticated production workflows remain **NOT RUN**.
- **GitHub Actions duplicate run:** workflow run `40629143615` failed before executable steps (empty step lists); log retrieval returned 404. Root cause remains **UNVERIFIED**. CircleCI is green; do not misclassify this as an application-test failure.
- **PR #251 / Issue #244:** merged at `a62502c981fad9a63c05813ed81f86956802f83a` after exact PR-head CircleCI 7/7 PASS. The STAFF denial test asserts each of 16 denied requests returns 403 and leaves the business-scoped audit-event count unchanged, and compares all columns for business-scoped Customer, Invoice, InvoiceLine, Payment, Supplier, and PurchaseOrder records. Issue #244 remains open for broader OWNER-positive, STAFF/non-member, foreign-business ID, and full route × role × tenant no-write/no-audit coverage.
- **PR #256 / Issue #242:** **MERGED** at main SHA `ecb518cf4b67b27cb82ec32c26fe6deae8bcc72a`. Isolated initial bundle measurement is **656.24 kB**, down from 770.18 kB and 43.76 kB below the 700 kB budget. Web production deployment is READY on this SHA; API deployment remains separately blocked by `build-rate-limit`.
- **PR #261 / Issue #244:** head `28d64c10aa067f83b86041eeb296eb76dcd764ec`; five substantive CircleCI jobs PASS, but `backend-accounting` FAILS. Root cause is not verified; keep open until exact failure is diagnosed and all six jobs plus aggregate pass.
- **PR #262 / Issue #110:** **MERGED** at `cb4c8a4d297b8a526b4de6e69e7909cbd4acbce3`; exact PR head `bbeac544fb1ab5538cd990b117e706ee05ddf082` passed all six substantive CircleCI jobs plus aggregate **7/7 PASS**. It adds the service-level OWNER-only stock guard, STAFF no-write/no-audit regression, STAFF audit-log denial, and receivables-aging regression. API deployment remains blocked by the Vercel quota; this code is not yet live.
- **PR #263 / Issue #249:** **MERGED** at `f36e2ea05c07f9b27f21d0927bf8c5934d1c9a86`; nine of 109 closed-unmerged PRs have evidence-based successor dispositions documented. **91/109 remain** for semantic review; no stale branch was merged wholesale.
- **BUILD-001 / Issue #241:** PR #258 merged at `91592ede7322ad6b2450d27b88e465c2ccec2630`. `frontend/package-lock.json` is lockfile v3 with 506 package entries; JSON parse and exact root dependency/devDependency spec parity were checked before merge. Five CircleCI project dependency installs use `npm ci --no-audit --no-fund`; explicit npm audit steps remain. Exact-main CircleCI passed 7/7.
- **Repository protections:** GitHub branch API reports `main.protected=false`; required review/check enforcement is not active via branch protection. Do not bypass safeguards; repository owner should configure required checks and review policy.
- **OPS-001:** isolated PostgreSQL restore drill remains blocked pending an approved non-production target. No production restore was attempted.
- **A11Y-001 / PERF-001:** authenticated Admin keyboard/screen-reader/mobile accessibility evidence remains incomplete. Performance acceptance is now measured: 656.24 kB initial / 122.13 kB lazy Platform Admin chunk versus 770.18 kB baseline. Web is deployed on current main; API remains on older SHA due Vercel `build-rate-limit`.
- **PR-001 / Issue #249:** current inventory snapshot: **230 branches** and **223 PR records** (**113 merged, 109 closed-unmerged, 1 open: #261**). Ten orphan branches have evidence-based dispositions; PR #260 restored two missing accounting regressions; PR #262 restored the service-level OWNER guard and receivables-aging regression; PR #263 documented the first nine closed-PR dispositions; the second nine-PR audit batch is recorded in `docs/BRANCH_RECONCILIATION_2026-10-28.md` on the current reconciliation branch. The semantic audit of all 109 closed-unmerged PRs remains **INCOMPLETE** (91 still to review); no branches were deleted or stale branches bulk-merged.

## Ordered queue

| Order | ID / priority | Outcome and evidence | Acceptance gate | Status |
|---:|---|---|---|---|
| 1 | REL-001 / P0 | Last fully green main SHA `cd26226c16174377a18e38ca55837570c81f1139` has CircleCI 7/7 PASS. Web is READY on `ecb518cf4b67b27cb82ec32c26fe6deae8bcc72a`; API remains deployed on older SHA `7e6e5847141d8f83c4045e2c927dca9a6e9e2448`. Current-main Vercel Web/API contexts fail with `build-rate-limit`; the ledger-only commit requires fresh CircleCI verification. | Keep exact-main CircleCI green; retry API deployment only after the quota recovers; no paid upgrade without authorization. | PARTIALLY VERIFIED (Web deployed; API deployment blocked) |
| 2 | FIN-SEC-001 / P0 — PR #254 | Merged at `91c86932c3344fff395058724f5d44ae4ee06dbd`; payment replay and OWNER/STAFF financial-posting regressions are present on main. Exact-main CircleCI is 7/7 PASS. | Keep regression tests and exact-main CI green. | VERIFIED MERGED |
| 3 | SEC-001 / P0 — PR #251 / Issue #244 | Merged at `a62502c981fad9a63c05813ed81f86956802f83a` after exact PR-head CircleCI 7/7 PASS. Per-request STAFF denial/no-audit and protected-row snapshot assertions are on main. | Continue broader OWNER-positive/non-member/foreign-tenant route coverage under issue #244. | VERIFIED MERGED (incremental scope; issue remains open) |
| 4 | SEC-SVC-001 / P0 — Issue #110 | **VERIFIED MERGED** in PR #262 at `cb4c8a4d297b8a526b4de6e69e7909cbd4acbce3`; exact PR head passed CircleCI 7/7. Service-level stock posting is OWNER-only; STAFF catalog creation remains allowed; regressions cover no-write/no-audit, OWNER success, STAFF audit-log denial, and receivables-aging. API deployment remains blocked, so this code is not live. | Preserve approved OWNER/STAFF matrix; verify API deployment and safe health/version smoke after Vercel quota recovery. | VERIFIED MERGED / DEPLOYMENT PENDING |
| 5 | SEC-FOREIGN-001 / P0 — PR #261 / Issue #244 | Five substantive CircleCI jobs PASS; `backend-accounting` FAILS on head `28d64c10aa067f83b86041eeb296eb76dcd764ec`; exact root cause not verified. | Diagnose the backend-accounting failure, rerun all six substantive jobs plus aggregate on exact head, and preserve foreign-tenant no-write/no-audit assertions. | IN_PROGRESS |
| 6 | CI-007 / P0 — Issue #240 | CircleCI aggregate and all six substantive contexts PASS on last fully green main `cd26226c16174377a18e38ca55837570c81f1139`; GitHub Actions still fails before executable steps; `main.protected=false`; Vercel Web/API contexts fail with `build-rate-limit`. | Recheck exact-main CircleCI after ledger refresh; repository owner configures required-check/review rules. No bypass. | IN PROGRESS |
| 7 | PR-001 / P1 — Issue #249 | PR #263 merged an evidence-based audit of 9/109 closed-unmerged PRs; **100 remain**. PR #262 restored the service-level OWNER guard and receivables-aging regression; PR #260 restored two accounting unit regressions. | Continue source/test/successor-chain audit for all remaining 100 closed-unmerged PRs; restore only proven missing intended behavior. | IN_PROGRESS |
| 8 | BUILD-001 / P1 — Issue #241 | PR #258 merged at `91592ede7322ad6b2450d27b88e465c2ccec2630`; lockfile v3 and five `npm ci` project installs are present; exact-main CircleCI 7/7 PASS. | Keep lockfile consistent with package manifest and preserve explicit audits. | VERIFIED MERGED |
| 9 | OPS-001 / P1 — Issue #106 | Full isolated PostgreSQL restore drill not evidenced; no approved restore target available. | Use an approved free/non-production target only; validate integrity and document RPO/RTO. No production DB operation. | BLOCKED |
| 10 | A11Y-001 / P1 | Platform Admin keyboard, screen-reader, mobile and WCAG 2.2 AA evidence remains incomplete. | Run accessibility checks on exact current SHA, fix findings, rerun. | NOT RUN |
| 11 | PERF-001 / P2 — Issue #242 / PR #256 | **VERIFIED COMPLETE:** merged at `ecb518cf4b67b27cb82ec32c26fe6deae8bcc72a`; isolated initial bundle measured **656.24 kB** (baseline 770.18 kB, 43.76 kB below 700 kB); Web deployment READY on this SHA. API deployment remains separately blocked by Vercel rate-limit. | Keep the 700 kB budget; verify API deployment after rate-limit recovery. | VERIFIED MERGED / MEASUREMENT VERIFIED |

## Execution discipline and next actions

1. Recheck exact-main CircleCI after this ledger-only commit; last fully green SHA `cd26226c16174377a18e38ca55837570c81f1139` passed 7/7. Web is deployed on `ecb518`; API remains on old SHA `7e6e5847141d` and its Vercel context is blocked by `build-rate-limit`.
2. Keep issue #244 open for broader OWNER-positive, STAFF/non-member, foreign-business ID, and full route × role × tenant no-write/no-audit coverage. PR #261's backend-accounting failure remains unresolved; the exact CI failure logs are inaccessible through the available connection.
3. Continue the semantic audit of the 100 remaining closed-unmerged PRs. PR #263 documented nine dispositions; PR #260 restored two accounting regressions; PR #262 restored the service-level OWNER guard and receivables-aging test. Never bulk merge stale branches.
4. PR #256 is merged and its measured initial bundle is 656.24 kB; keep the 700 kB budget. Retry the API deployment only after Vercel quota recovery; do not upgrade the plan without authorization.
5. The service-level stock-posting guard and receivables/audit regressions are merged in PR #262; production API verification is pending Vercel quota recovery. OPS restore drill remains blocked until an approved isolated non-production target exists; accessibility review remains NOT RUN. No production DB restore, paid plan upgrade, auth-policy mutation, or protection bypass is authorized.

---


## Platform Admin — five-task execution — 2026-10-27

Scope: keep all Admin work on `feat/platform-admin-user-directory-and-roles`; merge only after exact-head checks pass.

| ID | Task | Status | Evidence / acceptance gate |
| --- | --- | --- | --- |
| ADM-01 | Harden Firebase User Directory lookups and delegated-role authorization. | VERIFIED (isolated backend suite) | Typed `auth.UserNotFoundError`, exact UID/email lookup, cursor forwarding, and least-privilege regression tests. `python -m pytest -q --disable-warnings --tb=short -rN`: **184 passed, 5 skipped, 11 warnings**; `python -m compileall -q app tests` exit 0. |
| ADM-02 | Preserve Platform Admin access when the signed-in root admin has no workspace. | VERIFIED (isolated frontend/E2E) | Empty-workspace tab ordering fix retained. Frontend unit suite **18 passed**; `npm run build` exit 0; Playwright Admin E2E passed locally after fixing the Firebase account lookup mock and role-cell selector. Angular emitted existing NG8107 warnings. |
| ADM-03 | Prove the signed-in directory/search/role-grant flow in Chromium E2E. | LOCAL PASS; exact-head CI pending | Local Chromium E2E: **1 passed**. The initial failure was traced to `accounts:lookup` returning an empty Firebase user list; the mock now returns the signed-in test user. The role-grant assertion now targets the exact role cell. Need green CircleCI Browser Smoke on the latest commit. |
| ADM-04 | Reconcile the Admin changes with the latest mainline without losing unrelated main changes. | VERIFIED (tree/refs) | Sync commit `874ad67dafa2036977e7fbe0b2bc089e745833ef` has parents `main` `955e2314439a32a0266936da0d03947de61e8ec7` and prior feature head `50ccb09e3bd4842c30a3ed64406bc2660b74d928`. Main ref was rechecked at `955e231...`; recheck before merge. |
| ADM-05 | Run release gates, review permissions/PR state, then merge PR #202. | IN_PROGRESS / merge blocked | PR #202 remains Draft. Prior sync head passed backend-container, frontend-quality and backend-accounting but failed Browser Smoke; fixes were committed at `372a71c` (Firebase lookup mock) and `427cbb7` (role-cell assertion). Exact-head CircleCI is running/pending; keep Draft and do not bypass unknown branch-protection requirements. |

Additional checks: `npm audit --audit-level=high` reported **0 vulnerabilities**. Earlier `pip-audit` and offline Alembic SQL generation passed on prior snapshots. Live authenticated Firebase E2E and production bootstrap remain NOT RUN; no production configuration, secrets, database data, or deployment were changed. Isolated sandbox results are not a substitute for exact-head CI.
---

## ADM-MEM-001 — Owner-managed workspace memberships — 2026-10-28

- Status: IN_PROGRESS — conflict-resolved candidate prepared against the latest main SHA `53ecc6bac5d4e45a5fab5375d4fe067822d9ffa1`; exact-head CI and merge are pending.
- Scope: owner-only membership listing, role changes, and member removal; audit events for role changes/removal; protect the last owner; workspace-row locking for concurrent membership mutations; reject extra payload fields.
- Conflict resolution: keep the current-main timezone-aware dashboard and sales-return changes, then integrate only the membership model/routes from the stale branch. No unrelated operations/accounting PRs are included.
- Regression gates: list/promote/demote/remove, last-owner protection, non-owner denial, extra-field rejection, and audit events in `backend/tests/test_membership_management_api.py`.
- Acceptance: all required CircleCI checks pass on the exact PR head; then merge, verify main SHA and deployment SHA/version parity, and run safe production smoke checks.
- Exact-head checks before this candidate: NOT RUN. Production deployment: NOT RUN.

---

## Operations readiness API re-integrated on current main — 2026-10-27

- Added tenant-authorized supplier create/list, purchase-order list, recurring-invoice schedule list, and owner-only read-only operational health endpoints.
- Added regression coverage for list/create flows, workspace isolation, and owner-only health access. Exact-head CI is required before merge.

## Owner data-integrity review UI — 2026-10-27

- Added owner-gated, read-only UI for the existing workspace-authorized data-integrity report, including unlinked issued invoices and payment allocation currency/customer mismatches.
- Added regression coverage for owner gating, API wiring, and clearing report state on workspace switches.
- Validation must pass on the exact current-main PR head before merge; no production deployment performed.

## Customer search by contact fields — 2026-10-27

- Extended the workspace-scoped customer `q` filter to match name, email, and phone while retaining active-customer and tenant scoping.
- Added API regression coverage for all three fields. Fresh checks on the current-main candidate are required before merge.

## Tax summary report re-integrated on current main — 2026-10-27

- Added an owner-gated, workspace-authorized tax summary endpoint and bilingual UI, using saved tax totals from issued invoices, date filtering, and separate totals per currency.
- Added API regression coverage for currency separation, date ranges, and workspace authorization. This operational report is not a jurisdiction-specific tax filing.
- Exact-head CircleCI gates are required before merge; no production deployment performed.

## Admin Firebase directory failure-path regression tests — 2026-10-27

- Added regression coverage for missing Firebase accounts and unavailable directory lookups; failures must not persist role grants or audit events and must not leak upstream exception details.
- Original PR head passed four CircleCI checks; this refreshed, main-based candidate requires new checks before merge.

## Payment failure feedback re-integrated on current main — 2026-10-27

- Reapplied the payment error UX fix to current main without merging the stale branch history: payment API errors render as an accessible alert in the payment panel, preserve entered values and the idempotency key on uncertain outcomes, and clear error state on a new attempt or success.
- Added/updated the payment UI regression test. Exact-head CircleCI validation is required before merge; no payment was created and no production deployment was performed.



## Review findings addressed for expense UI — 2026-10-27

- Fixed numeric input handling: Angular's number value accessor can produce a numeric runtime value, so the form now stringifies the value before trimming/serializing it. Added a regression assertion that forbids direct `expenseAmount.trim()`.
- Preserved local wall-clock defaults/resets for `datetime-local` inputs and added a regression assertion so UTC conversion does not shift the intended entry date.


## Expense retry safety — 2026-10-27

- PR #35 exact-head source adds a same-session safeguard for ambiguous expense-save failures: it disables repeat submission and editable fields until the latest workspace expense list/dashboard refresh succeeds. The user is prompted to inspect recent entries before retrying.
- This is a UI-level safeguard, not a substitute for persistent server-side idempotency; the current database schema has no expense idempotency key. Adding database idempotency requires a coordinated migration/release and is not included in this PR. No production schema changes were applied.



## Expense management UI re-integrated on current main — 2026-10-27

- Reworked the stale PR #35 expense entry/history feature against current main instead of merging its 200+ commits of obsolete ancestry.
- Added typed API access, validation for positive amounts and valid local date/time, workspace-specific loading/refresh, bilingual navigation and form, and regression coverage.
- Exact-head CircleCI validation is required before merge. No production deployment was performed.



## Angular template parse failure fixed — 2026-10-27

- Vercel Preview of exact diagnostic SHA `969bd23caee3d795ce19aad0141e1b074c9b53ab` proved the frontend unit suite passed **19/19**, then Angular production build failed with `NG5002` at `frontend/src/app/app.component.ts:77`: the mobile More button's `[class.active]` attribute had an extra double quote after `tab === 'release-guide'`.
- Removed the duplicate quote and added `frontend/src/app/app.component-template-safety.spec.ts` to prevent this exact regression. The fix is not verified until the new exact-head build and CircleCI checks pass.
- No production deployment or database operation was performed.


## Current mainline integration — 2026-10-27 17:35 UTC

- **Mainline after PR #115:** merged commit `11c9308eb935f4305a49c946b6cdae50130516f0`. At the checkpoint before the release reconciliation, all four CircleCI checks and both Vercel status contexts reported success on this SHA. The PR #115 merge includes issued-invoice printing with HTML escaping and focused source regression tests; manual Android Chrome / installed-PWA print-to-PDF smoke remains unverified.
- **REL-001 / PR #192:** branch `integrate/release-v1-3-main-20261027` refreshed against the current mainline. Integration commit `d8c36a12232aee6578d9ca9f48b6c1d14c919297` preserves the v1.3.0 invoice allocation/outstanding balance, opening stock, and bilingual release guide changes while manually composing them with PR #115's print action. On this exact SHA, backend-container and backend-accounting passed; frontend-quality failed and browser-smoke remained pending. The failure root cause is not yet evidenced by CircleCI logs; this checkpoint must not be treated as verified.
- **OPS-001 / PR #135:** backup/restore drill branch refreshed against the same mainline; local shell syntax checks and two non-destructive output-safety cases passed. Exact-head CircleCI was still running at the time of this checkpoint. The production backup/restore drill itself is NOT RUN because no approved source credentials and isolated restore target were available.
- **Release safety:** these are source/preview validation steps only. No production deployment or production database operation was performed.


# Mainline integration checkpoint — 2026-10-27

- **PR #183 — VERIFIED MERGED:** CI/browser smoke and contributor governance merged as d979c59c725b398b132a52cfa0f824edde96fd95. Four CircleCI checks passed on its exact head and four checks passed on main after the merge.
- **PR #191 — VERIFIED MERGED:** PostgreSQL financial concurrency tests and payment idempotency savepoint recovery merged as 4538cf4de7f44e1a4e031f770157a780830f9259. All four CircleCI checks passed on the exact candidate and main after merge.
- **REL-001 — IN_PROGRESS:** integrating the v1.3.0 invoice/payment/stock/feature-guide slice on top of current main while preserving the merged concurrency fix. This is source integration only; no production deployment is authorized by this checkpoint.
- **ADMIN-001 — IN_PROGRESS:** Platform Admin user directory/role-grant changes remain separate until reconciled with the release guide/navigation and verified on the current mainline.
- **CI status:** the exact current main SHA 4538cf4de7f44e1a4e031f770157a780830f9259 has successful CircleCI backend-container, backend-accounting, frontend-quality, and frontend-browser-smoke checks. Vercel status contexts also reported success; this alone does not establish deployed source/version parity.
- **Release safety:** do not mark v1.3.0 live until production web/API deployed SHA and version parity plus health/readiness and relevant safe smoke checks are verified.

---

# Project Task Ledger

> **Active index updated 2026-10-27.** The queue below is the current summary; older checkpoints are historical evidence and may describe past states. Reconcile every status with current source, GitHub, CI, and deployment evidence.

## Task states

Use only `TODO`, `IN_PROGRESS`, `BLOCKED`, and `VERIFIED` for current work. A state is not proof by itself: record an exact SHA and observable evidence. Say **NOT RUN** when a check was not executed. Mark **BLOCKED** when a concrete permission, approval, or infrastructure issue prevents the next gate.

## Prioritized active queue

| ID | Priority | Task / outcome | Accountable role | Status | Acceptance gate / evidence |
| --- | --- | --- | --- | --- | --- |
| GOV-001 | P1 | Publish roles, task-contract rules, PR ownership, and review/release responsibilities for every contributor. | Engineering Coordinator + Task Steward | IN_PROGRESS | `CONTRIBUTING.md`, README and PR template are aligned. PR #239 has exact-head CircleCI 4/4 PASS, but its automated Codex review hit the usage limit; under the Owner policy effective 2026-11-10, governance acceptance uses documented maintainer self-review rather than a separate independent reviewer. |
| CI-001 | P1 | Keep the alternate CI path reproducible and validate the current candidate. | CI Operator + QA Owner | IN_PROGRESS | Financial PR #236 candidate `96f2e03e4cca34d4be86c57a0490f33147365e77` passed all four CircleCI contexts (runs 1325–1328). Admin PR #238 candidate `20a66c94a4e816026bef57ba8528db89c3e5d914` passed all four jobs plus aggregate `all-checks-passed` (runs 1410–1413 and workflow `39d6ac4d-4a47-47b8-acf4-33b29c317630`). GitHub Actions failures remain unresolved because job logs are inaccessible; do not infer their causes. |
| CI-002 | P1 | Classify GitHub Actions failures without spending exhausted runner allowance. | CI Operator | BLOCKED | On the latest PR head, `backend`, `frontend`, Python audit and JavaScript audit checks failed; connected job step lists were empty and log download returned 404. GitGuardian secret scan passed. The failures are unresolved infrastructure/runner evidence, not proof of application-test failure or success. Do not rerun Actions while the allowance is exhausted. |
| REL-001 | P0 | Reconcile source version and the production API deployment before a release. | Release Operator + Repository Owner | BLOCKED | Vercel reports production web READY on SHA `bb6ca65035b7afff3e087c2f9ab0797bfdf0b93e` and production API READY on SHA `82af326ffeec2188b5b837d86af1a76763f02fc6`; newer deployment attempts were cancelled. Verify live `/version`, `/health`, `/readyz`, aliases and deployment settings, then get release approval and deploy once safely. This audit did not deploy. |
| PR-001 | P1 | Triage stale, overlapping and chained PRs without losing unique code/tests. | Engineering Coordinator | IN_PROGRESS | Live GitHub inventory at `7506c65b7ede1bb66aa3af5024628ab507b6f18b`: 214 branches (213 non-main), 209 PR records (101 merged, 107 closed-unmerged, 1 open: #239). Nine branches have no matching current PR head; classify before deletion. |
| SEC-001 | P0 | Verify server-side authentication, authorization and tenant-isolation controls. | Security Verification Owner + QA Owner | IN_PROGRESS | Opening-stock OWNER fix merged via PR #225 with exact-head CircleCI 4/4 and GitGuardian success. Continue route-to-persistence, unauthenticated, unauthorized-role, cross-business, malformed-input and mismatched-reference negative coverage. |
| FIN-001 | P0 | Verify invoice/payment/stock integrity across retries, concurrency and lifecycle transitions. | Security / Financial Verification Owner + QA Owner | IN_PROGRESS | Main guards against void-after-approved-return (commit `6fde1b7`). PR #236 adds a PostgreSQL race test for return approval versus invoice void and passes CircleCI 4/4 on exact head `96f2e03e4cca34d4be86c57a0490f33147365e77`; supplemental isolated PostgreSQL test passed 5/5 on a non-exact snapshot. Maintainer self-review and clean exact-head local integration remain NOT RUN. Continue payment idempotency/allocation, repeated-SKU stock, currency/rounding and lifecycle coverage. |
| OPS-001 | P1 | Prove backup/restore recovers to an isolated database. | Operations / Release Operator | BLOCKED | PR #234 merged isolated restore target-catalog validation and deterministic no-real-database safety tests. A full encrypted backup/checksum/isolated-restore drill remains BLOCKED without an approved isolated target and credentials. Never test against production. |
| DOC-001 | P2 | Reconcile remaining documentation and task status with current source and production. | Documentation / Task Steward | IN_PROGRESS | Keep README, ADRs, runbooks, PR descriptions and the current task index consistent; preserve dated historical checkpoints but never treat them as current without reconciliation. |
| PR-REVIEW-001 | P1 | Review high-risk open PRs in dependency order. | Engineering Coordinator + Security Verification Owner | IN_PROGRESS | Reviewed metadata and exact-head CircleCI for #236 and #238; both remain Draft. Under the Owner policy effective 2026-11-10, no separate independent reviewer is required. Record the accountable maintainer's full self-review and verify any formal GitHub branch-protection approval actually enforced before merge. #239 has 4/4 CircleCI; its Codex review was unavailable due to usage limit. #173/#176/#187/#189 are closed-unmerged; #183 and #135 are merged. Continue checking unique changes and replacement PRs before branch cleanup. |

## Execution order

1. Finish this contributor-role and architecture-documentation correction, then verify all applicable checks on its exact new SHA.
2. Keep production release blocked until actual aliases/version/SHA and readiness are reconciled; deployment is outside this audit.
3. Reconcile overlapping CI work in #173 and #183, preserving the financial concurrency source/tests from #173 and browser smoke coverage from #183. Do not merge either blindly.
4. Diagnose runner failures from available run metadata/logs. If logs remain inaccessible, keep the infrastructure blocker explicit and rely only on the CircleCI jobs actually observed passing.
5. Triage open PRs by overlap, stale base and dependencies. Preserve unique changes and tests before closing or consolidating anything.
6. Complete security, financial and restore verification; update each task only with exact-SHA evidence.

## Audit evidence and limitations — 2026-10-27 17:31 Cairo

- Reviewed `AGENTS.md`, `README.md`, `TASKS.md`, accepted ADR-001, architecture baseline, security route inventory, production deployment runbook, PR template, four GitHub workflow files, open PR metadata, PR #183 diff, CircleCI statuses and Vercel production deployment metadata.
- Added `CONTRIBUTING.md`; aligned `docs/ARCHITECTURE_BASELINE.md` with accepted ADR-001; linked the guide from README; and added ownership/reviewer fields to the PR template.
- CircleCI exact-head evidence before these documentation commits: all four jobs passed on `14009b414e226297023618452317e0777522238b` at links https://circleci.com/gh/AbdullahOmaar/ai-business-assistant/5 through /8. Fresh checks on `392b47b9d0a7712e07e022b189bb6012bc04731d` must finish before GOV-001/CI-001 can be verified.
- GitHub Actions checks fail with no accessible job-step summaries/logs; their precise root cause remains unverified. No Actions rerun, merge, production deployment, production-data mutation, secret change, or PR closure was performed.
- Vercel production deployment metadata identifies the active READY web/API SHAs above, while newer deployment attempts were cancelled. Live endpoint version/readiness smoke was **NOT RUN** in this audit.
- Overall audit status: **PARTIALLY COMPLETE**. Governance documentation is authored; full PR triage, security/financial regression verification, CI runner diagnosis, and production-release reconciliation remain open.

---

## Historical workflow policy checkpoint — 2026-10-27

## Engineering process rules (adopted)

- **Branch discipline:** Avoid one branch per tiny task/edit. Group related changes, implementation, tests, and documentation into one coherent work item and PR. Reuse an existing in-progress branch when safe; split only for independent release/review/safety boundaries. Check open PRs first and prevent duplicate work.
- **Deployment discipline:** Production deployment is tied to a meaningful release, not every small task or commit. Batch related changes, complete validation, merge the release candidate, and deploy once per affected project for an important feature/feature bundle or critical fix. Do not redeploy an unaffected project.
- **Release safeguards:** Before deployment, confirm the exact main SHA, applicable checks, release markers ([release-web] / [release-api]), and Ignore Build Step behavior. Do not repeatedly retry quota-blocked deployments. Verify READY state, deployed SHA/version, health/readiness, and relevant smoke checks afterward.
- **Exceptions:** A critical security/production fix can be expedited with focused tests and documented evidence; required protections and authorization are never bypassed.

## Acceptance / verification

- Rules are recorded in AGENTS.md for all coding agents and in docs/PRODUCTION_DEPLOYMENT.md for release operators.
- This checkpoint records policy adoption only; it does not change application behavior or authorize a production deployment.
- Status: **IN_PROGRESS** until the documentation PR is reviewed/merged. No tests or deployment are required for this documentation-only change; GitHub checks remain the source of merge-gate evidence.

---

# Latest verified release checkpoint — 2026-10-27 00:20 UTC

This checkpoint supersedes older release notes below where they describe PR #168 as open, the frontend deploy as canceled, or the deployed frontend as the pre-payment-safety version. Historical records remain for audit.

## Ordered task status

1. **TASK-01 — Accounting, authorization, and tenant isolation: IN_PROGRESS.** PR #161 and #166 are merged. The tested backend candidate returned 144 passed, 1 skipped, including OWNER-only invoice issue/void and STAFF denial tests. Python dependency audit reported no known vulnerabilities. Full Firebase invalid-token and all-route tenant-isolation tests remain unverified against production.
2. **TASK-02 — GitHub Actions and container/security gates: BLOCKED.** Hosted jobs previously failed before executable steps/logs appeared because runner allocation was unavailable under the current allowance. Do not call it a passing CI result. A Docker/Podman container build was not possible in the alternate sandbox. Use an authorized free runner or restore GitHub-hosted Actions execution before calling the full CI gate VERIFIED.
3. **TASK-03 — PR reconciliation: VERIFIED for this release slice.** PR #161 merged as `0e4627f51a627ee3eba8ab2b6076724ccc9f3c35`; #166 merged as `5c71c9c2b622b7ec8009e26d959030a570a8db98`; #167 reconciled the task ledger as `021f964bdb839e9610a3b8690833ae1537269258`; #168 payment/report UI safety merged as `96cefa42b68a94ddc87b10563c3c26bd6784c394`.
4. **TASK-04 — Frontend build and payment/report safety: VERIFIED for bundle/tests; browser-level behavior IN_PROGRESS.** PR #168 Preview `dpl_53nUgACae3r8gA6t4B2FaHGuCaVi` was READY on head `6edeb62fe37a0e072e248fd976cf0d73aa285971`. Build logs show `npm test`: 5 passed, 0 failed; Angular bundle generation completed. The preview root and JavaScript asset returned HTTP 200, and the bundle includes the payment-success and “do not record again” warning text. After merge, frontend production deployment `dpl_62oniFz5kFHy3evLLfdF7XSgG6mo` became READY on exact main SHA `96cefa42b68a94ddc87b10563c3c26bd6784c394`. Production root and `/manifest.webmanifest` returned HTTP 200. Root references `main-Q42BBHZC.js`, which returned HTTP 200 and contains the expected payment safety messages. Vercel reported no frontend runtime errors in the queried last 30 minutes. These checks prove static delivery, not a real browser/login/PWA end-to-end test.
5. **TASK-05 — Production releases: IN_PROGRESS, basic smoke checks passed.** The production API alias `https://ai-business-assistant-api.vercel.app` returns HTTP 200 for `/health`, `/readyz`, and `/version`; it reports version `1.2.0`, commit `021f964bdb83`. PR #168 changed frontend files only after that API release, so it did not introduce new API source changes. The frontend production alias now points to the exact merged web commit `96cefa42...`.

## Deployment configuration correction

- Found and corrected the frontend Vercel Ignore Build Step. Before correction, its command was `git log -1 --pretty=%B | grep -q '\[release-web\]' && exit 0 || exit 1`. It returned success (exit 0) when the release marker was present, which Vercel interpreted as “skip deployment”; this canceled the post-merge production attempt despite the release marker.
- Updated only `commandForIgnoringBuildStep` for the frontend project to `git log -1 --pretty=%B | grep -q '\[release-web\]' && exit 1 || exit 0`. Confirmed by the subsequent production build logs: the corrected command ran and the deployment reached READY.
- Exact production deployment: `dpl_62oniFz5kFHy3evLLfdF7XSgG6mo`, source SHA `96cefa42b68a94ddc87b10563c3c26bd6784c394`, READY, alias `ai-business-assistant-web.vercel.app`.
- No paid plan changes, database migrations, row edits, Firebase setting changes, or secret changes were made.

## Database evidence and remaining release gates

- Neon database revision remains `0003_business_workflows`. A manual snapshot restore drill was performed on a separate branch; schema revision and counts for businesses (2), customers (4), invoices (19), invoice_lines (21), payments (0), payment_allocations (0), sales_returns (0), stock_movements (0), and audit_events (48) matched the original. The original branch was restored as default `main`; no production data rows were edited.
- Offline Alembic SQL generation succeeded across revisions 0001–0003, but real PostgreSQL migration/integration tests are still required.
- An unauthenticated API data-route check could not be completed: Vercel Authentication blocked the inspection tool at the share-link stage with HTTP 401 before the request reached the application. Do not interpret this as a product authorization pass or failure.
- Remaining P0: exact-main GitHub Actions suite, container build, real PostgreSQL migration/integration, Firebase invalid-token and cross-tenant tests, and real-browser sign-in/workspace/payment/PWA update flows. Do not claim the entire project is production-ready until these gates are evidenced.

---

# Latest verified release checkpoint — 2026-10-27 00:01 UTC

This checkpoint supersedes older entries below where they describe PR #161/#166 as open, unmerged, or not deployed. Historical notes are retained for audit history.

## Ordered task status

1. **TASK-01 — Accounting, authorization, tenant isolation: IN_PROGRESS.** PR #161 and #166 have been merged. The tested backend source tree returned 144 passed, 1 skipped; Python compilation succeeded. The tests include OWNER-only invoice issue/void and STAFF-denial cases, return/payment constraints, and tenant-boundary coverage. This does not yet prove every authenticated workflow against live PostgreSQL or Firebase.
2. **TASK-02 — CI and container/security gates: BLOCKED.** Current GitHub Actions jobs failed before exposing executable steps or usable logs while the hosted runner allowance is exhausted. Do not treat this as a code test failure or passing CI. Alternative evidence: backend 144 passed/1 skipped; pip-audit found no known vulnerabilities; offline Alembic SQL generation produced 357 lines. Docker/Podman was unavailable in the alternate sandbox, so the container build remains unverified.
3. **TASK-03 — PR reconciliation: VERIFIED.** PR #161 merged as 0e4627f51a627ee3eba8ab2b6076724ccc9f3c35. PR #166 merged as 5c71c9c2b622b7ec8009e26d959030a570a8db98. No open PR remains for this two-step release slice.
4. **TASK-04 — Build and product smoke checks: IN_PROGRESS.** The production Angular deployment dpl_fYvQanpoqguzWmqJ4jTShfW5RCmu is READY on source SHA 0e4627f51a627ee3eba8ab2b6076724ccc9f3c35. The production web alias root, manifest, main bundle and polyfills returned HTTP 200. This proves static delivery, not browser startup, Firebase login, installed-PWA update, or authenticated financial workflows. The latest web deployment attempt for the backend-only follow-up SHA 5c71c9c2b622b7ec8009e26d959030a570a8db98 was canceled by the configured ignored-build-step rule; PR #166 changed only backend service code and backend tests, so the relevant frontend source is unchanged from the READY deployment.
5. **TASK-05 — Production API release: IN_PROGRESS; health/version verified.** API deployment dpl_69UGtvtpdtX8sky3t4VnwVf5btbs is READY on exact release SHA 5c71c9c2b622b7ec8009e26d959030a570a8db98. Production /health, /readyz and /version returned HTTP 200; /version reports version 1.2.0, commit 5c71c9c2b622, environment production. The deployment-specific URL returned the same health/readiness/version results. Overall production readiness remains blocked by CI/container and browser-authenticated integration gates.

## Database evidence and safety

- The Neon production branch was read without SQL data mutations; Alembic revision is 0003_business_workflows.
- Manual snapshot snap-empty-butterfly-b9oyvwqd was restored to a separate branch. Read-only checks on the restored copy and original verified matching Alembic revision and counts for businesses (2), customers (4), invoices (19), invoice_lines (21), payments (0), payment_allocations (0), sales_returns (0), stock_movements (0), and audit_events (48).
- The original Neon branch name/default status was restored to main and re-checked. A separate restored drill branch remains for audit. No production migration, row edit, or paid-plan change was performed.
- Offline migration SQL generation does not substitute for applying migrations against a disposable PostgreSQL instance and running real-PostgreSQL integration tests.

## Next actions, in order

1. Resolve/record the GitHub Actions quota limitation and keep exact-SHA job results clearly marked BLOCKED until executable checks can run; do not bypass branch-protection requirements silently.
2. Run a real PostgreSQL integration/migration check, container build, dependency checks, and Firebase invalid-token / cross-tenant authorization tests using an authorized alternate runner.
3. Complete safe browser-level tests for sign-in, workspace isolation, invoice issue/void, payment allocation, sales returns, and installed-PWA startup/update.
4. Only then mark release readiness VERIFIED. Do not describe the project as fully production-ready while these gates remain open.

---

# Execution checkpoint — 2026-10-27 (production re-check)

## Five ordered release tasks
1. **TASK-01 — Accounting, authorization, tenant isolation:** IN_PROGRESS. The isolated backend suite passed on the tested PR trees (#161: 142 passed, 1 skipped; #166: 144 passed, 1 skipped). #166 adds OWNER-only invoice issue/void guards and STAFF-denial regression tests. These results are not live-PostgreSQL integration evidence.
2. **TASK-02 — CI and test gates:** BLOCKED for GitHub-hosted runs. Recent failures occurred before job steps; GitHub records exposed no usable step/log data. The exact #161 head fb53c685c2afd0ddde4ca0a3573d7bc56a7ce9a0 has a successful Vercel frontend check; the exact #166 head 21cbbbe173285edeb1a2a2c2663a0e94132fd6ee has a successful Vercel API Preview check. Those Vercel checks are builds, not substitutes for blocked CI/container/PostgreSQL gates.
3. **TASK-03 — PR reconciliation:** IN_PROGRESS. [#161](https://github.com/AbdullahOmaar/ai-business-assistant/pull/161) and [#166](https://github.com/AbdullahOmaar/ai-business-assistant/pull/166) remain Draft/open/unmerged. #166 is stacked on #161. Do not merge until required gates are satisfied.
4. **TASK-04 — Build and product verification:** IN_PROGRESS. Frontend production alias returns HTTP 200; the main JavaScript asset and PWA manifest return HTTP 200. This proves static delivery only, not browser-level Angular startup, sign-in, or authenticated business flows. Production API /health, /version, /readyz, /openapi.json, and /docs returned HTTP 200 in non-mutating smoke checks. /readyz returned {"status":"ready"}. Production API errors/logs: no errors/logs were returned for the last 30-minute query; broader runtime-log queries are unavailable on the current Hobby retention window.
5. **TASK-05 — Release and production verification:** BLOCKED for release promotion. Frontend production deployment dpl_7yWAtXwk14D4Go3kibvfbgJWfCCH is READY on main SHA 1b58df8a6695e02b845bc84a9ee7094286f32e83. Production API alias ai-business-assistant-api.vercel.app resolves to READY deployment dpl_3YoKDZX76b2rKG3PMijZar481XLg on older SHA c8078c563ad9d88f04cccee740efdb1b64527df7; /version confirms c8078c563ad9. Current main is 8 commits ahead of that API SHA. The attempted API production deployment for main SHA 1b58df8a6695e02b845bc84a9ee7094286f32e83 was CANCELED by the configured Ignored Build Step because the commit message lacked [release-api]. This matches release-marker behavior documented in the production runbook; do not change it blindly or promote unverified changes. The production API responds, but API/main version parity and full production readiness are NOT verified.

## Actions and evidence from this checkpoint
- Production frontend: https://ai-business-assistant-web.vercel.app — HTTP 200; HTML title is “مساعد الأعمال الذكي”; JS asset /main-6DYUF5IJ.js — HTTP 200; /manifest.webmanifest — HTTP 200.
- Production API: https://ai-business-assistant-api.vercel.app/health — HTTP 200 {"status":"ok"}; /readyz — HTTP 200 {"status":"ready"}; /version — HTTP 200, version 0.4.0, commit c8078c563ad9, environment production; /openapi.json and /docs — HTTP 200.
- Latest main combined status includes successful Vercel checks, but the API check points to a CANCELED deployment due to the release marker rule; GitHub Actions job execution is still blocked before steps. Do not interpret the combined Vercel status as all release gates passing.
- docs/PRODUCTION_DEPLOYMENT.md requires exact-SHA CI, PostgreSQL migration/integration verification, backup/restore proof, Firebase token verification, tenant isolation, dependency/container gates, and post-deploy smoke tests. No production database mutation or promotion was performed.
- Next: diagnose runner allocation via an alternate executor if available; finish exact-SHA tests; then use the documented [release-api] / [release-web] release trigger only after gates pass. Keep production promotion blocked meanwhile.

---

# Latest execution update — 2026-10-27

## TASK-01 — accounting, authorization, and tenant safety
- Status: IN_PROGRESS; service-layer invoice authorization is tested, but the broader production release gates remain open.
- Fixed a Python syntax error in `backend/app/extended_api.py` in the purchase-order audit event call. The fix is present in both #161 and stacked #166 branches.
- Corrected three stale/brittle regression tests: import the canonical `discounted_return_line_total` helper from `app.domain_rules`; assert version metadata against `app.version` rather than hard-coding obsolete `0.4.0`; check `Access-Control-Expose-Headers` on an actual CORS GET response (not the preflight response).
- PR #166 adds `owner_only=True` guards for invoice issue and void and negative STAFF-role tests asserting rejected actions leave invoices in `draft`.
- #161 branch, before this TASKS-only commit: `b860a0d37e02361da5c474348eb22e4d4110d861`; `py_compile app/*.py` succeeded and `python3 -m pytest -q --tb=no -p no:warnings` returned **142 passed, 1 skipped in 3.65s**.
- Stacked #166 branch, before this TASKS-only commit: `062f24937164cd165cee87c96bb872cf272cef87`; the same compile/test command returned **144 passed, 1 skipped in 3.73s**. This candidate includes the broader #161 backend/test tree plus OWNER-only invoice issue/void enforcement.
- Both test runs were executed in an isolated, credential-free Vercel Sandbox using source files from the respective Git branches. Python runtime was 3.14.4 (project requires Python >=3.12); production database credentials were not supplied.
- Dependency audit: `pip-audit -r backend/requirements.txt` returned `No known vulnerabilities found`, exit 0.
- Migration validation: `DATABASE_URL=postgresql+psycopg://ci:ci@127.0.0.1:5432/ai_business_assistant python3 -m alembic upgrade head --sql` succeeded, producing 357 lines of PostgreSQL SQL across revisions 0001–0003. This is offline SQL generation only; live PostgreSQL apply, `alembic check`, and real-PostgreSQL integration are still unverified.
- Outstanding warnings: Starlette/httpx TestClient deprecation, Pydantic `Field(ne=...)` deprecation, and FastAPI `on_event` deprecation. These were warnings, not test failures.

## TASK-02 — restore CI execution
- Status: BLOCKED for GitHub-hosted execution; an isolated alternative runner did execute the Python suite.
- Latest GitHub Actions runs for #161: backend/frontend `40415702374`, backend tests `40415702420`, container `40415702295`, dependency security `40415702428`; latest #166 runs: container `40415720659`, backend/frontend `40415720673`, backend tests `40415720641`, dependency security `40415720691`.
- All queried jobs report failure with `steps=null` and `logs_url=null`; this gives no evidence that any job step started. Do not interpret it as a code test failure or a passing CI result. Do not retry the identical runner failure repeatedly without a new route.
- A local PostgreSQL install attempt in the sandbox could not reach Ubuntu package mirrors because DNS resolution fails. Keep live PostgreSQL migration/integration checks blocked until a real isolated PostgreSQL service is available.

## TASK-03 — PR reconciliation
- Status: IN_PROGRESS.
- #161 [production safety workstream](https://github.com/AbdullahOmaar/ai-business-assistant/pull/161) and #166 [OWNER-only invoice issue/void](https://github.com/AbdullahOmaar/ai-business-assistant/pull/166) remain Draft and unmerged. #166 is stacked on #161. Do not merge either while the live PostgreSQL, container, CI, and production smoke gates remain unresolved.
- The backend/test blobs in #161 and #166 were compared; only `backend/app/services.py` and `backend/tests/test_services.py` differ, as expected for the additional invoice authorization change and its tests.

## TASK-04 — build and product verification
- Status: IN_PROGRESS; Preview builds are verified, production HTTP smoke tests remain blocked by outbound DNS resolution.
- Backend API Preview `dpl_HDUChKX6xpAJrseY2h3RR36ciEVS` was READY on #166 source SHA `062f24937164cd165cee87c96bb872cf272cef87`; logs show Python 3.12 selection, dependency install, bytecode compilation, build completion, and deployment completion. This is a packaging/build check, not execution of the test suite or proof of API health.
- Frontend Preview `dpl_BTBmyrkzP9mibv9CMw9ho14aBKJV` was READY on #161 source SHA `b860a0d37e02361da5c474348eb22e4d4110d861`; Angular production build completed and the generated UI build metadata/service-worker cache includes that SHA. This Preview build did not run `npm test`.
- Current #161 frontend test files were retrieved at the then-current branch head `a480a6eaf4908dfafd821ed32b91400ba43f5e50`; `node --experimental-strip-types --test src/app/workspace-load-guard.spec.ts` passed **4/4 tests, 0 failures** under Node v24.22.1. The Angular production build was independently READY on Vercel Preview `dpl_Dz2ux26tcbkSbvg1jDNzKzcvRK4y` at that SHA, including build-info/service-worker metadata.
- An additional `npm install --ignore-scripts --no-audit --no-fund` plus `npm audit --audit-level=low` attempt was terminated with exit 143 after 114.5 seconds; the sandbox then stopped. No npm-audit result is claimed for this current candidate. The earlier 0-vulnerability audit belongs to a different SHA and is historical only.
- `curl` probes for production `/health`, `/readyz`, and `/version` failed in this sandbox with DNS error 6; the web fetch returned cache miss. Production endpoints are UNVERIFIED, not passed or asserted to be down.

## TASK-05 — release/deployment verification
- Status: BLOCKED; do not deploy to production yet.
- `main` is `1b58df8a6695e02b845bc84a9ee7094286f32e83`.
- Frontend Production deployment `dpl_7yWAtXwk14D4Go3kibvfbgJWfCCH` is READY and points to that main SHA.
- Latest recorded backend Production attempt `dpl_FzS48jeLW5Yha9zb5cB98zJEzThm` was CANCELED by the configured Ignored Build Step because the commit message lacked `[release-api]`; this is an intentional skip, not a witnessed runtime failure. The production API alias last observed was tied to older SHA `c8078c563ad9d88f04cccee740efdb1b64527df7`, so API/main version parity is not verified.
- After this ledger update advances the branch heads, recreate API and frontend Preview builds on the new exact SHAs. Production promotion remains blocked until live PostgreSQL migration/integration, current frontend tests/build, container build, CI/dependency gates, and safe HTTP smoke tests pass. No merge, production deployment, or production data mutation occurred.


---

## Execution checkpoint — 2026-10-26 17:15 UTC

- Latest live PR #161 head observed immediately before this ledger edit: a94352d353b3b8fbf7a6092132964f3362aa1a5e; base/main recorded by GitHub: af4ba084cedcec7339498579ef5563ce7748bf7c. PR is open, Draft, and unmerged. Re-check head after this documentation commit because concurrent edits may advance it.
- Re-ran failed jobs for workflow runs 40366036176 (backend/frontend), 40366036186 (container), 40366036185 (dependency scan), and 40366036177 (backend tests). GitHub accepted retries. New runs for the latest observed candidate include backend/frontend 40366168982 (queued at last query), container 40366168740 (failure), dependency scan 40366168992 (failure), and backend tests 40366169193 (failure).
- Jobs on the latest completed attempts return steps=null / empty step lists and logs download fails with BlobNotFound. Therefore no passing test/build/audit is evidenced, and no command-level failure can be diagnosed from logs. Do not claim runner allocation failure for these exact newest attempts without runner metadata; previous runs did show runner_id=0 and no steps.
- Current #161 changed files include backend authorization/operations/services, timezone reporting, CORS/settings validation, regression tests, frontend API/app component, TASKS.md and release audit documentation. Source diffs do not substitute for executable verification.
- Open feature branches still require controlled reconciliation: #129 mobile invoice editor; #130 customer statements (mergeability false in latest read); #132 supplier/purchasing/expense/schedule UI; #133 tax summary; #134 broad operations/accounting consolidation (mergeability false in latest read); #157 workspace/report/payment retry UI protections. Do not merge stale/stacked branches blindly or create duplicate PRs.
- Confirmed outstanding release scope from open issues includes #79 credit notes/refunds/customer returns, #84 inventory valuation/COGS, #85 tax configuration/reporting, #86 bank/cash reconciliation, #87 period close/lock, #106 backup/restore drill, #110 owner/staff authorization, #111 rounding, and #94 release-safety roadmap. Inspect source and existing PRs before implementing any overlapping work.
- Status: implementation IN_PROGRESS; executable validation BLOCKED; merge/deployment BLOCKED. No main merge, production deployment, or production data mutation was performed in this checkpoint. Required next action: restore inspectable CI execution (hosted runner/platform support or authorized free runner), run backend/PostgreSQL tests, frontend checks/build, container build, and dependency audits on the exact final candidate SHA; fix observed failures and repeat before merge.


# Project Task Ledger

> Updated 2026-10-26 from live GitHub metadata. A task is VERIFIED only with implementation evidence and passing checks on the exact commit.

## Rules
- Keep one canonical execution track per task; reconcile existing PRs before opening duplicates.
- Use statuses: TODO, IN_PROGRESS, BLOCKED, VERIFIED.
- Never mark code complete from a diff alone. Record exact test/build/CI evidence.
- Never merge accounting, payment, authorization, or tenant-isolation changes without applicable passing tests.
- Use only free resources; no production data mutations or secrets in source/logs.

## PROD-SAFETY-001 — consolidated production safety workstream
- Status: IN_PROGRESS; release verification: BLOCKED.
- Canonical accounting PR: [#161](https://github.com/AbdullahOmaar/ai-business-assistant/pull/161), branch task/production-safety-consolidated. Live PR head observed during this review: 245b40f30e2c320f177545a0d837729dd2dbbbed (recheck before acting; this ledger update itself will advance the branch).
- Implemented but unverified slice: aggregate duplicate return rows by invoice line; enforce return quantity/value ceilings; apply OWNER checks to purchase-order receiving and sales-return approval; add regression tests.
- Canonical UI/payment safety PR: [#157](https://github.com/AbdullahOmaar/ai-business-assistant/pull/157), observed head 29e442167a0de3bfbde0c20f41d5ba2c4d9c580c. Covers workspace report request invalidation and payment retry/idempotency UI handling.
- Duplicate UI-only PR [#156](https://github.com/AbdullahOmaar/ai-business-assistant/pull/156) is closed as superseded by #157; no changes were merged.
- Distinct Drafts still require reconciliation, not blind duplication: [#154 timezone-aware report dates](https://github.com/AbdullahOmaar/ai-business-assistant/pull/154), [#158 settings PUT CORS preflight](https://github.com/AbdullahOmaar/ai-business-assistant/pull/158), [#160 recurring timezone and setting-key validation](https://github.com/AbdullahOmaar/ai-business-assistant/pull/160). All were open/Draft at review time. Their patches affect different areas except #154 and #157 both touch frontend/src/app/app.component.ts, so any consolidation must resolve overlapping changes and tests.
- Review finding on #154: report period UI still labels the configured business-local period as UTC. Fix the label to use the response timezone before considering this change complete. Also ensure approved return amounts are represented consistently in financial reporting; current report explicitly states returns are not netted.
- #158 changes backend/app/main.py and backend/tests/test_main.py; #160 changes backend/app/extended_api.py and backend/tests/test_api.py. No copy of these patches has been applied to #161 in this checkpoint; avoid creating duplicates until the source diff is merged deliberately and tests can run.
- Security/accounting review remains open: verify owner-only actions across API and service-layer entry points, tenant scoping on all invoice/payment/return references, duplicate/idempotent payment behavior, currency-safe allocations, and cumulative return quantity/amount limits. Existing diffs add some controls but do not constitute end-to-end proof.
- Additional scope still outstanding: return treatment in profit/loss/customer statements; currency-safe allocations; recurring invoices and actual background execution; API rate limits/input/CSV; frontend/PWA; dependency security; authenticated, non-mutating production smoke tests.

## Exact CI evidence — current observed #161 head
- Head: 245b40f30e2c320f177545a0d837729dd2dbbbed.
- Dependency security scan run [40360087495](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/40360087495): completed failure. Jobs "Audit JavaScript dependencies" and "Audit Python dependencies" report failure, but steps and logs are unavailable (steps=null, logs_url=null).
- Backend/frontend run [40360087354](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/40360087354): completed failure. Frontend and backend jobs report failure, but steps and logs are unavailable.
- Backend container run [40360087184](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/40360087184): completed failure. Build job has no exposed steps/logs.
- Backend tests run [40360087420](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/40360087420): queued at query time and returned zero jobs. Outcome not verified.
- Combined commit status query returned an empty status list. This is not a passing result.
- These are observable GitHub workflow states, but unavailable step/log payloads do not establish whether the runner was allocated or which command failed. Diagnose runner/workflow infrastructure before classifying failures as code defects. Re-query the exact new head after this ledger update.
- Local checkout/test execution remains blocked: the execution environment could not resolve github.com via DNS. This is an infrastructure limitation, not evidence of code failure or success.

## Merge and deployment gates
- Keep #161, #157, #154, #158, and #160 unmerged while checks are failing/queued or have no inspectable logs. Do not bypass branch protection or claim a test passed.
- Free validation fallback: inspect workflow YAML, test commands, dependency manifests, and runner configuration through GitHub; attempt a permitted GitHub Actions rerun and capture job details. If runners still fail before steps are exposed, record the exact platform blocker and continue source-level review without treating it as equivalent to tests.
- Before merge: reconcile overlapping diffs into one canonical branch; add missing regression coverage; backend/PostgreSQL tests, frontend tests/build, and security/dependency checks must pass on the exact candidate SHA.
- After merge: record the merge SHA and verify main head/CI. Before production release: verify deployed frontend/API versions and perform safe, authenticated, non-mutating smoke tests. No production deployment or production data mutation occurred in this checkpoint.

## Other release checks
### Production configuration and authenticated smoke tests
- Status: TODO.
- Verify Firebase configuration without exposing values, PostgreSQL connectivity, exact CORS origins, frontend runtime config, sign-in, workspace isolation, invoice/payment/return flows, health/readiness, and deployed commit/version.
- Use read-only/non-mutating checks; no production migrations or destructive actions.

### Mobile/PWA behavior
- Status: TODO.
- Verify installed PWA sign-in/navigation/update/cache version, viewport/keyboard behavior on a supported browser/device. If device access is unavailable, document exact unverified scenarios and continue independent work.

### Recurring invoice and notification execution
- Status: TODO.
- Establish whether a reliable worker/scheduler exists; if absent, propose and test a zero-cost-compatible implementation and document actual platform limits. Never assume recurring jobs are running.


## Follow-up evidence (2026-10-26)
- Retried failed jobs for runs 40360218318 (dependency scan), 40360218597 (backend/frontend), 40360218363 (container), and 40360218216 (backend tests). GitHub accepted the reruns, but this is not a pass: subsequent job queries still show failure with `steps=null` and `logs_url=null` for dependency, frontend/backend, and container jobs; backend test job was still queued with no logs at query time.
- Combined status queries for #161 head `23be0fb4d4312634833ba4ad08a6b0d7d9d2fa0b` and timezone UI fix commit `6592ba7f43196081f18c5b00d4dab12693e73efd` returned no status checks. No successful CI is evidenced.
- Fixed the known timezone display defect in PR #154: `frontend/src/app/app.component.ts` now displays `profitLoss.period.timezone` with UTC fallback rather than hard-coding UTC. Commit: `6592ba7f43196081f18c5b00d4dab12693e73efd`. Source change was applied once after verifying the exact prior text; frontend build/tests were not run.
- After that commit, PR #154 metadata reports `mergeable=false`; its base SHA also differs from #161's current main base. Treat #154 as requiring a fresh mergeability/rebase check before consolidation. No changes were copied into #161, and no PR was closed as part of this follow-up.
- Current decision: no merge or deployment. CI remains unverified/failed at the runner/job surface, and the timezone UI patch has not been validated by a frontend build.


## Execution update — CORS/settings/timezone reconciliation (2026-10-26)
- Status: implementation changes committed to the canonical #161 branch; validation BLOCKED by GitHub Actions runner allocation.
- Added the #158 CORS fix to #161 without copying a duplicate PR: `backend/app/main.py` now defines `CORS_ALLOWED_METHODS` including PUT and uses it in middleware; `backend/tests/test_main.py` adds a PUT preflight regression test. Commits: `82d070a851c116abe57679596a5a154ed5ff0b83`, `e8c4720bc69a46801622fb8c6edf258ac8e34395`.
- Reconciled #160's settings/schedule validation into the existing #161 `extended_api.py` (preserving the return changes already present): validate recurring schedule timezone with `ZoneInfo`; restrict setting keys to 1–100 character identifiers and reject secret-like names; normalize the key before lookup/persist. Added tests for invalid IANA timezone, secret-like keys, and valid locale. Commits: `e33f3f4f43480f2e4dba20dbcb22ee2f5662b686`, `d4282f7bc34d1a74977d6c00dd67397fcfc5afbf`.
- Reconciled #154's UI timezone label into #161's current app component without overwriting the #157 workspace/payment guard: report period now displays `profitLoss.period.timezone` with UTC fallback. Commit: `b78f9f01ef34902a773b90341b017276431b84a0`. The timezone-aware API date-boundary logic from #154 remains separate and is NOT yet merged into #161.
- Current runner diagnosis from GitHub REST job payloads for runs on head `d4282f7bc34d1a74977d6c00dd67397fcfc5afbf`: all jobs completed in ~3 seconds, `runner_id=0`, empty `runner_name`, and `steps=[]`. Latest runs: [backend/frontend 40360781344](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/40360781344), [dependency scan 40360781340](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/40360781340), [container 40360783554](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/40360783554), [backend tests 40360781432](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/40360781432). This is evidence jobs did not acquire a runner and no test command ran; it is not a code-test failure. Reruns show the same symptom.
- Free fallback assessment: the repo already uses `ubuntu-latest` hosted runners and a PostgreSQL service; workflow files include test commands and `workflow_dispatch` for backend/security jobs. No self-hosted runner or other free execution environment is connected through the available tools, and local git/network access still cannot resolve github.com. Changing test commands or removing gates would not solve runner allocation and is not acceptable.
- Current PR #161 remains Draft/open. No tests/builds have passed on the new commits. Keep merge and production release BLOCKED until a hosted runner is available or an authorized free runner is connected and the full gate passes.


## Follow-up: timezone API reconciliation completed in source (2026-10-26)
- Ported the timezone reporting logic from #154 into the canonical #161 branch while preserving the current customer-statement/reporting base: `backend/app/core_features_api.py` now validates IANA timezone values at business create/update, converts inclusive business-local dates into UTC half-open bounds, uses the business-local date for default report periods, and returns the configured timezone. Profit/loss now uses those bounds and explicitly documents that approved returns are not netted and tax accounting is incomplete.
- Removed frontend-generated UTC date bounds from `ApiService.dashboard`; the API now chooses the default 30-day window in the business timezone.
- Added the existing #154 regression suite as `backend/tests/test_business_timezone_reporting.py`, covering local-day boundaries, default 30-day range, invalid timezone names, and 23/25-hour DST days.
- Commits: `158ba785586ba582d8c02fa069a874b80eefc8ea` (backend timezone reporting), `045dc9997676abf809460e811d96462b47a1027d` (frontend default period), `e44857cdcdb2cfbdc7bcb196cbdd221394f9cf06` (timezone regression suite).
- The #154 code is now represented in #161's current source; #154 remains open/Draft until checks pass and the exact diff/base is reconciled. No duplicate implementation was added. #158 CORS and #160 setting/schedule validation are also represented in #161's source; no PRs were closed as a substitute for merging.
- Static source verification confirms the helper/imports, timezone response fields, frontend query change, and five timezone regression test functions are present. This is source inspection only, NOT a test run.
- Latest available CI evidence before these timezone commits shows runner allocation failure: jobs have `runner_id=0`, empty `runner_name`, and `steps=[]`. Re-query CI for the final SHA; merge stays BLOCKED until tests actually run and pass.


## Retry checkpoint (2026-10-26, exact PR #161 head e44857cdcdb2cfbdc7bcb196cbdd221394f9cf06)
- Status: IN_PROGRESS; validation: BLOCKED; merge: NOT AUTHORIZED until checks pass.
- Re-ran failed jobs through GitHub Actions for the previous candidate runs. The resulting runs for this exact head are: dependency security scan [40361007047] (Python audit queued at last query; JavaScript audit failed), backend tests [40361006905] (failed), backend container [40361006897] (failed), and backend/frontend [40361006889] (both jobs failed).
- Job IDs returned no step summaries and null logs URLs, including test job 121706099095, container build 121706099001, frontend 121706098613, backend 121706098762, and JS audit 121706101205. Therefore these failures do not show whether the commands ran; do not classify them as code failures or passing checks without logs.
- Combined commit status for this head returned an empty statuses list. No test/build/security pass is evidenced.
- Workflow source review confirms backend tests are configured to run on ubuntu-latest with PostgreSQL 16, apply Alembic migrations, check migration drift, run pytest, and render offline migration SQL. The backend container workflow builds the image and imports app.main; the dependency scan uses pip-audit and npm audit. The currently available job metadata does not expose execution steps or runner errors, so root cause remains blocked at GitHub Actions job/log visibility.
- Source review of backend/app/operations.py confirms owner-only membership checks are applied before purchase receiving and sales-return approval; return approvals lock the invoice and aggregate requested quantity/amount by invoice line before enforcing cumulative ceilings. These are source observations only, not runtime verification.
- Next action: restore inspectable GitHub Actions job logs or run the same commands in an available checkout/runner; then fix any concrete failure, rerun checks on the exact latest head, and only then consider merge. Do not deploy or mutate production data while blocked.


## Payment and tenant-boundary review (2026-10-26)
- Defense-in-depth fix: `record_payment` now requires OWNER membership inside the service layer, matching the API route's existing owner-only policy. Commit: `4c00031d5e33fa57d7f8c8f9f0d9cc195a9ed889`.
- Added a direct service regression test proving STAFF cannot call `record_payment` even if they bypass the HTTP route: `test_payment_service_requires_owner_role` in `backend/tests/test_services.py`, commit `e40ef1845e016bc6c4dca326e8a46ff097ea8a2c`.
- Added a tenant-isolation regression test proving a payment in tenant A cannot allocate tenant B's invoice: `test_payment_cannot_allocate_invoice_from_another_business`, commit `d07aac67a4394216d0d0ad08ff8082db45b0f72c`.
- Existing source review evidence: payment idempotency is scoped by `(business_id, idempotency_key)` and rejects replay with different payment details; allocation queries constrain invoices and allocations to the same `business_id`; the model declares a unique constraint on `(business_id, idempotency_key)`. Existing API tests deny staff sensitive payment actions, and `test_business_tenant_boundaries.py` exercises non-member read/write denial for payments and other resources.
- Existing return approval locks the sales return, source invoice, return lines and source invoice lines, scopes every lookup by business, aggregates requested quantity/amount by source invoice line, and enforces previously approved quantity/amount ceilings before stock movements. This is source-level review only; PostgreSQL concurrency behavior remains untested until CI can execute.
- Latest code head observed: `d07aac67a4394216d0d0ad08ff8082db45b0f72c`; current PR head after the ledger-only commit is `9344f7432ddd3837a1f0e6975112938f5b51c8fd`; base `af4ba084cedcec7339498579ef5563ce7748bf7c`. GitHub reports mergeable=true and mergeable_state=clean, but the PR remains Draft. Runs `40361340865` (dependency scan), `40361341036` (container), and `40361341002` (backend tests) subsequently completed FAILURE; every job has `runner_id=0`, empty runner name, and zero steps. Combined status is empty. This proves the runner never started the workflow commands; no test result exists. The ledger-only commit does not trigger code CI, so the latest code-head runs remain the relevant evidence.
- Task status remains IN_PROGRESS; validation and release remain BLOCKED. No merge or deployment has occurred.


## PR deduplication outcome
- Closed #154, #158, and #160 as superseded by #161 only after their source changes and regression tests were confirmed present in the canonical branch. All three are closed with `merged=false`; this was not a merge to main.
- #156 and #155 were already closed as duplicates/superseded. #157 remains open/Draft because its workspace request guards and payment retry UI behavior are distinct and have not been transplanted or validated here.
- Current open execution track is #161 plus distinct UI/payment safety #157. Release remains BLOCKED by runner allocation; no main merge or production deployment occurred.


## RELEASE-AUDIT-2026-10-26 — existing-scope production readiness review
- Status: BLOCKED; this is a source/configuration audit, not a passed test run or an accounting certification.
- Main SHA reviewed: `af4ba084cedcec7339498579ef5563ce7748bf7c`.
- Production frontend Vercel deployment is READY on the same SHA `af4ba084cedcec7339498579ef5563ce7748bf7c`.
- Production API Vercel deployment is READY but still runs `c8078c563ad9d88f04cccee740efdb1b64527df7`; `/version` returned `0.4.0`, commit `c8078c563ad9`, environment `production`. API `/health` returned 200 and `/readyz` returned 200 at review time. These liveness/readiness responses do not prove authenticated workflows.
- CI infrastructure evidence: main SHA run [40347841637](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/40347841637) (dependency scan) failed. Runs [40313758952](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/40313758952) (backend/frontend) and [40313758885](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/40313758885) (container) failed. Fresh candidate runs [40361274542](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/40361274542) and [40361254273](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/40361254273) report `runner_id=0`, empty runner name, zero steps, and no logs. This is evidence jobs did not acquire a runner; it is not evidence that tests ran and failed in application code.
- Confirmed source findings on current main:
  1. `backend/app/main.py` CORS methods omit `PUT` although settings use PUT. The existing fix/test is in open PR #158 and is also represented in the consolidated #161 patch; not yet on main.
  2. `backend/app/core_features_api.py` calculates date boundaries and report defaults in UTC rather than the business's configured timezone. Dashboard response labels timezone as UTC. PR #154/#161 contain the proposed correction, but it is not merged/verified on main.
  3. `backend/app/extended_api.py` creates purchase orders with status `approved` for any active member; the release runbook says staff may create drafts and sensitive procurement actions require owner authorization. The current route does not expose a separate approval lifecycle. Treat this as a procurement authorization/workflow blocker.
  4. Service-layer guards in `backend/app/services.py` and `backend/app/operations.py` generally check membership, not OWNER role. Some HTTP routes add owner checks, but critical operations need defense-in-depth service checks plus STAFF-denied/OWNER-allowed tests. PR #161 attempts part of this; keep unverified until CI runs.
  5. Frontend navigation in `frontend/src/app/app.component.ts` currently includes overview, customers, products, invoices, payments, assistant, reports, and audit only. There are no visible supplier/purchase-order, expense-register, or sales-return screens in main. The invoice editor is single-product-line according to README; the multi-line editor exists in open PR #129.
  6. Purchase receiving currently records stock movements, but the existing model does not complete supplier-bill/payment/accounts-payable posting. Purchase order total/receiving is not a complete procure-to-pay accounting cycle.
  7. Sales returns exist as an operational workflow, but credit notes/refunds and complete reversal of receivables/cash are still tracked as missing in issue #79. Profit/loss and customer statements explicitly do not net all return/credit-note effects.
  8. Inventory movements exist, but inventory valuation and cost of goods sold are not implemented; therefore profit/loss is a management summary/estimate, not a full accrual-accounting profit figure (issue #84).
  9. Tax summary is not jurisdiction-specific tax compliance or filing. Inclusive/exclusive tax policy, exemptions, and configured jurisdiction need explicit treatment (issue #85).
  10. Bank/cash reconciliation, period close/lock, and dated foreign-exchange rates are still open in issues #86, #87, and #88. Do not claim bank reconciliation, period locking, or converted multi-currency reporting.
  11. Recurring invoices have schedule configuration but no verified scheduler/worker; notification records are queued but delivery is not verified. No automatic execution is proven.
  12. Production backup/restore drill has not been completed against an isolated target. A backup script or provider metadata is not proof of recoverability (issue #106 / runbook).
  13. Android installed-PWA, real Firebase sign-in, role matrix, cross-business negative paths, and full invoice/payment/return smoke tests remain unverified.
- Scope decision: no unrelated product features are approved by this audit. Only existing-workflow fixes required for safe release should be added. Do not silently rewrite historical invoice/customer data.
- Required order: (1) restore executable CI runner and get inspectable logs; (2) reconcile the existing PRs into one candidate and close proven CORS/timezone/role/rounding/return defects; (3) finish the existing UI paths needed for customers, sales/invoices/payments, purchasing/receiving, expenses, returns, and balances; (4) add/verify regression tests; (5) perform a zero-cost backup/restore drill if feasible; (6) deploy only after gates pass; (7) verify frontend/API SHAs and authenticated smoke flows.
- No production deployment, production migration, historical-data rewrite, or live business mutation was performed during this review.

- Additional confirmed security blocker from the 2026-10-26 source review: current main rejects only a small exact list of sensitive setting keys in `backend/app/extended_api.py`; normalized aliases such as `API-KEY`, `pwd`, `passwd`, `access-key`, and `encryption_key` are not comprehensively rejected, while setting responses include stored values. Keep the generic settings table free of secrets and verify the broader validation patch in #160/#161 before release.

- Runtime review: Vercel error summaries for the production frontend and API reported no error clusters in the last 24 hours; raw 24-hour logs were unavailable on the Hobby retention window. This does not replace authenticated smoke tests. The audit report was committed to PR #161; current branch head before this checkpoint update was `df6954b54f17814fe3b790b82b5dde3e5e84689c`. Keep the PR draft because code tests remain unverified.


## Follow-up security fix — purchase-order authorization (2026-10-26)
- Confirmed source defect in the canonical #161 branch: `POST /purchase-orders` authorized any active member, then persisted the order directly with status `approved`. That allowed a STAFF member to create an approved procurement commitment despite the receiving route requiring OWNER.
- Applied defense-in-depth at the route boundary: purchase-order creation now calls `_authorized(..., owner_only=True)`, preventing STAFF from creating an already-approved order. This is the smallest safe change for the current workflow because no separate approval endpoint/lifecycle is present.
- Added API regression test `test_staff_cannot_create_approved_purchase_order`; it asserts STAFF receives 403 and no purchase-order line is persisted.
- Commits: authorization fix `4a3f57c358cbbb3df72d1e59bc6ff92b2d367f98`; regression test `3548922c1c59471d5d38d283e87618f319bd3903`.
- Validation: source edit and test addition were committed through GitHub; tests were NOT executed. On prior observed head `4bd529d06a60e1692e8ec5c447c3aab9bd9e6837`, latest backend test run [40361849566](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/40361849566) failed with no step payload; frontend/backend [40361849514](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/40361849514) and container [40361849567](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/40361849567) also failed without inspectable steps; dependency scan [40361849473](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/40361849473) remained queued. These are not passing checks and do not yet identify a code failure. Re-query CI on the new exact head.
- Status: implementation IN_PROGRESS; automated validation BLOCKED; merge/deploy remain blocked.


## Latest verification attempt — 2026-10-26
- PR #161 latest reviewed head before this ledger-only commit: 4bd529d06a60e1692e8ec5c447c3aab9bd9e6837; base main: af4ba084cedcec7339498579ef5563ce7748bf7c.
- Re-ran failed jobs on runs 40361849514 (backend/frontend), 40361849567 (container), 40361849566 (backend tests), and 40361849473 (dependency scan). GitHub accepted reruns, but fresh job records again show backend, frontend, container build, and backend test completed as failure with steps=null and logs_url=null; dependency jobs were queued at last poll.
- Direct log fetch for backend test job 121718300526 returned BlobNotFound; step query returned an empty list. The rerun created job 121719176852 with the same failure/no-log pattern. This is repeatable missing job/log evidence, not a test pass and not sufficient to diagnose a source defect.
- Additional source review: financial_summary and /reports/summary report issued invoice totals and allocated payments/expenses by currency, and explicitly disclaim that totals are not profit or cash balance. They currently do not net approved sales returns; profit/loss and customer-statement correctness remains a release blocker and should be addressed with explicit accounting semantics and tests before release rather than silently changing the meaning of existing summary fields.
- No production data was mutated; no merge/deploy was performed. Status remains IN_PROGRESS for source review and BLOCKED for runtime verification. Do not merge until tests/build/security checks are inspectably passing on the exact candidate SHA.


## Procurement authorization fix (2026-10-26)
- Status: IN_PROGRESS; runtime verification: BLOCKED on GitHub Actions job-log visibility.
- Source review found a concrete authorization/workflow defect in `backend/app/extended_api.py`: POST `/purchase-orders` created orders directly as `approved` for any active member, bypassing owner approval; the receipt endpoint also accepted nonpositive receipt quantities, which could create invalid/negative stock movements.
- Implemented on this PR branch: new orders start in `draft`; added owner-only POST `/purchase-orders/{order_id}/approve` with business scoping, row lock, state validation, nonempty-line check, and audit event; receipt endpoint rejects empty receipts and nonpositive quantities.
- Regression coverage updated in `backend/tests/test_api.py`: owner approval and receipt flow, zero-quantity receipt rejection, and STAFF denied approval while draft status remains unchanged.
- Not yet runtime-verified: tests have not been shown to execute. Prior workflow runs on candidate head `4bd529d06a60e1692e8ec5c447c3aab9bd9e6837` all reported failure but each job had empty steps and logs download returned BlobNotFound. Recheck Actions on the new head; do not merge until backend tests, frontend checks, container build, and dependency scans have inspectable successful results.


## Latest retry and source review — 2026-10-26
- Latest PR #161 head inspected: a3178296eb934e570050fdf33d45e4c4e2609ff6; base main af4ba084cedcec7339498579ef5563ce7748bf7c. PR remains Draft/open/unmerged.
- Latest workflow runs on this candidate: backend tests 40364867367; dependency scan 40364864811; container build 40364864962; backend/frontend 40364864937. All completed failure. Job records for test 121719714756, Python audit 121719706209, JS audit 121719707007, container 121719706389, backend 121719706692, and frontend 121719707444 expose steps=null and logs_url=null. Direct logs remain unavailable/BlobNotFound on prior exact attempts. No passing check is evidenced.
- Source review confirmed new purchase orders now start as draft; order approval and receipt are owner-only, business-scoped, state-checked, and audited; receipt rejects empty/nonpositive quantities and caps quantities at ordered amounts. A negative staff approval test was added. Payment recording is now owner-only in the service layer. These are code-level observations only; no runtime test result is available.
- Accounting follow-up: both summary/report surfaces currently show issued invoice totals and payments/expenses but do not include approved sales returns as a separate currency-scoped total. Existing endpoint text explicitly says these totals are not profit/cash balance. Treat return presentation in profit/loss/customer statements as unfinished; do not silently net returns into the issued-invoice total without a documented accounting contract and tests.
- Current status: implementation IN_PROGRESS; validation BLOCKED by unavailable GitHub Actions job steps/logs; merge/deploy NOT performed. Next: restore runner/job log visibility or use a working checkout/runner, run backend/PostgreSQL tests, frontend checks/build, container import/build and dependency scans, then address concrete failures and verify latest exact SHA before merge.


## Execution checkpoint — latest observed candidate (2026-10-26 17:03 UTC)
- Candidate PR: [#161](https://github.com/AbdullahOmaar/ai-business-assistant/pull/161), branch `task/production-safety-consolidated`, observed head `f133dd74b057f9c6f566d272e666152453d970d9`, base/main `af4ba084cedcec7339498579ef5563ce7748bf7c`; remains Draft/open.
- Reconciled purchasing lifecycle in candidate source: purchase order creation persists `draft`; a separate `POST /purchase-orders/{order_id}/approve` requires OWNER, locks/scopes the order to its business, validates it is still draft and has lines, then records an audit event. Receipt remains OWNER-only and only accepts approved/partially received orders.
- Candidate regression coverage now includes owner approval before receiving, staff denied purchase-order approval, sales-return quantity/value/cumulative-return checks, owner-only payment service checks, business-local timezone reporting, CORS PUT preflight, and rejection of secret-like settings keys. This is source/test-file inspection, not execution evidence.
- Latest workflow attempts on head `f133dd74b057f9c6f566d272e666152453d970d9`: [backend/frontend](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/40365000073), [container](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/40364999911), [dependency scan](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/40364999866). Jobs report failure with `steps=null`; fetching step summaries returns empty arrays, and logs are unavailable. Re-runs were accepted but reproduced the same failure-before-steps pattern. No test/build/audit command is evidenced as executed successfully.
- Main remains `af4ba084cedcec7339498579ef5563ce7748bf7c`. Production frontend points to that SHA; API remains on `c8078c563ad9d88f04cccee740efdb1b64527df7`. No deployment or merge was performed.
- Release blockers still open: executable CI on an available runner; UI integration for purchasing/expenses/returns and multi-line invoices from existing PRs; complete credit-note/refund and supplier payable lifecycle; inventory valuation/COGS; reconciliation/period close/tax-jurisdiction review; backup restore drill; authenticated safe production smoke tests.
- Next action: reconcile existing UI PRs (#129 and #132, plus statement/report PRs) into this candidate without overwriting current workspace/payment/timezone fixes; run all gates on one exact SHA when runner allocation works. Keep merge and deployment blocked until then.


## Regression review — purchasing role test (2026-10-26)
- Found and fixed a concrete test defect: the new test_staff_cannot_approve_purchase_order referenced the PurchaseOrder ORM model without importing it. Added the missing import in commit 2b907970d90a764551499b4bf050d04fc8c346e1.
- Current candidate after that source/test commit: 2b907970d90a764551499b4bf050d04fc8c346e1; main remains af4ba084cedcec7339498579ef5563ce7748bf7c.
- Workflows triggered for this candidate: container https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/40365361368, backend/frontend https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/40365361379, dependency scan https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/40365361391, backend tests https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/40365361451. All jobs returned failure with no step summaries; rechecking yielded steps=null. No command execution is evidenced, so this import fix is not runtime-verified.


## Procurement workflow follow-up — 2026-10-26
- Reconciled the current branch's procurement flow: purchase-order creation already records a `draft`, and a separate `POST /purchase-orders/{order_id}/approve` requires OWNER. The prior source had also restricted draft creation to OWNER, which prevented STAFF from preparing orders for owner review.
- Changed only the draft-creation authorization to allow an authorized business member; owner-only approval and owner-only receipt remain in place. Updated `test_staff_cannot_approve_purchase_order` so it now creates the draft as STAFF, confirms status is `draft`, attempts approval, and asserts 403 with the order still draft.
- Source commit: `06661ad9d38d72a0c013add54bcf13be1832fb82`; test commit: `c96675c9592958ccbeafbc1ebcfd80c1c90e9d26`.
- Static source verification only; test execution is still BLOCKED. Latest observed CI attempts on prior candidate `0065ee9f70553f99eed8ff96617379a97909bd9d` were all failures with `steps=null`: backend tests [40365490575](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/40365490575), backend/frontend [40365490600](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/40365490600), container [40365490672](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/40365490672), dependency scan [40365490550](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/40365490550). Re-query checks for the new exact candidate before any release decision.
- Release remains BLOCKED: no merge/deploy; main SHA remains `af4ba084cedcec7339498579ef5563ce7748bf7c` at last confirmed check. Open accounting gaps still include approved returns not netted from reported revenue, incomplete tax/credit-note lifecycle, no COGS valuation linked to sales, reconciliation/period-close and backup-restore verification.


## Continuation checkpoint — 2026-10-26 (latest PR review)
- Latest PR #161 head observed: 3b4e66baa8cbf748e50a07027ce852ad46175cbc; base main: af4ba084cedcec7339498579ef5563ce7748bf7c; PR remains open/draft/unmerged. Head has moved repeatedly while reviewing; always refresh before any source update.
- Re-ran failed workflows again (runs 40361849514 backend/frontend, 40361849567 container, 40361849566 backend tests, 40361849473 dependency audit). GitHub accepted retries, but the new jobs again reported backend/frontend/container/tests as failure with no step summaries and no logs URL. Direct log retrieval returned BlobNotFound. No executable test result is available.
- Existing UI work remains open and based on older main SHAs: PR #129 mobile invoice draft editor head 7b4c9aeee47516aa95c59d70a351af5026e94993 based on e682479c91ae6caeff99b47ab9174402d93599bb; PR #132 purchasing/expenses/schedule views head 537935b9c1ebd3dc0141fb1a6790f53db41a063e based on b657d2188878a73deccdbb750bae314dfd0c2d49; PR #157 workspace reports/payment retry protection head 29e442167a0de3bfbde0c20f41d5ba2c4d9c580c based on e1ccc669058786634bcc3eeb0ff411049d25b4c7. They remain draft/open and should not be merged blindly: stale base means conflict/regression review is required.
- Source inventory confirms extended_api.py exposes GET /payments only; no payment creation/allocation or refund/credit-note route is implemented in that router. This is a confirmed completeness gap for a full invoice/payment/return lifecycle, not a claim that another module has no such route; route-wide inventory is required before implementation to avoid duplicate endpoints.
- Current financial summary explicitly reports issued invoice totals and expenses by currency, not profit or cash balance. Receivables aging computes allocations but does not visibly net approved sales returns; because approved returns lack a verified credit-note/refund posting lifecycle, do not silently net them until accounting treatment is defined and tested.
- Status: source review IN_PROGRESS; runtime verification BLOCKED; merge/deploy NOT AUTHORIZED until exact-head test/build/security results are available and pass. No production data was mutated.


## Procurement workflow regression coverage — 2026-10-26
- Added `test_owner_can_approve_draft_purchase_order`: verifies owner-created draft starts in `draft`, owner approval returns `approved`, persists the transition, and retains the expected Decimal total.
- Test commit: `6242bcb151a5e17c7f8b99cca4efea43102420ee`. The staff workflow test also now exercises the intended lifecycle: STAFF creates a draft, STAFF approval is denied, and the order remains draft.
- Rechecked PR #161 head: `6242bcb151a5e17c7f8b99cca4efea43102420ee`, base/main: `af4ba084cedcec7339498579ef5563ce7748bf7c`, open and Draft. No workflow runs were returned for this exact head at the time of checking; the latest runs on the preceding test commit failed without step summaries, and log download returned 404 (no logs available). Do not infer that tests ran or passed.
- Status: code/test changes committed to candidate; validation BLOCKED; merge/deploy blocked.


## Follow-up route inventory correction — 2026-10-26
- Completed the cross-module route inventory after the earlier note: payment creation DOES exist in backend/app/api.py as POST /businesses/{business_id}/payments, calling services.record_payment. The earlier statement was scoped to extended_api.py only; do not interpret it as absence from the whole backend. Existing service logic enforces owner role, customer/business matching, invoice/business and currency matching, allocation ceilings, and idempotency-key detail consistency; existing tests cover idempotent replay, owner-only access, and cross-business invoice allocation.
- A fresh direct log fetch for job 121724266053 (backend tests), 121724178985 (container), 121724160171 (frontend), and 121724208196 (JS dependency audit) again returned BlobNotFound. Job metadata still has steps=null and logs_url=null. This is a repeatable CI evidence/runner-log problem, not a passing run and not enough to diagnose code failures.
- No safe code change was made based on an unverified accounting assumption. Next technical step is obtain an executable checkout/runner or repair the GitHub Actions logging/runner path, then run pytest, frontend tests/build, container import/build, migration drift, and dependency audits on the exact current head.


## Financial correctness follow-up — 2026-10-26

### FIN-RET-001 — Trace and specify sales-return accounting before changing formulas
- Status: IN_PROGRESS.
- Canonical implementation branch/PR: `task/production-safety-consolidated` / [PR #161](https://github.com/AbdullahOmaar/ai-business-assistant/pull/161).
- Evidence from `backend/app/core_features_api.py`: profit/loss revenue currently sums issued invoice `total`; response explicitly states approved sales returns are not netted and stored tax is included. This is a confirmed reporting limitation, not permission to subtract gross return totals blindly.
- Required source audit before implementation: inspect return/return-line schema and lifecycle, whether returned amounts represent gross/tax-inclusive or net values, discount allocation, tax rates/amounts, invoice-line references, approval timestamps/status, and any credit-note/refund records. Trace all existing customer statement, dashboard, aging, and profit/loss calculations.
- Acceptance: document a single source-of-truth treatment for approved vs draft/rejected returns; prove currency/business scoping; reconcile invoice subtotal, discount, tax, total, return lines and refund/payment data without inventing tax allocation rules.
- Safety: do not alter monetary formulas or tax allocation until the stored fields and intended accounting semantics are proven from code/tests.

### FIN-RET-002 — Add sales-return regression fixtures and invariant tests
- Status: TODO.
- Add tests for draft/rejected returns excluded from posted reporting; approved returns reflected only according to the verified accounting policy; duplicate request lines aggregated safely; cumulative returned quantity/value never exceeds the source invoice line; discounted lines and decimal rounding; zero/negative/over-limit amounts; cross-business invoice/line references rejected; wrong-currency allocations rejected; unauthorized staff approval rejected.
- Add reconciliation assertions that no amount is silently counted twice across invoice, return, credit note, and refund records. Where the current schema cannot support a safe assertion, add an explicit limitation and separate task rather than guessing.
- Required validation: backend tests against supported PostgreSQL behavior (including concurrent duplicate/over-return attempts), plus existing SQLite unit coverage where applicable. Do not mark VERIFIED from source inspection alone.

### FIN-REPORT-003 — Financial report reconciliation contract
- Status: TODO.
- Add fixtures covering invoice-only, partial payment, fully paid, approved return, expense, mixed currencies, business-local date boundaries, and DST transitions.
- Assert dashboard invoiced sales, collected payments, expenses, outstanding balances, and profit/loss remain distinct measures; no currency aggregation/conversion; date filtering is business-local and half-open in UTC.
- Report names must not imply net profit until COGS and the approved return/tax treatment are represented. Keep explicit limitations until the required ledgers exist.

### FIN-COGS-004 — Inventory valuation and cost-of-goods-sold linkage
- Status: TODO.
- Trace purchase receipt, stock movements, product cost, invoice line, return-to-stock, and cost history. Choose valuation method only after reviewing existing schema and business rules; do not derive COGS from current purchase price when historical cost is needed.
- Acceptance: documented valuation policy, immutable/reproducible cost basis, return reversal policy, currency and tenant isolation, and tests for stock/financial reconciliation. Keep profit/loss explicitly before COGS until then.

### FIN-TAX-005 — Credit notes, tax treatment, and refunds
- Status: TODO.
- Reconcile existing issues/PRs before adding work. Define the relationship between sales returns, credit notes, tax reversals, and cash refunds from the actual schema and applicable product requirements. Do not infer tax rates or split gross amounts into net/tax without source data.
- Acceptance: explicit state transitions, owner permissions, idempotent refund handling, audit trail, tenant/currency checks, and regression tests; any legally required accounting interpretation needs an owner/accountant decision before production activation.

### REL-CI-006 — Inspectable CI gate recovery (no runner assumptions)
- Status: BLOCKED.
- Latest observed PR #161 head before this ledger update: `a7e176f745e8205167341916892421f8f3297faf`; main/base SHA: `af4ba084cedcec7339498579ef5563ce7748bf7c`.
- Reran runs `40366521926`, `40366521727`, `40366521786`, and `40366521696`; GitHub accepted the retries, but all four returned failure. Their jobs expose `steps=null` and `logs_url=null`; this does not establish a code failure or prove runner allocation failure for those exact attempts.
- Next actions independent of runner availability: review workflow YAML, dependency manifests, and commands; add/maintain deterministic regression tests; run any tests possible in the current environment; preserve CI gates. Once an authorized execution environment yields inspectable successful checks on the exact final SHA, re-evaluate merge readiness.
- Do not bypass required checks, merge, deploy, or mark VERIFIED without evidence.

### Release gate — merge/deployment
- Status: BLOCKED.
- No merge or deployment is authorized by passing evidence at this checkpoint. PR #161 remains Draft/open; #157 is a separate Draft/open UI safety change and must be reconciled independently.
- Before merge: review return/payment/tenant authorization diffs, ensure no duplicated or conflicting UI changes, obtain passing backend/PostgreSQL tests, frontend tests/build, container build and dependency security scan on the exact candidate SHA.
- After merge only: record merge SHA, verify `main` head and CI, then perform safe read-only production version/health checks. Never infer deployed version from the production URL alone.


## Financial reporting clarification update — 2026-10-26
- Status: IN_PROGRESS; executable validation remains BLOCKED.
- Evidence reviewed in `backend/app/models.py`: invoice header stores `subtotal`, `discount_total`, `tax_total`, and `total`; sales-return header stores only `total`; return lines store quantity and amount but no tax allocation or credit-note/refund linkage. Therefore a safe net-of-return/tax formula cannot be inferred from the current return records alone.
- Safe additive change: `backend/app/core_features_api.py` now emits `revenue_basis` with the explicit contract “gross issued invoice totals before sales returns; stored invoice tax is included”. Existing currency-separated values and formulas remain unchanged. Commit: `87712e010aa87dc717fc3d6b594e706c708e098f`.
- Regression assertion added to `backend/tests/test_business_timezone_reporting.py` to check the new report basis while retaining the existing timezone, revenue, expense, and limitations assertions. Commit: `089cbdda74d56f035fa5a67f10b991598d54e932`.
- These source/test edits are committed to the canonical PR branch, but tests were not executed in this environment. Do not mark VERIFIED until the test runs on the exact head and report contract compatibility are checked.
- Next independent tasks: trace all frontend consumers of `profit-loss` to confirm additive-field compatibility; add a fixture with an approved return to prove the response remains explicitly gross-before-returns until tax/credit-note semantics are defined; review existing credit-note/refund work before implementation. No accounting amount or tax allocation was changed.


## Financial reporting contract follow-through — 2026-10-26
- Status: IN_PROGRESS; test execution not yet verified.
- Added a focused regression test that creates an issued invoice plus an approved sales return and asserts profit/loss remains explicitly gross-before-returns while the current schema has no tax allocation/credit-note ledger. Test file: `backend/tests/test_business_timezone_reporting.py`. Commit: `971b857423415807fdd804abb2f28277006d53fe`.
- Updated the frontend `ProfitLossReport` type to include `revenue_basis` and displayed that basis in the report UI, so the API's gross-before-return/tax-included caveat is visible rather than hidden in backend-only limitations. Commits: `8465cb6bf3a4e96c9b55e91b108ef37bcd475e55`, `a7c0dfb36cf2007406c3d928a48e6738c2a6f33a`.
- Existing frontend only consumes typed `currencies` and `period`; the new response field is additive and does not replace existing keys. Source inspection only; no frontend build or backend test execution has been claimed.
- Next: verify template compilation and backend fixture on CI or an authorized local test environment; inspect all return and customer-statement surfaces for consistent disclosures; only after tax/credit-note/refund semantics are established implement net-return accounting.


## Execution checkpoint — 2026-10-26 (latest independent review)
- PR #161 current observed head before this checkpoint: 0d1d9eb8ee957132b3f93a9b54982f2e63596fb6; base SHA: af4ba084cedcec7339498579ef5563ce7748bf7c. State: open, draft=true, merged=false, mergeable=true. Re-check metadata because this ledger edit advances the branch.
- Exact-head workflow runs returned by GitHub for that candidate: backend tests [40369574889](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/40369574889), backend/frontend [40369575309](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/40369575309), container [40369575108](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/40369575108), dependency scan [40369574923](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/40369574923) all report completed/failure. The backend test job response contains `steps=null` and `logs_url=null`; combined status is empty. This does not prove tests ran or passed and does not identify a code-level cause.
- Read-only source inspection confirms #161 includes transactional service workflows and regression coverage, including tenant-scoped invoice/customer/product lookups, payment idempotency and allocation validation, stock movement negative-inventory protection, owner-only purchase-order receiving, and owner-only return approval with cumulative quantity/amount caps. This is source evidence only, not runtime validation.
- Backend workflow configuration on main explicitly runs PostgreSQL 16, Alembic upgrade/current/check, pytest, and offline migration SQL rendering. These steps cannot be claimed successful while the current run exposes no steps/logs.
- Feature/release gap remains: sales returns are not yet proven to generate credit notes/refund/payment-ledger entries or net correctly into financial statements. Do not invent accounting treatment or change tax/COGS assumptions without established domain rules and tests. Other unresolved areas include inventory valuation/COGS, bank/cash reconciliation, period close, backup/restore evidence, and complete role-matrix checks.
- Status: PROD-SAFETY-001 implementation IN_PROGRESS; validation BLOCKED; merge/deployment BLOCKED. User requested continuing without waiting for runner; source review and repository work can continue, but a merge of payment/accounting/authentication changes with failed or uninspectable required checks would violate release safety. No merge/deploy was performed.
- Next actionable work: inspect and reconcile existing feature PRs/issues against current main; implement only a non-duplicative, bounded feature with explicit domain rules and tests. For release, GitHub Actions must expose successful backend/PostgreSQL, frontend build/test, container, and dependency-check results on the exact final candidate SHA.


## Feature implementation checkpoint — 2026-10-26
- Added a bounded slice of Feature 30 (Operational health and audit dashboard, issue #69) on canonical PR #161: backend middleware now generates a fresh UUID correlation ID for each HTTP response as `X-Request-ID`; it does not echo caller-supplied IDs. CORS now exposes this header so browser clients can read it. This adds no customer data, secrets, or production mutations.
- Regression tests added to `backend/tests/test_main.py`: verify health response IDs are valid server-generated UUIDs and caller-provided `X-Request-ID` is not trusted; CORS regression asserts the correlation header is exposed. Source commits: `b75368b2bb43893b000969976af151140c85aa2d`, `2f3dd74bf78dd110049872cf3c1d06430919e261`, `c5a0a738a96cd2ee5452c2e9f86c252afc51d773`, `5dfd607565b7aaa79ab4bd91f6401d35e28cae31`.
- Validation status: tests are authored but NOT executed locally or in CI. The latest observed workflow attempts for the preceding candidate all failed with missing step/log payloads; the exact newest candidate must still be checked. Feature status remains IN_PROGRESS, not VERIFIED. Readiness/database migration status and redacted operational error reporting remain unimplemented parts of issue #69.
- PR #161 at the time of this checkpoint: head `5dfd607565b7aaa79ab4bd91f6401d35e28cae31`, base `af4ba084cedcec7339498579ef5563ce7748bf7c`, state `open`, draft=true, merged=false. Do not merge or deploy until required backend/PostgreSQL, frontend/build, container, and dependency checks are successful and inspectable on the exact final head. No runner was manually provisioned or required from the user; source work proceeded via GitHub repository access.



## Execution checkpoint — receivables-aging regression coverage (2026-10-26)
- Status: IN_PROGRESS; validation BLOCKED until CI provides inspectable successful runs.
- Feature reviewed: existing `GET /api/v1/businesses/{business_id}/reports/receivables-aging` already separates balances by currency, flags mismatched-currency allocations and overallocations, and places missing due dates in a distinct bucket. Avoided duplicating this endpoint.
- Added API regression coverage in `backend/tests/test_api.py` for (1) missing due-date balances staying in `no_due_date` and currency-specific summaries, and (2) non-member access being denied without invoice disclosure.
- Commits: `26e767fec607bbeb8e17ac027c5b98c3a5c265ce` (initial test addition), `c8ce37a4f1f5fb23bffe719f83de3ac6d1ecde5b` (corrected expected fixture total after source review). These changes are source commits only; the tests have NOT been executed locally or successfully in CI.
- Release gate remains BLOCKED: latest previous candidate runs had failed workflow conclusions with unavailable steps/logs. Re-query CI for the new head. Do not merge or deploy until backend tests, frontend build/tests, container build, and dependency scans pass on the exact final SHA.
- Next accounting priorities remain credit notes/refunds (#79), inventory valuation/COGS (#84), tax reporting (#85), reconciliation (#86), and period close (#87); inspect existing branches/issues before any overlapping implementation.


## Execution checkpoint — approved-return visibility feature (2026-10-26)
- Status: implementation IN_PROGRESS; executable validation BLOCKED; merge/deploy BLOCKED.
- Added a separate approved-return amount/count to the profit-and-loss report, grouped by invoice currency and limited to approved returns attached to issued invoices whose original issue date is inside the selected report period. Return totals are NOT deducted from revenue or used to infer tax/credit-note/refund treatment.
- Rationale: SalesReturn stores a total and creation timestamp but no approval timestamp, tax allocation, discount allocation, credit-note link, or refund link. Filtering by the original invoice's issue date is explicitly documented to avoid silently inventing a return recognition date.
- Added regression assertions to the existing approved-return fixture and exposed the new fields in the frontend type and report UI with a clear non-netted label.
- Source edits are being committed to the existing canonical #161 branch; no runner was queried per the current instruction. Tests/build/security checks have not been executed in this checkpoint. Do not merge or deploy until the required gates have inspectable successful evidence.


- Follow-up test fixture: added draft and rejected sales returns to the approved-return reporting regression case, asserting they are excluded from the approved-return total/count. Source commit: `021dac13ffea9fde091fcef3356635835e8884a1`. This is source-level coverage only; not executed.


## Accounting priority checkpoint — credit notes/refunds (2026-10-26)
- Credit-note/refund feature (#79): **IN_PROGRESS**. The existing sales-return workflow only records/approves returned quantities and stock movements; it does not persist a credit note, record a refund, or post a customer-ledger adjustment. Do not represent an approved goods return as cash refunded.
- Added regression test `test_approving_sales_return_does_not_silently_rewrite_invoice_or_payment_balances` in `backend/tests/test_api.py` (commit `d344304c1cdbb3d6bd853cd2a9d997de17aef56b`). It asserts approval preserves the issued invoice snapshot, recorded payment, payment allocation, currency, and outstanding calculation until a separate audited credit-note/refund workflow exists.
- This is source-level test coverage only; the test has **not** been executed. Re-query Actions on the exact current head. Do not mark VERIFIED from authored tests alone.
- Remaining implementation before #79 can be VERIFIED: design a persistent credit-note record linked to invoice/customer/approved return, immutable line/tax/discount snapshots, idempotent refund records linked to actual recorded payments, per-currency caps, owner-only posting, audit events, and transactional/locked cumulative limits. Add an Alembic migration and positive/negative tests for partial credit, partial refund, duplicate idempotency key, already-refunded amount, cross-business/customer/currency mismatch, staff denial, and unchanged historical invoice/payment records.
- Accounting policy is intentionally not guessed: the current return model has no tax allocation or credit-note recognition date and no refund ledger. Until those are specified and implemented, do not net returns into revenue/tax/COGS or claim customer balances are fully reconciled.
- Status: code/test authoring **IN_PROGRESS**; executable verification **BLOCKED** if Actions does not expose inspectable passing steps; merge/deploy remain **BLOCKED** until the exact candidate SHA passes required checks.


## Live checkpoint — 2026-10-26 (current repository recheck)
- Status: source implementation IN_PROGRESS; executable validation BLOCKED; merge/deployment BLOCKED.
- Live compare at review time: `task/production-safety-consolidated` is 84 commits ahead and 1 behind `main`; base/main SHA `af4ba084cedcec7339498579ef5563ce7748bf7c`; PR #161 head `bfb70e0aac6fa354cd8127ae7008c55664ac49cb`. PR #161 remains open/Draft/unmerged and reports mergeable=true; re-check after any subsequent commit. Do not treat mergeable=true as passing CI.
- PR #157 remains open/Draft/unmerged at head `29e442167a0de3bfbde0c20f41d5ba2c4d9c580c`, base SHA `e1ccc669058786634bcc3eeb0ff411049d25b4c7`. Keep its UI/payment retry protections distinct until overlap and validation are reconciled. PR #156 is superseded/closed per PR #157 notes.
- Exact observed workflow runs associated with #161 head: backend tests [40371259716](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/40371259716) failure; dependency scan [40371259890](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/40371259890) failure; container build [40371259741](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/40371259741) failure; backend/frontend [40371259851](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/40371259851) failure. All fetched jobs returned `steps=null` and `logs_url=null`; therefore commands are not inspectable and neither code failure nor runner-allocation failure is proven by these records. Combined status query for this SHA returned an empty list.
- Source-only financial feature present on branch: profit/loss includes approved return amount/count separately, only for approved returns tied to issued invoices in the original invoice issue-date period; draft/rejected returns are excluded. Returns are not netted against revenue. API response discloses gross issued invoice totals before returns with stored invoice tax included because the current return model has no tax allocation, approval timestamp, credit-note link, or refund link.
- Credit note/refund lifecycle is not implemented as a ledger-backed workflow. A regression test was authored to assert that return approval does not silently change invoice/payment balances, but no test execution is evidenced. Do not add inferred tax allocation, credit balances, refunds, or customer-balance mutations without a verified policy and transactional model.
- No merge, deployment, production data mutation, or test pass is claimed in this checkpoint. Next: restore inspectable free CI execution or a permitted local test environment; run backend/PostgreSQL tests, frontend tests/build, container build, and dependency audits on the exact candidate SHA; resolve any code failures; then reconcile the one-commit main divergence and verify final CI before merge.


## Review checkpoint — 2026-10-26 (follow-up execution)

- **Current refs verified:** `main` = `af4ba084cedcec7339498579ef5563ce7748bf7c`; PR #161 head = `9b024410a63d9fe0df74c480675cd36bbc095b01`, open/Draft/unmerged, 85 commits ahead and 1 behind `main`. PR #157 remains open/Draft/unmerged at `29e442167a0de3bfbde0c20f41d5ba2c4d9c580c`. Re-check refs before merge; the current PR head includes a documentation-only checkpoint commit.
- **P0 return review — IN_PROGRESS, verification BLOCKED:** `main`'s `backend/app/operations.py::approve_sales_return` currently authorizes membership without OWNER-only restriction, checks negative amounts but does not enforce a discounted source-line amount ceiling or aggregate duplicate draft rows before validation. The candidate PR #161 source adds OWNER-only service authorization, duplicate-line aggregation, discounted per-line amount ceilings, cumulative amount/quantity checks, and tests in `backend/tests/test_operations.py`. This is material code review evidence, not a passing test result. No credit-note ledger, customer-balance adjustment, or cash refund workflow was found; do not invent these transitions or alter balances.
- **P0 payments — IN_PROGRESS, verification BLOCKED:** candidate branch contains service-level payment idempotency and business-scoped allocation checks with tests in `backend/app/services.py` and `backend/tests/test_services.py`; inspect transaction/race behavior and run tests on PostgreSQL before claiming safety. No successful test execution was available in this review.
- **P1 rounding — NEEDS RECONCILIATION:** current `main` already contains `ROUND_HALF_UP` via `backend/app/domain_rules.py::money`, line-first invoice rounding, and regression coverage in `backend/tests/test_domain_rules.py`. PR #112 remains open against older base `ae6512b...`; do not merge its stale branch directly. Compare its remaining changes with current main and #161 before deciding whether any unique patch remains.
- **P1 customer statement — ALREADY PRESENT ON MAIN:** current main SHA `af4ba084...` commit message explicitly includes the currency-safe customer statement endpoint, tests, API client and UI panel. PR #130 remains open/stacked on an older base and currently reports mergeable=false; treat as potentially superseded and inspect exact diff before any action. Do not duplicate this feature.
- **P1 operations/tax — NOT VERIFIED:** PR #132 (suppliers/purchasing/expenses/schedule UI) and #133 (currency-separated saved-tax summary) remain open/Draft and stacked on each other/older branches. Their descriptions explicitly say recurring invoice generation and notification delivery require a deployed worker/provider; no such execution is claimed. Keep tax summary labeled as saved-data summary, not a jurisdiction-specific filing. Do not merge stacked branches blindly.
- **UI payment retry — BLOCKED:** PR #157 remains the canonical UI/workspace invalidation and payment retry protection change; it is separate from #161 and still Draft with failed/uninspectable prior CI. Review overlap before integration; no duplicate PR opened.
- **Backup/restore — BLOCKED:** PR #135 remains open, non-Draft, on an older base. The script/documentation is not evidence of a completed isolated restore drill; no authorized isolated DB target/credentials are available in this session.
- **Execution environment check:** no Desktop Commander device is online; Vercel has zero existing sandbox sessions for `ai-business-assistant-api` and `ai-business-assistant-web`. No new sandbox or paid resource was created. GitHub workflow job records from the prior candidate have no inspectable steps/log URLs; the current documentation-only head has no associated PR-triggered workflow runs returned by the connector. Thus backend/PostgreSQL tests, frontend tests/build, container build and dependency audits were **not executed successfully or verified** in this turn.
- **Release decision:** do not merge or deploy. Next actionable step is obtain an authorized, inspectable free execution environment; run backend tests (including PostgreSQL integration), frontend unit tests/build, container build and dependency audits against the exact reconciled candidate SHA; fix observed failures; then verify all required checks and the one-commit `main` divergence before merging.


## Execution checkpoint — 2026-10-26 (Issue #79 follow-up)

- **Live repository refs:** default branch `main` remains `af4ba084cedcec7339498579ef5563ce7748bf7c`. PR #161 is open/Draft/unmerged at head `df13f892ea7c63d88ebc81ad240f7b21ad6b7312`, base `af4ba084...`, mergeable=true, 86 commits ahead / 1 behind. Mergeability is not evidence that required checks passed. No merge/deploy performed.
- **Issue #79 credit notes/refunds — IN_PROGRESS, verification BLOCKED:** reviewed `backend/app/models.py`, `backend/app/services.py`, `backend/app/extended_api.py`, `backend/tests/test_api.py`, and Alembic configuration. Existing model has issued invoice header totals and line snapshots, payment records plus allocations, sales returns and stock movements. No credit-note or refund persistence model/API/migration was found in the reviewed source. Invoice line `line_total` stores pre-allocation line amount, while invoice header stores separate subtotal, discount, tax, and total; current return rows do not provide a historically approved tax/discount allocation snapshot. Therefore a correct credit note cannot safely infer tax/discount distribution or mutate invoice/payment balances. Implementing a partial model without defined line snapshot semantics, migration chain, and transaction/concurrency tests would risk financial corruption; no unverified accounting write path was added.
- **Existing return safeguards:** PR #161 source includes owner-only return approval, duplicate line aggregation, discounted amount ceilings, cumulative approved quantity checks, and a regression asserting approval does not silently rewrite issued invoice/payment/allocation values. These are source-level observations only; no test pass is claimed.
- **Latest CI on current #161 head:** backend/frontend run [40372295505](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/40372295505) failure; backend tests [40372295485](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/40372295485) failure; container [40372295558](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/40372295558) failure; dependency scan [40372295436](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/40372295436) failure. Job records return `steps=null` and `logs_url=null`, so commands and failure cause are unavailable. These results are not evidence that tests ran or passed.
- **PR reconciliation snapshot:** #129 open/Draft (head `7b4c9a...`, stacked on #130 lineage); #130 open/Draft, mergeable=false, stale stacked base; #132 open/Draft stacked on #129; #133 open/Draft stacked on #132; #134 open/non-Draft, mergeable=false; #135 open/non-Draft, older main base. #157 remains canonical UI/payment retry PR. Do not merge stale/stacked branches directly or open duplicates.
- **No code tests/build/migration were executed successfully in this turn.** Current tools expose GitHub source and workflow metadata but no inspectable runner logs or connected free execution device. PostgreSQL concurrency tests cannot be honestly simulated by SQLite alone. No paid resources or production writes were used.
- **Next step:** secure an inspectable free runner/authorized test environment, then first agree/derive credit-note line tax/discount snapshot rules from the existing invoice contract; implement append-only credit-note/refund records with composite tenant constraints, OWNER authorization, unique idempotency, locked invoice/payment/return rows, atomic audit events, a migration, and PostgreSQL concurrency/rollback tests. Until that evidence exists, keep Issue #79 and release verification BLOCKED; do not merge/deploy.


## Release gate review — 2026-10-26 (merge/deploy request)

- **Current candidate SHA:** `9b32ebcb6f9520047689c1443ee05767ed720455` on `task/production-safety-consolidated`; PR #161 is still Draft/open/unmerged, base `main` SHA `af4ba084cedcec7339498579ef5563ce7748bf7c`, branch comparison reports 87 ahead / 1 behind. Combined status for the candidate SHA has no status entries. No merge performed.
- **Current main CI/deployment checks:** combined status on main SHA `af4ba084...` contains successful Vercel frontend and API checks, but these are deployment checks, not backend/frontend test suite, PostgreSQL concurrency, migration, container, or dependency-audit passes.
- **Production source alignment:** Vercel frontend `ai-business-assistant-web.vercel.app` is READY on main SHA `af4ba084...`; API `ai-business-assistant-api.vercel.app` is READY but on older SHA `c8078c563ad9d88f04cccee740efdb1b64527df7`. The mismatch is recorded as a release risk; no production promotion/deployment was initiated because the candidate has no successful test/build/security evidence.
- **Open accounting feature PR discovered:** #162 (receivables aging report) is open/Draft at `7250154a7dd478214d5248ffef1af3d0757a2e5c`; its own description says validation has not run and it must not be merged until CI passes. Keep it unmerged.
- **PR reconciliation:** #156 is already closed as superseded by #157. #129, #130, #132, #133, #134, #135, #157, #161, and #162 must not be merged as a blanket operation: they include stacked/overlapping changes and/or explicitly unverified code, old bases, or required operational evidence still missing. No duplicate PR created.
- **Issue closure policy:** Issues #79, #84–#87, #106, #110, #111 and #94 remain unresolved by source review or require live PostgreSQL/backup restore/financial-policy evidence. They were not closed merely to clear the backlog; closing them would misrepresent completion.
- **Release decision: BLOCKED.** Current production URLs report READY, but API is behind main and candidate test/build/security gates are not proven. Do not merge or deploy unverified financial/security changes. Required next action: run tests/build/migrations/dependency scans on an inspectable free runner against the exact rebased candidate; implement and test credit-note/refund workflows with PostgreSQL locks/rollback/idempotency; reconcile branch bases and verify production API compatibility before release.


## Execution update — 2026-10-26 follow-up review
- Rechecked production aliases: frontend deployment is READY on main SHA `af4ba084cedcec7339498579ef5563ce7748bf7c`; API deployment is READY but still on older main SHA `c8078c563ad9d88f04cccee740efdb1b64527df7`. Deployment READY does not prove authenticated application health; API/frontend release versions are mismatched. No deployment or merge was performed.
- Rechecked main SHA CI: only the two Vercel deployment statuses are successful; GitHub Actions workflow runs list is empty for this SHA. No backend/PostgreSQL, frontend build/test, container, or dependency-audit pass is evidenced.
- Reviewed PR #162 receivables-aging source. Added a review note to its conversation: the test named currency-separated creates the USD invoice in another business, so tenant filtering excludes it and does not actually test multi-currency totals within one business. Requested same-business USD coverage plus allocation/settled/overallocated/missing-due-date and authorization tests. PR #162 remains Draft/unmerged pending these tests and executable CI.
- Current release status remains BLOCKED. Do not close unresolved accounting/security issues or merge stacked Draft PRs to make the backlog appear clean. Next: fix the PR #162 test gaps, recover inspectable CI runner execution, then run the exact candidate's backend/PostgreSQL tests, frontend checks/build, container build and dependency audits before any merge/deploy.


## Follow-up CI retry — 2026-10-26
- Re-ran failed jobs for workflow runs 40373759138 (Backend tests), 40373759150 (backend container), and 40373759094 (dependency security scan) on candidate commit `57f0a336b79bd0222c098b8d9e4c020f17f567c8`. GitHub reports all three runs completed with failure again. Job log retrieval returned BlobNotFound and job summaries expose no steps/log URLs, so this still does not establish a code-level failure or a successful execution; runner allocation/execution evidence is unavailable.
- Workflow run 40373759100 (backend/frontend verification) also completed failure. Combined commit status remains empty. Exact-candidate CI gate is NOT PASSED.
- PR #161 is now mergeable at GitHub metadata level, but remains Draft and its required checks have no proven pass. PR #162 remains Draft and has an identified currency-separation test gap. No PR merged and no version bump or deployment was made; promoting either candidate now would bypass the project's explicit safety gates.
- Next action: restore working GitHub Actions runner/log access or provide an authorized zero-cost runner, then execute the required tests/build/audits on the exact final SHA. Resolve PR #162 test gap before merge; only then bump the app version, merge in dependency order, and verify both production aliases report the intended SHA/version.


## Runner diagnosis — 2026-10-26 follow-up
- Status: CI execution `BLOCKED`; merge and release remain `BLOCKED`.
- Retried backend/frontend workflow [40373759100](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/40373759100). GitHub accepted the retry, but jobs 121754140586 (frontend) and 121754141305 (backend) again completed `failure` with no steps or logs. This is not evidence of a failing test assertion or build command.
- Fresh runs triggered by the receivables-aging test change on commit `bbfd1dfd8a944d0cf81cf5ca11ddc2ec759ffb39` also failed before executable steps became available: backend/frontend [40375252045](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/40375252045), backend/PostgreSQL [40375251986](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/40375251986), container [40375251897](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/40375251897), and dependency audit [40375251912](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/40375251912). The observed jobs contain `steps=null` and `logs_url=null`. Candidate head `697fe4f8f8089d1719cb58e904cd07672c7601df` has no successful CI statuses.
- Historical comparator [40196952908](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/40196952908) did assign runners and successfully execute frontend build/audit plus backend pytest/PostgreSQL migration checks. Current failure signatures occur before equivalent steps are available.
- GitHub's public status page reported Actions operational on 2026-10-26: https://www.githubstatus.com/. Independent GitHub Community reports describe the same `runner_id=0` / zero-step signature, including a current report of a possible account-level billing/hosted-runner restriction: https://github.com/orgs/community/discussions/208438 and https://github.com/orgs/community/discussions/211324. These reports are clues, not proof of this account's cause.
- Local fallback is unavailable here: the authorized Desktop Commander device `49a1431e4bcb` is Offline (last seen 1048 hours ago), and this execution container cannot resolve `github.com` via DNS. No local test command was run.
- Next zero-cost remediation: inspect GitHub Billing & licensing > Usage for Actions minutes/storage and spending-limit/payment alerts; inspect repository Settings > Actions > General/policies. Do not raise a paid budget blindly. If settings appear normal, open GitHub Support with run IDs above and request a hosted-runner/account restriction review, or bring an authorized development machine online for a controlled local run / free self-hosted runner.
- PR #161 remains Draft and unmerged; PR #162 remains Draft and unmerged. No code tests/builds passed on the exact current candidate SHA, and no merge, version bump, or production deployment occurred.


## Consolidation source review — receivables-aging overlap
- Status: `IN_PROGRESS` (source review actioned; executable verification remains `BLOCKED`).
- Found two stale receivables-aging tests at the end of `backend/tests/test_api.py` on this consolidation branch. They asserted a different response contract (`invoice_count`, list-shaped `by_currency`, `aging_bucket`, and a return-adjusted outstanding balance) from the separate canonical implementation in PR #162, which returns `as_of`, a currency-keyed `by_currency` mapping, `bucket`, and explicitly derives balances only from allocations. The route was not added by PR #161. Those tests would be invalid on this branch and overlapped the feature in PR #162.
- Removed only those two stale receivables-aging tests from PR #161 in commit `ee8bc8556b796f9a4a101e8ea050b69a36a0869b`. The purchase-order receiving/approval regression test immediately before them remains intact. No feature route or production behavior was changed by this cleanup.
- Confirmed source changes in PR #161 include: OWNER-only service-layer payment recording; OWNER checks for return approval and purchase-order receipt; sales return cumulative quantity/value validation grouped per original invoice line before stock movements; PO creation defaults to draft and needs explicit owner approval; IANA timezone validation and DST-aware local-date bounds; CORS PUT and setting-key checks. Corresponding regression tests are present in the branch diffs.
- This is source inspection, not test proof. CI runs for the current branch still show no executable steps/logs (see runner diagnosis above); keep PR #161 Draft and unmerged until the exact head passes the required workflows.
- Receivables aging remains isolated in PR #162. Its strengthened regression tests on branch head `bbfd1dfd8a944d0cf81cf5ca11ddc2ec759ffb39` exercise same-business EGP/USD separation, cross-business exclusion, multiple aging classifications, settled and overallocated values, and non-member denial; these tests are also not yet executed. PR #162's latest head is `24fcd45a2ef866e158281288763427968f5a022b` after its task-ledger update.


## Consolidation cleanup validation — 2026-10-26
- Status: source cleanup committed; executable validation `BLOCKED`.
- PR #161 head commit `ee8bc8556b796f9a4a101e8ea050b69a36a0869b` removes the two stale receivables-aging tests that were inconsistent with the separate report implementation and absent route on this branch. The final following commit `ed9117bbb50f85b82b934ac0309d092b687228fd` only updates this task ledger.
- New workflow attempts associated with the cleanup remain non-passing and have no step/log payloads: [backend tests 40375638917](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/40375638917), [container 40375638655](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/40375638655), [backend/frontend 40375638945](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/40375638945), [dependency audit 40375638692](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/40375638692). No test commands are evidenced as executed.
- Source review confirms the remaining owner-only payment/return/purchase-receive controls, quantity/value ceilings for sales returns, draft-then-owner-approve purchase order lifecycle, timezone boundaries, CORS PUT policy, and safe setting-key/schedule-timezone checks are present alongside tests. These changes still need executable verification on the exact current candidate head.
- Do not mark the implementation verified or merge. Do not set a version or deploy until the runner blocker is resolved and all required checks pass.


## Receivables-aging integration absorbed into canonical safety track — 2026-10-26
- Status: implementation `IN_PROGRESS`; executable release verification `BLOCKED`.
- Ported the currency-safe aging handler from #162 into the canonical safety branch in commit `9a890258030745552ddf15b39f0fb123cc0adf25`, replacing the existing route in place. The route now preserves the response contract consumed by `frontend/src/app/api.service.ts` and `app.component.ts`; it does not register a duplicate endpoint.
- Added the regression test `test_receivables_aging_is_business_scoped_currency_safe_and_owner_authorized` in commit `20634adeb16622a3f6ea8048dee53dfe729d0aa8`. It verifies the existing response contract, all open aging buckets, missing due dates/customer links, same-business EGP/USD balances, multiple mismatched payment currencies without summing them together, settled and overallocated exclusions, cross-business invoice exclusion, currency totals, and denial of a non-member (403).
- Independent local scratch validation completed: 5 pure domain-rule tests passed; 4 SQLAlchemy query/aggregation tests passed; 5 workspace-load-guard tests passed. These were isolated copies/harnesses (14 passing tests total), not a run of the repository's pytest, frontend package, or PostgreSQL integration suite.
- Latest full CI for the related #162 code candidate failed before steps/logs; no code-level pass or failure is established. The main blocker remains GitHub Actions runner dispatch / account settings and unavailable local repo checkout. No merge, version bump, or production deploy occurred.
- #162's aging code is now represented on this canonical branch; after checking the documentation/branch state, mark #162 superseded rather than merging the same route twice. Keep #161 Draft until actual backend/PostgreSQL, frontend/build, container, and dependency checks pass on the exact canonical head SHA.


## PR deduplication status — 2026-10-26
- PR #162 (receivables aging feature) is now `CLOSED`, `merged=false`; its route and regression test were moved identically to this canonical branch. No code was discarded by closing it.
- PR #118 (aging test/tenant boundary coverage) is now `CLOSED`, `merged=false`. Its tenant non-member test was confirmed identical to an existing test on this branch. Its unique partial-payment case (30.00 EGP allocated against a 100.00 EGP invoice) was added to the comprehensive canonical aging test in commit `55260661c2dd81debda946133f5f69c7dfbbb78c`, with assertions for 30.00 allocated and 70.00 outstanding. The stronger current handler already applies explicit same-business joins.
- These closures remove duplicate/obsolete review tracks only; neither closure counts as a feature merge or validation success. PR #161 remains Draft/open/unmerged with release verification blocked by GitHub Actions runner failures before executable steps/logs. No version bump or deployment occurred.


## Accounting-rounding PR reconciliation — 2026-10-26
- PR #112 (`fix/accounting-rounding-half-up`) is now `CLOSED`, `merged=false` as superseded; this is not a feature merge.
- Source evidence: `backend/app/domain_rules.py` SHA `65db4183de57a1cbf7a981ae46c4fb48f1aa97c8`, `backend/app/services.py` SHA `091b4fe34d62f477c75eb9dc88742cb74afe19be`, and `docs/ACCOUNTING_ROUNDING_POLICY.md` SHA `1510e93fd101ac74bf7ee99837b0c0345fd57b1a` were byte-for-byte identical between PR #112's branch and `main`. Main already has the line-level `ROUND_HALF_UP` tests in `backend/tests/test_domain_rules.py`.
- The old PR #112 `extended_api.py` snapshot was stale and weaker than the canonical #161 sales-return workflow: #161 retains discounted-return-value allocation, duplicate-line aggregation, invoice/line locks, cumulative quantity/amount ceilings, owner-only approval, and broader API regression tests. Do not merge the old file over current code.
- Issue #111 must be rechecked separately before closure; existing source and regression coverage are evidence of implementation presence but full CI remains blocked. Do not claim a full-suite pass from source checks.


## Duplicate/obsolete PR closure verification — 2026-10-26
- PR #118: confirmed `CLOSED`, `merged=false`. Its non-member tenant test is byte-identical to an existing test on this branch. Its partial-allocation aging case is now covered in the canonical regression: `AGE-30` has a same-currency EGP allocation of 30.00 plus mismatched USD 5.00 and EUR 3.00; the test expects only 30.00 allocated, 70.00 outstanding, and a separately disclosed `3.00 EUR; 5.00 USD` warning. Test commit: `55260661c2dd81debda946133f5f69c7dfbbb78c`.
- PR #112: confirmed `CLOSED`, `merged=false`. Main's `domain_rules.py`, `services.py`, and accounting rounding policy document exactly match that branch, and main already contains the line-level HALF_UP regression. The older return flow is superseded by the stronger canonical #161 implementation/tests; its stale `extended_api.py` was deliberately not merged.
- These were duplicate-branch closures only; neither PR closure was treated as an application merge. Canonical PR #161 remains Draft/open/unmerged with full validation blocked by GitHub Actions jobs ending before any step/log execution.


## Data-integrity report absorbed from stale branch — 2026-10-26
- Status: implementation `IN_PROGRESS`; executable test verification `BLOCKED`.
- PR #116 introduced an owner-only read-only report for issued invoices with missing customer links, payment allocations with currency mismatches, and allocations where payment/customer and invoice/customer differ. Neither `main` nor the canonical #161 branch previously had this route.
- Ported the unique capability into `backend/app/extended_api.py` commit `38251b8a2039ba89231302d68dab567a46c68832` as `GET /api/v1/businesses/{business_id}/reports/data-integrity`. It enforces OWNER membership, validates pagination (`limit` 1–200 and nonnegative `offset`), scopes all results to the same business, and joins allocation/payment/invoice on both IDs and business IDs. It is read-only and never repairs or mutates records.
- Added an API regression in `backend/tests/test_business_tenant_boundaries.py` commit `8b89ab9de611738bed71ab86576d4dfd4408ac24`: one legacy unlinked invoice, one allocation with USD payment against EGP invoice, one payment/invoice customer mismatch, exclusion of another workspace's legacy invoice, exact mismatch identifiers, non-member 403, and persistence unchanged after report reads.
- PR #116 is being retired as superseded after confirming its unique read-only report and test are represented by this stronger implementation; this is not a code merge and not a verification pass.
- Validation remains blocked by the GitHub Actions runner issue: backend/PostgreSQL, frontend/build, container and dependency checks fail before executable steps/logs. Do not merge or deploy until the exact canonical candidate passes the full gates.


## Data-integrity report follow-up verification — 2026-10-26
- PR #116 is confirmed `CLOSED`, `merged=false`; its owner-only report code and regression were ported into #161, which remains the canonical Draft.
- Ran a separate scratch SQLAlchemy harness against equivalent composite join/filter logic for the new report: 4 checks passed — unlinked issued invoice surfaced; same-business currency mismatch surfaced; same-business customer mismatch surfaced; intentionally corrupt cross-business allocation excluded by the composite business joins. A follow-up read check confirmed invoice/customer-link and payment amount remained unchanged.
- Scope limitation: the scratch harness is not the FastAPI endpoint, repository pytest, or PostgreSQL suite. The new integrated API test `test_data_integrity_report_is_owner_only_read_only_detects_currency_and_customer_mismatches` has been added but is not yet executed. GitHub Actions jobs are still failing before steps/logs; no production data was changed.
- Next: verify the precise current #161 candidate and Actions settings/runner restriction, then execute full backend/PostgreSQL, frontend/build, container, and dependency gates. No merge, version bump, or deployment.


## Monetary rounding audit follow-up — 2026-10-26
- Status: source policy and callers reconciled; executable validation `BLOCKED`.
- Confirmed policy in `backend/app/domain_rules.py`: `money(value)` quantizes to cents with explicit `ROUND_HALF_UP`; `calculate_invoice_totals` rounds each line before subtotal, then discount, tax, and final total. `backend/tests/test_domain_rules.py` includes half-cent multi-line examples (1.500 × 0.01), discount/tax invariants, validation boundaries and exact cumulative return ceilings.
- Static scan of every Python module under `backend/app/` on this canonical branch found two remaining unqualified monetary quantize calls outside `money()`: `assistant_api.py` summary display and `operations.py` approved sales-return total. Replaced them with `money()` in commits `7280f24ac4ccc5e1020c8e4c7401b25351dddd25` and `a9a6cf331b58865559dc3b589a6c5e7ee1fd10d3`. Follow-up static scan found no direct `.quantize(` calls in the scanned application modules except the shared `money()` / stock-quantity rules, which specify `ROUND_HALF_UP`.
- No historical invoices, payments, customer links, or production data were modified.
- Issue [#111](https://github.com/AbdullahOmaar/ai-business-assistant/issues/111) remains open until real backend/PostgreSQL and accounting regression tests pass on the exact final candidate. GitHub Actions jobs continue to fail before executable steps/logs, so no repository-suite pass can be claimed.


## Vercel preview build evidence — 2026-10-26
- Frontend preview deployment [dpl_2gwfQTknRVSmoW6dxaky1ZM763BX](https://vercel.com/thepresidentabdo-9110s-projects/ai-business-assistant-web/2gwfQTknRVSmoW6dxaky1ZM763BX) is `READY` on candidate SHA `780d73d7e18356a937842bd5ccd2a61b47217867`. Vercel logs confirm `npm install` completed, its npm audit output reported zero vulnerabilities for that install, Angular `ng build` completed successfully, and output was deployed to a non-production preview URL: https://ai-business-assistant-9y3c7c6xr-thepresidentabdo-9110s-projects.vercel.app
- The initial API preview attempt [dpl_GUA3HpGLErisssBLmLLRyH3JcLvk](https://vercel.com/thepresidentabdo-9110s-projects/ai-business-assistant-api/dpl_GUA3HpGLErisssBLmLLRyH3JcLvk) was `CANCELED` by the project's existing Ignored Build Step, which skips API builds unless the commit message contains `[release-api]`. The logs show cancellation before dependency installation or Python build; this is not a code build failure.
- A follow-up documentation-only commit with the expected marker will request another **preview-only** API build. It does not change any Vercel project settings, production alias, or version number.
- These Vercel preview results do not replace backend pytest/PostgreSQL, frontend unit tests, container build, or dependency workflows. GitHub Actions still has no exposed executable steps/logs. No production deployment or data mutation occurred.


## Execution checkpoint — version 1.2.0 candidate (2026-10-26)

- User requested the demo/release version be set to 1.2.0. Candidate metadata is being aligned on the existing Draft PR branch only; this is not a production release.
- Required checks remain BLOCKED: the current consolidated safety PR has not demonstrated successful full backend/PostgreSQL tests, frontend tests/build, container build, dependency audit, authenticated workflow checks, or installed-PWA smoke tests. Prior Actions runs failed before executable steps/logs were available.
- Production remains unchanged until those gates pass. Verify the exact resulting branch SHA, CI status, and both deployment aliases after candidate metadata updates. Do not mark release VERIFIED based on version strings alone.


## Merge-resolution checkpoint — 2026-10-26 21:20 UTC

- Status: IN_PROGRESS; source reconciliation: complete for PR #161; executable verification: BLOCKED; main merge: BLOCKED.
- Latest main observed: `1b58df8a6695e02b845bc84a9ee7094286f32e83`. Safety branch before reconciliation: `39f3ffba67ac80c3f92f63c99e81498605520460`. Merge-resolution commit pushed to `task/production-safety-consolidated`: `de45cfdc4f9f3d08816daf11c1676d9e760a53be` (first parent is latest main; second parent preserves the safety branch history).
- Reconciled the four overlapping files with a three-way merge against merge-base `e1ccc669058786634bcc3eeb0ff411049d25b4c7`: `backend/app/extended_api.py`, `backend/tests/test_business_tenant_boundaries.py`, `frontend/src/app/api.service.ts`, and `frontend/src/app/app.component.ts`. Preserved current-main customer-statement/audit UI/API/tests and branch-side data-integrity, settings/schedule/timezone, receivables-aging, and report-period changes. Source assertions passed for expected endpoints, UI contracts, tests, and absence of conflict markers.
- GitHub now reports PR #161 mergeable=true and compare `main...de45cfd` ahead 116 / behind 0. The `main` branch itself was not modified.
- CI for exact head `de45cfdc4f9f3d08816daf11c1676d9e760a53be` failed immediately without executable step summaries: backend tests run 40403112798; backend/frontend run 40403112725; dependency scan 40403112783; container build 40403113207. Job records expose `steps=null` and `logs_url=null`; fetching job logs returned `BlobNotFound`. These runs do not provide evidence that tests/builds actually executed, nor that they passed. No repo test/build/security gate is marked VERIFIED.
- Next action: restore inspectable CI execution (working GitHub-hosted runner or authorized free runner), run backend/PostgreSQL tests, frontend tests/build, container build, and dependency audits on the final integrated SHA; fix any reported code failures and repeat. Do not merge or deploy while these gates are unverified.
- Production was not changed. Prior safe endpoint check still showed API version `0.4.0`; recheck version and deployment SHA after any eventual merge/release.


## Execution update — 2026-10-27
- Status: implementation remains IN_PROGRESS; executable validation BLOCKED; merge/deployment BLOCKED.
- Rechecked `main`: `1b58df8a6695e02b845bc84a9ee7094286f32e83`. PR #161 head at this checkpoint: `6c53f6e0c4250293fffab18a7f60250f3710dd9c`; GitHub comparison reports 117 commits ahead and 0 behind. This is ancestry evidence only, not test evidence.
- PR #161 was returned to Draft because its documented release gates remain unverified. PR description now records this checkpoint and the latest CI attempts.
- Retried failed GitHub Actions jobs for backend tests [40403442316](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/40403442316), backend/frontend [40403442159](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/40403442159), container [40403442226](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/40403442226), and dependency audit [40403442049](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/40403442049). All retry attempts completed as failure; each job query returned `steps=null` and `logs_url=null`. Therefore no executable test/build/audit result is evidenced; do not classify this as a code-level failure or a pass.
- The main commit status currently exposes successful Vercel status contexts for the existing frontend/API deployments only. This does not verify the candidate branch or prove that a new production version was deployed.
- No merge, production deployment, version bump, production-data mutation, or paid-resource change was performed. Next: obtain inspectable CI execution using an authorized available runner, then run the full backend/PostgreSQL, frontend tests/build, container, and dependency gates on the exact updated head before considering merge.


## TASK-06 — Platform Admin Screen and API

- **Status: BLOCKED** — frontend tests/build and API packaging/route registration are verified, but backend regression tests, PostgreSQL integration, dependency/container gates and authenticated role-boundary tests remain unverified. GitHub Actions fails before execution because no Runner is allocated; Vercel preview SSO blocks the protected browser/API smoke test. Do not mark VERIFIED or merge until required gates pass.
- **Branch:** feat/platform-admin-screen
- **PR:** [#172 — feat(admin): add secure Platform Admin screen](https://github.com/AbdullahOmaar/ai-business-assistant/pull/172) (Draft, open, not merged).
- **Main SHA:** 32e16880dfb777a5efd688ccf0eaaf8773e425e1 (last verified; unchanged by this task).
- **Application code candidate:** 079098f749497721a615283bf60f2303e11e00c1. Exact previews below were built from 6fd441845de0fd452e381055422e91931772243f; that commit includes the code candidate and the release/task-ledger update. This evidence-refresh commit modifies only TASKS.md, not application code.
- **Files changed:**
  - backend/app/platform_admin_api.py — deny-by-default Platform Super Admin allowlist; real metrics; invoice/payment aggregates separated by currency; workspace search/filter/pagination and allowlisted sorting; read-only membership details; activate/deactivate requiring a reason and an AuditEvent in the same transaction; read-only audit filters.
  - backend/app/main.py — registers the platform-admin router.
  - backend/tests/test_platform_admin_api.py — regression tests for default deny, OWNER/STAFF non-escalation, missing identity verifier, live counts/currency grouping, workspace scoping, status audit/idempotence, audit filtering/read-only behavior, sorting and invalid sort values. Backend pytest has not run to completion.
  - frontend/src/app/api.service.ts — typed client methods and filter contracts.
  - frontend/src/app/platform-admin.component.ts — responsive Arabic RTL/English LTR admin UI, live metrics, currency-separated finance panels, searchable/filterable/sortable/paginated workspace directory, membership details, reasoned access-state changes, read-only audit stream, permission description and loading/empty/error/success states. Local audit date filters are normalized to ISO UTC.
  - frontend/src/app/app.component.ts — renders admin navigation only after server-side authorization probe; existing workspace pages remain intact; sign-out clears admin state.
  - docs/PRODUCTION_DEPLOYMENT.md — secure out-of-band allowlist configuration and rollout.
  - TASKS.md — this task and evidence ledger.
- **Security:** only backend env PLATFORM_SUPER_ADMIN_UIDS grants platform access for an exact server-verified Firebase subject such as firebase:{FIREBASE_PROJECT_ID}:{uid}. Empty/unset denies all. No default admin, self-promotion, client role trust or implicit access from OWNER/STAFF. Financial data is read-only and currency-separated. No payment/balance/refund writes or workspace deletion. Status changes require a reason and are audited in the same transaction.
- **Scope limits:** the existing model has no safe user-directory/invitation workflow, so user creation/invitations, full names/emails and global role mutation are not exposed. Platform settings, health actions and financial correction/refunds remain unavailable because no safe matching workflow/endpoint was found.
- **Web preview:** [Open preview](https://ai-business-assistant-p34dqmb04-thepresidentabdo-9110s-projects.vercel.app), deployment dpl_3ovuj9HG1TraZT75yxvTchJN9mqJ, source SHA 6fd441845de0fd452e381055422e91931772243f, state READY. HTTP GET on the root returned 200 with Arabic RTL HTML and title “مساعد الأعمال الذكي”. Vercel build logs show npm test had 5 tests, 5 passing, 0 failing; Angular reported Application bundle generation complete and Vercel deployment completed.
- **API preview:** [Open API preview](https://ai-business-assistant-rconml2ys-thepresidentabdo-9110s-projects.vercel.app), deployment dpl_EiDSssnr2AtQbmTompuoabHqPwhC, same SHA, state READY. GET /openapi.json returned HTTP 200 and registered six /api/v1/platform-admin routes. sort_by is limited to created_at/name/members and sort_order to asc/desc. This confirms packaging/routes, not database correctness or authorization.
- **Browser/auth gate:** Browser automation without credentials reached Vercel SSO login. A protected overview request was blocked at the SSO share-link layer with deployment_authentication_required after_redirect, before FastAPI. No valid non-production UID or allowlist was guessed/configured. Authorized dashboard screenshot and application-level 401/403 checks remain unverified.
- **GitHub Actions on exact preview SHA 6fd441845de0fd452e381055422e91931772243f:** [Backend tests](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/40435863551), [backend/frontend verification](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/40435863685), [dependency scan](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/40435864027), and [container verification](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/40435863597) all failed before executing steps. Job records show runner_id=0, blank runner name, and zero steps. This is Runner allocation failure, not an executed test failure or pass.
- **Production impact:** none. Both deployments have target=null (Preview). Production secrets/allowlist, data, migrations and deployment were not changed; main remains unchanged.
- **Next steps:** obtain an available Runner or approved isolated environment to run backend pytest, PostgreSQL-specific migrations/integration, dependency scans and container build; obtain authorized non-production preview access and a verified test principal to exercise denied/allowlisted access and capture the dashboard screenshot; then review the final diff and latest-head gates. Keep PR #172 Draft; do not merge or deploy production while gates remain blocked.


## Admin scope and verification update — 2026-10-27 (supersedes earlier “backend pytest has not run” line for this candidate)

- **Feature inventory and ordered plan:** added [docs/PLATFORM_ADMIN_SCOPE.md](docs/PLATFORM_ADMIN_SCOPE.md). It separates implemented P0 features from P1 operational/security capabilities and P2 features that require authoritative identity/billing sources or safer domain workflows. The plan includes authorization, platform overview, business directory/details/status lifecycle, audit viewer, accessibility, Admin UI tests, PostgreSQL verification, independent CI and final merge gates.
- **Test harness defect found and fixed:** `backend/tests/test_platform_admin_api.py` used `@pytest.fixture` without importing `pytest`. The initial Admin test collection failed with `NameError: name 'pytest' is not defined`. Added the missing import on this branch in commit `862204611b51ea28d89c0b44c8f4ad51466be0fc`; PR #172 now points to a newer head. The test harness then collected and passed.
- **Alternative runner (not GitHub Actions):** reused the already-existing Vercel Sandbox `backend-regression-20261027` on the Hobby account; no new runner, paid plan, or cloud resource was created.
- **Admin-targeted validation:** `python -m py_compile app/platform_admin_api.py app/main.py tests/test_platform_admin_api.py` passed; `python -m pytest -q tests/test_platform_admin_api.py --tb=short -p no:warnings` → **8 passed in 1.12s**.
- **Backend regression validation:** `python -m compileall -q app tests` passed; `python -m pytest -q --tb=short -p no:warnings` → **161 passed, 1 skipped in 5.63s**. These are real tests run in the isolated sandbox after applying the Admin API/test/main files fetched from the PR over the existing backend regression workspace. The entire workspace was not a git checkout of the exact PR SHA, so this is strong alternative test evidence but **not** an exact-commit CI attestation.
- **Frontend/auth gates remain open:** prior Vercel Preview evidence on app-code source `6fd441845de0fd452e381055422e91931772243f` shows web tests 5/5 and Angular build complete; the subsequent change to frontend application files is not recorded in the current branch after that source. However, an authenticated Admin browser flow remains NOT RUN because Vercel SSO blocks the protected preview. No non-production Admin principal or allowlist has been guessed/configured.
- **Independent CI alternative:** PR #173 includes CircleCI configuration, but the CircleCI project has not yet been authorized/set up and no hosted pipeline result exists. YAML parsing is not execution evidence. The required onboarding step is to authorize this private GitHub repository in CircleCI, choose the existing `.circleci/config.yml`, validate it, and capture a successful pipeline on the exact candidate SHA; do not pay or weaken branch protections.
- **Release gates still BLOCKED:** exact-SHA full checkout tests; real PostgreSQL migration/integration and lock/rollback tests; dependency audit and backend container build on the exact Admin candidate; admin allowlist/unauthorized-vs-authorized browser tests; documented maintainer self-review; and inspection of main’s actual required checks. PR #172 stays Draft/unmerged until these are resolved. No production configuration, allowlist, secrets, database, or deployment has been changed.
- **Next action:** complete independent source review and remaining tests on a known exact commit; validate CircleCI once authorized; then refresh PR #172 head/main/protection metadata and merge only if required gates allow it. After merge, verify the actual main SHA. Never treat the old GitHub Actions failures (zero steps / no runner) as pass or as an application-code test failure.


## Exact-main reconstruction and PostgreSQL schema check — 2026-10-27

- Reconstructed a backend test workspace matching PR #172's base SHA `32e16880dfb777a5efd688ccf0eaaf8773e425e1` plus the Admin files: took the already validated #170 regression workspace, reverse-applied only #170's backend-only changes in `backend/app/services.py`, `backend/pyproject.toml`, `backend/tests/test_core_features_api.py`, `backend/tests/test_domain_rules.py`, and `backend/tests/test_services.py`; the `backend/tests/test_sales_return_regressions.py` file introduced by #170 was removed in the reverse patch, matching its absence from main. `git hash-object` then matched GitHub main's blob SHAs for all five extant changed files (services.py, pyproject.toml, test_core_features_api.py, test_domain_rules.py, test_services.py). PR #172's exact Admin API, test, and main.py blobs were then applied; its test file is at blob `044ff2e94988aaac5cddfe3c51e40d03ab8514f2`.
- On this reconstructed base+Admin tree: `python -m py_compile app/platform_admin_api.py app/main.py tests/test_platform_admin_api.py` passed; Admin-focused tests **8 passed in 1.16s**; `python -m compileall -q app tests` passed; full backend suite **152 passed, 1 skipped in 6.64s**.
- Real PostgreSQL schema check against the non-default restored drill branch `br-muddy-dust-b9v6d01n` (project `flat-meadow-20571697`): `python -m alembic current` → `0003_business_workflows (head)`; `python -m alembic check` → `No new upgrade operations detected`, exit 0. This was read-only; no data/schema migrations were applied. Offline SQL generation also passed and produced 357 lines. This confirms schema metadata consistency, but does not replace PostgreSQL API transaction/lock/concurrency testing.
- Dependency audits run in the same isolated environment: `pip-audit -r requirements.txt` → `No known vulnerabilities found`; `npm audit --audit-level=high` → `found 0 vulnerabilities` for the lockfile/dependency graph present in the sandbox. Frontend `npm test` on the sparse frontend snapshot passed **4/4**, but that snapshot contains only `workspace-load-guard` test files, not the full application. A separate earlier Vercel Preview of app-code SHA `6fd441845de0fd452e381055422e91931772243f` is READY and was reported in the PR with 5/5 frontend tests and Angular production build complete; later commits change only backend tests/docs, not frontend source.
- **Still BLOCKED:** Docker/Podman are absent in the Vercel Sandbox, so container build was NOT RUN; CircleCI has config in PR #173 but the repository has not been authorized/selected in CircleCI and no hosted pipeline exists; preview SSO still prevents an authenticated browser test; branch-protection API access was denied (`403 Resource not accessible by integration`), and the Admin candidate has no GitHub status entries. Do not bypass protections or mark these gates green. PR #172 remains Draft/unmerged until the remaining applicable requirements are satisfied or a documented project-owner gate decision is made.


## Admin API edge-case hardening — 2026-10-27

- **Bug fixed:** mixed timezone audit date filters could raise an unhandled aware-vs-naive datetime `TypeError` and surface as HTTP 500. Added UTC normalization in `backend/app/platform_admin_api.py`: naive query times are treated as UTC; aware values are converted to UTC before range comparison and database filtering.
- **Regression coverage:** added mixed timezone reversed-range assertion (HTTP 422 with the documented validation message) and mixed timezone valid-range assertion (HTTP 200) in `backend/tests/test_platform_admin_api.py`.
- **Latest candidate source SHAs:** Admin API blob `5b37146c658345d275a9963fbd942c80d1249dd8`; Admin tests blob `b05284b3c8a8c418026e7780efa234afa549fce5`; latest source commit `bd709296513240b0d13c591d433fafe701fb92bd` (subsequent documentation commits follow).
- **Latest tests in reconstructed main+Admin backend:** `py_compile` passed; Admin tests **8 passed in 1.14s**; `compileall` passed; complete backend suite **152 passed, 1 skipped in 5.96s**; `pip-audit -r requirements.txt` reported `No known vulnerabilities found`.
- **Database/schema check:** read-only against Neon non-default restored drill branch `br-muddy-dust-b9v6d01n`: Alembic current revision `0003_business_workflows (head)` and `alembic check` returned `No new upgrade operations detected`, exit 0. Offline SQL generation produced 357 lines. No schema migration was applied.
- **Frontend evidence:** Vercel web/API Preview deployments from app-code SHA `6fd441845de0fd452e381055422e91931772243f` are READY; prior candidate logs record frontend tests and Angular build passing. The latest code change is backend-only. `npm test` in the sparse local frontend snapshot passed 4/4; `npm audit --audit-level=high` found 0 vulnerabilities. Full browser auth test remains blocked by Vercel SSO.
- **Remaining gates:** Docker/Podman are absent and apt repositories are unreachable from the sandbox, so a container image build was NOT RUN. CircleCI is not configured for this private repo yet; no CircleCI pipeline run exists. GitHub Actions on older SHAs failed before steps due missing runners; current PR head has no status entries. Branch protection API read returned 403 for this integration, so protection requirements cannot be independently inspected. Do not call these gates passing or bypass unknown required checks.
- **Merge status:** PR #172 remains Draft/open/unmerged at this checkpoint. Owner requested merge, but this ledger does not mark the candidate release-ready until the remaining required CI/container/browser/review gates are resolved without bypassing repository protections. Production config, allowlist, data and deployment settings remain unchanged.


## PostgreSQL route smoke and exact Vercel Preview build — 2026-10-27

- **Read-only live PostgreSQL API smoke completed** against Neon project `flat-meadow-20571697`, non-default restored drill branch `br-muddy-dust-b9v6d01n` only (not production/default branch). In the Vercel Sandbox runner, FastAPI TestClient used `DATABASE_URL` for that branch. With a synthetic test principal resolver and a temporary test-only allowlist value (nothing added to Vercel/production env), `/health`, `/readyz`, `/api/v1/platform-admin/access`, `/overview`, `/businesses`, and `/audit-events` all returned **200**. Mixed-timezone reversed audit range returned **422**, and a subject not in the temporary allowlist received **403** for `/overview`. This validates PostgreSQL query compatibility for the read-only routes and the allowlist guard. It does not validate Firebase signature/revocation/foreign-project checks, mutation/transaction rollback/row-lock behavior, or authenticated browser flow. No write query was run against Neon.
- **Exact candidate Vercel API Preview build:** created via existing Git connection for feature branch commit `a03d79f16a085d2349f14a72b995eb1b821f6de4`; deployment `dpl_5yi7qZiFEKeNJkXo5sGHMfxoFd7i` at `https://ai-business-assistant-p7qo1u7c7-thepresidentabdo-9110s-projects.vercel.app`; state **READY**, target null/preview, build log ends `Build Completed` / `Deployment completed`. No production alias was assigned. The deployment's URLs remain protected by Vercel SSO; no temporary access-bypass link was created.
- **Alternative CI search:** searched connected tools for CircleCI integration (none available), and GitLab for an existing project mirror (none found). No mirror/repository was created to avoid accidental public exposure or extra infrastructure. Updated PR #173's CircleCI config to use lockfile-based `npm ci` and invoke actual frontend `npm test` before build; PyYAML parsing and structural assertions passed in the existing sandbox. CircleCI still has no hosted run because the private GitHub repository has not been authorized/selected in CircleCI.
- **Current state remains BLOCKED for merge:** exact-main-backend + Admin tests pass (Admin 8; full backend 152 passed, 1 skipped), both dependency audits return no known vulnerabilities, PostgreSQL read paths and Alembic drift check pass, and the exact API Preview build is READY. Still NOT RUN: Docker image build (no Docker/Podman; apt sources unreachable), real Firebase identity/browser flow (preview SSO and no non-production authorized principal), real PostgreSQL admin write/locking/rollback test, CircleCI hosted pipeline, and branch-protection inspection (GitHub integration returns 403). Current candidate remains fail-closed because platform access requires an explicit backend allowlist; no admin UID was configured. Do not merge by bypassing any unknown required check or claim these gates passed.


## Admin P1 runtime status — 2026-10-27

- **Feature implemented on PR #172 branch:** `GET /api/v1/platform-admin/system-status` is allowlist-protected and read-only. It reports the API version, shortened commit, deployment environment, current check timestamp, database connectivity (`healthy` / `unavailable` / `unconfigured`) and identity verifier configuration (`configured` / `unconfigured`). It reports degraded status when dependencies are not ready and does not return raw exceptions, DSNs, environment-variable values, credentials, or customer data.
- **Frontend:** added a typed `PlatformSystemStatus` API contract and Arabic RTL / English LTR runtime panel on the Admin overview. The panel includes explicit explanatory copy that verifier configuration is not proof that an individual Firebase token is valid, and responsive status cards.
- **Regression tests added:** healthy metadata, degraded dependency state with a simulated sensitive database error (asserts no password/host leakage), and non-allowlisted principal denial.
- **Validation executed in the existing Vercel Sandbox:** `py_compile` passed; focused Admin suite **11 passed**; `compileall` passed; full backend suite **155 passed, 1 skipped in 6.34s**. This was a reconstructed isolated test workspace, not a hosted exact-SHA CI attestation.
- **Source commits:** backend API `29a90301b3fa9a1d7d10bb91e4c35327dd4cba77`; Admin tests final source commit `592881be2002df986e6e6faede15617c6d7267d8`; frontend API contract `5f0ee1d7ec22f5cf9cd5c94d957255a021615bf7`; Admin UI `15eccfb69b1d696f779bf39e7153c73f5129ca55`; scope doc `c953f268c07a93cefdea75e747abac24df70d250` (later commits may follow).
- **Not yet verified:** latest exact-head Vercel frontend build / Angular template compilation, real Firebase token flow, PostgreSQL status mutation/locking/rollback, Docker build, and hosted CircleCI. No production alias, production allowlist, production secrets or production data were changed.


## Admin runtime status — full local verification checkpoint — 2026-10-27

- **Backend candidate validation after P1 addition:** `python -m py_compile app/platform_admin_api.py app/main.py tests/test_platform_admin_api.py` passed; `python -m pytest -q tests/test_platform_admin_api.py --tb=short -p no:warnings` → **11 passed**; `python -m compileall -q app tests` passed; full backend suite → **155 passed, 1 skipped in 6.34s**.
- **Frontend source validation:** fetched the current PR branch's tracked Angular source/config files into the existing Vercel Sandbox (no new runner/resource), ran `npm install --no-audit --no-fund`, `npm test` → **5 passed, 0 failed**, and `npm run build` → Angular `Application bundle generation complete`, exit 0. Build metadata said commit `unknown` because this isolated sandbox does not contain `.git`; do not treat it as an exact hosted commit build. One Node `MODULE_TYPELESS_PACKAGE_JSON` warning remains; no test failed.
- **Dependency scans after the feature change:** `npm audit --audit-level=high` → `found 0 vulnerabilities`; `pip-audit -r requirements.txt` → `No known vulnerabilities found`.
- **Hosted Vercel validation attempt:** explicitly created web/API Preview deployments for commit `ec448aa5930b58ef71cf8c2805b78071be90eae8`. Both were intentionally canceled by each project's Ignore Build Step because the latest commit message lacked `[release-web]` / `[release-api]`. This is policy-driven cancellation, not a build failure. No release markers were added and no production alias was changed.
- **PostgreSQL limitation:** the prior read-only PostgreSQL smoke validated the six existing admin/health read routes before `/system-status` was added. A new direct smoke of `/system-status` against Neon was NOT RUN because the secure connection-string-to-runner handoff was blocked; no query was executed in that attempt. The new endpoint's healthy/degraded behavior is covered by isolated API tests; PostgreSQL execution of the new route remains an explicit follow-up.
- **Latest feature commit sequence:** backend endpoint `29a90301b3fa9a1d7d10bb91e4c35327dd4cba77`; tests `592881be2002df986e6e6faede15617c6d7267d8`; frontend service `5f0ee1d7ec22f5cf9cd5c94d957255a021615bf7`; frontend component `15eccfb69b1d696f779bf39e7153c73f5129ca55`; scope doc validation update `759ced400d688847473743e8b8bf19275150a1ef`. The latest PR head is a later docs-only commit; refresh it before any further release decision.
- **Release status remains BLOCKED:** no CircleCI hosted pipeline, no Docker image build, no real Firebase token/signature/revocation/browser flow, no PostgreSQL admin status-write lock/rollback test, and branch-protection requirements cannot be inspected by this GitHub integration (403). PR #172 remains Draft/unmerged; main and Production remain unchanged. Do not bypass unknown required checks.


## Admin structured security events — 2026-10-27

- Added single-line JSON security events in `backend/app/platform_admin_api.py` for verified principals rejected by the platform allowlist (`platform_admin.access_denied`) and successful workspace status changes (`platform_admin.business_status_changed`). Events include UTC timestamp, request ID from middleware, verified actor subject, outcome and route/business target. No authorization/cookie headers, tokens, request bodies, raw exception text, or administrative reason are emitted in these logs.
- Added two regression tests that parse captured log records and verify actor, target, request ID, outcome and redaction behavior.
- Re-ran validation in the existing Vercel Sandbox after syncing current backend files: Admin suite **13 passed in 1.36s**; compile/compileall passed; full backend suite **157 passed, 1 skipped in 6.71s**. These are isolated sandbox results, not hosted exact-SHA CI.
- Updated `docs/PLATFORM_ADMIN_SCOPE.md` with the new P1 security-events capability and remaining boundaries.
- Still NOT RUN: central log collection, alert thresholds/retention/dashboard, logging of pre-route invalid/expired Firebase token failures, Docker, hosted CircleCI, and real PostgreSQL status-change locking/rollback. No production configuration/data changed.


## Execution checkpoint — Platform Admin UI validation — 2026-10-27

- **Status:** IN_PROGRESS; no merge or production deployment.
- Added frontend/src/app/platform-admin-helpers.ts and frontend/src/app/platform-admin-helpers.spec.ts to isolate and test the minimum meaningful reason required before a workspace status change.
- Updated frontend/src/app/platform-admin.component.ts to use the shared validator and frontend/package.json so npm test discovers every src/app/*.spec.ts test rather than only the workspace-load-guard test.
- Local isolated Node test run for the new helper: **2 passed, 0 failed** (node --experimental-strip-types --test .../platform-admin-helpers.spec.ts). This validates the pure helper only; it is not an exact repository frontend build.
- Still NOT RUN on the exact PR head: complete npm test, Angular production build, frontend audit, authenticated browser UI/accessibility test. GitHub Actions statuses remain empty because jobs previously failed before runner allocation; do not interpret absent status entries as green.
- Next: refresh the exact PR head and inspect changed-file diff; run the full frontend test/build/audit in an authorized sandbox if source transfer works; continue with real PostgreSQL and identity boundary gates. Keep production settings, allowlists, data, and aliases unchanged.

- Follow-up validation action: request a **non-production frontend preview** for the updated Admin test suite using the repository's documented `[release-web]` preview marker. This marker is on the feature branch only; it is not a production merge or alias promotion.

- Validation note: the Admin frontend helper tests are included in the full frontend test glob; a fresh non-production Vercel preview is requested from this exact candidate. No production deployment is requested.

- Preview checkpoint: request a non-production build for this exact, main-synced Admin branch head; production aliases remain untouched.


## Verification result — Platform Admin frontend preview — 2026-10-27

- Vercel preview dpl_E7Xgnw7q6XSAyJyS9uwqCvQxubGb reached READY on source SHA 5e9af868256fec955e37b9ddee7cda5d4df8d004.
- Build logs show npm test: 7 passed, 0 failed; Angular Application bundle generation complete; deployment completed. Initial bundle: 569.28 kB raw and 127.87 kB estimated transfer.
- This verifies the frontend tests and build only. Authenticated browser behavior remains NOT RUN because the preview URL is not accessible through the available browser-fetch tool; real Firebase allowlist tests, PostgreSQL integration, and container build remain outstanding.
- Application source did not change after the tested SHA; later commits only update task documentation and main ancestry. PR #172 remains Draft/open/unmerged. No production alias, allowlist, database, or secret was changed.

## Merge campaign checkpoint — 2026-10-27 03:28 UTC

- User requested autonomous task execution and merging all branches. Applied the repository safety rule: merge only coherent, verified changes; do not bypass CI/security/branch protections or merge stale/duplicate branches just to empty the PR list.
- PR #171 (documentation-only agent orchestration rules) was marked ready and squash-merged successfully. Merge commit: 13736ddde71027b1adc80b2242c50ebe9a250324. PR metadata rechecked as closed, merged=true.
- PR #54 (authenticated API route inventory) was closed without merge after its own thread documented that docs/SECURITY_ROUTE_INVENTORY.md already exists on current main and the PR is stale/duplicate. This avoids a duplicate-path conflict; the route inventory remains maintained on main.
- Main previously observed at 32e16880dfb777a5efd688ccf0eaaf8773e425e1; recheck the current main SHA and CI after this merge before any further integration.
- Remaining open branches include financial/inventory integrity (#170), CI/CircleCI and PostgreSQL concurrency gates (#173), Platform Admin (#172), mobile statement overflow (#174), and numerous older/stale feature PRs. Do not merge these as a blind batch: overlapping accounting service changes and non-fast-forward/stale-base conflicts are present, and latest GitHub Actions attempts have failed before executable steps. PR #172 also contains security-sensitive platform-admin authorization and must not be merged without negative auth tests.
- Known CI gaps remain: GitHub Actions runner allocation/dispatch failure (runner_id=0, no executable steps/logs on latest recorded runs); CircleCI authoritative config validation/hosted execution not yet evidenced; frontend lockfile not committed; actual container build and exact configured CI-version verification still outstanding. Prior isolated PostgreSQL test results are useful but do not replace current-head hosted checks.
- Status: PR #171 merge VERIFIED; PR #54 duplicate closure VERIFIED; all-branches merge campaign PARTIALLY COMPLETE; financial/admin/product PR merges BLOCKED pending exact-head gates and reconciliation. Production deployment and production data remain unchanged.
- Next action: recheck main SHA/status, diagnose available CI execution route, reconcile the latest accounting PR heads, then validate/merge one coherent branch at a time. Keep all security and financial release gates intact.


## Execution checkpoint — 2026-10-27 — workspace release metadata and payment UX

- **UI-RELEASE-01 — Show release version beside Workspace label: IN_PROGRESS.** Added a sidebar metadata block showing UI/API versions and the frontend build timestamp formatted in Africa/Cairo; added the same timestamp to the mobile version strip because the sidebar is replaced by the mobile navigation dock. The timestamp is explicitly labeled as build time (deployment approximation), not falsely represented as an authoritative Vercel deployment-created timestamp.
- **PAY-UX-01 — Payment authorization clarity: IN_PROGRESS.** The API intentionally enforces owner-only payment recording. The UI previously displayed payment navigation to all workspace roles, which could lead staff users to submit requests that the server correctly rejects. Payment navigation and form are now owner-gated, and non-owners receive a clear explanation; server-side authorization remains authoritative.
- **PAY-TEST-01 — Regression coverage: IN_PROGRESS.** Added `frontend/src/app/release-payment-ui.spec.ts` for release metadata, mobile timestamp visibility, owner-only payment controls, and idempotency-key preservation. Frontend test script now includes all `*.spec.ts` files. Exact-branch tests/build and preview deployment are pending.
- **PAY-DIAG-01 — Root cause limitation:** production API `/version` responds HTTP 200 (v1.2.0, commit `021f964bdb83`), and Vercel's aggregated runtime-error view reported no runtime errors for the last 24 hours. Detailed runtime logs were unavailable on the current Hobby retention window. No authenticated production payment request was replayed because that could create a real financial record. The exact user-facing payment failure remains unconfirmed; next validate the API route and inspect authenticated failure details using a non-production test workspace.
- **Merge/deploy gates:** no production payment, database, or alias was changed. This branch requires exact-head frontend tests/build and preview checks before merge. Financial backend changes still require the current-head PostgreSQL and CI gates; do not merge all branches blindly.

- **Preview trigger — 2026-10-27:** Added a `[release-web]` checkpoint commit to ensure the Vercel Ignore Build Step does not cancel the UI candidate preview. PR #175 remains Draft; exact-head build/test result will be recorded after the deployment reaches a terminal state.

- **PAY-API-01 — Owner payment endpoint regression:** Added a backend API test that records a payment for an issued invoice and replays the same idempotency key, asserting one payment and one allocation are persisted. The test is committed but NOT RUN yet because the available hosted runner failures occur before steps and the private repository could not be cloned into the disposable Vercel sandbox. A new `[release-web]` commit requests an updated frontend preview for the new exact head.

- **UI-STATEMENT-01 — integrated into PR #175:** ported the six-column customer statement scroll containment and long-reference wrapping onto the current mainline component to avoid the stale-base conflict in PR #174. Added the existing two CSS contract tests to the same branch; mobile-browser E2E remains NOT VERIFIED due to Vercel SSO.

- **Exact-head Preview verification — 2026-10-27:** Vercel deployment `dpl_HR8628wrZSw6hGC6qk2r2aJhaChm` reached READY for source SHA `7c407bf894ae235a730a6084d7ef45611142808e`. Build logs report **10 frontend tests passed, 0 failed**, followed by successful Angular bundle generation (main bundle 458.21 kB raw / 104.32 kB estimated transfer). Preview root returned HTTP 200 with Arabic RTL HTML; its served JS bundle includes the workspace release metadata, build/deployment label, owner-only payment messaging, and statement overflow styles. This is source/build smoke evidence, not an authenticated financial transaction test or real mobile touch E2E.
- **Production payment workflow:** NOT VERIFIED. The backend API success/idempotency test exists on this branch but has NOT RUN. Do not claim that the owner's payment failure is fully fixed until this backend test and a non-production signed-in payment flow pass. GitHub Actions remain infrastructure-blocked before steps.

- **PAY-API-01 — isolated for validation:** moved the new owner-payment API test out of the UI release branch because it has not yet executed; it must pass in a separate backend test PR before any backend/payment release claim. The UI PR now contains only frontend code, frontend regression tests, and task evidence.


## Production release checkpoint — 2026-10-27 — workspace release metadata and mobile UX

- **UI-RELEASE-01 — VERIFIED COMPLETE:** PR #175 merged as `1a2ae107e76f7576f044b8b8314f1528660d895e`. Production frontend then received the static demo/roadmap via PR #59, merge SHA `a41f3d99760a1294c17de1538e9a91f5ae9fc6d9`. Vercel frontend production deployment `dpl_4e2h8htrBipt3kffvao4Whjmh5TH` is READY for that exact SHA. Build logs report **10 frontend tests passed, 0 failed**, and Angular bundle generation completed.
- **Production smoke — VERIFIED:** `https://ai-business-assistant-web.vercel.app/` returned HTTP 200 with Arabic RTL HTML; `/demo/` returned HTTP 200. The served bundle `main-NBJUDCSA.js` contains the workspace release metadata, build/deploy-time label, owner-only payment message, and customer-statement mobile overflow styles. UI/API versions currently render from package/runtime metadata as UI 1.2.0 / API 1.2.0. The timestamp is the frontend build time in Cairo timezone, not an authoritative Vercel deployment-created timestamp.
- **API deployment — intentionally NOT promoted:** Vercel canceled the API deployment because the commit did not include the configured `[release-api]` marker. Production API remains `1.2.0`, commit `021f964bdb83`; `/health` and `/readyz` both returned HTTP 200. No backend code, database, or production payment record was changed in this release.
- **PAY-UX-01 — PARTIALLY COMPLETE:** UI now hides payment entry for non-owner roles and displays an explicit owner-only explanation, matching the existing server-side authorization. This addresses the verified UI/API permission mismatch, but a separate owner-side “payment does not work” failure is **NOT VERIFIED** because no authenticated non-production payment workflow was available. No real production payment was submitted.
- **PAY-API-01 — BLOCKED / NOT RUN:** Draft PR #176 adds an API regression test for owner payment creation and idempotent replay. GitHub Actions on the exact candidate head fails before executable steps (`steps=null`, no logs, `runner_id=0`); private-repository cloning into the Vercel sandbox was rejected. Keep the test PR Draft until it runs in an authorized executable environment.
- **Merge hygiene:** PR #171 merged (`13736dd...`); PR #175 merged (`1a2ae10...`); PR #45 merged (`43a3d7c...`); PR #59 merged (`a41f3d9...`); PR #11 merged (`492bf01...`); PR #12 merged (`41edbea...`). PR #54 closed as duplicate; PR #174 closed as superseded by #175; PR #157 closed after confirming its core logic/tests were already on main; PRs #1/#5/#8/#9 closed as stale or superseded documentation/architecture proposals.
- **Remaining release gates:** PR #170 (financial/inventory integrity) and #173 (CI/PostgreSQL/container gates) remain Draft pending exact-head PostgreSQL/concurrency and CI evidence; PR #172 Platform Admin remains Draft pending negative authorization tests; PR #135 backup/restore script remains unmerged because an actual isolated restore drill is not evidenced; PR #43 assistant retry/cost controls remain unmerged pending review of bounded retry/cost exposure. Do not merge these blindly.
- **Current mainline:** last confirmed application-code release SHA `a41f3d99760a1294c17de1538e9a91f5ae9fc6d9`; subsequent main commits `492bf01...` and `41edbea...` are documentation-only learning workflow/plan merges. Production frontend remains verified on `a41f3...`; API remains on `021f964bdb83`.


## Platform Admin post-merge / production checkpoint — 2026-10-27 11:30 UTC

- **Merge:** PR #172 merged successfully by squash; merge commit `17e8533de376d2438ea5dee57ee6a86b30c9f081`. The production Vercel web and API deployments were both created from this exact commit and reached **READY**.
- **Production web:** deployment `dpl_8Q881qKgm45zbJJDBvsu4J7NUVL9`, alias `https://ai-business-assistant-web.vercel.app/`. Build evidence: frontend tests **12 passed / 0 failed**, npm audit reported **0 vulnerabilities**, Angular bundle generation completed, and Vercel deployment completed.
- **Production API:** deployment `dpl_bbRYe54RVrW4ugFriC6SYNpb6kjB`, alias `https://ai-business-assistant-api.vercel.app/`. Python 3.12 build/bytecode compilation and Vercel deployment completed. Smoke: `/health` returned `{"status":"ok"}`; production `/openapi.json` contains the `/api/v1/platform-admin/*` routes.
- **Access verification:** production browser smoke displays the sign-in page when unauthenticated. The production API project environment list does not contain `PLATFORM_SUPER_ADMIN_UIDS`; therefore Platform Admin access remains deny-by-default and the admin navigation will not appear until an explicitly verified Firebase UID is authorized. No UID was guessed, no allowlist or secret was changed, and no credentials were requested in chat.
- **Still NOT RUN / BLOCKED:** authenticated admin browser E2E, Firebase token/UID authorization check, exact-main backend/PostgreSQL integration suite, container image build, and successful hosted GitHub Actions run. Earlier Actions attempts failed before executable steps due Runner allocation; isolated backend test evidence is not a substitute for exact-SHA CI.
- **Status: PARTIALLY COMPLETE.** The screen/API are merged and deployed; the authorized admin identity and remaining backend/security/container release gates are outstanding. Next: establish the owner-approved Firebase UID through a secure sign-in/console workflow, set the production allowlist only after identity confirmation, then verify both denied and explicitly authorized sessions without exposing secrets.


## Platform Admin live-browser smoke — 2026-10-27

- **Production browser smoke: VERIFIED.** A live, non-mutating browser session at `https://ai-business-assistant-web.vercel.app/` completed in 34 seconds; JavaScript initialized and the normal Arabic sign-in form rendered. The app was not stuck on the startup screen. No credentials were entered and no data was changed.
- **Production API health: VERIFIED.** `/health` returned `{"status":"ok"}`; the deployed OpenAPI document exposes the `/api/v1/platform-admin/*` endpoints.
- **Admin UI visibility: BLOCKED on verified identity setup.** Platform Admin navigation is intentionally gated by the backend `GET /api/v1/platform-admin/access` check and the explicit `PLATFORM_SUPER_ADMIN_UIDS` allowlist. No allowlist value was guessed or changed. The screen is deployed but cannot be displayed to an unauthenticated session.
- **Release source parity:** after this checkpoint, production web/API deployments were rebuilt from current main commit `82af326ffeec2188b5b837d86af1a76763f02fc6` and both reached READY. Web deployment `dpl_6xM6CABA7My2cyDYgpFRggtSqJAw` ran 12 frontend tests (12 passed, 0 failed), npm audit reported 0 vulnerabilities, Angular bundle generation completed, and deployment completed. API deployment `dpl_Anb7dJnZkW9CZYhXa9ZdjUedz99F` selected Python 3.12, compiled bytecode, built successfully, and deployed. The application source remains unchanged; the commit primarily updates release evidence.
- **Remaining gates:** real signed-in Firebase admin browser test, Firebase UID verification and explicit allowlist configuration, hosted GitHub Actions/CircleCI execution, actual container build, and live PostgreSQL integration/rollback checks remain NOT RUN or BLOCKED. Do not call the project fully production-ready.
- **Status: PARTIALLY COMPLETE.** Screen/API merged and deployed; unauthenticated runtime smoke passed; the only immediate blocker to showing the actual admin screen is secure admin identity enrollment. CI/container/database release gates remain separately open.


## Exact-main deployment verification — 2026-10-27 11:37 UTC

- **VERIFIED COMPLETE — production deployment:** current-main SHA `82af326ffeec2188b5b837d86af1a76763f02fc6` is READY in both Vercel projects. Frontend: `dpl_6xM6CABA7My2cyDYgpFRggtSqJAw`, aliases include `https://ai-business-assistant-web.vercel.app/`; backend: `dpl_Anb7dJnZkW9CZYhXa9ZdjUedz99F`, alias `https://ai-business-assistant-api.vercel.app/`.
- **Frontend gate:** Vercel build logs confirm 12 tests passed, 0 failed; npm audit found 0 vulnerabilities; Angular bundle generation and deployment completed.
- **API gate:** Python 3.12 selected, bytecode compilation and build completed, deployment completed. A post-deployment health check is recorded below.
- **Post-deployment browser smoke:** normal sign-in form rendered and JavaScript initialized; no stuck loading state, no credentials entered, no data changed.
- **Not a full production-readiness declaration:** hosted GitHub Actions/CircleCI, actual container image build, live PostgreSQL integration/rollback, and authenticated Firebase admin/tenant-boundary E2E remain NOT RUN/BLOCKED. Platform Admin still requires a securely verified Firebase UID before allowlist enrollment.


## Mobile UI refinement — main-synced candidate — 2026-10-27

- **UI-MOB-01 — IN_PROGRESS:** Version/API label and build time moved into a compact workspace-header card; duplicate mobile/header labels removed while sidebar release metadata remains.
- **UI-MOB-02 — IN_PROGRESS:** Customer rows wrap on narrow screens and existing table overflow styles preserve audit/statement columns in horizontal scroll containers.
- **UI-INV-03 — IN_PROGRESS:** Invoice creation is collapsed in a native disclosure, independent from filtering existing invoices by customer.
- **Merge approach:** Reapplied the minimal UI changes on the latest main rather than merging stale conflicting PR #178/#179. Exact-head preview build/tests must pass before merge or production deployment.
- **Status: IN_PROGRESS;** production aliases unchanged.


## Release v1.2.1 rebase attempt — 2026-10-27

- Recreated the release candidate from the latest main SHA `bb6ca65035b7afff3e087c2f9ab0797bfdf0b93e` on branch `fix/release-v1.2.1-rebased-main-2026-10-27`, avoiding the stale PR #170 base instead of force-pushing or overwriting shared history.
- Reapplied version 1.2.1 to frontend package, backend package and FastAPI metadata; reapplied duplicate-SKU stock aggregation and added regression coverage for cross-tenant business access, zero stock balance, payment allocation/currency/idempotency and sales-return approval.
- Added `docs/RELEASE_CANDIDATE_v1.2.1.md` as the release evidence ledger. The candidate was merged via PR #185 as commit `7472026c2e0b02dcdc9ea8db43574c0ff416a66b`; production deployment remains pending.
- **Status: MERGED / DEPLOY BLOCKED.** The rebased backend suite passed 169 tests, 1 skipped; frontend tests passed 5/5 and Angular production build completed in the isolated verification environment. GitHub Actions retries still failed before steps were allocated; container build remains NOT RUN. Production `/version` still returns 1.2.0 at API SHA 82af326ffeec. The frontend auto-deployment for merge SHA 7472026c2e0b02dcdc9ea8db43574c0ff416a66b was canceled because Vercel's Ignored Build Step did not see `[release-web]` in the merge commit message. API deployment creation was previously blocked by Vercel's free daily quota (HTTP 402, retryAfter 86400). Do not claim v1.2.1 is released until both deployments are READY and production `/version` confirms the new version.


## Post-merge checkpoint — v1.2.1 — 2026-10-27

- **PR #185 merged:** https://github.com/AbdullahOmaar/ai-business-assistant/pull/185
- **Merge SHA:** `7472026c2e0b02dcdc9ea8db43574c0ff416a66b`; GitHub confirms merged=true. Main contains frontend and backend package version 1.2.1 and FastAPI version metadata update.
- **Alternative release-candidate verification:** backend `py_compile` passed; full backend suite **169 passed, 1 skipped in 4.67s** in the persistent Vercel regression sandbox. Frontend `npm run build` passed: **5 tests passed** and Angular bundle generation completed; NG8107 warnings remain non-fatal.
- **GitHub Actions:** backend tests, dependency scan, container, and combined verification jobs failed before executing steps (`steps=null`, `logs_url=null`) even after retry; treat as runner infrastructure failure, not a pass. Docker/Podman container build remains **NOT RUN**.
- **Production smoke after merge:** API `/version` returned HTTP 200 but still reports version **1.2.0**, commit `82af326ffeec`; API `/health` returned HTTP 200. Web root returned HTTP 200. Production is therefore **not yet v1.2.1**.
- **Deployment blockers:** the automatic frontend deployment for merge SHA `7472026c2e0b02dcdc9ea8db43574c0ff416a66b` was canceled by Vercel's Ignored Build Step because the merge commit message lacked `[release-web]`. API deployment creation previously returned HTTP 402 `api-deployments-free-per-day` with `retryAfter=86400`. Next action: trigger a tagged `[release-web] [release-api]` release commit after quota resets; verify READY deployments and production `/version`, `/health`, `/readyz` before marking release VERIFIED.

---

# Automation Testing Cycle — 2026-10-27 — IN_PROGRESS / BLOCKED

This section records the current automation-testing workstream and supersedes earlier status claims for this cycle.

## Reconciliation since the prior checkpoint

- Merged current `main` commit `068936f5973c695b8f61840143bd8acb37dc8baa` into this branch with merge commit `c97e71bac1846bec6015490f2680d4d1fe29f6f7`.
- Reviewed the resulting three-way diff and found stale branch versions that would have reverted the API/package version to 1.2.0, weakened repeated-line stock validation, and deleted regression tests and the release-candidate checklist. Commit `1c49dc7fb309e873edf14cd24f0294d9a93ee76a` restored those paths to current-main blobs.
- GitHub comparison now reports zero commits behind main and exactly four intended changed files: `.circleci/config.yml`, `TASKS.md`, `frontend/e2e/startup.spec.ts`, and `frontend/playwright.config.ts`. This is diff reconciliation only; it is not a passing test result.

## Ordered execution and evidence

1. **Disable the exhausted GitHub Actions path: VERIFIED.** Removed `.github/workflows/frontend-e2e.yml` from `automation-testing-e2e` in commit `fc7da57be5715fcd65783fccc2740b459a85021f`. This prevents this newly added browser workflow from automatically consuming GitHub Actions minutes. No GitHub Actions workflow was manually dispatched or re-run.
2. **Make browser tests deterministic: IMPLEMENTED, execution NOT RUN.** Updated `frontend/e2e/startup.spec.ts` in commit `20dd9c662c9870ef53c4212fb4e56596aabdd58e` to mock `/runtime-config.json` with intentionally incomplete public configuration. Tests can exercise the explicit setup screen and Arabic/English direction changes without contacting Firebase, a live API, or modifying production data.
3. **Alternative runner config: PRESENT; YAML syntax/structure VERIFIED, hosted execution BLOCKED.** `.circleci/config.yml` defines disposable PostgreSQL + Alembic/pytest, frontend test/build/audit, Playwright Chromium, Python audit, and a disposable backend container build. PyYAML successfully parsed the config and confirmed the required jobs/workflows. This is not CircleCI schema validation or a pipeline run. No CircleCI connector is available in the connected tools.
4. **Latest validation: PARTIAL / historical evidence only.** GitGuardian completed successfully on `fc7da57be5715fcd65783fccc2740b459a85021f` with no secrets detected across 10 scanned commits. The earlier Vercel Preview on `e65e46920f4634bbf1a1d75cbcca99630803ad84` reported 12 frontend tests passed and a successful Angular production bundle; neither result validates the current branch head or Playwright.
5. **Runner fallback attempts: BLOCKED.** A Vercel Preview request for the current head was rejected with HTTP 402 `api-deployments-free-per-day` (retry after 24 hours). Attempting to create a sandbox directly from the private Git repository failed at `git clone`; an existing isolated sandbox could validate YAML syntax only, not run the full repo. Desktop Commander is offline.
6. **Automation cycle acceptance: BLOCKED — do not mark VERIFIED.** Required remaining evidence: a real CircleCI pipeline on the latest branch head showing backend/PostgreSQL migrations and tests, frontend tests/build/audit, Playwright browser smoke results, and container build/import check. If CircleCI is not already linked, enable the project and trigger on the branch; then fix any actual failures and update this ledger with the run URL and result.

## Current branch / PR

- Branch: `automation-testing-e2e`
- Implementation commits: `20dd9c662c9870ef53c4212fb4e56596aabdd58e` (deterministic Playwright fixture) and `fc7da57be5715fcd65783fccc2740b459a85021f` (remove Actions workflow). Reconciliation commits are listed above; this ledger update will itself advance the branch head.
- PR #183: draft/open, not merged. GitHub currently reports mergeable=true, merge state `unstable` with no status checks; latest source compare was ahead 17 / behind 0 and showed only the four intended files: https://github.com/AbdullahOmaar/ai-business-assistant/pull/183
- No production deployment was created for this change. The attempted new Vercel Preview was blocked by the platform quota before a deployment was created.

---

---


## CircleCI execution evidence — 2026-10-27

- **VERIFIED on commit `c86c18c139b2d1dc1b8b1a45382692d94b0b9a50`:** GitHub commit status API reports all four `verify-all-changes` CircleCI jobs as `success`: `backend-accounting` (https://circleci.com/gh/AbdullahOmaar/ai-business-assistant/1), `frontend-quality` (https://circleci.com/gh/AbdullahOmaar/ai-business-assistant/2), `backend-container` (https://circleci.com/gh/AbdullahOmaar/ai-business-assistant/3), and `frontend-browser-smoke` (https://circleci.com/gh/AbdullahOmaar/ai-business-assistant/4). Status timestamps were 2026-10-27 14:03:58–14:04:40 UTC.
- **Separate outstanding checks:** GitHub Actions check-runs on the same SHA report failures for `backend`, `frontend`, `Audit Python dependencies`, and `Audit JavaScript dependencies`; GitGuardian secret scan succeeded. These are distinct from the four successful CircleCI jobs. Logs could not be retrieved through the available connector (GitHub log download returned 404), so the cause of those failures is not asserted. Do not rerun GitHub Actions while the runner allowance is exhausted.
- PR #183 remains Draft/open/unmerged. GitHub comparison reports branch `automation-testing-e2e` ahead 18 and behind 0 relative to `main`; changed files remain the four intended paths. CircleCI evidence above is for the exact SHA shown, not for any later commit.
- **Next gate:** inspect the CircleCI job pages/artifacts and determine whether the separate GitHub Actions checks are required or are stale/unavailable before changing PR readiness. No production deploy or merge performed.

## Platform Admin execution — 2026-10-27 (post-merge checkpoint)

- **Single-branch workflow:** all Admin implementation/reconciliation stayed on `feat/platform-admin-user-directory-and-roles`; no second feature branch was created.
- **ADM-01 — VERIFIED:** PR [#190](https://github.com/AbdullahOmaar/ai-business-assistant/pull/190) merged to `main` as `fb76df9dd7e7278efa277014cbcc18ae06f37a4a`. The merge reconciled the Admin feature with the then-current mainline; the resulting main tree contains the global directory, delegated roles, migration, tests, and UI.
- **ADM-02 — VERIFIED in isolated tests:** the global Firebase directory covers cursor pagination, exact email/UID lookup, accounts without workspace memberships, and safe response fields. Full backend suite: **176 passed, 5 skipped, 11 warnings**; focused `tests/test_platform_admin_api.py`: **18 passed**. Authenticated live Firebase E2E remains **NOT RUN**.
- **ADM-03 — VERIFIED in isolated tests / production NOT RUN:** regression tests cover bootstrap-only root access, rejection of self-grants/root assignment, disabled-account rejection, reason-required grants/revokes, and audit rows. The recorded isolated PostgreSQL 16 validation applied revision `0004_platform_user_roles` and `alembic check` reported no schema drift. No production DB operation or admin UID enrollment occurred.
- **ADM-04 — VERIFIED by unit tests/build:** frontend tests **18 passed, 0 failed**; Angular production build **PASS**. Real signed-in browser/Firebase authorization E2E remains **NOT RUN**.
- **ADM-05 — PARTIALLY VERIFIED:** `python -m compileall -q app tests` **PASS**; offline Alembic SQL generation **PASS** (391 lines, includes `platform_role_grants` and `platform_admin_audit_events`). Current source-snapshot runs produced 11 non-failing deprecation warnings. `npm run lint` is unavailable because no lint script exists. Dependency audits passed on the earlier isolated candidate; they were **NOT rerun** after the merge. Container build was not run in the sandbox.
- **ADM-06 — MERGED; post-merge CI IN_PROGRESS:** all four CircleCI contexts passed on PR head `91afb7028431bfed24fde3f1c3eead45efbcc66f` (backend-container, backend-accounting, frontend-quality, frontend-browser-smoke). On post-merge main `fb76df9dd7e7278efa277014cbcc18ae06f37a4a`, backend-container is **success**, frontend and accounting/browser checks were **pending** at the last observation. Vercel web status was success; Vercel API preview reported the external `build-rate-limit` failure. No deployment was initiated here.
- **ADM-07 — BLOCKED:** production activation requires a verified bootstrap UID configured out-of-band. Do not guess the UID, change production secrets, mutate production data, or deploy without release authorization.
- **Source-snapshot issue resolved for local validation:** an older sandbox snapshot failed collection because `app/api.py` imported `record_payment` absent from that snapshot's `app/services.py`. After syncing the relevant mainline source into the existing sandbox, the full backend and focused Admin suites passed. The initial error was stale/inconsistent sandbox source, not a failing Admin regression.

**Next action:** re-check the exact post-merge main statuses; keep production activation blocked until authenticated browser/authorization E2E and release gates are satisfied.



## Branch consolidation pass — 2026-10-28

### Verified merges on current main
- PR #208 — startup/mobile E2E coverage; merge SHA `8772438405764734bda6f475e31bd50c22341c86` (exact-head CircleCI: 4/4 success).
- PR #210 — formula-safe payment CSV export and CSV unit tests; merge SHA `7721291231cb4985468bcde6813143d13afa5fae` (exact-head CircleCI: 4/4 success).
- PR #213 — mobile audit/invoice layout polish; merge SHA `52ea765da234c1a7421febd232d40676cff42587` (exact-head CircleCI: 4/4 success). The first candidate had a missing closing wrapper; the replacement fixed it before merge.
- PR #214 — customer/product/invoice search, status filtering, safe CSV export, and filter unit tests; merge SHA `ac770fdfd079acc1bca4e360bc278b10c6e9d074` (exact-head CircleCI: 4/4 success).
- PR #215 — supplier, purchasing/receiving, recurring schedule, notification queue, and owner-only operational-health UI; workspace-scoped state is cleared on workspace change/logout; merge SHA `64e44b01c39256a669a5fdb3002f4a7b9dafcc48` (exact-head CircleCI: 4/4 success).
- PR #217 — provider resilience: one bounded retry for 429/5xx and transport errors, bounded timeouts, safe error mapping; merge SHA `8a1ebbfe334980b02795e238be05fad560bd4f28` (exact-head CircleCI: 4/4 success). The 8,000-character history cap is isolated separately in PR #219 and is not merged yet.

### Stale branch disposition
- Closed as superseded/duplicate after comparison with current main: PRs #15–#19, #47, #56, #57, #73, #128, #132, #134, #181, #195.
- PR #150 was closed because its new GitHub Actions workflow violates the current CircleCI-only CI constraint and its seeded ledger was stale. A compliant replacement would refresh the ledger from current records and validate it within existing `.circleci/config.yml`.
- The first replacement candidates #209 and #211 were closed after newer current-main candidates were opened. PR #216's combined AI-resilience candidate failed `backend-accounting` and was closed; its retry/timeout slice passed as #217. Original PR #43 was closed as superseded. PR #219 isolates the history cap and is pending exact-head CI.
- Unrelated draft PR #212 was not changed.

### Remaining verification and deployment blockers
- AI resilience: PR #216's combined candidate failed `backend-accounting`; its CircleCI job log was inaccessible through the available connector, so the cause was not asserted. The retry/timeout slice passed all four exact-head CircleCI checks and was merged as PR #217. PR #219 adds only the 8,000-character history cap and its integration test; it must pass all exact-head CircleCI checks before merge.
- Current main SHA is `8a1ebbfe334980b02795e238be05fad560bd4f28`; PR #217's exact-head CircleCI checks were 4/4 success, while the merge-commit CircleCI checks were pending at the last read.
- Vercel web/API checks fail with `build-rate-limit` on the Hobby team. The latest listed production API deployment is on SHA `8772438405764734bda6f475e31bd50c22341c86`; the latest listed web deployment is on SHA `f9a51952822ecbdea4004250930c7cf17c1371fc`. The current main SHA is not confirmed deployed. No deployment, paid plan upgrade, or production mutation was performed.
- Next: verify PR #219's exact-head CircleCI result and post-merge checks; revisit Vercel after the build-rate limit resets or obtain explicit authorization for a paid-plan change.


## Platform Admin review & hardening checkpoint — 2026-10-28

Scope: ADM-01 through ADM-16; execution is in progress on `security/platform-admin-hardening-2026-10-28`. This checkpoint records only evidence observed during this run; it does not replace older task history.

| Task ID | Priority | Evidence / current finding | Status |
| --- | --- | --- | --- |
| ADM-01 | P0 | Current main SHA: `068b0b4825765684078c3db44ecd9cafbb7e1cf4`. Baseline CircleCI contexts passed. Latest READY production Web source SHA is `8a1ebbfe334980b02795e238be05fad560bd4f28`; API source SHA is `8772438405764734bda6f475e31bd50c22341c86`. API `/readyz` returned HTTP 200 and `/version` reports `877243840576`. Vercel status checks show the daily build-rate-limit page. | IN_PROGRESS |
| ADM-02 | P0 | Inspected Platform Admin API, UI, Firebase resolver, request dependencies, membership routes/tests, and role models. Initial route/permission/data/audit/test inventory is in `docs/PLATFORM_ADMIN_SECURITY_REVIEW.md`. Full test mapping and accessibility workflow verification remain. | IN_PROGRESS |
| ADM-03 | P0 | Firebase resolver uses `check_revoked=True`, validates project audience/issuer, and creates project-qualified subjects. Existing tests cover missing bearer, invalid/revoked tokens, wrong-project claims and version metadata. Production authenticated verification remains untested. | IN_PROGRESS |
| ADM-04 | P0 | Explicit server-side permission map and Platform-vs-Workspace role boundary reviewed. Added a parameterized delegated-role endpoint matrix; added cross-workspace membership list/patch/delete IDOR regression tests. CircleCI on latest code head is pending. | IN_PROGRESS |
| ADM-05 | P0 | Role grants are read from the database during request authorization; existing regression test verifies access denial after revocation. Real Firebase revocation latency is not measured. | IN_PROGRESS |
| ADM-06 | P0 | Membership mutation routes lock the workspace row and protect the last owner; existing tests cover sequential owner protection. Concurrent PostgreSQL stress/integration validation remains outstanding. | IN_PROGRESS |
| ADM-07 | P0 | Grant/audit writes share one transaction. Added a commit-failure rollback test and fixed absent-role revocation so it does not create a misleading revoke audit record. Latest CircleCI pending. | IN_PROGRESS |
| ADM-08 | P1 | Added CSV formula-injection, export-bound, no-store, truncation and authorization regression tests. The CSV-only commit `7978e5e66f4869faf284074736f24a8193c715ae` passed all four CircleCI contexts; later additions await CI. | IN_PROGRESS |
| ADM-09 | P0 | Reviewed global overview, workspace membership summaries, and Firebase user directory fields. Role-based data-minimization policy needs product confirmation; no confirmed cross-workspace bypass observed in inspected routes. | IN_PROGRESS |
| ADM-10 | P1 | Fixed stale overview/system-status snapshots after failed refreshes; added mocked Playwright coverage for 403 responses. Latest CircleCI pending. | IN_PROGRESS |
| ADM-11 | P1 | Source shows Arabic RTL/English LTR and some ARIA states, but full keyboard, screen-reader, mobile and WCAG 2.2 AA validation has not run. | NOT RUN |
| ADM-12 | P1 | Reviewed reason-required workspace status and role grant/revoke flows, confirmation and API error handling. End-to-end acceptance remains pending. | IN_PROGRESS |
| ADM-13 | P1 | Added permission-matrix, audit atomicity, absent-role revoke and CSV security regression tests. Latest code head `0a0dce8a0f2ad496aa32744992c8f111aa106720` has CircleCI runs 849–852 pending. | IN_PROGRESS |
| ADM-14 | P1 | Extended mocked Playwright Admin E2E to assert stale overview/runtime data disappears after 403 responses. Exact-head browser smoke is pending. | IN_PROGRESS |
| ADM-15 | P1 | Production Web/API source SHAs do not match main; deployment status checks show a daily quota failure. Production deploy is not authorized by this task and remains blocked pending explicit release authorization and verified gates. | BLOCKED |
| ADM-16 | P1 | Rollback/restore execution and post-rollback verification are not yet documented or run for this review. | NOT RUN |

### Change and verification record

- Changed on the review branch: `backend/app/platform_admin_api.py` — avoid a false revoke audit when the role is already absent; `backend/tests/test_platform_admin_api.py` — CSV, delegated permission matrix, audit atomicity and absent-role revoke tests; `backend/tests/test_membership_management_api.py` — cross-workspace IDOR regression; `frontend/src/app/platform-admin.component.ts` — clear stale overview/runtime snapshots after refresh errors; `frontend/e2e/platform-admin.spec.ts` — mocked 403 regression; `docs/PLATFORM_ADMIN_SECURITY_REVIEW.md` and `TASKS.md` — inventory and evidence ledger. No production code has been deployed, and no production credentials/database were changed.
- Test execution: local execution NOT RUN in this environment. CircleCI on CSV-only code/test commit `7978e5e66f4869faf284074736f24a8193c715ae`: `backend-container` PASS (run 813), `backend-accounting` PASS (run 814), `frontend-quality` PASS (run 815), `frontend-browser-smoke` PASS (run 816). Latest code/test head `7e935995c932121e261d8c5d337df93226b6e31b`: runs 866–868 are pending at last check (backend-container result not yet present). Earlier commit `adf8ed2` had backend-accounting failure; source inspection found a tab-assertion mismatch and corrected it in `7978e5e`. CircleCI logs for that failure were inaccessible, so the causal link is inferred rather than log-confirmed.
- Production checks: read-only HTTP checks only. The Admin endpoint probe was blocked before reaching the app by Vercel deployment authentication; no authenticated admin session or mutation workflow was exercised.
- Branch protection: GitHub API returned HTTP 403 `Resource not accessible by integration`; repository rulesets API returned HTTP 403 indicating rulesets are unavailable on the repository plan. Branch protection requirements remain unverified, not absent.
- Vercel deployment listing: READ-ONLY listing succeeded after resolving the linked team/project IDs. Latest READY production deployment metadata is recorded above; no deployment was attempted.
- Next action: resolve the latest exact-head CircleCI runs, fix any failures, then complete concurrency/accessibility evidence. Keep merge/deployment blocked until checks pass, branch-protection requirements are known, and production deployment is explicitly authorized.


## Platform Admin hardening — post-merge verification update — 2026-10-28

| Task ID | Priority | Evidence | Status |
| --- | --- | --- | --- |
| ADM-01 | P0 | Current main is merge commit `8626ce2a30ae9a343bc9e8c72a0d98b6c5aa3890`. CircleCI contexts backend-container (882), frontend-quality (881), backend-accounting (883), and frontend-browser-smoke (884) all passed on that merge commit. Vercel Web status remains blocked by the daily build-rate limit; API deployment check passed, but production Web/API source parity and authenticated Admin smoke remain unverified. | IN_PROGRESS |
| ADM-02–ADM-05 | P0 | Route/permission inventory and authz regression coverage were merged through PR #223. Firebase revocation latency measurement and full endpoint-by-role negative coverage remain follow-up work. | IN_PROGRESS |
| ADM-06 | P0 | Existing membership code locks the workspace row and protects the last OWNER; cross-workspace membership list/patch/delete regression was merged. SQLite tests do not establish concurrent PostgreSQL race safety. | IN_PROGRESS |
| ADM-07 | P0 | Role-grant/audit atomicity regression and absent-role revoke no-op were merged. A separate workspace status/audit commit-failure regression has been added on `security/platform-admin-audit-atomicity-followup`; exact-head CI pending. | IN_PROGRESS |
| ADM-08–ADM-10 | P0/P1 | CSV injection/bounds/access tests and stale UI snapshot clearing were merged; exact merge SHA CI passed all four contexts. Data-minimization policy still needs product confirmation. | IN_PROGRESS |
| ADM-11–ADM-12 | P1 | Source review shows locale direction and basic ARIA states, but full keyboard/screen-reader/mobile/WCAG 2.2 AA and complete sensitive-workflow acceptance are NOT RUN. | NOT RUN |
| ADM-13–ADM-14 | P1 | PR #223 merged as `8626ce2a30ae9a343bc9e8c72a0d98b6c5aa3890`; all four CircleCI contexts passed on merge SHA. | IN_PROGRESS |
| ADM-15 | P1 | No deployment performed. Production Web deployment remains blocked by Vercel daily build-rate limit and explicit production-release authorization is still required. | BLOCKED |
| ADM-16 | P1 | Rollback steps and post-rollback evidence still need to be written and reviewed. | NOT RUN |

### Current execution record

- PR #223 is merged; merge SHA: `8626ce2a30ae9a343bc9e8c72a0d98b6c5aa3890`.
- Merge SHA CircleCI: backend-container PASS (882), frontend-quality PASS (881), backend-accounting PASS (883), frontend-browser-smoke PASS (884).
- Follow-up branch adds a regression test asserting that if the workspace status + audit transaction commit fails, the workspace active state remains unchanged and no audit row is persisted. This test has not run yet.
- Local test execution remains NOT RUN; rely on exact-head CircleCI for executed evidence.
- No production deployment or production data mutation performed.


### Follow-up checkpoint — 2026-10-28

- PR #224 initial exact-head CircleCI: backend-container PASS (897), frontend-quality PASS (899), frontend-browser-smoke PASS (900), backend-accounting FAIL (898).
- The failing job's detailed logs are not available through the connected GitHub integration. Source review identified that the new failure-path test used the default FastAPI `TestClient`, which re-raises server exceptions instead of returning the production-style HTTP 500 response. Updated the test to use `TestClient(app, raise_server_exceptions=False)` for that assertion; this is a reasoned fix, not yet confirmed by a rerun.
- Added `docs/PLATFORM_ADMIN_SECURITY_REVIEW.md` rollback runbook. The runbook is documented only; no rollback/deployment executed, and production rollback target/schema compatibility remain unverified.
- Corrected code commit: `719b0ef9361993d5387351e2b5384d02ba877956`; documentation commit: `6fc6e3d815af974446c1f9bf9e8a79163e0c208a`. Exact current PR head checks must be re-read after these commits.
- Local tests: NOT RUN (repository checkout/runtime dependencies are unavailable in this session). Production release: NO-GO pending exact-head CI, concurrency/accessibility evidence, deployment parity, authenticated Admin smoke, and explicit authorization.


### Deployment evidence refresh — 2026-10-28

- Vercel API production deployment `dpl_5VH6yC7nN8oTPS65Z78rTAaJFErA` is READY at source SHA `8626ce2a30ae9a343bc8e9c72a0d98b6c5aa3890`, matching current `main` at inspection time.
- Latest listed READY Web production deployment `dpl_3PLEvrGRx6rb6hamkVNV5Nq5is9K` is source SHA `8a1ebbfe334980b02795e238be05fad560bd4f28`, which does not match current `main`. No Web production deployment was found for the current main SHA in the Vercel deployment listing.
- Web deployment build events show a successful build and a warning that the initial JS bundle exceeded the configured 700 kB budget by 30.87 kB (total 730.87 kB). This is a performance warning, not a build failure. The GitHub Vercel Web status still reports the build-rate-limit failure, so the current Web production alias remains a release gate.
- No production deployment, promotion, alias change, rollback, or data mutation was performed. Do not infer production Admin behavior from public readiness alone; authenticated Admin smoke remains NOT RUN.

## Repository consolidation and release checkpoint — 2026-10-28

### Verified merges in this execution
- PR #223 — Platform Admin authorization/audit/CSV/workspace-isolation hardening; merged as `8626ce2a30ae9a343bc9e8c72a0d98b6c5aa3890`; exact-head CircleCI passed 4/4.
- PR #224 — workspace status/audit transaction atomicity regression; merged as `51a8af25b362a7d9e12823dc64f23bccc4cd95a9`; exact-head CircleCI passed 4/4.
- PR #225 — opening-stock OWNER guard now executes before product/audit/stock writes; missing test model imports corrected; merged as `e4117291ab64bbac395ba6c64c15bbf1914d27b4`; exact-head CircleCI passed 4/4.
- PR #212 was closed as superseded by #225. Its older branch was not merged wholesale because it also carried stale audit/task material.

### Current repository snapshot
- Main SHA at release branch creation: `e4117291ab64bbac395ba6c64c15bbf1914d27b4`.
- The three latest main post-merge CircleCI contexts were pending at the last status read; re-check exact main SHA before release approval.
- GitHub API inventory returned 197 branches total (196 non-main). Of those, 83 non-main branch heads exactly match a merged PR head SHA from the 188 closed PRs returned by the API; these are cleanup candidates, not auto-delete authorization. Three duplicate-head groups were found: `ci/free-local-assistant-fallback-validation`/`feat/free-local-assistant-fallback`, `feat/assistant-resilience-usage-limits`/`feat/assistant-resilience-usage-limits-verified`, and `test/payment-integrity-regression`/`test/payment-integrity-regression-fixed`. Semantic diff review of all remaining branches is still IN_PROGRESS; do not claim the full inventory is complete.
- Available GitHub connector actions do not expose a remote branch-delete operation. No branches have been deleted; cleanup requires an authorized deletion path and per-branch no-unique-work verification.
- PR #222 remains an outdated Draft documentation PR and needs an evidence-based close/update decision.
- Vercel status checks currently report `build-rate-limit` for both Web and API on the Hobby team. No paid-plan change was made. A production release is NOT VERIFIED until the release SHA is deployed to both projects, aliases/versions are checked, and safe smoke tests pass.

### Release candidate v1.3.2
- Release branch: `release/v1.3.2-security-consolidation-20261028`.
- Version bump is a PATCH candidate because the release scope is security/authorization/audit correctness and release metadata consistency, with no intended breaking API change.
- Updated candidate metadata: frontend `package.json`, backend `pyproject.toml`, FastAPI `app.version`, build-info fallback, service-worker cache fallback, bilingual in-app release history, and a cross-file version-consistency regression test.
- Exact-head CircleCI, local test execution, production deployment, deployment SHA parity, and production smoke tests remain pending/not run until the release candidate checks and deployment quota are resolved.

## Post-release consolidation checkpoint — 2026-10-28 (latest main)

### Current verified source and quality
- Current main SHA: `c60cc98498b67c2735836d433aec78e871ce7a64`. The latest commit is `ci: run backup restore safety guard tests`; compare against the prior release merge `6773389e030416c2ef91b6db04fd9bc24cb08399` shows only `.circleci/config.yml` changed.
- CircleCI on the exact current main SHA: backend-container PASS (1036), frontend-quality PASS (1035), frontend-browser-smoke PASS (1034), backend-accounting PASS (1033). 4/4 CircleCI contexts pass.
- Version metadata on the release merge: frontend `package.json`, backend `pyproject.toml`, FastAPI `/version`, build-info fallback, PWA cache fallback, and bilingual release history were aligned to `1.3.2`. PR #226 merged as `6773389e030416c2ef91b6db04fd9bc24cb08399`; exact-head CircleCI passed 4/4.

### Deployment verification and blocker
- API production deployment `dpl_3c8nAFG1m99wk64eYzv1nwzjZbGu` is READY for release SHA `6773389e030416c2ef91b6db04fd9bc24cb08399`. Read-only smoke checks returned HTTP 200 for `/version` (`1.3.2`, commit `6773389e0304`), `/readyz`, and `/health`.
- API deployment source SHA is not the latest `main` SHA because PR #228 subsequently changed only CircleCI configuration. Exact SHA parity with current main is therefore NOT VERIFIED.
- Web production remains on older source SHA `8a1ebbfe334980b02795e238be05fad560bd4f28`; no Web deployment exists for release SHA `6773389e030416c2ef91b6db04fd9bc24cb08399` or current main.
- Current main Vercel Web and API checks both fail with `build-rate-limit`. A direct authorized Vercel deployment attempt returned HTTP 402 `payment_required`, code `api-deployments-free-per-day`, message “Resource is limited - try again in 24 hours (more than 100)”, `retryAfter=86400`. No plan upgrade or billing change was made.
- CLI fallback was investigated: no Vercel CLI or local Vercel auth is present in this execution environment, and the connected Desktop Commander device is offline. Do not promote the old Web deployment or claim production deployment complete. Retry after the quota reset, or have the account owner resolve the plan/quota requirement.

### Branch inventory progress
- Current GitHub API count: 200 branches total, 199 non-main; open PR count: 0 at this checkpoint.
- Of the 199 non-main branches, 83 heads exactly match a merged PR head SHA among the fetched closed-PR history; these are cleanup candidates pending final per-branch safety verification. Three duplicate-head groups were confirmed:
  - `ci/free-local-assistant-fallback-validation` and `feat/free-local-assistant-fallback`
  - `feat/assistant-resilience-usage-limits` and `feat/assistant-resilience-usage-limits-verified`
  - `test/payment-integrity-regression` and `test/payment-integrity-regression-fixed`
- Semantic review found the payment-integrity and accounting-rounding test branches contain no unique test-function names versus current main. The old return-discount branch's helper is superseded by `domain_rules.discounted_return_line_total` on main and its tests are older subsets. These are stale/duplicate candidates, not merges to replay.
- `security/owner-staff-permission-matrix` contains a unique STAFF workflow policy test, but it encodes product permissions that differ from current main. Keep BLOCKED pending an approved role/permission matrix; do not silently broaden or restrict STAFF permissions.
- Full semantic review of all 199 non-main branches is NOT COMPLETE. Exact merged-head matching alone does not prove every remaining branch obsolete.
- Remote branch deletion is BLOCKED by tool capability: the connected GitHub action set exposes no branch-delete operation. No branch refs were deleted. Final cleanup requires an authorized GitHub deletion path and per-branch confirmation that no unique work remains.

### Open follow-up / next action
- No open PRs were present at this checkpoint. PR #212 and #222 were closed as superseded; #223, #224, #225, and #226 are merged.
- Next: complete remaining semantic branch review; then retry Web/API production deployment after Vercel's 24-hour deployment quota resets, verify the final deployed SHA/version and safe smoke tests, and delete only verified stale remote branches when an authorized deletion operation is available.

## Backup/restore guard hardening — current-main candidate — 2026-10-28

- Candidate branch: `fix/backup-restore-target-safety-main-20261028`, based on current main `55b4992cd8ca782d55ecbfb9de59bae8bd02677a` (current main had advanced beyond the earlier draft candidate).
- Hardened `scripts/backup-restore-drill.sh` target-catalog validation to reject non-empty user relations, routines, types, non-default schemas, and non-default extensions before dump/restore; retained source/target identity rejection and encrypted-backup safety checks.
- Added stubbed regression coverage in `scripts/backup-restore-drill.test.sh` for identical database identity and non-empty target catalogs. Stubs fail if `pg_dump`, `pg_restore`, `gpg`, or checksum commands are reached, so tests do not contact a real database.
- Updated `docs/BACKUP_RESTORE_DRILL.md` to describe the expanded target-catalog guard. No live database, credentials, backup, or restore target was used.
- Prior candidate PR #230 exact-head CircleCI passed 4/4, but its branch had become two commits behind current main and carried a stale `TASKS.md` checkpoint; this focused candidate rebases the same reviewed script changes on current main. Exact-head CircleCI for this branch: pending.
- Actual isolated restore drill: NOT RUN. Keep production restore readiness BLOCKED until an explicitly approved isolated restore is executed and documented.

## Consolidation checkpoint — 2026-10-28, after finance and backup guard merges

### Latest verified mainline changes
- PR #231 — Firebase auth now has explicit fail-closed regression coverage when `FIREBASE_PROJECT_ID` is absent; merged as `55b4992cd8ca782d55ecbfb9de59bae8bd02677a`; exact-head CircleCI 4/4 PASS.
- PR #233 — `void_invoice` rejects an issued invoice after approved sales returns, preventing double stock restoration; merged as `6fde1b7191314a8225285f44154fa8963c89ae65`; exact-head CircleCI 4/4 PASS.
- PR #234 — isolated backup-restore target catalog guard now checks user relations, routines, types, non-default schemas and non-default extensions; deterministic shell tests reject same source/target identity and non-empty targets before dump/restore; runbook updated. Merged as `0346fa32de69ad83b2d58dcbd9caadbd6580bb60`; exact-head CircleCI 4/4 PASS.
- Earlier PR #223/#224/#225/#226 and PR #228 are recorded in the prior checkpoints. Release metadata is `1.3.2`.

### Latest main and CI snapshot
- Main SHA: `0346fa32de69ad83b2d58dcbd9caadbd6580bb60`.
- At the latest status read, `frontend-quality` and `backend-container` were PASS; `backend-accounting` and `frontend-browser-smoke` were still PENDING on post-merge main runs. The exact PR heads for #233 and #234 each passed all four CircleCI contexts.
- The two stale drafts #230 and #232 were closed as superseded by focused, current-main PRs #234 and #233 respectively. There were no open PRs immediately after those closures; this checkpoint PR is documentation-only.

### Branch inventory — latest API snapshot
- 206 branches total, 205 non-main.
- 200 closed PRs were returned across the fetched pages: 93 merged and 107 closed without merge.
- 90 non-main branch heads exactly matched a merged PR head SHA. These are cleanup candidates, not an instruction to delete without checking branch-specific work.
- Three duplicate-head groups (six refs) remain confirmed:
  - `ci/free-local-assistant-fallback-validation` / `feat/free-local-assistant-fallback`
  - `feat/assistant-resilience-usage-limits` / `feat/assistant-resilience-usage-limits-verified`
  - `test/payment-integrity-regression` / `test/payment-integrity-regression-fixed`
- Additional semantic reviews: payment-integrity and accounting-rounding branch test functions are subsets of current main; return-discount allocation logic is superseded by `domain_rules.discounted_return_line_total`; CORS/settings, timezone, sales-return guard and workspace-load-guard branches were reviewed as stale/subset candidates. A unique Firebase unconfigured-project regression was ported and merged in #231.
- `security/owner-staff-permission-matrix` still has a unique role-policy test whose assumptions conflict with current STAFF product permissions. Status: BLOCKED pending an explicit role/permission matrix; do not merge blindly.
- Full semantic review of all 205 non-main branches is NOT COMPLETE. The connected GitHub tools still expose no branch-delete operation, and no branch refs have been deleted. Cleanup remains BLOCKED until an authorized deletion path is available and each candidate is proven to contain no unique work.

### Production deployment — BLOCKED
- Vercel API production deployment `dpl_3c8nAFG1m99wk64eYzv1nwzjZbGu` is READY on release SHA `6773389e030416c2ef91b6db04fd9bc24cb08399`, serving version `1.3.2`; `/version`, `/readyz`, and `/health` returned HTTP 200. That deployed SHA predates PR #231/#233/#234 and is not current-main parity.
- Web production remains on old SHA `8a1ebbfe334980b02795e238be05fad560bd4f28`; no Web deployment exists for release SHA `6773389e030416c2ef91b6db04fd9bc24cb08399` or current main.
- Current main Vercel Web/API checks fail with `build-rate-limit`. A direct deploy request returned HTTP 402 `api-deployments-free-per-day`, “Resource is limited - try again in 24 hours (more than 100)”, `retryAfter=86400`. No paid plan change was made.
- CLI fallback is unavailable in the execution environment: no Vercel CLI/auth is configured and the connected Desktop Commander device is offline. Do not promote old Web/API builds as if they contained current-main code.
- Production readiness: NOT VERIFIED. Retry deployment only after the quota resets or the owner resolves the account limit; then deploy the final current main SHA to both projects and verify aliases, `/version`, health/readiness, browser smoke, and PWA/version behavior.

### Next action
Wait for post-merge CircleCI on `0346fa32de69ad83b2d58dcbd9caadbd6580bb60` to finish, finish semantic branch review, and retry Web/API production deployment after the Vercel quota window. Delete only verified stale branches when an authorized deletion operation is available.


## Vercel frontend release-metadata path fix — 2026-10-28

- **Issue:** #245 — https://github.com/AbdullahOmaar/ai-business-assistant/issues/245
- **Confirmed production failure:** Vercel Web deployment `dpl_2ZjjtcVeHNzrNaR3fY663CCFrKUJ` failed on source SHA `f04c0e194b3afbefb56a979a5688f80d277b3ece`. The frontend suite ran 41 tests, with 1 failure: `1.3.2 release metadata is consistent across frontend and backend` raised `ENOENT: no such file or directory, open '/vercel/frontend/package.json'`. Vercel's build events record `npm run build` exit 1; npm audit found 0 vulnerabilities.
- **Change:** `frontend/src/app/release-guide.spec.ts` now resolves the frontend project root in both monorepo and frontend-only build layouts. Frontend package/build-info/service-worker/release history assertions always run; backend package/API version parity is additionally checked when a full-repository checkout is present, preserving the stronger CircleCI assertion.
- **Code commit before ledger update:** `fc023ee13abc7cc7d10d33d264395d8e505b78df`. Branch: `fix/vercel-release-metadata-test-root-20261028`.
- **Focused validation:** `node --experimental-strip-types --test src/app/release-guide.spec.ts` in the full-repository sandbox layout: **6 passed, 0 failed**. A separate frontend-only layout at `/tmp/aba-frontend-only` (no nested `frontend/` or `backend/` directory) passed **5 passed, 0 failed**; the backend parity test is correctly absent only in that deployment layout.
- **Limits:** These are focused sandbox tests, not an exact-head CircleCI result or a completed Vercel production build. Full frontend `npm run build`, all four CircleCI jobs, aggregate check, and PR review remain **NOT RUN / PENDING** after the latest commit. No production deployment, alias change, database mutation, or paid-plan change performed.
- **Next:** run full frontend test/build and exact-head CircleCI on the final PR head; open a focused PR only after those gates are green. Do not deploy production as part of this fix.


### Vercel root-fix verification refresh — 2026-10-28

- Current implementation candidate before this ledger-only commit: `fc023ee13abc7cc7d10d33d264395d8e505b78df`; task ledger was added in `6f6b37ed772c7777de6c9aecab4c1fce6e1fa17a`.
- Focused test execution was repeated in two distinct layouts: full repository, **6 passed / 0 failed**; frontend-only root with no nested `frontend/` or `backend/` folders, **5 passed / 0 failed**.
- PR #246 is open as Draft: https://github.com/AbdullahOmaar/ai-business-assistant/pull/246.
- Exact PR head at last status read: `6f6b37ed772c7777de6c9aecab4c1fce6e1fa17a`. CircleCI `frontend-quality` PASS (1464; includes frontend unit tests/build), `backend-container` PASS (1466), and `frontend-browser-smoke` PASS (1465). `backend-accounting` was PENDING (1467); re-check after this ledger-only commit.
- This branch is based on main before PR #238 introduced the aggregate job, so its current CircleCI config does not define `all-checks-passed`. Keep this build fix independent; require all four existing jobs on its exact head, then re-check the aggregate after it exists on main rather than mixing unrelated CI configuration into this fix.
- Vercel's production failure is confirmed by deployment events; a preview build for this branch was **NOT FOUND** in the latest deployment listing. Production deploy, alias promotion and data mutation remain NOT RUN. The next gate is exact-head CircleCI 4/4; open PR review remains required.


### Exact-head CircleCI completion — 2026-10-28

- Candidate SHA `b1ff0d68d22149b5fe5c013ba102e2ca149f882c`: all four CircleCI contexts passed:
  - frontend-quality: PASS, run 1471
  - frontend-browser-smoke: PASS, run 1468
  - backend-container: PASS, run 1470
  - backend-accounting: PASS, run 1469
- Focused release-metadata spec passed **6/6** in the full-repository sandbox layout and **5/5** in an isolated frontend-only layout.
- PR #246 remains Draft at this checkpoint; reviewers may inspect the change. The CircleCI aggregate is not included on this branch's current main base because it is defined in independent PR #238; do not copy unrelated CI configuration into this build fix.
- Vercel preview deployment for this branch was **NOT FOUND** in the deployment listing, and a production deploy was **NOT RUN**. The historical main production Web build failure is confirmed by logs, but successful production behavior remains unverified until a suitable preview/release build passes.
- This entry itself changes the candidate SHA. Re-run and verify the four CircleCI contexts on the resulting exact head before treating the candidate as merge-ready. No production data/configuration/aliases changed.


## Release 1.3.3 — build-root fix and version alignment — 2026-10-28

- Status: IN_PROGRESS — candidate branch `chore/release-1.3.3-20261028` based on main merge SHA `2c7857c1663856b0e70475c3152b551e9693f814`.
- Reason: production Web deployment on previous main failed because release-guide.spec.ts assumed a nested `frontend/package.json`; PR #246 fixed that path and was merged after CircleCI 4/4 PASS and Vercel Preview PASS.
- Version bump candidate: align frontend package, backend package/API version, build-info fallback, PWA service-worker fallback cache, bilingual in-app release history, release-history docs, and cross-file version tests at `1.3.3`.
- Required validation: exact-head CircleCI frontend-quality (tests/build), frontend-browser-smoke, backend-container, backend-accounting; Vercel preview/build for the candidate; then review/merge and verify production deployment SHA, `/version`, `/health`, `/readyz`, and frontend smoke.
- This task-ledger entry is written before the final release-branch commit and does not claim the candidate is tested, merged, or deployed. Production checks are pending.


---

# UI/UX Bug Batch — 2026-10-28

Scope: one branch only, `fix/ui-ux-review-batch-2026-10-28`, created from `main` at `f04c0e194b3afbefb56a979a5688f80d277b3ece`. The spoken count was 21, but the recorded findings contain 22 distinct items when invoice-list cards and invoice-create form sizing are tracked separately. Do not merge or deploy until all release gates pass.

| ID | Finding | Code status |
| --- | --- | --- |
| UI-01 | Splash stuck on “Starting the app” | Bounded runtime-config, Firebase session, and API request waits; retry UI added. Needs passing build/browser validation. |
| UI-02 | Version/build time placement on Home | Version and build time centered inside the current-business card; duplicate sidebar/mobile strips removed. |
| UI-03 | Home should feel more interactive and AI-oriented | Added a Home AI assistant shortcut. Visual validation pending. |
| UI-04 | Add Invoice should appear before invoice filters | Create form precedes the single customer filter. |
| UI-05 | Invoice cards need clearer mobile layout | Compact invoice-specific mobile grid rules added. Visual validation pending. |
| UI-06 | Customer cards need clearer mobile layout | Compact customer-specific mobile grid rules added. Visual validation pending. |
| UI-07 | Expense category “General” is unclear | Free text replaced with Arabic-labeled category options while preserving backend values. |
| UI-08 | Notification type offers only “businesses” | Added selectable kinds and localized list labels; backend accepts a string kind. |
| UI-09 | AI suggestion buttons disappear after sending | Suggestions remain visible after chat messages. |
| UI-10 | Release guide/history needs organization | Responsive spacing and summary styling added. Visual validation pending. |
| UI-11 | Admin identity/permissions card is oversized | Summary padding, gaps, and permission-token sizing reduced. Visual validation pending. |
| UI-12 | Admin metrics need better mobile sizing | Compact responsive metric-card layout added/refined. Visual validation pending. |
| UI-13 | Admin invoice-status table scroll is excessive | Compact fixed-layout table rules added for mobile. Visual validation pending. |
| UI-14 | Audit action names are English | Arabic labels added for known business actions; unknown values still fall back to source text. |
| UI-15 | Audit filters need more options | Added localized filters for invoice, payment, expense, product, supplier, stock, purchase, return, import, pricing, and recurring events. |
| UI-16 | Receivables aging is unclear | Known aging-report limitations translated and responsive cards added. Visual validation pending. |
| UI-17 | Report limitations appear in English | Known backend limitations mapped to Arabic; unknown server strings still need review. |
| UI-18 | P&L revenue basis says “Gross issued invoice total” | Actual backend revenue-basis wording mapped to Arabic. |
| UI-19 | Text fields/dropdowns are too large | App-wide scoped input/select/textarea sizing rules added. Visual validation pending. |
| UI-20 | Data-integrity warning/report wording is English | Actual backend warning mapped to Arabic. |
| UI-21 | Tax report contains English | Known backend tax limitation strings mapped; review all live output before VERIFIED. |
| UI-22 | Invoice fields should match data size | Responsive invoice grid and compact numeric-field sizing added. Visual validation pending. |

## Important implementation commits

- `23f0a951681e8e12af381b9142601df7fe2a5f5f` — bounded runtime-config and Firebase session waits.
- `c8d02a81163840a2e266490266f06e1544ee9088` — invoice order, expense/notification/audit controls, report labels, persistent AI suggestions, and workspace metadata.
- `78cb5cfcd00a688932cb522644fe8a0655592553` — responsive forms/cards and input sizing.
- `cc190b652c2a5ab9cf8a189307760d8160c0104e` — compact Admin identity and invoice-status panels.
- `550b8322a543098b392bdeacd330fbb1a49d29c6` — translations based on actual backend report wording.
- `cbbfd88e12c10dc3dc67f9198ddf3f4937d3e2dd` — retryable Firebase session observer.
- `f165362d88f65c53c1ce23a8b222f2105ac2e2f1` — keep API timeout active while parsing the response body.
- `ca3317f11cd60b77ee857cb5b909a868fee8f703` — compact mobile invoice/customer card layout.
- `95daaa138d77e425811ae56d464f3dd8314a6c87` — expanded audit event vocabulary.
- `09baba95ac929ff92acb2cb26cd04bdf93daf1bd` — align release metadata beside the current workspace.
- `0ffdb206a35ef9a36ada34bfa9df117a696a600f` — regression assertion for centered workspace metadata.


- **PR-001 / Issue #249 — batch 2 candidate:** nine additional closed-unmerged PRs (#257, #252, #216, #211, #209, #205, #201, #199, #198) were traced to merged terminal successors and verified present on the audit base; no stale changes were restored. Inventory pagination confirms 230 branches, 222 closed PRs (113 merged / 109 unmerged), and one open PR (#261). Exact-head CI is pending for this documentation-only reconciliation branch; do not mark it merged until the checks pass.

## Verification ledger — UI/UX batch, 2026-10-28

- PR #243 was merged on 2026-10-28. Verified merge commit and current main head at the post-merge check: `7d9f270662b7a838ee1eae4748c2df4634c19448`.
- Pre-merge exact head `55cb69422295c3480932993267f84e0212ffc1b7` passed CircleCI **7/7**: frontend-unit-tests (1672), frontend-production-build (1674), frontend-dependency-audit (1677), frontend-browser-smoke (1673), backend-accounting (1675), backend-container (1676), and aggregate `verify-all-changes/all-checks-passed`.
- Fix commit `9c71ba1629e2e56bf2627ce173781ec707838168` updated `frontend/src/app/release-payment-ui.spec.ts` to validate the current workspace-card version/build metadata and absence of duplicate mobile metadata, replacing stale assertions for removed UI.
- The feature branch was synchronized with main v1.3.3 and the Platform Admin concurrency/security tests. The CircleCI aggregate gate now requires all six substantive jobs.
- Existing GitHub Actions workflows fail almost immediately with `runner_id: 0`, an empty `steps` array, and completion within about 3 seconds; retries reproduced the same infrastructure pattern. The log endpoint returns HTTP 404 `BlobNotFound`. No GitHub Actions commands ran. CircleCI provided the successful verification route.
- Post-merge CircleCI checks on main SHA `7d9f270662b7a838ee1eae4748c2df4634c19448` were **PENDING** at the latest poll. Vercel Web and API status contexts returned **FAILURE** with `build-rate-limit`; no production deployment was performed or attempted. Treat release/deployment as blocked until the Vercel quota/plan limit is resolved through an authorized route.
- Visual/mobile accessibility review remains **NOT RUN**. The 22 UI/UX findings have code changes, but 22/22 fully visually verified is not claimed.
- Branch protection/ruleset settings could not be read through the connected integration (403). The PR merge succeeded through GitHub's normal merge API after the CircleCI aggregate passed; no protection was intentionally bypassed.

## Historical financial-concurrency checkpoint imported from PR #236 — 2026-10-28

- Supplemental isolated PostgreSQL 18.6 validation on a layered sandbox snapshot: **217 passed, 11 warnings, 0 skipped**; the return-approval vs invoice-void race test passed **5/5 repeated runs**. This was not a clean checkout of the exact PR SHA, so it is supplemental evidence only.
- Prior exact candidate `96f2e03e4cca34d4be86c57a0490f33147365e77` passed CircleCI 4/4 (runs 1325–1328). The synchronized candidate `51c63b79fb36340940a6f9d01ed0e828ee3c4640` later passed CircleCI 5/5 (runs 1667–1670; aggregate workflow `3847a2c8-e00b-4e09-8837-af75481ce9a9`), but main subsequently advanced to `7d9f270662b7a838ee1eae4748c2df4634c19448` and requires a fresh candidate check.

## Branch consolidation verification — 2026-10-28

- Latest main SHA: `7506c65b7ede1bb66aa3af5024628ab507b6f18b`.
- Live inventory: **214 branches** (213 non-main); **209 PR records** — 101 merged, 107 closed without merge, 1 open PR (#239).
- Nine branches have no matching current PR head: `feat/first-ten-business-foundation`, `fix/accounting/line-rounding-reconciliation`, `fix/backup-restore-target-safety-current-main-20261028`, `fix/deterministic-frontend-install`, `fix/invoice-stock-return-safety`, `learning/toto-practice`, `security/owner-staff-permission-matrix`, `verify/api-release-dec7`, `verify/merged-main-dec7`. Review their trees before any deletion.
- PRs #236, #238, #243, and #248 are merged. PR #239 is the sole open PR at this snapshot. CircleCI 7/7 PASS on main; Vercel Web/API remain blocked by `build-rate-limit`.

## Repository reconciliation / release checkpoint — 2026-10-28 (PR #264 branch)

- Current main SHA verified after release merge: `1aa803436c45aaf8c3a5c0bf1bbc2d9e386a713a`.
- Release v1.3.4 is deployed: Vercel Web deployment `dpl_8tQwd46MEPxJxCdYKGsqWXKb7kZG` READY and API deployment `dpl_5AtRUQ5EFmr1WNaP2EDvaRz5cziN` READY; both reference the same main SHA. The production aliases are assigned to these deployments.
- Exact-main CircleCI: frontend unit tests, production build, dependency audit, backend container, backend accounting, browser smoke and aggregate gate all PASS.
- Issue #249 inventory refreshed with pagination: 233 branches (100 + 100 + 33); 226 PR records (100 + 100 + 26): 114 merged, 109 closed-unmerged, 3 open. No branch deletion or bulk stale merge.
- Semantic audit ledger now covers 27/109 closed-unmerged PRs across three batches; 82 remain. Batch 3 disposition evidence is in `docs/BRANCH_RECONCILIATION_2026-10-28.md`.
- Closed-unmerged PRs #195, #194, #189, #187, #181, #176, #173, #164 and #163 were checked against current source/tests and terminal merged successors. Core startup E2E, Firebase lookup failure handling, v1.3.0 feature guide/invoice/stock, repeated-SKU stock guard, mobile UI, payment idempotency and PostgreSQL concurrency tests are present. The old GitHub Actions concurrency/runner-diagnostic changes are not restored because the current CircleCI pipeline is the authoritative green gate and the Actions provider remains blocked before job steps.
- No new runtime behavior was restored in this batch. Visual/mobile accessibility review, authenticated production workflows, live Firebase failure injection and an isolated PostgreSQL restore drill remain NOT RUN.
- Next action: continue semantic patch review of the remaining 82 closed-unmerged PRs; only restore a unique intended behavior if current-main source/tests prove it is missing.


## Repository reconciliation checkpoint — batch 4 (2026-10-28)

- Added evidence-based dispositions for closed-unmerged PRs #162, #160, #159, #158, #157, #156, #155, #154, #151, and #150 to `docs/BRANCH_RECONCILIATION_2026-10-28.md`.
- Verified current main contains the receivables-aging API/client and currency-safe tests; timezone validation and business-local reporting; CORS PUT preflight policy/test; workspace request invalidation; sales-return amount/quantity guards; and payment idempotency/replay safety.
- Supersession evidence: #162 -> #92/#96; #150 is an unadopted controller proposal; #151 -> #153; #154/#155/#158/#159/#160 -> #161. #156/#157 behavior is already present across current-main source/tests, so stale UI snapshots were not restored.
- Formal audit ledger: 37/109 closed-unmerged PRs reviewed, 72 remain. Inventory: 233 remote branches (100+100+33+0); 226 PR records (100+100+26+0), 114 merged, 109 closed-unmerged, 3 open.
- Latest main SHA remains `1aa803436c45aaf8c3a5c0bf1bbc2d9e386a713a`; release v1.3.4 Web/API are READY on that SHA and CircleCI aggregate passed.
- No source/runtime changes in this batch. Next: continue semantic patch review; restore only a unique, intended behavior proven missing on current main.


## Repository reconciliation checkpoint — batch 5 (2026-10-28)

- Added dispositions for closed-unmerged PRs #149, #148, #147, #146, #144, #143, #140, #136, #134, and #133.
- Terminal successors/source evidence: #143/#144/#148/#149 -> #161; #146/#147 -> #168 plus later #254 payment regression; #140 -> #141; #134's feature set is now split across #141/#192/#197/#203/#215; #133 -> #197. The v1.0.0 badge branch #136 is obsolete after current v1.3.4 release.
- Current main contains business-timezone reporting, return amount/quantity guards, CORS PUT preflight, workspace request invalidation, payment idempotency/retry safety, assistant suggestions/build metadata, tax summary, and operations/data-integrity UI. No stale snapshot was merged.
- Formal audit ledger: 47/109 closed-unmerged PRs reviewed, 62 remain. Inventory remains 233 branches and 226 PR records (114 merged, 109 closed-unmerged, 3 open).
- Current main SHA `1aa803436c45aaf8c3a5c0bf1bbc2d9e386a713a`; v1.3.4 Web/API deployments READY on that SHA and CircleCI aggregate PASS.
- No source/runtime changes in this batch; continue semantic review of remaining closed-unmerged PRs.


## Repository reconciliation checkpoint — batch 6 (2026-10-28)

- Added evidence-based dispositions for closed-unmerged PRs #178, #174, #165, #132, #130, #129, #128, #127, #123 and #121.
- Current-main evidence confirms the customer statement API/UI and mobile scroll tests; invoice draft editor and release guide; owner-only data-integrity report; owner activity log; supplier/purchasing/recurring-schedule/notification UI and APIs; and the test-before-build frontend gate are already present through terminal successors/current commits.
- No stale UI snapshots or duplicate APIs were restored.
- Formal audit ledger: 57/109 closed-unmerged PRs reviewed, 52 remain. Inventory remains 233 branches and 226 PR records (114 merged, 109 closed-unmerged, 3 open).
- Main SHA `1aa803436c45aaf8c3a5c0bf1bbc2d9e386a713a`; v1.3.4 Web/API deployments READY on that SHA and CircleCI aggregate PASS.
- No source/runtime changes in this batch. Continue the remaining semantic audit before declaring issue #249 complete.


## Repository reconciliation checkpoint — batch 7 (2026-10-28)

- Added dispositions for closed-unmerged PRs #120, #119, #118, #117, #116, #114, #113, #112, #108 and #104.
- Current-main evidence: owner activity log and customer statement integrated via #125; currency-safe receivables aging via #92 plus later accounting tests; data-integrity UI via #203; mobile version display via #105 and later release metadata; HALF_UP rounding and invoice draft editor are present; sales-return quantity/amount checks were consolidated in #105/#161.
- Formal audit ledger: 67/109 closed-unmerged PRs reviewed, 42 remain. Inventory remains 233 remote branches and 226 PR records (114 merged, 109 closed-unmerged, 3 open).
- Latest main SHA `1aa803436c45aaf8c3a5c0bf1bbc2d9e386a713a`; v1.3.4 Web/API READY and CircleCI aggregate PASS on the same SHA.
- No source/runtime changes in this batch. Continue semantic review of remaining PRs; no stale branch cleanup or bulk merges.


## Repository reconciliation checkpoint — batch 8 (2026-10-28)

- Added dispositions for closed-unmerged PRs #103, #101, #98, #76, #74, #73, #72, #71, #70 and #58.
- Verified current-main behavior for v1.3.4 release metadata, safe CSV preview-before-confirmation, mobile invoice drafts, deterministic authorized local assistant fallback, customer statement/audit event APIs, owner-managed workspace membership role changes with last-owner concurrency tests, tenant-scoped customer search, scheduled CircleCI dependency audits, and workspace-switch request invalidation.
- Formal audit ledger: 77/109 closed-unmerged PRs reviewed, 32 remain. Inventory remains 233 branches and 226 PR records (114 merged, 109 closed-unmerged, 3 open).
- Main SHA `1aa803436c45aaf8c3a5c0bf1bbc2d9e386a713a`; v1.3.4 Web/API READY and CircleCI aggregate PASS on that SHA.
- No source/runtime changes in this batch. Continue semantic review of the remaining 32 PRs.


## Repository reconciliation checkpoint — batch 9 (2026-10-28)

- Added dispositions for closed-unmerged PRs #57, #56, #54, #53, #50, #49, #48, #47, #46 and #44.
- Current main already contains payment CSV export, generic spreadsheet-safe CSV serialization, customer/product/invoice search/filter/export, the security route inventory, tenant-isolation regressions, assistant safety tests, Arabic-first mobile/PWA behavior and foreign-workspace denial tests.
- Added one missing focused regression only: `frontend/src/app/payment-csv-export.spec.ts` asserts owner-only/empty-state controls, exported ledger columns, allocation count, dated filename and use of the shared formula-safe CSV helper.
- Formal audit ledger: 87/109 closed-unmerged PRs reviewed, 22 remain. Inventory remains 233 branches and 226 PR records (114 merged, 109 closed-unmerged, 3 open).
- Latest main SHA `1aa803436c45aaf8c3a5c0bf1bbc2d9e386a713a`; v1.3.4 Web/API READY and CircleCI aggregate PASS on that SHA.
- No production behavior/deployment configuration changed. Continue the remaining semantic review and run exact-head CI before merging this reconciliation PR.


## Repository reconciliation checkpoint — batch 10 (2026-10-28)

- Added dispositions for closed-unmerged PRs #43, #42, #41, #40, #39, #38, #36, #27, #25 and #23.
- Current main contains assistant provider timeout/retry and bounded conversation history via #217/#219; payment integrity regressions; empty-stock zero-balance coverage; Arabic RTL/startup shell; and responsive mobile navigation. CORS, repeated-SKU stock validation and sales-return lifecycle are already present through later mainline safety PRs.
- #42/#41 are duplicate heads. #27's Firebase Hosting path is obsolete while Vercel is the active production target. #25's old deployment/runtime config was not copied. #23 is an obsolete disconnected sample shell.
- Formal audit ledger: 97/109 closed-unmerged PRs reviewed, 12 remain. Inventory remains 233 branches and 226 PR records (114 merged, 109 closed-unmerged, 3 open).
- Current main SHA `1aa803436c45aaf8c3a5c0bf1bbc2d9e386a713a`; v1.3.4 Web/API READY and CircleCI aggregate PASS on that SHA.
- No runtime/deployment configuration changes in this batch. Continue the final 12 PR reviews and exact-head CI for PR #264.


## Closed-unmerged PR reconciliation — PR audit complete, branch inventory pending (2026-10-28)

- Added final dispositions for #22, #21, #20, #19, #18, #17, #16, #15, #9, #8, #5 and #1.
- Formal PR audit ledger: **109/109 closed-unmerged PRs reviewed** against source, tests, linked successors and current-main behavior. No stale PR was reopened or merged wholesale.
- Current main already contains the evolved PostgreSQL/FastAPI/Angular architecture, secure Firebase identity, tenant-scoped APIs, models/migrations/domain rules, safe CSV parser/export helpers, inventory integrity, payment replay validation, sales-return guards, and current mobile/PWA UI. Old shells and conflicting architecture proposals were not restored.
- One focused test-only gap identified in batch 9 is included in this PR: `frontend/src/app/payment-csv-export.spec.ts`.
- Inventory counts reverified: 233 remote branches (100+100+33+0); 226 PR records (100+100+26+0): 114 merged, 109 closed-unmerged, 3 open.
- **Still pending:** materialize all branch names + SHA + associated PR numbers/states into the reconciliation report; exact-head CircleCI/security checks on PR #264 must pass before merge. This issue is not VERIFIED COMPLETE until both are done.
- Release v1.3.4 remains deployed Web/API READY on main SHA `1aa803436c45aaf8c3a5c0bf1bbc2d9e386a713a`; CircleCI aggregate passed on that SHA.


## Complete branch inventory verified — 2026-10-28

- Materialized all remote branch refs into `docs/BRANCH_RECONCILIATION_2026-10-28.md` with full branch name, exact SHA, matching PR numbers/states, and whether each PR head SHA matches the current branch.
- Branch pages: 100 + 100 + 33 + 0 = **233 branches**. PR pages: 100 + 100 + 26 + 0 = **226 PR records** (114 merged, 109 closed-unmerged, 3 open).
- **12 branches have no associated PR** in the complete paginated inventory; **12 branches have at least one associated PR whose head SHA differs** from the current branch ref. These are recorded for review, not deletion.
- All **109/109 closed-unmerged PRs** have evidence-based dispositions in the reconciliation report. No branch was deleted, no PR reopened, and no stale branch merged wholesale.
- Remaining gate: exact-head CircleCI/security checks for PR #264 must pass before merge. The payment CSV test is a focused regression only; no runtime or deployment config changes are included.
- Production release v1.3.4 remains READY for Web and API on main SHA `1aa803436c45aaf8c3a5c0bf1bbc2d9e386a713a`; no deployment is requested for this audit PR.


## Issue #249 final inventory checkpoint — 2026-10-28

- Full branch table is now materialized in `docs/BRANCH_RECONCILIATION_2026-10-28.md`: 233 branch names, full SHAs and matching PR state/head-match evidence. Snapshot was captured immediately before the inventory refresh commit at branch SHA `7792d8c7e475351a17ab8e44750a3346f014bc49`; the audit branch itself advances as documentation commits land.
- Pagination evidence: branches 100+100+33+0 = 233; PRs 100+100+26+0 = 226 (114 merged, 109 closed-unmerged, 3 open).
- 12 branches have no associated PR and 12 branches have a PR head SHA that differs from the live branch SHA; both sets are recorded for owner review, not deletion.
- All 109 closed-unmerged PRs have semantic dispositions. No branch deletion, PR reopening, stale wholesale merge, production data change, or production deployment was performed as part of reconciliation.
- Remaining gate: exact-head CircleCI + security checks on PR #264. Do not merge until they pass; no production deployment is authorized for the docs/test-only reconciliation PR.
- Release v1.3.4 Web/API remain READY on main SHA `1aa803436c45aaf8c3a5c0bf1bbc2d9e386a713a`.


## T43 Firebase auth state synchronization — 2026-10-30

- Source review found `AuthService.initialize()` used `onAuthStateChanged` only as a one-shot initial-session barrier, then unsubscribed immediately. This left the cached `User` reference stale when Firebase sign-out/auth-state changes occurred in another tab.
- Implemented a persistent observer: initial callback resolves the startup promise but keeps the listener; every later auth-state callback updates the cached user; timeout/error paths clear cached identity, unsubscribe and allow a retry.
- Added Node regression coverage for persistent listener lifetime, later user-state updates, timeout/error cleanup and explicit sign-out clearing.
- This is client auth-session synchronization only; backend Firebase token verification with `check_revoked=True` remains authoritative. No backend authorization, membership, database schema, financial data or production configuration changed.
- Tests/build/browser cross-tab smoke: NOT RUN in this connector-only environment. Exact-head CircleCI status pending; no CI rerun requested. PR will remain Draft until exact-head checks and independent review pass.


## T43 auth observer regression hardening — 2026-10-30

- Refactored the Firebase auth-state lifecycle into frontend/src/app/auth-state-observer.ts so listener lifetime and recovery behavior can be tested without Firebase/Angular runtime setup.
- AuthService.initialize() now delegates initial readiness, persistent state updates, terminal observer error handling, timeout cleanup and retry-state reset to the helper. Backend ID-token verification and server-side membership/role authorization remain unchanged.
- Replaced regex-only source assertions with five behavioral Node tests covering: initial readiness plus subsequent user/sign-out changes; terminal observer error clearing and unsubscribe; initial observer error rejection/cleanup; timeout rejection/cleanup; and synchronous initial callback registration.
- Exact current branch head before this ledger update: d115057242cb5527e95a4eb43264a570abd4a07c; base main: d99b71b57ced822cd8f7bc5dfa2a4835b0a2f14f; branch is 10 commits ahead / 0 behind.
- Exact-head combined status on d115057242cb5527e95a4eb43264a570abd4a07c: empty (NOT PASS; no checks reported). This commit and the follow-up ledger commit use [skip ci]; CircleCI remains frozen and was not triggered/retried.
- Node tests, frontend build, browser cross-tab smoke and independent security review: NOT RUN. Desktop Commander remains OFFLINE; no local checkout/runtime available.
- PR #316 remains OPEN / DRAFT / UNMERGED. No merge, deployment, production configuration, backend authorization, schema or data change.


## T43 auth observer terminal-event fencing — 2026-10-30

- Hardened frontend/src/app/auth-state-observer.ts with a terminal-state fence: callbacks arriving after timeout or observer error are ignored, so a queued late event cannot repopulate a signed-out/stale cached identity.
- Extended behavioral Node coverage to assert late user callbacks remain ignored after a terminal observer error and after the initial auth timeout.
- Latest code head before this ledger update: 02538f6e512cacbd272368640c708de94290e043. Tests remain authored but NOT RUN; no test result is inferred from source readback.
- This is still client session-cache lifecycle only. Server-side Firebase token verification and membership/role authorization remain authoritative and unchanged.
- Follow-up commits use [skip ci]; exact-head status is not treated as PASS, CircleCI remains frozen, and no workflow was triggered/retried.


## GitHub Actions execution probe — 2026-10-30 (owner-requested)

- Inspected existing workflows on main: .github/workflows/ci.yml (pull_request/push frontend+backend paths), backend-tests.yml (pull_request + workflow_dispatch), backend-container.yml (pull_request/push backend paths), dependency-security.yml (pull_request/push frontend+backend paths + schedule + workflow_dispatch). No new workflow or replacement CI was introduced.
- A normal frontend-path commit on this existing PR successfully triggered GitHub Actions. Branch runs API currently reports 11 recent workflow runs, all with conclusion=failure. Probe commits: 9ab975a772b2c1b190c861ec741797bb8dd3fd94, 71c1c52ad6ccf02808ac5f311375c15934c88d80, d5582110bbcd895ad808f9979dd3a611d8643843.
- Latest exact-head runs on d5582110bbcd895ad808f9979dd3a611d8643843: Verify backend and frontend #41079091825 (failure); Dependency security scan #41079082874 (push, failure) and #41079091918 (pull_request, failure). Earlier probe runs on 9ab975a772b2c1b190c861ec741797bb8dd3fd94: #41078791281, #41078805019, #41078805102 (all failure).
- Latest jobs completed in approximately 3 seconds with zero steps, empty runner_name and runner_group_name. Workflow-job log retrieval returns 404 BlobNotFound; no runner log is available. Trigger/orchestration is accepted, but jobs do not reach the first step. Root cause (runner provisioning, repository/organization Actions policy, or another platform-side condition) is NOT VERIFIED; do not claim quota/billing as the cause.
- No GHA rerun requested: initial attempts failed before any step and no logs were available, so blind retries would not isolate the cause.
- Exact PR head: d5582110bbcd895ad808f9979dd3a611d8643843. PR #316 OPEN / DRAFT / UNMERGED. Combined status also reports SemaphoreCI and six CircleCI contexts as FAILURE; CircleCI remains frozen per owner instruction and was not retried.
- Auth helper additionally isolates teardown and consumer error-handler exceptions; a sixth behavioral Node regression test covers both without masking the original auth failure. All six Node tests remain authored, NOT RUN locally; frontend build, browser smoke and independent security review remain NOT RUN.
- Next: inspect repository/organization Actions policy and runner availability in GitHub UI with an owner/admin, or obtain runner logs/annotations from GitHub Support. Do not add/replace CI workflows; keep PR Draft and unmerged.

## T43 auth observer synchronous setup failure hardening — 2026-10-30

- Continued the existing Master-owned T43 / PR #316 branch; no new branch or PR.
- Source review at prior head `eb528e91833cf9187ce696b9bbc26f221b25799a` found a setup race: the helper resolved readiness inside the first callback before `subscribe()` returned. If subscription setup then threw after a synchronous first callback, the catch block saw readiness as settled and silently discarded the setup error.
- Updated `frontend/src/app/auth-state-observer.ts` to defer readiness resolution until subscription setup returns and the `onReady` callback succeeds; setup/ready failures now clear cached identity, set a terminal fence, release the observer when an unsubscribe handle exists, notify the error callback, and reject readiness.
- Added two behavioral regressions in `frontend/src/app/auth-state-regressions.spec.ts`: synchronous initial callback followed by subscription setup failure; and `onReady` failure with observer cleanup.
- Supplementary isolated local Node 22.16 harness for the helper: **7/7 scenarios PASS** (cross-tab updates, terminal error, timeout/late-event fencing, synchronous setup failure, `onReady` failure, initial error, teardown/consumer-error exception handling). This is not the repository's full frontend test command or a build.
- Official repository Node test command, Angular build, browser cross-tab smoke, and exact-head GitLab validation: NOT RUN in this environment. CircleCI remains frozen; the GitLab mirror is not modified/pushed to; existing GitHub Actions runner failures remain unresolved.
- Backend Firebase token verification and server-side membership/role authorization are unchanged. No schema, finance, payroll, production data/configuration, merge or deployment changes.
- Next: run the official frontend tests/build and browser cross-tab smoke on this exact source commit through an authorized runner, complete documented maintainer T43/security self-review, then proceed through the remaining release gates.


## T43 GitLab validation addendum — 2026-10-30

- User explicitly authorized syncing the current T43 auth source snapshot to the GitLab clone for an isolated test run.
- GitLab test branch: `test/firebase-auth-state-sync-20261030`.
- GitHub source commit tested: `f6168b95ae8c0c264249de2d5c29ad0e4c19b255`.
- The GitLab connector did not expose a raw Git push/ref-update operation. The three source files were therefore transferred as a content-equivalent GitLab commit `9dc70786784a523608e67b2ce1bf597b3afe6c10` (parent exactly the original GitHub source parent `eb528e91833cf9187ce696b9bbc26f221b25799a`). All three Git blob SHAs were read back and matched the GitHub source commit exactly:
  - `auth-state-observer.ts`: `62f0733bb3f3c7c3bc251906266dbfd2f10b646c`
  - `auth-state-regressions.spec.ts`: `a9c03376b1b78c5cd317a3fd8efa04dfa93b6f4b`
  - `TASKS.md`: `5319ee1bf09b4867b9b86cffa2abca980ab40ebb`
- Added the existing, previously validated GitLab-only test config `.gitlab-ci.yml` on the isolated test branch (no deployment or production-write jobs). Final GitLab test commit: `96586cd4a708fb3a828887fbd994ae1193593136`.
- Pipeline `3010237745`: **8/8 jobs PASS**, duration 203 seconds. Backend pytest: **253 passed, 0 failed**. Frontend Node test command: PASS. Playwright: **4 passed**. Angular build: PASS. Backend container smoke: PASS (`FastAPI import OK`). Backup/restore safety script: PASS. `pip-audit`: no known vulnerabilities. `npm audit --audit-level=high`: 0 vulnerabilities.
- Non-failing warnings: `@firebase/auth@1.13.8` declares Node `>=24.12.0`, while the current GitLab Node test/build/audit jobs use Node 22.12 (browser image Node 22.18); `npm` reports EBADENGINE warnings. Angular emits existing NG8107 optional-chain warnings. These warnings did not fail the jobs and should be reconciled in CI runtime/toolchain follow-up.
- GitLab pipeline SHA differs from the GitHub source commit because the GitLab clone used an equivalent commit and the isolated CI config is an additional file. Source code blob identities are exact; do not represent the GitLab commit SHA as the GitHub PR SHA.
- GitHub PR #316 remains OPEN / DRAFT / UNMERGED. GitHub combined status on source commit `f6168b95...` remains empty; documented maintainer security self-review remains NOT RUN. This GitLab run is strong exact-source-file validation, but not GitHub-native required-check evidence or independent approval.
- No merge, version bump, production deployment, production DB write, or GitLab original feature-branch mutation occurred.

## T43 cross-tab session-to-shell propagation — 2026-10-30

- Follow-up source review found the Firebase observer updated AuthService's cached user after cross-tab sign-in/sign-out, but AppComponent did not subscribe to those changes. A remote sign-out could therefore leave the old workspace shell and sensitive records rendered until refresh.
- Added a safe replayable AuthStateBroadcaster with subscriber exception isolation and tests for initial replay, no pre-initial emission, unsubscribe and listener-failure isolation.
- AuthService now publishes a minimal {uid,email} snapshot whenever verified Firebase auth identity changes; Firebase User internals are not exposed to the app shell. Same-UID duplicate observer/sign-in updates are suppressed.
- AppComponent subscribes during its lifecycle, clears all workspace-scoped state on remote sign-out/account change, rechecks platform-admin/workspace access on remote sign-in, and unsubscribes on destroy. Local sign-in/out transitions are fenced to avoid duplicate loading.
- Membership-list requests are versioned and discarded if they resolve after the active UID/session changes. Existing workspace-load generation guard continues to reject late data from a previous selected workspace.
- Existing current-main behavior already includes membership-scoped workspace listing/selection/switching, WorkspaceLoadGuard, owner-only membership listing/role changes/removal, last-owner protection, audit events, and OWNER/STAFF only. Invitation flows are not present in current API and are not invented by this change.
- Validation on this follow-up source: NOT RUN yet. Next: exact GitLab test-branch sync and full 8-job pipeline; then review cross-tab sign-out/account-switch races and request independent Chat 5 security review. No merge, version bump, production deploy, backend contract/schema/financial change, or production data mutation.

### Auth transition race follow-up — 2026-10-30
- Auth snapshots observed while startup or a local sign-in/sign-out flow is in progress are queued; after the flow finishes, the latest snapshot is reconciled against the current UID/email. This prevents a remote sign-out/account switch racing initialization or a local auth action from being silently ignored.
- Sign-up now uses the same auth-state broadcaster as sign-in and the Firebase observer.
- This follow-up source still requires the full GitLab 8-job pipeline and independent review; no production release action.
- Added a UID guard to platform-admin access resolution so a slow response from a previous signed-in identity cannot overwrite the current account's platform-admin visibility.


## T43 tenant-scoped audit and customer-statement response fencing — 2026-10-30

- QA/security review of PR #316 head `acaa0ca4f60f5cd6e3ca3caf8ebe948aa8432527` found that `clearWorkspaceData()` did not clear audit events/totals/filters or customer-statement state, and `loadAuditEvents()` accepted late responses without a tenant/identity/request-generation fence.
- Added independent request generations for audit and customer-statement reads. Clearing workspace state now invalidates both generations and clears every displayed audit/statement field.
- Audit responses are accepted only when request generation, business ID, authenticated UID, signed-in state, and current owner role still match the captured request.
- Customer-statement responses are accepted only when request generation, business ID, authenticated UID, selected customer, and signed-in state still match.
- Workspace state is also cleared when membership role changes for the same business, not only when the business ID changes.
- Added focused request-generation regressions for same-business identity and role transitions.
- Follow-up branch: `fix/tenant-audit-statement-fence-20261030`; stacked Draft PR #320 targets PR #316's branch. No changes were made to PR #316's branch or main.
- GitLab isolated mirror pipeline #3010472807: **SUCCESS, 8/8 jobs**, 301 seconds, final source mirror commit `e2f38b95f28625a4e1807b060a1936682cd1518c`. Results: backend pytest 253/253; frontend Node tests 80/80; existing Playwright 4/4; Angular production build, backend container smoke, backup/restore safety, npm audit (0 vulnerabilities), and pip-audit (no known vulnerabilities) PASS. Exact GitHub source blobs for the three transferred files were read back from GitLab and matched. This remains external GitLab validation, not GitHub-native exact-head required-check evidence.
- Full authenticated cross-tab Firebase browser journeys and independent review remain NOT RUN. No merge, version bump, production deploy, database write, or production configuration change.

- Latest GitHub exact-head status read: PR #316 head `acaa0ca4f60f5cd6e3ca3caf8ebe948aa8432527` reports six CircleCI contexts FAILURE; PR #320 head `b695eaea26724193df4e4453d625440ad9f4abe9` reports six CircleCI contexts FAILURE plus SemaphoreCI FAILURE. CircleCI remains frozen; no retry/trigger was issued. GitLab pipeline success is not GitHub-native required-check evidence. Maintainer self-review and authenticated Firebase cross-tab/account-switch browser journeys remain NOT RUN.

## T18 — Master implementation checkpoint — 2026-11-06

**Status:** PARTIALLY COMPLETE / IN PROGRESS. This is a focused implementation slice on a new Master-owned branch from the verified current main; it is not T18 or product completion.

- **Base main:** `e5a765083860a9141f2f2fe366858234873120e9`
- **Branch:** `master/t18-chat-mobile-ux-20261106`
- **Implementation head before this ledger update:** `485a368c40249b45395b842fea695b86d08a7e5a`
- **Scope:** T18 chat request identity/tenant fencing and mobile keyboard-aware composer only.
- **Files changed:**
  - `frontend/src/app/app.component.ts`
  - `frontend/src/app/workspace-load-guard.ts`
  - `frontend/src/app/workspace-load-guard.spec.ts`
  - `frontend/src/app/app.component-template-safety.spec.ts`

### Implemented in source

- Capture business/workspace ID, signed-in state, Firebase UID and current workspace role at chat request time.
- Run chat success/error/finally callbacks only while request generation and identity/role/workspace remain current.
- Invalidate chat requests and clear sending state whenever workspace data is cleared.
- Discard stale responses after workspace/auth changes; a current-generation role/identity mismatch clears the stale chat state without restoring the old draft.
- Preserve current-request failure retry behavior and draft restoration.
- Observe `visualViewport` resize/scroll and calculate keyboard inset; make the mobile composer sticky above the keyboard and hide the fixed bottom dock while the composer is focused/keyboard is open.
- Add deferred-promise regression coverage for workspace switch, logout, same-business/different UID, role change, stale success/error/finally, superseded request generation and current-failure draft preservation.
- Add source-level assertions for the request guard and mobile viewport layout.

### Preserved boundaries

- No backend authorization, API contract, route, business rule, database schema or migration changed.
- Existing four-slot mobile navigation contract is unchanged.
- Existing light-surface contrast correction and WCAG assertions were already present on main; not duplicated.
- PR #323 remains closed/unmerged and was not restored or merged wholesale.
- T42 remains Chat 1-owned; no T42 files/branch were edited.
- T50 authenticated acceptance remains blocked pending a verified synthetic-only environment and dedicated identities.

### Validation and release gates

- Exact-blob focused unit tests: `node --experimental-strip-types --test workspace-load-guard.spec.ts` — **13/13 PASS**. Local `git hash-object` values matched the GitHub branch blob SHAs exactly for both `workspace-load-guard.ts` and `workspace-load-guard.spec.ts`.
- Focused TypeScript 5.8.3 strict check of exact `workspace-load-guard.ts`: **PASS** (`tsc --noEmit --strict --target ES2022 --lib ES2022,DOM workspace-load-guard.ts`). Full Angular production build/template compilation **NOT RUN**.
- Browser responsive checks at 360/390/412px, RTL/LTR, Android keyboard and physical-device acceptance **NOT RUN**.
- CircleCI remains frozen; no CI trigger/retry was issued. Current-main 7/7 is baseline evidence only, not branch evidence.
- No PR created (avoid triggering frozen CI); no merge, deployment, production write or migration.
- Canonical Figma file URL was supplied, but Figma account access is View-seat only and Figma MCP metadata/screenshot calls are rate-limited; design-file inspection/editing is **BLOCKED**. No Figma changes or replacement file created.

**Next action:** inspect the exact branch diff and run permitted local unit/build checks if an authorized runner becomes available; complete browser/Android acceptance when an authorized session exists; then coordinate the Design System/Figma handoff before broader screen implementation. Do not mark VERIFIED COMPLETE until exact-head checks and acceptance evidence exist.


## T18 — Shared UI foundation and Home launcher consolidation — 2026-11-06

**Status:** PARTIALLY COMPLETE / IN PROGRESS. This is a source implementation checkpoint on the existing Master branch. It does not complete T18 or approve the broader visual redesign.

- **Base main:** `e5a765083860a9141f2f2fe366858234873120e9`.
- **Branch:** `master/t18-chat-mobile-ux-20261106`.
- **Implementation head before this documentation checkpoint:** `9667c3a894e678fa760ae7934c3e108cbe1ef560` (47 commits ahead / 0 behind main at checkpoint).
- **Files in branch diff:** `frontend/src/app/app.component.ts`, `frontend/src/app/app.component-template-safety.spec.ts`, `frontend/src/app/workspace-load-guard.ts`, `frontend/src/app/workspace-load-guard.spec.ts`, `frontend/src/app/workspace-module-catalog.ts`, `frontend/src/app/workspace-module-catalog.spec.ts`, five files under `frontend/src/app/shared/ui/`, `frontend/src/styles.css`, and this ledger.

### Shared UI and Clean Code implementation

- Added standalone, `ChangeDetectionStrategy.OnPush` presentational components with signal inputs / outputs:
  - `AbaCardComponent`: applied to 21 existing workspace panel sections using the `section[abaCard]` selector. Native `section` semantics and existing panel classes/attributes remain intact.
  - `AbaMetricCardComponent`: used by the four dashboard KPI cards; labels and values are projected so page-specific data and financial meaning remain in the page.
  - `AbaQuickAccessCardComponent`: one reusable accessible button/card for Home module destinations.
  - `AbaSectionHeaderComponent`: reusable heading/description/count, including an explicit heading ID for `aria-labelledby`.
  - `AbaStateMessageComponent`: common loading/error feedback; retry behavior remains owned by the caller.
- Added semantic CSS custom properties in `frontend/src/styles.css` for text, surfaces, primary colors, borders, focus, radius and spacing. Shared components consume these tokens with fallbacks.
- Replaced duplicated Home launcher destination markup with one typed 19-entry `WORKSPACE_MODULE_CATALOG`; the launcher count and cards derive from the same role-filtered list. Existing `canAccessWorkspaceTab` remains the presentation gate; backend authorization remains authoritative.
- Current presentation counts from the existing access policy: STAFF 12; OWNER 18 without platform-admin availability; 19 when that capability is available.
- Removed the duplicate second Home quick-card list. The separate AI suggestion rail remains a distinct pattern and retains its own suggestion-card UI.
- Shared components support RTL via logical text alignment / direction-aware arrow, visible keyboard focus and reduced-motion preferences. No new routes or business workflows were added.

### Focused validation

- New `workspace-module-catalog.spec.ts`: **4/4 PASS** on the exact catalog source copied to a local isolated test directory; local catalog blob hash matched GitHub blob `5bac0eaa83618ba485637b280ef95cac70fbcb70`.
- Strict TypeScript 5.8.3 check for `module-access.ts` + `workspace-module-catalog.ts`: **PASS**.
- Existing exact-blob workspace request guard tests from the earlier T18 checkpoint: **13/13 PASS**; guard source was not changed in this UI follow-up.
- `app.component-template-safety.spec.ts` full execution: **NOT RUN**.
- Full frontend `npm test`: **NOT RUN**.
- Angular production build / strict template compilation: **NOT RUN**; Angular dependencies are not installed in the available local runner.
- Browser checks at 360/390/412px, RTL/LTR, keyboard-open layout, accessibility tree and Android Chrome/PWA acceptance: **NOT RUN**.
- Figma visual review remains **BLOCKED** by the connected View-only seat and read limits.

### CI / delivery safety

- No CI job was manually triggered or retried. GitHub branch content commits caused provider status contexts to appear automatically; this was not a manual CI action. The latest read-only status snapshot on implementation head `9667c3a894e678fa760ae7934c3e108cbe1ef560` showed CircleCI frontend-production-build, frontend-browser-smoke, frontend-unit-tests, frontend-dependency-audit and backend-accounting PENDING; Semaphore reported FAILURE and remains non-authoritative / retired. Do not trigger or retry any provider.
- No PR, merge, deployment, API contract change, backend change, database write or migration.
- Existing T42 ownership and T50 synthetic-only acceptance boundaries remain unchanged.

**Next action:** continue read-only status/source review; run the full frontend tests and Angular production build only on an authorized local runner without triggering CI; then complete RTL/LTR viewport and Android keyboard acceptance. Keep this branch unmerged and do not open a PR while required CI is frozen or exact-head validation remains incomplete.


## T18 — Shared UI source-review follow-up — 2026-11-06

- Follow-up implementation head before this note: `6fce30056677ac89c340da52b45cadc0b4176273` (57 ahead / 0 behind the verified main base).
- Kept the shared card as a native semantic host component using only `section[abaCard]` and content projection; no custom card element replaces native sections.
- Simplified the card primitive to visual framing only. Section headings remain a separate `AbaSectionHeaderComponent`.
- Kept the Home module catalogue data-only. The app shell filters it through the existing `canAccessTab` method, which delegates to the established `canAccessWorkspaceTab` policy. The catalogue is presentation data, not authorization.
- Preserved legacy `article.metric` cards used in non-dashboard reports. Dashboard KPI cards now use `aba-metric-card`; projected value typography is styled by the consuming app stylesheet because Angular component-scoped styles do not automatically style projected nodes.
- Removed obsolete duplicate Home quick-card CSS and kept the distinct AI suggestion rail. Repaired source-level assertions so they independently verify AI suggestion cards and Home quick-access cards.
- Exact catalog and test blob hashes: `workspace-module-catalog.ts` = `01d1c4e3a496983be4d4b15d83fcbb474ae04fe8`; `workspace-module-catalog.spec.ts` = `140fb575fe5077ea0778fead86352b1cd2250a4c`.
- Local Node 22 catalog tests: **4/4 PASS**. Strict TypeScript 5.8.3 check for `module-access.ts` and `workspace-module-catalog.ts`: **PASS**. Full Angular compile, full frontend suite and browser/device acceptance remain **NOT RUN**.
- Latest read-only status snapshot on implementation head `6fce30056677ac89c340da52b45cadc0b4176273`: CircleCI frontend-unit-tests, frontend-dependency-audit, backend-accounting, frontend-browser-smoke and frontend-production-build are **PENDING**; Semaphore is **FAILURE / non-authoritative retired provider**. No PR exists. Do not trigger/retry CI.
- Final docs-only ledger commit uses `[skip ci]`; it does not authorize a PR, merge or deployment.


## T18 — Shared UI integration source-review checkpoint — 2026-11-06

- Pre-consolidation implementation head: `740217213e3250cb4d486dac3746e40f373b63d4` (68 ahead / 0 behind the verified main base). The branch is Master-owned and has no PR; its source snapshot is being consolidated into one commit without changing the implementation tree.
- Reused `AbaSectionHeaderComponent` across 15 workspace headings; all simple H2 section headings now use the shared component. The remaining legacy `section-head` cases have distinct H3/action layouts and are intentionally preserved pending a separate visual/semantic review.
- Payment header actions are projected through the shared header action slot; audit panel retains its native `section abaCard` host. Source checks confirm balanced native section tags, balanced shared-header tags, and valid Angular property expressions.
- Final source review checks PASS: 21 native panel hosts, 15 shared section headings, 4 dashboard KPI components, one reusable quick-access template over the 19-item catalogue, no duplicate Home quick-card markup, and preserved legacy report metric cards.
- Local focused evidence remains: catalog Node tests 4/4 PASS; strict TypeScript 5.8.3 catalog/access check PASS; earlier exact-blob request-guard tests 13/13 PASS. Full app component source test, full npm suite, Angular production/template build, browser and Android QA remain NOT RUN.
- Latest read-only status snapshot on pre-consolidation implementation head `740217213e3250cb4d486dac3746e40f373b63d4`: CircleCI frontend-production-build, frontend-unit-tests, frontend-browser-smoke, backend-accounting and frontend-dependency-audit PENDING; Semaphore FAILURE is non-authoritative/retired. No manual CI trigger/retry, no PR, merge or deployment.
- Figma visual verification remains BLOCKED by the connected View-only seat/read limits. Continue only on the same Master branch; do not open a PR or merge until authorized local/browser/device validation is complete.


## T18 — P1 UX implementation work packages (single owner / single branch) — 2026-11-06

**Owner:** Project Master (this execution). **Branch:** `master/t18-chat-mobile-ux-20261106`. Do not dispatch parallel writers or create another branch/PR. T18 remains IN PROGRESS; Phase 1 UX Blueprint is accepted as documentation only. Phase 2/3 Figma design gates remain separate and are not represented as complete.

### Work packages and order

| Order | Priority | Work package | Current state | Completion evidence required |
| --- | --- | --- | --- | --- |
| 1 | P0 | Shared UI foundation and page anatomy | PARTIALLY COMPLETE | Five shared OnPush components; 21 native card hosts; 15 shared section headings; four KPI components; one 19-destination catalogue reused by Home/More; 13 empty, 11 error and six page-loading states migrated to shared feedback. Focused tests pass; Angular build and visual regression NOT RUN |
| 2 | P0 | App shell and role-aware navigation | PARTIALLY COMPLETE | Grouped 16 secondary destinations into five work areas from the same role-filtered catalogue; native More nav, aria-current on all 16, central canAccessTab visibility for sidebar, bounded scroll and RTL active marker. Four-slot dock and desktop sidebar structure retained. Runtime/keyboard/device QA NOT RUN |
| 3 | P0 | App-wide interaction states and recovery | PARTIALLY COMPLETE | Shared feedback now covers 13 empty states, 11 inline alert errors, six page loading states and chat loading/error/retry. Remaining global banners, validation, denied/success and full journey recovery still need audit; preserve form input; success only after server confirmation |
| 4 | P0 | Responsive, RTL/LTR and accessibility | NOT RUN | Browser evidence at 360/390/tablet/desktop in Arabic RTL and English LTR; keyboard, focus, touch targets, contrast, text scaling, reduced motion, safe areas and assistive-technology checks |
| 5 | P1 | Dashboard, Customers, Products, Invoices and Payments usability | NOT STARTED | Page-level layout and interaction acceptance against existing API contracts; payment owner-only visibility; invoice totals remain distinct from collected payments; currencies stay separate |
| 6 | P1 | Expenses, Reports, Suppliers, Purchasing, Recurring Invoices and Notifications | NOT STARTED | Consistent forms/lists/filters/states while preserving current limitations; no AP, supplier payment, receiving, cash settlement, tax or accounting semantics beyond approved scope |
| 7 | P1 | Employees/Payroll, Platform Admin and operational views | NOT STARTED | Preserve server-side role/tenant authorization and payroll privacy; verify admin capability gating; audit, integrity and operational health remain read-only where specified |
| 8 | P1 | Nine critical journey acceptance | NOT RUN | Execute documented journeys with OWNER/STAFF/denied paths, tenant/workspace switching and error/recovery outcomes in a safe synthetic environment; source review alone is not runtime PASS |
| 9 | GATE | Figma Design System and high-fidelity handoff | BLOCKED / NOT STARTED | Restore authorized access to canonical AIBA Design Foundations; Phase 2 tokens/components and Phase 3 screens/prototype require separate visual review and acceptance |
| 10 | GATE | Final QA and delivery | BLOCKED / NOT RUN | Full frontend npm tests, Angular production/template build, browser/device QA and documented maintainer self-review; no CI trigger/retry, PR, merge or deployment while freeze/gates remain unresolved |

### Boundaries and decisions

- Current 19 destinations and nine journeys are the accepted UX Blueprint inventory; their documentation acceptance does not imply rendered visual or authenticated runtime acceptance.
- Keep the existing four-slot mobile dock and More menu until the Master reviews the updated work-area grouping direction. No new Settings/membership route or invitations.
- Preserve current invoice/payment/expense/report meanings and currency separation. UX changes must not introduce AP, COGS, GL, posting, FX, tax, payroll, cash-settlement or supplier-payment semantics.
- Server authorization is authoritative; hiding a card or menu item is presentation only.
- One writer: Master on this branch. Chat 1/T42 must not edit shared `app.component.ts` or `TASKS.md` while T18 owns the integration window.
- No CI trigger/retry, replacement CI, TinyFish, production DB write/migration, merge or deployment without the project's separate authorization and gates.

**Next executable slice:** finish remaining P0 workspace-context, global banners, validation/denied/success and recovery source audit on this branch; then obtain an authorized local runner for full tests/build. If a browser/device or Figma gate is unavailable, continue independent source-level work and keep that gate explicitly BLOCKED / NOT RUN.

## T18 — P0 navigation and information-architecture source slice — 2026-11-06

- **Master decision:** keep the existing four-slot mobile dock (Home, Invoices, Customers, More) and group the 16 secondary destinations into five work areas in More. No destination, route or business capability was added or removed.
- **Groups:** Products & purchasing; Finance & reports; Team & administration; Monitoring & operations; Assistant & tools.
- The 16 secondary destinations are defined once in `WORKSPACE_MODULE_CATALOG` with a typed `mobileGroup`. `WORKSPACE_MODULE_GROUPS` defines bilingual group labels. Home and More both consume the same catalogue; `mobileMoreGroups` derives visible groups from `homeModuleCards`, which filters through the existing `canAccessTab` policy.
- Sidebar visibility now uses `canAccessTab` for protected destinations instead of duplicating OWNER/platform-admin conditionals. `setTab` still enforces the same presentation gate; server-side authorization remains authoritative.
- More is a native `nav` landmark with ordinary buttons (not an ARIA application `menu`), keyboard Tab navigation, `aria-expanded` / `aria-controls` on the trigger, `aria-current="page"` on active destinations, Escape dismissal, five labelled work-area groups, a bounded scroll region and logical RTL active marker.
- More content is capped at `min(70dvh, 560px)`, scrolls internally and remains above the mobile dock/safe-area inset. Desktop sidebar and primary mobile dock structure were not redesigned in this slice.
- Focused catalogue suite now **7/7 PASS** (exact catalog and spec blobs); strict TypeScript 5.8.3 check for `module-access.ts` and `workspace-module-catalog.ts`: **PASS**. Static navigation/source review: **17/17 PASS**.
- Authenticated OWNER/STAFF browser behavior, actual keyboard focus restoration, 360/390/tablet device rendering, RTL/LTR screenshots and Android Chrome/PWA behavior remain **NOT RUN**. Full Angular template/build and app-wide test suite remain **NOT RUN**.
- No route/API/backend/schema/financial changes. No CI trigger/retry, PR, merge, deployment or production write.

## T18 — P0 shared interaction-state source slice — 2026-11-06

- Reused `AbaStateMessageComponent` across 13 empty states, 11 simple inline alert errors, six page-level loading states and the existing chat loading/error/retry flow.
- Empty states now expose a consistent `status` role; error states use `alert`; loading/success states use polite live announcements. Retry actions remain caller-owned; no new retry behavior or business side effect was invented.
- Removed obsolete `.empty` CSS. Added semantic danger/success design tokens and made the state component a block-level host so projected placement remains predictable.
- Shared state component remains standalone, OnPush and signal-driven. The app template safety suite now asserts that legacy empty/error/loading paragraphs are not reintroduced.
- Focused local validation: catalogue suite 7/7 PASS; strict TypeScript 5.8.3 catalogue/access check PASS; 16 static source checks PASS. Full app template safety suite, Angular build, full frontend tests and browser/device behavior NOT RUN.
- Remaining state audit: global banners, field-level validation, permission-denied guidance, server-confirmed success, and journey-specific recovery. Do not convert a failed request into success or alter API/financial behavior.

## T18 — Expense form accessibility follow-up — 2026-11-06

- Continued on the existing single-writer branch `master/t18-chat-mobile-ux-20261106`; no second branch or PR was created.
- Added bilingual field-level validation feedback for expense category, description, amount and date/time. Invalid controls expose `aria-invalid` and reference their localized message with `aria-describedby`; messages are announced through a polite live region.
- The submit action remains available when the form is invalid so Angular can mark the form submitted and reveal feedback. The existing `expenseForm.valid && createExpense()` guard remains in place; invalid data is not sent.
- Preserved current backend-aligned constraints: description max 500, amount greater than zero with two-decimal step, vendor max 160, reference max 128, required category and date/time. No API, payload, currency, financial or persistence behavior changed.
- Added a focused source regression test in `frontend/src/app/expense-ui.spec.ts` and presentation styling in `frontend/src/styles.css`.
- Commits: `6a5d167d838d2697aff36ad50697fbebda7c01dc` (template), `679fb8d6b20ee635ea9d13a1c0ac6d9b70bc1531` (regression test), `8a5e5fa9644712bbd6b5e549f371704539601fd1` (styles).
- Readback/source assertions: **7/7 PASS**. Exact-head status contexts are empty because commits use `[skip ci]`; this is **NOT** a green CI result. The focused Node test, full frontend test suite, Angular template/build, browser/device, RTL/LTR and screen-reader acceptance remain **NOT RUN**.
- No CI trigger/retry, PR, merge, deployment, backend/API/schema, database, migration or production change.
- Next: continue the P0 interaction-state and responsive/RTL source audit, then pursue authorized local/browser validation. Keep merge blocked until the exact candidate has required passing validation and maintainer review.

## T18 — Workspace context and RTL/LTR shell follow-up — 2026-11-06

- Continued on the same T18 implementation branch; no branch or PR duplication.
- Workspace context: the current workspace bar is now a named region; the current business name is a polite live region, and the workspace selector describes that current business. Selection still calls the existing `switchBusiness($event)` path; no tenant authorization or switching semantics changed.
- RTL/LTR shell: replaced physical left/right positioning for the sidebar/main offset and key inline alignment with logical CSS properties. The sidebar and content offset now follow `inline-end`; navigation text, active marker, hero mark, user chat alignment, and supporting inline spacing follow logical direction. Removed redundant English-only physical overrides for those shared shell elements.
- Added source regression coverage for workspace-context announcements and logical RTL/LTR layout.
- Commits: `f21206eaf8477d90a240447eccfed45760e30a68` (workspace semantics), `f571f9c417adf30ee798b908ca57b8ae7f911660` (workspace test), `1b07c147edd4572299b62da71e02e378639648b1` (logical shell CSS), `b4e09c7f441eb9f74b87bf9a361585b6c9b5fb35` (RTL/LTR regression test).
- Readback/static source assertions: **PASS** for workspace region/name/description, logical sidebar/content positioning, start-aligned nav text, logical active marker, logical chat alignment and removal of the corresponding physical English overrides. This is source inspection, not execution of the Node test suite or browser rendering.
- Exact-head status contexts remain empty due to `[skip ci]`; full frontend tests, Angular template/build, 360/390/tablet browser checks, RTL/LTR visual review, keyboard/screen-reader and Android PWA acceptance remain **NOT RUN**.
- No CI trigger/retry, PR, merge, deployment, backend/API/schema, database, migration or production change.
- Next: continue the remaining P0 interaction-state and responsive/accessibility audit. Merge remains gated on exact-candidate validation and maintainer review; do not bypass the CircleCI freeze or missing browser/device evidence.

## T18 — Responsive RTL refinement — 2026-11-06

- Continued the same T18 branch and preserved the four-slot mobile dock and existing More navigation contract.
- Release-guide lists now use logical inline padding instead of a language-specific physical left/right override.
- The mobile dock active item no longer inherits the desktop inline-start border marker; the dock retains its own active treatment while the More-menu destination keeps its logical inline-start marker.
- Added source regression coverage for both responsive cases.
- Commits: `b573476fd886241721cb2af6b446255b580da82c` (responsive RTL CSS), `edc5ff6a1fad8f91cad007c2a89f207b04787761` (regression test).
- Static readback assertions PASS for logical list padding, removal of the English-only physical override, mobile dock marker reset and preservation of the More-menu marker. Browser visual validation remains **NOT RUN**.
- Full frontend tests, Angular template/build, viewport/device, keyboard/screen-reader and Android PWA acceptance remain **NOT RUN**. No CI trigger/retry, PR, merge, deployment, backend/API/database or production change.
- Next: complete source-only interaction-state/accessibility review, then seek permitted local/browser validation. Merge remains gated on required exact-head evidence and maintainer review.

## T18 — Shared feedback accessibility regression guard — 2026-11-06

- Extended the app template-safety suite to read the shared `AbaStateMessageComponent` source and assert its semantic feedback contract: errors use alert semantics, loading/success use polite live announcements, action controls remain buttons with caller-provided disabled state, and the spinner respects reduced-motion preferences.
- Existing application behavior is unchanged; this adds regression coverage for the shared feedback component already used across workspace loading, empty, error and success states.
- Commit: `7c181e143ecd232ac972db2e41decf91d813931a`.
- Static source checks confirm the expected role/live-region/action/reduced-motion expressions are present. The Node test suite itself remains **NOT RUN**.
- Exact-head CI status, full frontend suite, Angular build/template compilation, browser/device/keyboard/screen-reader, RTL/LTR and Android PWA acceptance remain **NOT RUN**. No CI trigger/retry, PR, merge or deployment.
- Next: finish source-only acceptance review and obtain authorized local/browser evidence; keep merge blocked until required gates are satisfied.

## T18 — Focus indicator and semantic color contrast — 2026-11-06

- Increased `--aba-color-focus-ring` from `#93c5fd` to `#2563eb`; updated the app-shell and shared feedback component fallback values to match. Focus indicators now exceed 3:1 against both the white surface and page background in the token calculation.
- Added a design-token regression test that calculates WCAG contrast ratios for the semantic text/status palette (minimum 4.5:1) and focus indicator (minimum 3:1).
- Verified from the current checked-in token values: all tested text pairs PASS (lowest 4.76:1); focus indicator is 5.17:1 on white and 4.82:1 on page background.
- Commits: `733a490ceadd738e8784926ae779a2d4a8a10c95` (focus token), `b06ec748bc283ba00a2f4430fb0dd34d6d35aa38` (contrast test), `ae17a4838b75d6e19cdf123088921396791d4f67` (app fallback), `cccfcb08fac78808cb0b49b0af7d36e269726af4` (shared feedback fallback), `70900ac62ae2f80ad44cf29b61b1dbf5c55804ba` (token parser/test alignment).
- Static token calculation and source readback PASS. The Node test itself remains **NOT RUN**; browser focus-ring visibility remains **NOT RUN**.
- No CI trigger/retry, PR, merge, deployment, backend/API/schema/database or production change.
- Next: complete the remaining source-level responsive/accessibility review and secure authorized test/browser evidence before review/merge.

## T18 — Contrast regression parser correction — 2026-11-06

- Corrected the design-token test's CSS declaration parser to accept the semicolon at the end of a CSS custom-property declaration. The first parser draft would not have matched the actual token lines; this correction is included before any test-pass claim.
- A direct parser check against `--aba-color-focus-ring: #2563eb;` now extracts `#2563eb` successfully.
- Commit: `071db36ec0a35498716294da7c245ff526c5e31a`.
- Static calculation from the checked-in tokens: all 13 semantic text/status pairs meet 4.5:1 (minimum 4.76:1); focus indicator meets 3:1 (5.17:1 on surface, 4.82:1 on page). This calculation is not execution of the committed Node test.
- Repository Node tests, Angular build/template compilation, browser/device focus visibility, screen-reader and RTL/LTR visual acceptance remain **NOT RUN**. Exact-head GitHub status contexts remain empty due to `[skip ci]`; CircleCI remains frozen. No CI trigger/retry, PR, merge or deployment.
- Next: final source/diff review, then obtain an authorized runner/browser and required exact-head checks before opening a PR or attempting merge.

## T18 — Expense validation test precision — 2026-11-06

- Strengthened `frontend/src/app/expense-ui.spec.ts` to assert the exact `aria-invalid` and `aria-describedby` expression for each of the four expense controls, the corresponding message IDs, and every Arabic/English validation message.
- Existing submit guard and backend-aligned limits remain asserted. This is test coverage only; runtime behavior is unchanged.
- Commit: `4465b0ee34eafa1ca3a193357fcac8bfeba63778`.
- Source readback confirms the four control-to-message associations and bilingual copy are present. The test itself remains **NOT RUN**.

## T18 — Remaining critical forms: notifications, suppliers, purchasing, recurring, reports and chat — 2026-11-06

- Notification form: added field-level localized validation for type/title/body; preserved scheduled time as optional and existing title/body max lengths.
- Supplier form: added an Angular form validity guard and accessible validation for required supplier name and optional email format. Email, phone, address remain optional; existing 160/254/32/500 character limits are unchanged.
- Purchase order form: added a form validity guard and field-linked errors for order number, supplier, product, quantity and unit cost. Preserved existing constraints exactly (64 chars, required supplier/product, quantity min 0.001 step 0.001, unit cost min 0 step 0.01). No receiving/stock behavior changed.
- Recurring schedule form: added field-linked errors for interval, next run and timezone; preserved customer as optional and existing interval 1–3650 / timezone max 64 constraints.
- Reports: custom profit/loss dates and receivables aging now use form-valid guards and localized field errors. Existing date-required rules remain unchanged; tax summary and audit filters remain optional.
- AI chat composer: added accessible name and localized feedback for empty/whitespace-only drafts; submit no longer disables the only path to reveal the error. `chatDraft.trim()` and the existing `sendChat()` guard still prevent empty requests.
- Reused a shared `.form-validation` presentation style; no API, database, authorization, financial, stock, recurring execution, notification delivery or payroll semantics changed.
- Commits: `66fc4af5c733f389f6709dd4f9fa7d2d468d11c2`, `0ff02a9f8604be80d3c017df0bb0fa00125a7e90`, `7556cf5b34da20869a334bbb2fb874042293222b`, `d12355bbc082c9bae9056aad24c22026688e85be`, `0b595cdbb6700085a9bbd0d7791eea9f46b2284e`, `e08273e07019ce9748bc7b76fffb6a7452680264`, `d9f89c6f1486f30ed487ac23cc30777fd2411107`, `14b8dc0d331c7ee94804fdca10287c109bfb62a1`, `a41436fbb32dc16d4d12013ab004e851604cacce`, and `76e5de7946c9c21a9be89f7e87ac06558cf2944e`.
- Source audit: **16/16 forms inventoried**; all required forms have validity guards; optional tax/audit filters remain optional; **33/33** dynamic error-description references resolve to existing field-message IDs; **33/33** error messages have field associations; no duplicate test names; all targeted regression test source blocks are present.
- These are source-level assertions only. Node tests, Angular template/build, browser/device, keyboard/screen-reader, authenticated OWNER/STAFF/two-tenant and PWA acceptance remain **NOT RUN**. Exact-head GitHub status remains empty due to `[skip ci]`; CircleCI remains frozen. No PR, merge, deployment, CI trigger/retry or production change.
- Next: final diff/security review and authorized validation. Keep the existing T18 branch; do not create a new branch before a gated merge.

## T18 — Remove duplicated build metadata — 2026-11-06

- Removed the second UI/API version and build-time card from the page heading. The single workspace-release metadata region remains beside the workspace context/switcher and adapts to the mobile workspace bar.
- Removed the now-unused duplicate card styles and mobile overrides. Startup splash release information remains a separate loading state, not a second persistent shell card.
- Added a regression test requiring the workspace release region and preventing the page-header duplicate.
- Commits: `8323daf42c7e1d0d65a0fd8366e1baa85c2dfaba` (template/CSS) and `6b36381188fcfc948cee6e3e5a22f2682878519b` (test).
- Source readback confirms one persistent release metadata block in the workspace bar and no `.workspace-build-card` markup or CSS. Visual spacing still requires browser validation (**NOT RUN**).

## T18 — Prevent cross-module operations error leakage — 2026-11-06

- Added `operationsErrorTab` so load/action errors are associated with the module that produced them (notifications, suppliers, purchases or recurring schedules).
- Scoped each module's error banner to its matching tab; load starts, action starts, successful actions and workspace reset clear the scope. Validation errors for purchase and recurring schedules also set their module scope.
- Existing success/warning messages were already tab-scoped and remain unchanged. API error mapping and retry behavior are unchanged.
- Added a regression test for error scope assignment and view conditions.
- Commits: `f079cdc1ef209a701feba5730c194e3ff091fe4e` (state/template) and `1aa07c19fc412816662a518161bd3b715c5baf69` (test).
- Static source readback PASS for all four module guards and reset paths. Runtime test remains **NOT RUN**.

## T18 — Notification default option consistency — 2026-11-06

- Corrected the notification category option from `businesses` to `business`, matching the component's existing default and payload fallback. This prevents the required select from starting with a value that has no matching option.
- Confirmed the backend `NotificationInput.kind` accepts a non-empty string (max 40); no backend enum or payload semantics were changed.
- Added a regression assertion for the default value/option match.
- Commits: `5f7953087efea197fb9900411b6064424fb998d1` (template) and `87325cedb7a3feeec698127160dd0df3aeaeec67` (test).
- Source readback PASS; Angular template and runtime selection behavior remain **NOT RUN**.

## T18 — Focus Home dashboard on key workspace shortcuts — 2026-11-06

- Replaced the Home page's all-19-destination launcher with five concise quick-access links: Invoices, Customers, Products & Services, Expenses and Reports. This removes the redundant Overview self-link and reduces duplication with the complete desktop/mobile navigation.
- Added the pure selectHomeQuickAccessModules selector and HOME_QUICK_ACCESS_TABS order in frontend/src/app/workspace-module-catalog.ts. The selector receives the already role-filtered homeModuleCards, preserves the existing canAccessTab visibility policy, returns only destinations present in that accessible set, uses stable product-defined order and does not mutate the input.
- The remaining authorized destinations stay available through the existing desktop sidebar and grouped mobile More navigation. No routes, roles, permissions, API contracts, business/financial behavior or backend code changed.
- The Home section now uses bilingual “Quick access / الوصول السريع” copy and focused component-source and selector regression specs, including exact five-item ordering, role-filtered subset behavior and input immutability.
- Commits: 7d68e2badc4c9bf9f22204bfa6e4651d22a96fdf (selector), 87606534c173b390bb0d4354afbb42a6c64ca5f0 (component), 08ab49c9f18c47b51afcad8f1bb98f0d478c6a8c (component test), 9144018582023b1b65dbad4ce2580478acdd549a (selector tests).
- Exact-blob source readback: selector/helper, component delegation, template loop/title/count and regression test presence PASS; no duplicate test names; all 33 dynamic aria-describedby targets still resolve. This is static readback, not execution.
- Node frontend tests, Angular template/production build, browser/device, rendered 360/390/412px RTL/LTR, keyboard/screen-reader and authenticated OWNER/STAFF/two-tenant acceptance remain NOT RUN. Desktop Commander device is OFFLINE; CircleCI trigger/retry freeze remains active and exact-head check-runs/status contexts are empty. No PR, merge, deployment, CI trigger/retry, API/DB/schema/migration or production change.
- Next: continue source-level P1 Home/shared-shell review and exact-diff security review on this same branch. Merge remains gated; do not create a new branch until a normal authorized merge is verified.

## T18 — Mobile Home KPI hierarchy — 2026-11-06

- Aligned the Home dashboard's responsive KPI layout with the accepted P1 Home handoff: four existing API-backed metric cards remain a single desktop row, two columns at tablet widths, and one column at phone widths up to 760px.
- This avoids compressing currency totals and labels into two narrow cards at 360/390px. No metric, source, date basis, currency grouping, count or financial definition changed.
- Added a source regression assertion for desktop four-column, tablet two-column and mobile single-column breakpoints.
- Commits: cb2fc9b7871dcbe027061900b73f46e64f4ce0ea (responsive CSS) and 81e1126a87e518c0a670c60181061ab639eb81d7 (test).
- Exact-source readback confirms the final mobile override is last in component styles and preserves the four dashboard response groups. This is static evidence only; rendered 360/390/412px RTL/LTR checks remain NOT RUN.
- No chart, recent-activity feed, pending-work counter or attention panel was invented because no supporting current dashboard data source was verified. No backend/API/DB, financial semantics, permission or deployment changes.

## T18 — Shared quick-access focus fallback and source audit — 2026-11-06

- Aligned the reusable quick-access card's fallback keyboard-focus color with the semantic focus token (#2563eb), matching the shared focus treatment when token styles are unavailable. Existing RTL arrow mirroring and reduced-motion behavior remain intact.
- Added a source regression test for the focus fallback and RTL direction behavior.
- Commits: a60488feefe202e198857f603dcf8784b41c4564 (shared component) and 15485707be0e4e8fb08306283c33408f6f074858 (test).
- Exact-source audit at implementation/test head 15485707be0e4e8fb08306283c33408f6f074858: 16 forms inventoried; all 14 forms containing required controls have validity guards; the tax/audit report filters remain optional; 34/34 dynamic aria-describedby targets resolve to existing IDs; 119 source-level test declarations across five frontend spec files with no duplicate test names. Quick-access selector, mobile single-column KPI rule and focus fallback assertions are present.
- These are static readback assertions only. The 119 tests have NOT been executed; Angular template/production build, browser/device, rendered RTL/LTR, keyboard/screen-reader and authenticated OWNER/STAFF/two-tenant checks remain NOT RUN.
- Exact branch-head GitHub status contexts and check-runs remain empty. CircleCI trigger/retry freeze remains active. No PR, merge, deployment, CI trigger/retry, API/DB/schema/migration or production change.
- Next: reconcile the latest UX/T18 Notion handoff, continue the remaining source/diff review, and keep merge/new-branch sequencing gated until exact-head CircleCI validation is explicitly allowed and passes.


## T18 — Bilingual AI composer placeholder — 2026-11-06

- Source review found the AI chat textarea retained Arabic placeholder text when the app was switched to English, while its accessible name and surrounding interface were bilingual.
- Localized the existing placeholder through the component's established `t(ar, en)` helper. No chat request, validation, API, permission, workspace or business behavior changed.
- Added a source regression assertion for the bilingual binding and to prevent the Arabic-only literal placeholder from returning.
- Commits: `4a61657ebe793af484f9b4bee8faba36d7fea00e` (template fix), `a13d849ad737b69cd48242d056b4eff1e0a72f98` (regression assertion), and `abcea70a17d0add016c5f01e420710b8650d765c` (corrected the source-test regex matcher after readback).
- Source/test implementation head after matcher correction: `abcea70a17d0add016c5f01e420710b8650d765c`; subsequent ledger updates are documentation-only and use `[skip ci]`.
- Static source/diff audit on the 15-file candidate: 19 unique destinations, five More groups, five Home shortcuts, 16 forms (14 required-field guards; tax/audit filters optional), 93 semantic tokens with 72 referenced and zero missing, 36 `aria-describedby` bindings (34 fixed IDs plus two indexed invoice-line ID pairs), and two `visualViewport` listeners each added/removed. Five frontend spec files contain 121 `test()` declarations (120 named, no duplicate names). A limited common private-key/token/credential-URL pattern scan found no matches. These are source-level checks only; all 121 tests remain **NOT RUN**. Angular template/production build, browser RTL/LTR, keyboard, screen-reader and Android PWA checks remain **NOT RUN**. No CI was triggered or retried.
- No PR, merge, deployment, backend/API/database/schema/migration, financial semantics or payroll changes.
- Next: continue the remaining source/diff review and obtain an authorized runner/browser plus exact-candidate CircleCI validation before PR/merge.


## T18 — Localized accessible region names — 2026-11-06

- Source review found three English-only static accessible names in Arabic mode: customer CSV import region, product CSV import region, and invoice totals preview.
- Replaced them with the existing bilingual `t(ar, en)` binding; visible UI, CSV behavior, invoice calculations and API contracts are unchanged.
- Added a source regression assertion for all three localized accessible names and prevention of the old static English-only labels.
- Commits: `4da110d5ce020a83b84f30c9eb25245132d93f5f` (template fix) and `302d68af34674d00d1892b935d3b16f89c58549b` (regression assertion).
- Exact source readback confirms all three bindings and the regression assertion. Across the five frontend spec files, 122 `test()` declarations are present (121 named, no duplicate names); all remain **NOT RUN**. No CI trigger/retry was issued.
- No PR, merge, deployment, backend/API/database/schema/migration, financial semantics or payroll changes.
- Next: continue exact-diff source review; obtain an authorized runner/browser and explicit resolution for the CircleCI freeze before normal PR validation/merge.


## T18 — Owner decision: CircleCI freeze lifted — 2026-11-06

- The repository owner explicitly instructed: “شيل الفريز خالص وكمل شغل” (lift the CircleCI freeze completely and continue).
- This is the effective owner decision lifting the previous CircleCI run/retry restriction recorded in the earlier T18 checkpoints. The historical freeze notes remain as history; they are superseded by this entry and must not be treated as active.
- CircleCI remains the sole approved CI provider under `AGENTS.md` and `.circleci/config.yml`. GitHub Actions, GitLab CI, Semaphore and TinyFish are not substitutes. No branch protection, required check, maintainer review or merge gate is waived.
- Authorized next action: allow the normal CircleCI pipeline to run for the current T18 candidate and retry failed CircleCI jobs only when a failure is observed and the retry is appropriate. Record results against the exact SHA.
- Current implementation candidate before this decision record: `dfd9cabd1d9239628c721614d3b69c7bc06c2fc5`. This decision commit changes the task ledger only; it does not change application behavior.
- Frontend tests, Angular build and browser/device acceptance remain **NOT RUN** until actual provider results or authorized device evidence are observed.
- Merge remains subject to a normal PR, exact-head required checks, maintainer diff review and owner merge authorization. Production deployment remains separately unauthorized.


## T18 — Mobile chat UX / exact-head validation checkpoint — 2026-11-06

- Owner explicitly lifted the prior CircleCI freeze on 2026-11-06. The owner decision is recorded above; CircleCI remains the sole approved validation provider.
- PR #346: https://github.com/AbdullahOmaar/ai-business-assistant/pull/346
- Branch: `master/t18-chat-mobile-ux-20261106`; candidate before this ledger update: `78f9a51318055baaa15b3abae9329cffd86f38ae`; base main: `e5a765083860a9141f2f2fe366858234873120e9` (236 ahead / 0 behind at this checkpoint; 23 changed files).
- CircleCI `verify-all-changes` on candidate `78f9a51318055baaa15b3abae9329cffd86f38ae`: all six substantive jobs plus `all-checks-passed` **7/7 SUCCESS**. Job numbers: backend-accounting 13537; frontend-browser-smoke 13538; frontend-unit-tests 13539; backend-container 13540; frontend-production-build 13541; frontend-dependency-audit 13542; aggregate all-checks-passed succeeded in workflow `a269109b-dd65-4c6d-be17-f5ab76ed3734`.
- Playwright browser smoke: all 16 tests passed, including `mobile-chat.spec.ts` (Pixel 7 Chromium emulation). The mobile chat scenario verifies empty/loading/error/retry/response, authenticated Bearer context, and composer visibility at 360x800 and reduced viewport 360x420 with the dock non-interactive.
- Earlier failures were diagnosed and fixed: stale source assertions were aligned with the current tenant-snapshot/CSS-token/print-snapshot implementation; Angular build's missing `isCurrentTenantRequest` import was fixed with a regression assertion; browser smoke's duplicate `getByText('Demo Retail')` locator was replaced by unique `#workspace-current-name` and the test was moved to Pixel 7 emulation.
- Diagnostic GitHub Actions on candidate `78f9a513...` also completed: 199/199 frontend Node tests, Angular production build, backend pytest and PostgreSQL migration validation succeeded. These are supplemental diagnostics only, not the approved release gate.
- Build warning remains: initial bundle 807.63 kB, 107.63 kB over the 700 kB warning budget; Angular NG8107 optional-chain warnings remain. Do not raise the budget to hide this; record as a follow-up optimization.
- SemaphoreCI still reports failure but is retired/non-authoritative per the project operating record; it is not a release gate and no replacement CI was used.
- Maintainer source review was recorded as PR COMMENT review 5807689593 on an earlier candidate; refresh the review on the final post-ledger SHA before merge. Physical Android keyboard/screen-reader testing remains **NOT RUN**; Pixel 7 is browser emulation only. Figma visual review remains blocked by View-only access.
- No backend/API/schema/migration, financial posting semantics, payroll, or production data changes. Production deployment remains separately unauthorized.
- This ledger-only commit changes the PR head; all required CircleCI jobs must be revalidated on the new exact SHA before merge.


## T18 — UI/UX hardening continuation — 2026-11-07

**Status: IN_PROGRESS / parent T18 remains PARTIALLY COMPLETE. Owner: Project Master. Single active branch: `master/t18-uiux-hardening-20261107`. Base: `8f2e326fce39fe45f4aebe0f1820576e45b75483`.**

### Current-main reconciliation
- The prior T18 branch `master/t18-chat-mobile-ux-20261106` was integrated by PR #346 (merge commit `c5fe115daa72e92b4f814ee502405225e1b3dc79`). It is not an active branch; GitHub branch inventory currently contains only `main`, and open PR inventory is empty.
- Current main is `8f2e326fce39fe45f4aebe0f1820576e45b75483` after PR #347. PR #346's shared UI foundations, 19-destination role-filtered catalogue, five Home shortcuts, shared state components, mobile More navigation, localized form validation and Pixel 7 emulated chat smoke are already integrated; do not recreate them.
- Latest exact-main CircleCI status on `8f2e326...`: frontend-unit-tests, frontend-dependency-audit, frontend-production-build, frontend-browser-smoke, backend-accounting, backend-container and aggregate all-checks-passed are SUCCESS. Semaphore failure is retired/non-authoritative. Vercel deployments created for the docs-only PR #347 were canceled by Ignore Build Step; no new production deployment or live UI acceptance is claimed.
- Last observed T18 frontend build warning (PR #346 candidate): initial bundle 807.63 kB against 700 kB warning budget; Angular NG8107 optional-chain warnings. Do not raise the budget. Confirm diagnostics on the current candidate before changing code.
- Remaining external acceptance: physical Android keyboard/screen-reader testing NOT RUN; Figma visual review BLOCKED by View-only access. Pixel 7 Playwright emulation is not physical-device evidence.

### Single-branch execution checklist
1. **P0 — Reduce initial bundle safely:** inspect current lazy boundaries and build diagnostics; defer heavy role-gated UI that is only needed after navigation; preserve OWNER-only payroll and platform-admin access; add regression coverage; measure actual initial bundle after build.
2. **P0 — Resolve Angular NG8107:** capture exact current compiler diagnostics; correct only template optional-chains proven unnecessary by strict template types; preserve null-safe behavior where values are genuinely nullable; add focused source/template regression coverage.
3. **P1 — 19-route UX audit:** reconcile current route catalogue with rendered shell and page templates; review navigation, hierarchy, forms, filters, tables, action feedback, empty/error/retry and permission-denied states. No new routes or unsupported capabilities.
4. **P1 — Responsive and bilingual acceptance:** cover 360/390/412px, tablet and desktop; Arabic RTL and English LTR; focus restoration, keyboard navigation, touch targets, safe areas and text scaling. Add automated browser coverage where feasible.
5. **P1 — Critical journeys:** verify current documented journeys for OWNER, STAFF, denied access and workspace switching in a synthetic/non-production context. No production test writes.
6. **Gates — Physical device and Figma:** keep Android physical keyboard/screen-reader and Figma visual review explicitly NOT RUN/BLOCKED until device access and appropriate Figma permissions are available. Continue all independent source/test work meanwhile.
7. **Final verification:** run frontend unit tests, production build, dependency audit and browser smoke through approved CircleCI on the exact candidate SHA; review full diff; update this ledger and T18 Notion evidence. No merge or production deployment without separate authorization.

### Initial implementation target
- Current `app.component.ts` eagerly imports `EmployeePayrollComponent` and renders it only when the OWNER selects Employees. Evaluate Angular `@defer` for this isolated view to move it out of the initial bundle; preserve the existing role guard and provide an accessible localized loading placeholder.
- Existing Platform Admin is already in an `@defer` block. Do not regress its lazy boundary.
- No backend/API/database/schema/migration, financial semantics, payroll rules, authorization policy, production data or deployment changes are in scope.
- Initial branch creation and task registration are not implementation completion. Keep T18 PARTIALLY COMPLETE until every applicable criterion has evidence.

## T18 UI/UX engineering checkpoint — 2026-11-07

- Active branch: `master/t18-uiux-hardening-20261107`; draft PR #348; base main `8f2e326fce39fe45f4aebe0f1820576e45b75483`; checkpoint head `7f347ee0991ec2af15ba6e7211fb20bb412e8ada` (43 ahead / 0 behind at readback).
- Implemented on this single branch: role-filtered full Home module directory plus five shortcuts; dashboard loading/error/empty states; accessible shared confirmation dialog for invoice void and PO receipt; explicit preliminary-report, incurred-expense and in-app payroll-payout wording; local search across payments, expenses, suppliers, purchase orders, recurring schedules and notifications; Arabic/English filter labels; workspace-switch search reset; prior mobile navigation/access and lazy-loading fixes retained.
- Source/test inventory: `docs/UX_NESTED_SURFACE_INVENTORY.md`.
- Exact-head CI at checkpoint: CircleCI frontend unit tests, production build, dependency audit, backend container and backend accounting SUCCESS; frontend browser smoke PENDING. GitHub Actions backend/frontend and dependency security scan SUCCESS. Semaphore remains retired/non-authoritative.
- No merge, production deployment, API/backend/schema/migration or financial-rule change.
- Remaining gates: finish CircleCI browser smoke; authenticated synthetic OWNER/STAFF/second-tenant/non-member journeys; Android Chrome/PWA keyboard/safe-area/RTL/LTR and screen-reader acceptance; Figma visual review remains BLOCKED by View-only access. UX-06 duplicate version metadata awaits rendered evidence. Phase 2/3 design work remains gated.
- Next action: obtain/inspect the exact CircleCI browser-smoke failure and fix it on this branch; meanwhile continue route-by-route nested-surface source audit and prepare the authorized authenticated/device test plan. Do not merge or deploy without separate authorization.


## T18 continuation — OWNER-only opening-stock UX alignment — 2026-11-07

- **Work package:** T18 — MVP Frontend, Mobile & Arabic RTL UX. Existing branch only: `master/t18-uiux-hardening-20261107`; existing PR #348 remains OPEN / DRAFT / UNMERGED.
- **Source implementation commit:** `31d49daf7ff382a8cf065a9c11ed6eeebab83f54` (parent `1ad820d9fcd1d306772fd99f34c6be2a67020d1a`).
- **Implemented:** positive opening-stock input is shown only to OWNER; STAFF can create a stock-tracked product with zero opening stock; product payload forces zero for non-owners even if stale component state exists; the OWNER-only quantity resets on workspace/role context change. No API permission or stock rule was changed.
- **Files in implementation commit:** `frontend/src/app/app.component.ts`, `frontend/src/app/app.component-template-safety.spec.ts`, `docs/UX_NESTED_SURFACE_INVENTORY.md`.
- **Regression coverage:** test authored for OWNER-only input, STAFF fallback payload and workspace reset. The test file was read back from GitHub and its reset-method boundary assertion was corrected in this continuation.
- **Exact-head quality:** all frontend Node tests, Angular template/production build, browser smoke and dependency audit are **NOT RUN** on the new candidate. The previous head `1ad820d9...` had five CircleCI checks SUCCESS and `frontend-browser-smoke` FAILURE; none of those statuses transfer to a new SHA. The source commit used `[skip ci]`; no CircleCI trigger/retry or replacement CI was used. The browser-smoke job output remains inaccessible; root cause UNKNOWN.
- **Review/delivery:** source/test/docs readback only; PR remains draft. No merge, deployment, API/backend/database/schema/migration, stock ledger, financial/payroll semantics or production data changes.
- **Next action:** retrieve the existing CircleCI browser-smoke failure details through authorized CircleCI access, then run the approved exact-head validation when the no-trigger freeze is explicitly lifted; continue the remaining responsive/RTL/LTR and role/tenant UX source review meanwhile.


## T18 — STAFF stock-tracked product browser regression authored — 2026-11-07

- On the same active branch and PR #348, extended `frontend/e2e/mobile-chat.spec.ts` to assert STAFF can open Products, enable stock tracking, cannot see a positive opening-stock input, and submits a zero opening-stock payload when creating a product.
- The Playwright scenario mocks Firebase and the business API; no production or real workspace writes are possible from this test path.
- Updated `docs/UX_NESTED_SURFACE_INVENTORY.md` with the authored browser coverage.
- **NOT RUN:** Playwright/CircleCI on the candidate; browser regression must not be described as passing. The exact-head status read on parent `4d308bab3a64dcb9e8e8de19d952d40aa5c0dc15` returned zero status contexts. No CI was triggered/retried.


## T18 — Purchase-order receipt affordance aligned with current backend lifecycle — 2026-11-07

- **Finding:** the Angular template exposed OWNER "Receive remaining" for any order with remaining quantity, including drafts. Current main backend `backend/app/operations.py` rejects receipt unless status is `approved` or `partially_received`.
- **UI change:** the button is now visible only for OWNER + approved/partially-received + remaining quantities. Draft orders with remaining quantity show a localized explanation that receiving is unavailable until approval.
- **Safety:** dialog-opening and confirmation handlers re-check the same eligibility predicate. No approval UI was invented; no API/backend, stock or business lifecycle rule changed.
- **Regression coverage authored:** source test asserts both allowed statuses, remaining quantity, draft explanatory copy, template eligibility and handler guards.
- **Validation:** source read/write assertions only; repository tests and build **NOT RUN**. No CI trigger/retry; commit uses `[skip ci]`. Current candidate remains draft PR #348, unmerged and undeployed.


## UX inventory structure tidy-up — 2026-11-07

- Consolidated the purchase-order receipt state acceptance into the existing `Purchase receipt confirmation` row in `docs/UX_NESTED_SURFACE_INVENTORY.md`; removed the temporary standalone table row appended during the fix.
- No application behavior changed in this documentation checkpoint.
- Repository tests/build remain NOT RUN; no CI trigger/retry. PR #348 remains OPEN / DRAFT / UNMERGED.


## T18 exact branch evidence refresh — 2026-11-07

- **Source baseline refreshed:** `17594661bb6214db81b5fb696e6245d1f0d1aac1` on `master/t18-uiux-hardening-20261107`; PR #348 is OPEN / DRAFT / UNMERGED, with 20 changed files and 53 commits at this readback. Branch inventory contains only `main` and this active work branch.
- **UI outcomes in this branch:** OWNER-only positive opening-stock input with STAFF zero-quantity fallback; Receive remaining is limited to OWNER orders in `approved` / `partially_received` states with remaining quantities, while drafts show localized explanation. Neither change alters backend authorization or domain rules.
- **Authored regression coverage:** `app.component-template-safety.spec.ts` includes source-level checks for both UI contracts; `mobile-chat.spec.ts` includes a mocked STAFF create-product Playwright scenario asserting `opening_quantity: "0"`.
- **Exact-head quality:** current combined status returned zero contexts (NOT PASS). Frontend Node tests, Angular production build, dependency audit and Playwright are **NOT RUN** on this source baseline. No CircleCI trigger/retry or replacement CI was used; documentation/source commits use `[skip ci]`.
- **Historical failure:** CircleCI `frontend-browser-smoke` failed on previous head `1ad820d9fcd1d306772fd99f34c6be2a67020d1a`; five other CircleCI jobs were SUCCESS on that old SHA. Failing output is inaccessible, so root cause remains UNKNOWN. Do not transfer old results to current head.
- **Delivery:** maintainer review submissions are empty; no merge, deployment, production data or database operations performed. T18 remains IN_PROGRESS / PARTIALLY COMPLETE.
- **Remaining:** responsive rendered checks, RTL/LTR visual acceptance, authenticated OWNER/STAFF/two-tenant journeys, keyboard/screen-reader and physical Android/PWA remain NOT RUN/BLOCKED; Figma visual review remains blocked by View-only access.


## T18 — membership-role reset assertion added — 2026-11-07

- Expanded the product opening-stock regression to assert `loadBusinesses()` detects `business.role` changes and clears workspace-local form state, in addition to checking the reset itself and the non-owner zero payload.
- This is test/documentation coverage for existing behavior; no additional app behavior changed.
- Test remains **NOT RUN**; commit uses `[skip ci]`, and no CI trigger/retry was issued.


## T18 — mobile keyboard visibility assertion corrected — 2026-11-07

- Source review found the mobile chat Playwright scenario compared the send button against `window.innerHeight`, which includes the simulated keyboard-covered region. That could pass even if the composer was hidden behind the Android keyboard.
- Updated the same scenario to assert both send button and textarea remain above the actual `visualViewport` bottom. The application already positions the sticky composer using the measured keyboard inset; no runtime behavior changed.
- **Validation:** test source updated and readback pending; Playwright and CI **NOT RUN**. No CI trigger/retry; commit uses `[skip ci]`.


## T18 — bilingual invoice / purchase-order status UX — 2026-11-07

- Route-level source audit found invoice search did not include the localized invoice status already shown in the list; purchase-order list rendered raw status codes (`partially_received`, etc.) and search could not match Arabic labels.
- Added optional status-label search callbacks to `filterInvoices()` and `filterPurchaseOrders()`; wired the current localized invoice/PO label into search. Added Arabic/English labels for the five statuses constrained by the current backend PurchaseOrder model and used the label in the purchase-order row.
- Added Arabic filter regression assertions and a source/template assertion for the localized PO label.
- **Validation:** source changes/tests readback only; frontend Node tests, Angular build and Playwright **NOT RUN**. No CI trigger/retry; commit uses `[skip ci]`.
- No domain behavior or backend/API/database/schema/migration/financial/payroll behavior changed.


## T18 — notification status localization — 2026-11-07

- Extended the bilingual status UX audit to Notifications: the row now displays localized labels for the four backend-constrained statuses (`pending`, `sent`, `failed`, `cancelled`), and local search includes the localized status label.
- Added Arabic search and template/source regression assertions.
- **Validation:** tests authored / NOT RUN; no CircleCI trigger/retry. No delivery semantics, API, backend, DB or schema changes.


## T18 — operational health status localization — 2026-11-07

- Source audit found the owner-only read-only Operational Health page displayed raw API status values `ok` and `degraded`. Added localized display labels (Healthy / سليم; Degraded / يحتاج مراجعة) while preserving the not-checked state.
- Added a source/template regression assertion. No API authorization or operational-health behavior changed.
- Test authored / **NOT RUN**; no CI trigger/retry; frontend-only.


## T18 — payment method label localization — 2026-11-07

- Source audit found the payment form already translated controlled method options, but saved payment rows displayed raw method codes and search only matched the API value.
- Added Arabic/English display labels for `cash`, `bank_transfer`, `card`, `wallet`, `other`; local search now also matches the localized label.
- Added Arabic search and template/source regression assertions. API payload values remain unchanged.
- Tests authored / **NOT RUN**; no CI trigger/retry; no financial/payment semantics changed.


## T18 — expense category localization — 2026-11-07

- Source audit found fixed expense category codes (General, Supplies, Rent, Utilities, Transport, Marketing, Payroll, Maintenance, Other) were displayed raw in saved rows despite bilingual create-form options.
- Added a localized category label for each current UI option; saved rows and local search now use the label while preserving the stored API category value.
- Added Arabic search and template/source regression assertions. No expense or cash-settlement semantics changed.
- Tests authored / **NOT RUN**; no CI trigger/retry.

## T18 — inventory row reconciliation — 2026-11-07

- Updated the existing nested-surface inventory rows for Payments/Expenses, Purchasing/Notifications and Reports/Operational Health to reflect the new localized display/search behavior.
- No application code changed in this documentation checkpoint; tests remain NOT RUN.


## T18 — preserve unknown status values in localized labels — 2026-11-07

- Hardened the localized PO, notification and operational-health status helpers: known backend values use bilingual labels, while unknown non-empty values remain visible as raw text for diagnosis instead of being hidden behind a generic label.
- Added source assertions for fallback behavior. No API/domain semantics changed.
- Tests authored / **NOT RUN**; no CI trigger/retry.


## T18 — assistant citation bilingual display — 2026-11-07

- Localized the assistant source-list heading and invoice/expense source-type labels for Arabic and English; expense citation category uses the same localized category helper as the Expenses list.
- Preserved unknown source types and source IDs. No assistant response or citation authorization semantics changed.
- Added source/template regression assertions; tests **NOT RUN**; no CI trigger/retry.


## T18 — AI assistant surface added to nested inventory — 2026-11-07

- Added the previously unlisted AI assistant route as a distinct row in the existing UX nested-surface inventory, documenting its empty/loading/error/retry behavior and bilingual source citation labels.
- No application behavior changed in this documentation checkpoint.


## T18 — inventory formatting correction — 2026-11-07

- Corrected the assistant surface row separator in `docs/UX_NESTED_SURFACE_INVENTORY.md` so it is a distinct Markdown table row.
- No application code changed. Tests NOT RUN.


## T18 — Home error recovery and notification kind parity — 2026-11-07

- Removed the duplicate Home-local error alert; the shared page-level error banner remains the single error/recovery announcement. Home empty state appears only when there is no error.
- Added the actual notification form kind `business` to the bilingual label map and retained `businesses` for legacy values.
- Updated the in-app feature catalogue to describe the current bilingual list/search labels; no release version or deployed release note was added.
- Added source and feature-guide regression assertions. Tests **NOT RUN**; no CI trigger/retry; commit uses `[skip ci]`. No backend/API/financial/payroll semantics changed.


## T18 — Customer Statement and Platform Admin audit labels — 2026-11-07

- Localized the three Customer Statement event types returned by the backend while preserving unknown future values.
- Extracted the existing workspace audit action/target map into a shared pure helper and reused it in Platform Admin activity audit; raw unknown action/target values remain visible unchanged.
- Updated the in-app feature guide and nested-surface inventory. No audit, balance, permission, API, backend or financial behavior changed.
- Tests authored / **NOT RUN**; no CI trigger/retry; commit uses `[skip ci]`.


## T18 — Customer Statement feature-guide parity — 2026-11-07

- Updated the existing Customers feature-guide detail to describe bilingual statement event labels, matching the current frontend implementation.
- Added a feature-guide source regression. **NOT RUN**; no CI trigger/retry; no release version bump.


## T18 — notification audit event localization — 2026-11-07

- Cross-checked backend AuditEvent writer literals and added bilingual labels for the existing `notification.queued` action and `notification` target in the shared audit label map.
- No event creation, queue delivery, API or backend behavior changed. Tests authored / **NOT RUN**; no CI trigger/retry; `[skip ci]`.


## T18 — complete current backend AuditEvent label coverage — 2026-11-07

- Cross-checked backend AuditEvent writer literals and added bilingual labels for membership role changes/removal, employee create/update, payroll create/update/approve/pay, and platform workspace activate/deactivate.
- Added matching target labels for membership, employee and payroll. Existing unknown-value fallback remains.
- No backend, payroll, membership, permission or financial semantics changed. Tests authored / **NOT RUN**; no CI trigger/retry; `[skip ci]`.


## T18 — shared Platform Admin role audit labels and exhaustive vocabulary test — 2026-11-07

- Replaced the role-audit action ternary with the shared bilingual audit helper and added explicit `platform.user_role.granted` / `platform.user_role.revoked` labels.
- Added exhaustive source-level unit coverage for all current backend audit action and target values (including membership, employee/payroll, notification and platform-admin events), while preserving unknown-value fallback.
- No audit storage, role-grant/revocation, authorization or backend behavior changed. Tests **NOT RUN**; no CI trigger/retry; `[skip ci]`.


## T18 exact-head evidence checkpoint — affa12e44737bf7cc51f28696350e3106a4469f6 — 2026-11-07

- **Branch / PR:** `master/t18-uiux-hardening-20261107` / PR #348 OPEN / DRAFT / UNMERGED; base main `8f2e326fce39fe45f4aebe0f1820576e45b75483`.
- **Source candidate:** `affa12e44737bf7cc51f28696350e3106a4469f6`; 72 commits ahead / 0 behind; 24 changed paths (frontend, tests and UX documentation only).
- **Latest UX coverage:** 19-destination role-filtered module catalogue; mobile More and chat keyboard viewport handling; OWNER-only opening stock and PO receipt; localized invoice, PO, notification, payment, expense and operational-health values/search; bilingual assistant citations; Customer Statement event types; shared audit labels covering all current backend AuditEvent and PlatformAdminAuditEvent action/target values; Home duplicate error announcement removed.
- **Static source review:** 16 forms; required controls carry accessible descriptions; form buttons have explicit types; no duplicate static IDs. These are source inspections, not rendered acceptance.
- **Authored tests:** source/component and filter tests for the listed behaviors, including exhaustive audit vocabulary and feature guide. **NOT RUN**.
- **Exact-head quality:** GitGuardian SUCCESS only; combined status zero contexts. Frontend Node tests, Angular build, dependency audit and Playwright **NOT RUN**. CI triggers/retries prohibited by current session instruction; no CI triggered.
- **Delivery:** all changed paths remain frontend/docs/TASKS. No backend/API/database/schema/migration, financial/payroll semantics, production data, merge or deployment. No Vercel preview for the branch.
- **Remaining:** rendered responsive and RTL/LTR checks; authenticated OWNER/STAFF/two-tenant journeys; keyboard/screen-reader and physical Android/PWA; exact-head test/build/browser/dependency evidence; review of any future backend event values. Keep PR Draft.


## T18 — exact workspace membership audit target — 2026-11-07

- Matched the membership audit target label to the backend's actual `business_membership` target type for role changes and removals.
- Added the emitted value to exhaustive bilingual target tests; generic membership alias retained for legacy values. Tests **NOT RUN**; no CI trigger/retry; `[skip ci]`.


## T18 exact source checkpoint — 39a24862637968145d7e93503db474771162c864 — 2026-11-07

- **Delivery:** existing branch `master/t18-uiux-hardening-20261107`, PR #348 OPEN / DRAFT / UNMERGED. No duplicate branch or PR.
- **Audit vocabulary cross-check:** compared all current backend AuditEvent and PlatformAdminAuditEvent action literals across operations, extended/core features, services, employee/payroll and platform-admin APIs. All 34 current action values and 17 emitted AuditEvent target types have bilingual mappings; unknown values retain raw fallback. Dedicated platform role history uses the same helper.
- **Customer Statement:** all three current backend event types have bilingual labels; balances and event values are unchanged.
- **Home:** shared page-level error/retry is the only dashboard failure alert; true-empty state is hidden while error exists.
- **Static source review:** 16 forms, required controls accessible, form buttons have explicit types, no duplicate static IDs. Not rendered/browser acceptance.
- **Tests:** source/filter/helper/feature-guide regression tests authored, including exhaustive audit action/target coverage. **NOT RUN**.
- **Exact-head quality:** GitGuardian Security Checks only; combined status zero contexts. Frontend tests, Angular build, dependency audit, Playwright **NOT RUN**. CI trigger/retry prohibited by current session instructions.
- **Scope:** frontend/docs/TASKS only; no backend/API/database/schema/migration, financial/payroll semantics, production data, merge or deployment. No Vercel preview.
- **Remaining:** run exact-head tests/build/browser/dependency validation when an authorized runner is available; responsive RTL/LTR, OWNER/STAFF/two-tenant, keyboard/screen-reader and physical Android/PWA acceptance. Keep PR Draft.


## T18 P0 — defer Firebase runtime SDK from initial bundle — 2026-11-07

- Replaced eager runtime imports of `@firebase/app` and `@firebase/auth` in `AuthService` with a cached dynamic-import promise invoked only after `runtime-config.json` validates.
- Firebase app/auth functions remain the same; sign-in, sign-up, observer, token and sign-out behavior is unchanged. Failed SDK chunk loading clears the promise so a later retry can re-attempt the import.
- Added source regression coverage for type-only imports, dynamic import boundaries, runtime-config ordering and retry reset.
- **Bundle impact is UNVERIFIED until Angular build runs.** No bundle budget was raised. Tests/build NOT RUN; no CI trigger/retry; `[skip ci]`.


## T18 P0 initial-bundle source checkpoint — 51542d513c97ff93c12dd5fa05183b9346c9a0c1 — 2026-11-07

- **Branch / PR:** `master/t18-uiux-hardening-20261107` / PR #348 OPEN / DRAFT / UNMERGED; 76 commits ahead / 0 behind; 26 changed paths.
- **Source change:** `AuthService` no longer has runtime static imports from `@firebase/app` or `@firebase/auth`. It uses a cached dynamic-import promise only after `runtime-config.json` validates; the promise resets on import failure. Auth observer, sign-in, sign-up, token and sign-out APIs are unchanged.
- **Regression:** added `auth-lazy-loading.spec.ts` to assert type-only imports, dynamic imports, config-before-SDK ordering and retry reset.
- **Bundle result:** NOT MEASURED. Initial bundle reduction and Angular budget compliance are **UNVERIFIED** until an Angular production build and bundle analysis run. Budget was not raised.
- **Exact-head checks:** GitGuardian SUCCESS only; combined status zero contexts. Node tests, Angular build, dependency audit and Playwright **NOT RUN**. CI triggers/retries remain prohibited by current session instruction.
- **Scope:** 26 changed paths, frontend/tests/docs/TASKS only. No backend/API/database/schema/migration, financial/payroll semantics, production data, merge or deployment. No Vercel preview.
- **Remaining:** run exact-head tests/build/bundle analysis/browser/tenant/device acceptance when an authorized runner is available; keep PR Draft.


## T18 — fail-closed active tab after membership/platform-role refresh — 2026-11-07

- **Finding:** the interactive workspace-switch path already revalidated the active destination after a role change, but the asynchronous `loadBusinesses()` membership/auth refresh path did not.
- **Implementation:** commit `510c38d68e6190d377ef922bd8b92eef66885c75` updates the selected workspace/role, then applies the existing `canAccessTab()` policy via `setTab('overview')` before clearing/reloading workspace data. This also closes More through the existing `setTab()` behavior.
- **Regression:** extended `app.component-template-safety.spec.ts` to assert role assignment → access revalidation → workspace reset ordering and the existing setTab guard.
- **Files:** `frontend/src/app/app.component.ts`, `frontend/src/app/app.component-template-safety.spec.ts`, `docs/UX_NESTED_SURFACE_INVENTORY.md`.
- **Validation:** readback/static source review only; regression authored / **NOT RUN**. Full frontend tests, Angular build, browser role-transition, keyboard/screen-reader and authenticated OWNER/STAFF acceptance remain **NOT RUN**.
- **Delivery boundary:** no API/backend/database/schema, new permission policy, financial/payroll semantics, production data, CI trigger/retry, merge or deployment. Commit uses `[skip ci]`.

## T18 — Phase 2 code-level interaction foundation — 2026-11-07

- **Existing work item:** continue master/t18-uiux-hardening-20261107 / PR #348 (OPEN / DRAFT / UNMERGED); no duplicate branch or PR.
- **Source implementation checkpoint:** 44e913fd4dee773fda5b7d53b2ed83aa0968be3e (source commits 6cf233187d2f389ba637bfe500965ce6f8bc7325 and 44e913fd4dee773fda5b7d53b2ed83aa0968be3e).
- **Files:** frontend/src/styles.css, frontend/src/app/design-tokens.spec.ts.
- **Implemented:** added semantic control tokens for 44px minimum control height, 10px control radius and 12px inline padding; standardized shell buttons, primary/secondary states, text/select/textarea controls, shared card surfaces and table headers/hover; added Windows forced-colors focus fallback. Existing mobile 16px input rule is preserved to avoid browser auto-zoom.
- **Regression:** added a design-token source test covering unique token definitions, control/surface selectors, forced-colors fallback and mobile input sizing.
- **Static readback:** unique token names, required new token definitions, balanced CSS braces, expected style selectors and test presence all PASS. These are source checks only; Node tests, Angular build, dependency audit, Playwright and rendered acceptance are NOT RUN.
- **Exact-head provider observation on source SHA 44e913f:** GitGuardian SUCCESS; CircleCI frontend-unit-tests, production-build, dependency-audit, browser-smoke and backend-accounting statuses PENDING at the observed read. GitHub Actions dependency/backend/frontend workflows were IN_PROGRESS and are non-authoritative for this repository. No manual CI trigger/retry was issued; the two source commits were not marked [skip ci], so provider automation started from the push. Do not use these runs as evidence until their exact-SHA outcomes are read and the approved CircleCI gate is confirmed. Subsequent documentation commits use [skip ci].
- **Deployment:** Vercel returned zero preview deployments for this branch at the read time. No merge or production deployment.
- **Design gate:** code-level interaction foundation work has started under the user-authorized T18 UI implementation. Figma Variables/component-library delivery and visual verification remain NOT RUN/BLOCKED by View-only access; this code work does not claim Figma Phase 2 acceptance.
- **Boundaries:** no backend/API/database/schema/migration, product scope, financial/payroll/stock semantics or production data changes.
- **Next:** continue the route-level visual consistency pass on existing frontend presentation files; keep PR Draft and preserve separate exact-head, rendered, authenticated, Android/PWA and screen-reader acceptance gates.

## T18 — no-membership Platform Admin navigation revocation guard — 2026-11-07

- **Finding:** when `loadBusinesses()` returned no workspace memberships, it selected Platform Admin if authorized but did not change the active tab when `platformAdminAvailable` was false. The admin component was still capability-gated, but the navigation state could retain a revoked destination.
- **Fix:** the no-membership branch now preserves the Platform Admin destination only while the explicit capability is true; otherwise it routes to Overview through the existing `setTab()` path.
- **Regression:** added source assertion for both the capability-present and capability-absent branches.
- **Validation:** source/readback only; test authored / **NOT RUN**. Full Node tests, Angular build, authenticated Platform Admin revocation and browser/device acceptance remain NOT RUN. No CI trigger/retry; `[skip ci]`.
- **Scope:** frontend navigation only; no authorization policy, API/backend, database/schema, business/financial/payroll behavior, production data, merge or deployment changes.

## T18 — Phase 2 UX implementation follow-up — 2026-11-07

- **Latest source/branch checkpoint:** 295ea51d9355e9fb5399398af04eb924dc1fb564 on master/t18-uiux-hardening-20261107; PR #348 OPEN / DRAFT / UNMERGED; 88 commits ahead / 0 behind main.
- **Design-system implementation in this branch:** shared 44px control target, 10px control radius and semantic field spacing; primary/secondary controls; destructive secondary actions retain danger colors; semantic card/table surfaces; consistent page/section heading scale, filters, notices, chat messages and assistant suggestion surfaces; forced-colors focus fallback. Existing mobile 16px field sizing remains.
- **Source regression:** design-tokens.spec.ts now covers the new interaction and route-level selectors. Thirteen test declarations are present; Node tests and Angular build remain NOT RUN.
- **Static source review:** 96 unique --aba-* tokens; balanced CSS braces/parentheses; 13 color contrast pairs >= 4.5:1 (minimum 4.76:1) and focus contrast >= 4.82:1. These are static calculations, not rendered accessibility evidence.
- **Latest exact-head quality:** combined GitHub status has zero contexts; GitGuardian SUCCESS only. No CircleCI result is attached to 295ea51. Current exact-head tests/build/dependency audit/Playwright are NOT RUN.
- **Historical CircleCI candidate 44e913f:** frontend-production-build, dependency-audit, backend-container and backend-accounting SUCCESS; frontend-unit-tests and frontend-browser-smoke FAILURE. Failure output was inaccessible; failing test/root cause UNKNOWN. These checks predate subsequent source changes and do not validate current head. Semaphore failure is retired/non-authoritative.
- **Automation boundary:** initial style/test commits lacked [skip ci] and automatically started CircleCI/GitHub Actions; no manual trigger or retry was issued. Subsequent source/docs commits use [skip ci]. GitHub Actions is non-authoritative and is not substituted for CircleCI.
- **Delivery:** no Vercel preview deployment for this branch, no merge, no production deployment, and no backend/API/database/schema/migration, financial/payroll/stock semantic or production-data changes.
- **Remaining:** run exact-head frontend tests/build/audit/Playwright only when an approved runner/policy permits; diagnose old CircleCI failures if logs become accessible; complete rendered RTL/LTR, authenticated role/tenant, physical Android/PWA, keyboard and screen-reader acceptance. Figma Variables/component-library review remains NOT RUN/BLOCKED by View-only access.

## T18 — shared navigation handler for no-membership destinations — 2026-11-07

- Refined the no-membership `loadBusinesses()` path so both the authorized Platform Admin destination and the revoked-capability Overview fallback call `setTab()` instead of assigning `tab` directly.
- This preserves the existing destination/capability behavior while also applying the shared operations-message cleanup and mobile More dismissal.
- Regression coverage now asserts both branches use the shared handler and that the handler closes More. Test authored / **NOT RUN**; no CI trigger/retry; `[skip ci]`.
- No new authorization policy, backend/API/DB/schema, financial/payroll semantics, production writes, merge or deployment.

## T18 — shared UI presentation continuation and phase-gate reconciliation — 2026-11-07

- **Current exact source head:** 136b65a09b84bc3176a80a1f18bffffa8e22b94f on master/t18-uiux-hardening-20261107; PR #348 OPEN / DRAFT / UNMERGED; 97 commits ahead / 0 behind main; 28 changed paths.
- **Presentation coverage added:** auth/setup cards, invoice disclosure/line rows, aging buckets, CSV import panel/errors, warning notices, helper/footnote contrast, install actions/shadows and reduced-motion behavior now use existing semantic tokens. Destructive secondary controls preserve danger treatment. Existing 16px mobile field font and 44px minimum control target remain.
- **Regression coverage:** 16 test declarations in design-tokens.spec.ts, including control dimensions, route surfaces, destructive action semantics, authentication/forms, warning/import/install surfaces and reduced motion. Tests are authored / NOT RUN.
- **Static source checks:** 96 unique semantic tokens; balanced CSS braces/parentheses; selector/token presence checks pass. Selected text contrast pairs meet >=4.5:1 and focus pairs >=4.82:1. These are source calculations, not rendered accessibility verification.
- **Exact-head validation:** combined status has zero contexts; GitGuardian Security Checks SUCCESS only. CircleCI, frontend Node tests, Angular build, dependency audit and Playwright are NOT RUN on 136b65a. No preview deployment, merge or production deployment.
- **Historical CI caveat:** CircleCI on older SHA 44e913f had frontend unit-test and browser-smoke failures; other substantive jobs passed. Logs/root cause UNKNOWN and this historical run does not validate current head. No manual CI trigger/retry; follow-up commits use [skip ci].
- **Formal UX phase boundary:** the user explicitly authorized this bounded code-level T18 UI implementation on the existing branch. This is not formal Phase 1 acceptance, not completion of the UX workstream's Figma Variables/component library, and not Phase 3 high-fidelity screen/prototype/usability acceptance. Formal Phase 2/3 gate status remains NOT STARTED; Figma authoring and rendered/authenticated acceptance remain NOT RUN/BLOCKED.
- **Scope boundary:** frontend presentation/styles/tests and T18 ledger only; no new routes/features, API/backend/database/schema/migration, financial/payroll/stock semantics, production data, merge or deployment.
- **Next:** continue safe source-level UX/accessibility review; obtain authorized runner and explicit CI-freeze resolution before exact-head tests/build/browser validation; complete RTL/LTR, OWNER/STAFF/two-tenant, responsive, Android/PWA, keyboard and screen-reader acceptance.
## T18 — notice semantics and forced-colors disclosure focus — 2026-11-07

- **Current source head before this ledger update:** `d92e08d2c2bc1b23156835efec2479db4910c9b7`; existing branch `master/t18-uiux-hardening-20261107`, PR #348 OPEN / DRAFT / UNMERGED.
- **Notice hierarchy:** generic `.notice` surfaces and install-help guidance use informational tokens, `.notice.warning-notice` retains warning tokens, and the install CTA remains success-accented. This removes a misleading success-green treatment from report limitations and data-integrity explanatory copy.
- **Keyboard/high-contrast:** Windows forced-colors focus fallback now includes native `summary:focus-visible`, so the invoice disclosure trigger retains a visible system-color outline.
- **Regression coverage:** two new source tests cover generic/info vs warning semantic separation and disclosure focus in forced-colors mode. `design-tokens.spec.ts` now contains 19 test declarations; `confirmation-dialog.spec.ts` contains 3.
- **Static readback:** 97 unique `--aba-*` tokens; all CSS variable references resolve; CSS braces balanced; selectors and test declarations present. Static checks only; Node tests, Angular build, dependency audit, Playwright and rendered screenshots are NOT RUN.
- **Delivery:** commits use `[skip ci]`; no CI trigger/retry, preview, merge or production deployment. No API/backend/DB/schema/migration, permission, financial/payroll/stock semantics or production data changes.
- **Next:** continue route-level presentation and accessibility review; exact-head automated and rendered acceptance remain gated by the active CI trigger freeze and unavailable interactive device/browser runner.


## T18 — confirmation and install-help semantic refinement — 2026-11-07

- Generic explanatory notices and install-help guidance now use informational blue tokens; warning notices remain amber, install CTA remains success-accented, and destructive controls retain danger treatment.
- Shared confirmation dialog now references defined warning/danger semantic tokens rather than undefined token names with fallback-only colors. Warning and error copy use their corresponding semantic text colors.
- Added a forced-colors focus fallback for the dialog container when focus trapping has no enabled action button.
- Regression: existing design-token notice test updated to assert informational install-help; confirmation-dialog.spec.ts adds a semantic-token/forced-colors source test. All are authored / NOT RUN.
- Source checks passed before write: no remaining undefined warning/danger token names in the dialog, semantic selectors present, balanced component CSS.
- No backend/API/domain/financial/payroll/stock semantics changed; no CI trigger/retry, merge, preview or production deployment.


## T18 — preserve quick-access card sizing under global control normalization — 2026-11-07

- Source review found the global 44px button / 10px radius normalization also matched the shared quick-access card button, overriding its intended 104px card height and card-radius styling.
- Excluded `.aba-quick-access` from the global control normalization so the shared navigation card retains its own 104px minimum height and card radius while normal action buttons keep the 44px target.
- Added a source regression asserting both the exclusion and the component-specific dimensions.
- Test authored / NOT RUN; no CI trigger/retry, merge or deployment. No behavior, route, role, API or domain semantics changed.


## T18 — responsive shared section-header hierarchy — 2026-11-07

- **Starting branch/head:** `master/t18-uiux-hardening-20261107` / `290c3d56fc285719b3ae4a4ef4bf47c35a8b2e86`; existing PR #348 remains OPEN / DRAFT / UNMERGED. No new branch or PR created.
- **Finding:** the shared section heading and projected count/action controls shared a single horizontal flex row at narrow widths. Long localized or dynamic titles could compete with controls for available width; this was a source-level layout risk, not a rendered defect claim.
- **Implementation:** long h2/h3 titles now use safe wrapping; at 600px and below the shared header uses a single-column layout with controls on a full-width row aligned to the logical start. RTL/LTR uses logical alignment; tablet/desktop layout is unchanged.
- **Files:** `frontend/src/app/shared/ui/aba-section-header.component.ts`, `frontend/src/app/design-tokens.spec.ts`, `docs/UX_NESTED_SURFACE_INVENTORY.md`, `TASKS.md`.
- **Regression:** one focused source test declaration added; authored / **NOT RUN**. Frontend Node tests, Angular build, dependency audit, Playwright, rendered responsive/RTL/LTR and assistive-technology checks remain **NOT RUN**.
- **CI/release:** commit message uses `[skip ci]`; no CircleCI trigger/retry, replacement CI, merge, preview/production deployment, backend/API/database/schema/migration, financial/payroll/stock semantics or production data change.
- **Next:** continue source audit of shared component and nested-page responsive constraints; run exact-head validation only after the CI trigger/retry freeze is explicitly lifted and an approved runner/browser is available.


## T18 — keyboard-accessible horizontally scrollable tables — 2026-11-07

- **Starting branch/head:** `master/t18-uiux-hardening-20261107` / `8df911cfbd477261167d3bde28b4f8bd5f0ba8b5`; PR #348 remains OPEN / DRAFT / UNMERGED.
- **Finding:** wide data tables use horizontal overflow on narrow screens, but their scroll containers were not focusable or exposed as named regions. Keyboard users could not reliably reach the horizontal scroll surface.
- **Implementation:** the two workspace table wrappers and six Platform Admin table wrappers now use `role="region"`, `tabindex="0"` and localized accessible names. Shared focus styling includes the table region and Windows forced-colors fallback.
- **Files:** `frontend/src/app/app.component.ts`, `frontend/src/app/platform-admin.component.ts`, `frontend/src/app/app.component-template-safety.spec.ts`, `frontend/src/styles.css`, `frontend/src/app/design-tokens.spec.ts`, `docs/UX_NESTED_SURFACE_INVENTORY.md`, `TASKS.md`.
- **Regression:** source assertions cover all table wrappers in both templates and shared focus/forced-colors styling; authored / **NOT RUN**. Frontend Node tests, Angular build, dependency audit, Playwright, keyboard browser and screen-reader checks remain **NOT RUN**.
- **CI/release:** commit uses `[skip ci]`; no CI trigger/retry, merge, preview/production deployment, backend/API/database/schema/migration, financial/payroll/stock semantics or production data change.
- **Next:** continue shared accessibility/responsive source review; obtain authorized runner and CI-freeze resolution for exact-head automated and rendered acceptance.


## T18 — keyboard access for AI conversation history — 2026-11-07

- **Starting branch/head:** `master/t18-uiux-hardening-20261107` / `657cce352b25f168ae4d0747674296144f107b74`; PR #348 remains OPEN / DRAFT / UNMERGED.
- **Finding:** the assistant conversation history is a bounded `overflow:auto` region. It had a polite live announcement but no log role, accessible name or keyboard focus target.
- **Implementation:** the history now exposes `role="log"`, `tabindex="0"` and a localized Arabic/English name. Shared focus indicators cover chat history and wide tables, including forced-colors mode.
- **Files:** `frontend/src/app/app.component.ts`, `frontend/src/app/app.component-template-safety.spec.ts`, `frontend/src/styles.css`, `frontend/src/app/design-tokens.spec.ts`, `docs/UX_NESTED_SURFACE_INVENTORY.md`, `TASKS.md`.
- **Regression:** source assertions added / **NOT RUN**. Full Node tests, Angular build, Playwright, keyboard-only browser and screen-reader acceptance remain **NOT RUN**.
- **CI/release:** `[skip ci]`; no CI trigger/retry, merge, preview/production deployment, backend/API/database/schema/migration, financial/payroll/stock semantics or production data change.


## T18 — shared app-shell semantic color token consolidation — 2026-11-07

- Replaced 64 repeated hard-coded color declarations across the App Shell with existing semantic tokens for inverse/tertiary/muted/secondary/navigation text, primary and raised navigation surfaces, subtle/white surfaces, and subtle borders. Existing fallback colors are retained; rendered colors are unchanged.
- Added a source regression to verify the shell uses the shared tokens and no longer repeats the targeted raw color values.
- Static source checks: 97 unique design tokens; all shell token references resolve except the intentionally runtime-set `--aba-keyboard-inset`; CSS braces remain balanced. `design-tokens.spec.ts` now has 22 test declarations.
- Tests/build/dependency audit/Playwright/rendered RTL/LTR and assistive-technology checks remain NOT RUN. Commit uses `[skip ci]`; no CI trigger/retry, preview, merge or deployment.
- Source commit: `dba869fb6970ecf85839081f11ff86dbe507adf3`; existing PR #348 remains OPEN / DRAFT / UNMERGED.


## T18 — mobile navigation dock token alignment — 2026-11-07

- Replaced seven repeated mobile dock color declarations with existing semantic navigation tokens for dock border/glass surface, navigation text and active icon accent. Fallback values preserve the existing visual palette.
- Added a source regression for the mobile dock's shared navigation token usage.
- `design-tokens.spec.ts` now has 23 test declarations. Tests/build/Playwright/rendered responsive and RTL/LTR acceptance remain NOT RUN.
- Source commit: `001c5607ebde9ddb55a0699fef222c692729e2b8`; existing PR #348 remains OPEN / DRAFT / UNMERGED. No CI trigger/retry, preview, merge or deployment.


## T18 — feature-surface design token alignment — 2026-11-07

- Platform Admin now maps its local ink/muted/line/panel/teal/background variables onto the shared semantic tokens, defines its previously missing surface-soft variable, and uses the shared focus ring. Existing permission boundaries and behavior are unchanged. Two source regression declarations cover the token contract.
- Employee & Payroll component-local styles now consume shared tokens for surfaces, controls, typography, primary actions, success/warning/error/info states and 44px action targets. The change is presentation-only; payroll privacy, approval, payout and accounting behavior are untouched.
- Readback: no unresolved shared token references in Platform Admin or Employee & Payroll; Payroll component CSS braces balanced; warning and success surfaces use their distinct semantic tokens. Source test declarations: Platform Admin 2, Employee/Payroll 10, App Shell design tokens 23. All authored / NOT RUN.
- Implementation commits: Platform Admin `0a595a3e4336dcc4501495a2ace59cc755beae3d` (test correction `c8fcbe774fe1710c21cf7eb80a664a1113cb425c`); Payroll `5843b4e6ccceea2d941e47f21ef8c4c8dc7663de` and corrective semantic-surface commit `70876d61f2624d67b7fa1ce395d4429f45f1fe01`.
- No CI trigger/retry, merge, preview or deployment. Node tests, Angular build, dependency audit, Playwright, RTL/LTR browser rendering and screen-reader acceptance remain NOT RUN.


## T18 — feature status semantics and mobile section hierarchy — 2026-11-07

- Global notice surfaces now distinguish informational default, success, danger/error, and warning variants. Platform Admin's existing `notice success/error/warn` states are preserved by higher-specificity shared token rules; Payroll success messages now declare `success-notice`, while its warning remains warning-colored.
- Employee & Payroll section headings stack into one column at 600px and below; count badges align to the logical start. Platform Admin section headings/actions also stack at 600px and below.
- Source regressions: App Shell design-token suite 23 declarations, Platform Admin design-token suite 4, Employee/Payroll UI suite 11. Authored / NOT RUN.
- Static readback: notice variant selectors present, Payroll success/warning token declarations correct, mobile heading rules present, component CSS braces balanced. No rendered browser/device claim.
- Source commit: `27a0ced47d44bccbcb0cc6bef0347a64804db917`; existing PR #348 OPEN / DRAFT / UNMERGED. CI trigger/retry, preview, merge and deployment remain NOT RUN.


## T18 — Platform Admin status palette consolidation — 2026-11-07

- Platform Admin status chips, runtime health indicators, notices, caution blocks, data notes, read-only badges and empty-state accents now use shared success/danger/warning/info/primary semantic tokens with preserved fallback colors.
- Added a source regression covering the shared status palette. Platform Admin design-token suite now contains 5 test declarations.
- Global notice variants continue to distinguish generic info, success, error/danger and warning states across App Shell, Platform Admin and Payroll.
- Tests/build/browser/device/screen-reader acceptance remain NOT RUN. No role or permission behavior changed; no CI trigger/retry, merge, preview or deployment.
- Source commit: `8b5e1929d09dcb74fdcb8b3ca899104ec0d012bd`; existing PR #348 OPEN / DRAFT / UNMERGED.


## T18 — empty and filtered states for admin directories — 2026-11-07

- Platform Admin user directory now distinguishes an empty account directory from an exact-email/UID search miss.
- Platform Admin workspace directory now distinguishes filtered no-match results, an out-of-range page, and a genuinely empty directory; copy is bilingual.
- Payroll employee search now distinguishes an empty employee directory from no matching search results.
- Source regressions: Platform Admin user-management suite 8 declarations; Employee/Payroll suite 12; App Shell design-token suite 23. All authored / NOT RUN.
- No API, pagination, search, role or data semantics changed; only empty-state messaging. No CI trigger/retry, preview, merge or deployment.
- Source commit: `1597288d1f21622341aa232bf5298f366adb275f`; existing PR #348 OPEN / DRAFT / UNMERGED.


## T18 — Mobile Hybrid Modern app header extraction and implementation — 2026-11-07

- **Notion source:** accepted design direction in Master Task Plan, “Mobile dashboard top-section redesign — Hybrid Modern handoff (2026-11-07)”; detailed structure and acceptance in UX/UI Redesign Workstream, “Mobile Dashboard Top Section — Hybrid Modern Direction (2026-11-07)”. The architecture note recommends a small reusable boundary, not a broad AppShell refactor.
- **Starting branch/head:** `master/t18-uiux-hardening-20261107` / `34a7662da8a1d0b3a55cee0168c645c4ac18ee2f`; existing PR #348 remains OPEN / DRAFT / UNMERGED, base `8f2e326fce39fe45f4aebe0f1820576e45b75483`.
- **Implementation commits:** `34a7662da8a1d0b3a55cee0168c645c4ac18ee2f` — initial mobile header; `276cde861f5283a94aaec1fd6633bebfd8e865e3` — safe-area and polite workspace announcement; `4bd5585df6d7ddbfdf543d677122ec4dd48823ab` — root-shell conditional install CTA spacing and safe-area handling, removing duplicate component-local top gap.
- **Files:** `frontend/src/app/app.component.ts`; new `frontend/src/app/shared/ui/aba-mobile-app-header.component.ts`; new `frontend/src/app/shared/ui/aba-mobile-app-header.component.css`; new `frontend/src/app/mobile-app-header.spec.ts`.
- **Implementation:** extracted a mobile-only standalone header with brand/app name, build-generated UI version, workspace context and existing selector for multiple workspaces, current page title, Home-only concise greeting, notification/assistant shortcuts and an account menu that reuses language/sign-out actions. The old mobile page-heading markup and duplicate workspace bar are replaced on mobile only; desktop shell remains unchanged. The root shell, not the child header, manages the existing install CTA: top spacing is conditional on browser install state and install-help visibility, and safe-area insets are applied once to avoid double gaps.
- **Contract decision:** current API `NotificationRecord` exposes queue `status` but no read/unread state. The design handoff requested an unread indicator, but adding a badge from queue status would be misleading; therefore the notification shortcut is present without an unread count until a truthful API field exists.
- **Regression:** five source-level test declarations authored in `mobile-app-header.spec.ts`, discovered by the existing top-level `src/app/*.spec.ts` script glob. Static source readback assertions 12/12 PASS on implementation commit `4bd5585df6d7ddbfdf543d677122ec4dd48823ab` for component import/rendering, legacy heading removal, mobile-only workspace-bar hiding, dynamic version, workspace selector/event mapping, keyboard account-menu handling, RTL/overflow, shell-managed safe-area/install spacing, polite workspace announcement and notification-contract honesty. Node test suite / **NOT RUN**.
- **Validation:** GitGuardian Security Checks SUCCESS on implementation commit `4bd5585df6d7ddbfdf543d677122ec4dd48823ab`; documentation-only branch head `432c85765f95f696bd9d15fca587a94050b8e99b` currently has no check runs and combined status PENDING with zero contexts. Angular build, dependency audit, Playwright, rendered 360/390/412px RTL/LTR, install prompt/help overlap, real workspace switching, screen-reader and screenshot comparison **NOT RUN**. No preview deployment.
- **CI policy conflict:** repository `TASKS.md` contains a 2026-11-06 “CircleCI freeze lifted” note, while the active project-session instruction for this execution still forbids CI triggers/retries. The stricter active instruction was followed; no CI was triggered.
- **Scope:** this header slice changes frontend presentation and source tests only. No route, permission, API, backend, database/schema/migration, financial/payroll/stock semantics or production data change. The separate Home / Overview dashboard implementation is recorded in the following T18 section. No merge or deployment.
- **Next:** continue the Home / Overview dashboard source-level responsive/accessibility review and complete rendered acceptance when an approved runner/browser is available.


## T18 — Home / Overview Dashboard source-backed hierarchy refinement — 2026-11-07 — source evidence through `9e41a9468721fca0f34614a62ab6ffb80704c209`

- **Design source:** accepted P1 Home / Dashboard UX direction and canonical `UX-SPEC-01`; current-main API-to-UI contract reconciliation confirms four cards, superseding the earlier three-card exploratory concept.
- **Starting branch/head:** `master/t18-uiux-hardening-20261107` / `1fd14f0a82571f5fdc43abe4472e2664e9cd5626`; existing PR #348 remains OPEN / DRAFT / UNMERGED, base `8f2e326fce39fe45f4aebe0f1820576e45b75483`.
- **Implementation commits:** `b5f6f59b9a65d1a7b5fa0efa52d0bb51b4bb4d82` — Home period/source-basis hierarchy, four cards, skeletons, shared metric-card projected styles and seven source regression declarations; `1fd14f0a82571f5fdc43abe4472e2664e9cd5626` — removed technical “no outstanding count” copy; `8c3acefc15bb02f1421e5552ddc63b8dde7214c8` — compacted quick access and collapsed the module directory; `5d033a678e7f00e4c287330a6716e41426ec49c5` — preserved semantic heading structure; `0b98a5f6d42114b02dac340fb5639436dbefc887` — isolated amounts/currency codes/counts for RTL; `5cf297b666eb28434c1f49e6e2be05c2e9eae8f3` — added named metric groups; `58e19236c11a4cb7bfcad936158f5217c5c2980e` — replaced currency-less empty-state zeroes with a neutral dash; `386825f57713c54921c32cef601e8059d6bfc61d` — added visible Arabic/English metric labels and separated the label projection from values; `5fede078d598444067f1f2213162dfade0cbfed7` — strengthened source assertions for label/value projection and empty-state currency semantics; `9e41a9468721fca0f34614a62ab6ffb80704c209` — explicitly isolated business-local start/end dates LTR inside the RTL period strip.
- **Files:** `frontend/src/app/app.component.ts`; `frontend/src/app/shared/ui/aba-metric-card.component.ts`; `frontend/src/app/home-dashboard.spec.ts`; shared metric-card component contract remains unchanged.
- **Source evidence:** current backend dashboard endpoint defaults to the last 30 business-local calendar days, returns start/end dates and timezone, and returns four arrays: `invoiced_sales`, `collected_payments`, `expenses`, `outstanding_balances`. Invoiced sales use invoice issue date; collected payments use payment received time; expenses use incurred time; outstanding balances are issued-invoice totals less recorded allocations, grouped by currency and clamped at zero. Outstanding balances have no count field. The frontend does not send date query parameters.
- **Implementation:** removed the large decorative Home hero; added a compact period/date/timezone strip; preserved the four separate currency-safe metric groups; added source timestamp basis notes; wrapped amounts/currency codes/counts and the period's start/end dates in explicit LTR bidi isolation; gave each card a visible localized Arabic/English label in the dedicated label projection, separate from the amount/count/source-basis value projection; changed empty currency groups from an unqualified `0` to a neutral dash because no currency is available to qualify that amount; strengthened the caveat to distinguish invoice value from collections and avoid net-profit claims; added accessible non-data loading skeletons; changed the page title to “الرئيسية” / “Overview”. The five role-filtered quick-access destinations remain; the complete role-filtered module directory is now a native keyboard-accessible disclosure collapsed by default. Quick access is two columns at 390/412px and one column at 360px; the trust note uses a neutral surface.
- **Deliberate omissions:** no attention/pending-work panel, trend chart, receivables aging or recent activity because the current Dashboard API response does not provide those fields/series. No invented outstanding count or mixed-currency totals.
- **Regression:** 11 source-level declarations authored in `home-dashboard.spec.ts`; static source readback assertions 27/27 PASS on source head `9e41a9468721fca0f34614a62ab6ffb80704c209`, including four visible localized labels, four named groups, four LTR-isolated amount/currency pairs, three isolated counts, and neutral empty-state placeholders. These are readback assertions, not Node test execution. Node test suite / **NOT RUN**.
- **Validation:** Angular build, dependency audit, Playwright, rendered desktop/tablet/360/390/412 RTL/LTR, multi-currency overflow, OWNER/STAFF/second-tenant, keyboard/screen-reader, 200% zoom and physical Android/PWA acceptance **NOT RUN**. No Vercel preview deployment.
- **CI policy conflict:** repository `TASKS.md` contains a 2026-11-06 note that CircleCI freeze was lifted, but the active project-session instruction for this execution forbids CI triggers/retries. The stricter active instruction was followed; no CI was triggered.
- **Scope:** frontend presentation/tests/docs only. No API/backend/database/schema/migration, financial/tax/FX/GL/COGS/AP/settlement/payroll/stock semantics, permission or production-data changes. No merge/deployment.
- **Next:** continue source-level review of Home plus the mobile Hybrid Modern header; then request the approved exact-head test/build/browser validation only after the runner and CI/session restrictions are resolved.

- **Ownership:** user explicitly confirmed on 2026-11-07 that no other writer is active. This conversation is the sole active writer for branch `master/t18-uiux-hardening-20261107` / PR #348. Earlier manual-claim/released notes about an unknown concurrent writer are historical and superseded; no atomic lease is claimed.
- **Merge/deployment coupling:** Vercel Git integration created production-target hooks on main SHA `8f2e326fce39fe45f4aebe0f1820576e45b75483` for both Web and API; both were CANCELED by Ignore Build Step. On frontend-only main SHA `c5fe115daa72e92b4f814ee502405225e1b3dc79`, Web was READY while API was CANCELED. This branch changes frontend paths only; merging to main is expected to trigger a Web production deployment, while API is expected to be ignored based on the prior frontend-only evidence. This is not merge/deploy authorization; exact project ignore settings remain not directly exposed.
- **CI policy reconciliation:** repository `TASKS.md` records a 2026-11-06 CircleCI freeze-lift note, but the active project-session instruction for this execution forbids CI triggers/retries. The stricter active instruction was followed; no CI was triggered.

## T18 — Mobile Hybrid Modern header semantic-token alignment — 2026-11-07

- **Branch / PR:** `master/t18-uiux-hardening-20261107` / PR #348 OPEN / DRAFT / UNMERGED; base `main` at `8f2e326fce39fe45f4aebe0f1820576e45b75483`.
- **Code commits:** `ddd2895939e3afe4f2b559970c9ad029c4c7e925` (semantic-token CSS) and `7d5015943549d895763e0540a8fd5ab04a57f544` (regression assertion correction); changed `frontend/src/app/shared/ui/aba-mobile-app-header.component.css` and `frontend/src/app/mobile-app-header.spec.ts`.
- **Implementation:** mobile header brand, workspace context, version pill, greeting and assistant shortcut now consume the shared semantic primary/info/surface tokens; account popover uses shared shadow and dropdown-layer tokens. This removes the header's duplicate hard-coded blue palette without changing its layout, navigation, workspace data, permissions, or interactions.
- **Regression authored:** `mobile-app-header.spec.ts` now asserts semantic token usage and rejects hard-coded blue declarations while allowing semantic-token fallback values. This test is authored / **NOT RUN**.
- **Documentation:** `docs/UX_NESTED_SURFACE_INVENTORY.md` updated to reflect token usage and test coverage; source evidence baseline refreshed through `7d5015943549d895763e0540a8fd5ab04a57f544`.
- **Notion review:** the UX Workstream and T18 records confirm the mobile-only Hybrid Modern top-section direction and its current implementation. No distinct pending suggestion text was exposed in page comments; the connected Notion suggested-edit status is `upgrade_required`, so no unseen suggestion is treated as reviewed or approved.
- **Validation:** Node tests, Angular build, dependency audit, Playwright, rendered 360/390/412 RTL/LTR, safe-area/install prompt, keyboard, screen-reader and physical Android/PWA checks **NOT RUN**. No CI trigger/retry; code commits carry `[skip ci]`. No preview, merge or deployment.
- **Next:** continue Home / Overview source-level responsive/accessibility review as the next priority. Keep the four API-backed currency-separated metrics and do not invent trends, pending-work, aging or recent-activity data. Rendered acceptance remains blocked by the unavailable approved runner/browser.


## T18 — Home reporting-period loading hierarchy — 2026-11-07

- **Branch / PR:** `master/t18-uiux-hardening-20261107` / PR #348 OPEN / DRAFT / UNMERGED; main base `8f2e326fce39fe45f4aebe0f1820576e45b75483`.
- **Code commits:** `d30ade7a03870dcb19e6d7cf459b28f4286bf5c0` added a compact non-data reporting-period skeleton to the Home loading branch; `bbd738e33a16610584b2313ce35e28df772a7dc3` localized its visible labels in Arabic/English; `d8633aecf7ab6ea0c82e6eedc84bcac9575a3f00` added the Home regression declaration.
- **Files:** `frontend/src/app/app.component.ts`, `frontend/src/app/home-dashboard.spec.ts`.
- **UX rationale:** the Home period/date/timezone hierarchy now retains its shape while the Dashboard response is loading, reducing top-of-page layout shift. Skeleton is `aria-hidden`; the existing localized loading state remains the screen-reader announcement. No dates, timezone, metrics or business data are fabricated.
- **Regression:** Home spec now has 12 source-test declarations. Static source readback on the code head verified the bilingual skeleton, loading-branch placement, CSS sizing, four named KPI cards and omission of unsupported data panels (9 focused assertions). This is not Node test execution.
- **Documentation:** `docs/UX_NESTED_SURFACE_INVENTORY.md` updated through `eab53aa19d822769de26c223f49d977db363fb0a`.
- **Validation:** Node tests, Angular build, dependency audit, Playwright, rendered responsive/RTL/LTR, keyboard/screen-reader and physical Android/PWA remain **NOT RUN**. No CI trigger/retry; commits use `[skip ci]`. No preview, merge or deployment.
- **Next:** continue Home / Overview source review; rendered acceptance requires an approved online runner/browser. Keep the four API-backed currency-separated metrics and avoid unsupported trends, pending-work, aging or recent-activity data.


## T18 — Home workspace-switch metric isolation regression — 2026-11-07

- **Branch / PR:** `master/t18-uiux-hardening-20261107` / PR #348 OPEN / DRAFT / UNMERGED; main base `8f2e326fce39fe45f4aebe0f1820576e45b75483`.
- **Code commit:** `f6f621188796ca7dca517d50694b5ca849767ab0`; added a Home regression declaration in `frontend/src/app/home-dashboard.spec.ts`.
- **Coverage:** asserts workspace switching calls the shared reset, the reset clears `dashboard` and invalidates the workspace-load generation, and `loadWorkspaceData()` fences stale responses against the current workspace ID before writing Home metrics. This protects the four tenant-scoped KPI groups from stale cross-workspace display.
- **Existing implementation verified:** `switchBusiness()` resolves the destination workspace/role, clears workspace-scoped state, then reloads. The load path rejects responses whose request generation or current workspace no longer matches.
- **Documentation:** `docs/UX_NESTED_SURFACE_INVENTORY.md` refreshed through `9d7e927147a30c960fb98dd6b649d2a81762b403`; Home spec now has 13 source-test declarations.
- **Validation:** source-level implementation review only; the new Node regression is authored / **NOT RUN**. Angular build, dependency audit, Playwright, rendered RTL/LTR, role/tenant browser journeys, keyboard/screen-reader and physical Android/PWA remain **NOT RUN**. No CI trigger/retry, preview, merge or deployment.
- **Next:** continue the Home / Overview source-level responsive and accessibility audit. Exact-head executable/rendered acceptance remains blocked by the offline approved runner and no-CI-trigger restriction.


## T18 — Home metric detail readability — 2026-11-07

- **Branch / PR:** `master/t18-uiux-hardening-20261107` / PR #348 OPEN / DRAFT / UNMERGED; base `main` at `8f2e326fce39fe45f4aebe0f1820576e45b75483`.
- **Code commits:** `37d6bb4a32d176e33f0527a433a418f5e5d650d3` adjusts Home reporting-period metadata, KPI count/source-basis copy and the data-integrity note to 12px with readable line-height; `f4b95fa773ec99f962877ff7e161c3e1267471f1` adds a source regression declaration.
- **Files:** `frontend/src/app/app.component.ts`, `frontend/src/app/home-dashboard.spec.ts`.
- **UX rationale:** improves legibility of secondary but decision-relevant Home context without changing the compact hierarchy, KPI values, API contract, currency treatment or financial meaning. The Home-only selector overrides the global 10px metric-small default for count/basis content; the reporting period and trust caveat also use 12px.
- **Regression:** Home spec now has 14 source-test declarations and asserts the three 12px readability rules. Authored / **NOT RUN**.
- **Documentation:** `docs/UX_NESTED_SURFACE_INVENTORY.md` updated through `5ed677e1094952c9639f0f84b2dd443597c758c1`.
- **Static source readback:** 16 focused assertions PASS on exact code head `f4b95fa773ec99f962877ff7e161c3e1267471f1`, covering 4 source-backed KPI cards, currency isolation, 4/2/1 responsive hierarchy, readable detail copy, loading skeleton, no unsupported panels, tenant reset/stale-response fence and mobile-header semantic tokens. This is not Node test execution.
- **Validation:** Node tests, Angular build, dependency audit, Playwright, rendered RTL/LTR, 360/390/tablet/desktop, screen-reader and physical Android/PWA remain **NOT RUN**. No CI trigger/retry; commits use `[skip ci]`. No preview, merge or deployment.
- **Next:** continue the Home / Overview source review and verify the latest exact-head status/provider access. Figma visual authoring remains blocked by Starter + View seat; suggested-edit discovery on the UX Workstream returns `upgrade_required`, so no unseen suggestion is treated as reviewed.


## T18 — Home semantic section heading — 2026-11-07

- **Branch / PR:** `master/t18-uiux-hardening-20261107` / PR #348 OPEN / DRAFT / UNMERGED; base `main` at `8f2e326fce39fe45f4aebe0f1820576e45b75483`.
- **Code commits:** `ec3e806cd15d99372831963e3357aa5169ba27f6` replaces the visual-only Home Business Summary eyebrow with a real level-two heading in both ready and loading layouts; `f5ff4eccb77438e94349f1f8f6476c85832671f8` adds heading-hierarchy coverage; `12a106d5ab40df7b02fba72112cf0966b9fb437c` corrects the regression to assert both ready and skeleton headings.
- **Files:** `frontend/src/app/app.component.ts`, `frontend/src/app/home-dashboard.spec.ts`.
- **UX rationale:** adds a navigable H2 under the page H1, making the Home reporting/metric section discoverable through heading navigation while keeping the compact period strip and its loading skeleton structurally consistent.
- **Regression:** Home spec now has 15 source-test declarations; new declaration asserts both ready and loading headings and the 14px semantic heading style. Authored / **NOT RUN**.
- **Documentation:** `docs/UX_NESTED_SURFACE_INVENTORY.md` updated through `580704a107b10a451d2b0cded20d76f0f1079cc7` (evidence-baseline normalization after the semantic-heading row update).
- **Validation:** source readback only; no Node test/build/browser execution. Node tests, Angular build, dependency audit, Playwright, rendered RTL/LTR, 360/390/tablet/desktop, screen-reader and physical Android/PWA remain **NOT RUN**. No CI trigger/retry, preview, merge or deployment.
- **Next:** continue Home source/accessibility audit and re-read exact-head status; do not add charts/alerts/activity/aging without a verified API source and approved metric definition.


## T18 — Home loading-heading regression alignment — 2026-11-07

- **Branch / PR:** `master/t18-uiux-hardening-20261107` / PR #348 OPEN / DRAFT / UNMERGED; base `main` at `8f2e326fce39fe45f4aebe0f1820576e45b75483`.
- **Pre-edit head:** `5493306d5859a6614ec4c51891c75dde682a5efd`.
- **Code commit:** `bb7f079e84b30e9a1ad2eb2b2ee2464ab386b2ef` updates the Home loading-skeleton source regression to expect the current bilingual heading label `Business summary` (matching the ready state) and adds an explicit stale-copy guard.
- **Files:** `frontend/src/app/home-dashboard.spec.ts`.
- **Finding:** the implementation had correctly changed the old visual eyebrow to a semantic H2, but the pre-existing loading-branch assertion still expected the old uppercase English label. The assertion was stale and would fail if executed. This fix aligns the test with the actual localized UI contract; it does not change runtime behavior.
- **Source readback:** 16 focused assertions PASS on code head `bb7f079e84b30e9a1ad2eb2b2ee2464ab386b2ef`: four KPI groups, distinct localized labels, currency-isolated amounts, no invented outstanding count, ready/loading bilingual heading, no stale heading copy, semantic heading tests, mobile two-column / narrow one-column quick access, and tenant stale-response fence. This is static source inspection only.
- **Regression suite:** `home-dashboard.spec.ts` now contains 16 authored test declarations. Node execution **NOT RUN**.
- **Documentation:** `docs/UX_NESTED_SURFACE_INVENTORY.md` updated through `cb16f98992cec846e9c03842a86e8ad16545a982`.
- **Validation:** Node tests, Angular build, dependency audit, Playwright, rendered RTL/LTR at 360/390/412/tablet/desktop, OWNER/STAFF/two-tenant browser journeys, keyboard/screen-reader and physical Android/PWA remain **NOT RUN**. Desktop Commander remains Offline; no CI trigger/retry. No preview, merge or deployment.
- **Next:** continue Home source review; preserve only the four source-backed currency-separated KPI groups and keep unsupported charts/alerts/activity/aging out. Rendered acceptance remains blocked by the approved runner/browser availability.


## T18 — Home loading announcement deduplication — 2026-11-07

- **Branch / PR:** `master/t18-uiux-hardening-20261107` / PR #348 OPEN / DRAFT / UNMERGED; base `main` at `8f2e326fce39fe45f4aebe0f1820576e45b75483`.
- **Code commits:** `283d19b4ba5f05e396f3ee32c328310df18deff0` removes the Home-specific loading live-status component while preserving the visual period/KPI skeleton; `c1bd1c62a25123d6eb5b008ea6d9d5b4a35a5cde` updates the Home loading-state regression to assert the single shared workspace-level loading announcement and adds a dedicated duplicate-announcement guard.
- **Files:** `frontend/src/app/app.component.ts`, `frontend/src/app/home-dashboard.spec.ts`.
- **UX/accessibility rationale:** the app shell already announces workspace loading once. The Home branch previously emitted a second live loading status at the same time. The Home skeleton remains visible but aria-hidden, while the shared status component is the sole announcement; error/retry remains handled by the existing shell-level state.
- **Regression:** Home spec now has 17 source-test declarations; authored / **NOT RUN**.
- **Documentation:** `docs/UX_NESTED_SURFACE_INVENTORY.md` updated through `30b410a9909afb0eef5f9c8383b54d5d6b229bda`.
- **Static source readback:** 12 focused assertions PASS on code head `c1bd1c62a25123d6eb5b008ea6d9d5b4a35a5cde`: exactly one shared loading status, no Home duplicate, period/KPI skeleton retained, 4 named KPI groups, localized semantic heading, quick access + role-filtered module directory, 12px detail copy, tenant stale-response fence, and 17 Home test declarations. Static inspection only; not test execution.
- **Validation:** Node tests, Angular build, dependency audit, Playwright, rendered RTL/LTR at 360/390/412/tablet/desktop, OWNER/STAFF/two-tenant browser journeys, keyboard/screen-reader and physical Android/PWA remain **NOT RUN**. Desktop Commander remains Offline; current session instruction prohibits CI triggers/retries. No preview, merge or deployment.
- **Next:** continue the Home responsive/accessibility source audit; preserve the current API-only metric contract and do not invent attention, trends, aging or recent activity. Keep PR Draft and do not merge/deploy without separate authorization.


## T18 — Mobile header 44px touch-target alignment — 2026-11-07

- **Branch / PR:** `master/t18-uiux-hardening-20261107` / PR #348 OPEN / DRAFT / UNMERGED; base `main` at `8f2e326fce39fe45f4aebe0f1820576e45b75483`.
- **Code commits:** `edd4442eb4266ecccc3be3836c694c4f3e52be4c` sets the mobile brand action, workspace selector and assistant shortcut to a 44px minimum height; `1bf7413c015e05f2e59873ce048bf9ff6b40af66` adds source regressions for all interactive header target sizes.
- **Files:** `frontend/src/app/shared/ui/aba-mobile-app-header.component.css`, `frontend/src/app/mobile-app-header.spec.ts`.
- **UX rationale:** notification/profile controls and account-menu actions were already 44px, while the brand button inherited 38px and workspace/assistant controls were 40px. Aligning the remaining controls removes inconsistent touch-target sizing without changing behavior or navigation.
- **Regression:** mobile header spec now has 7 source-test declarations; authored / **NOT RUN**.
- **Documentation:** `docs/UX_NESTED_SURFACE_INVENTORY.md` row and evidence baseline normalized through `01f201eed15852a6b159bbf1181656b02845f1a5`.
- **Static readback:** 5 focused source assertions PASS for brand, workspace selector, assistant shortcut, notification/profile and account-menu targets. This is not browser/device testing.
- **Validation:** Node tests, Angular build, dependency audit, Playwright, rendered RTL/LTR at 360/390/412/tablet/desktop, keyboard/screen-reader and physical Android/PWA remain **NOT RUN**. No CI trigger/retry, preview, merge or deployment.
- **Next:** continue the Home / header source audit and preserve the accepted Hybrid Modern layout; verify rendered touch targets and safe-area behavior on a real mobile browser when an authorized runner/device is available.


## T18 — Home module disclosure touch target — 2026-11-07

- **Branch / PR:** `master/t18-uiux-hardening-20261107` / PR #348 OPEN / DRAFT / UNMERGED; base `main` at `8f2e326fce39fe45f4aebe0f1820576e45b75483`.
- **Code commits:** `70109da62ee05b7484075e06c4c650d290dcdf41` gives the native Home All Modules disclosure summary a 44px minimum touch target; `3d8c84ec6609f48aa2041cb22e13335196bc98ff` guards that minimum in the Home regression spec.
- **Files:** `frontend/src/app/app.component.ts`, `frontend/src/app/home-dashboard.spec.ts`.
- **UX rationale:** the collapsed module-directory summary is the primary tap/click target for revealing the full role-filtered module list. It previously relied on text + a 32px decorative toggle for its height; the new 44px minimum aligns it with the header's touch-target baseline without changing native `details/summary` keyboard behavior.
- **Regression:** Home spec now has 17 source-test declarations; authored / **NOT RUN**.
- **Documentation:** `docs/UX_NESTED_SURFACE_INVENTORY.md` updated through `6f1600f01f7d824140cc3ea613ca95600543c903`.
- **Validation:** static source readback only; Node tests, Angular build, dependency audit, Playwright, rendered RTL/LTR and 360/390/tablet/desktop touch verification remain **NOT RUN**. No CI trigger/retry, preview, merge or deployment.
- **Next:** complete source-only Home review and exact-head reconciliation; physical/browser acceptance remains dependent on an authorized online runner/device.


## T18 — Release impact preflight — 2026-11-07

- **Candidate:** `fe1cbbb9669b0052fc06f179184717c9e893f684`; branch `master/t18-uiux-hardening-20261107`; PR #348 OPEN / DRAFT / UNMERGED; base/main `8f2e326fce39fe45f4aebe0f1820576e45b75483`; 202 commits ahead / 0 behind; 35 changed paths.
- **Scope:** all PR paths are frontend source/tests plus `TASKS.md` and UX inventory. No backend/API/database/schema/migration, financial/payroll/stock semantics or production data changes.
- **Vercel impact:** both Web and API projects are Git-linked. Current latest main SHA `8f2e326fce39fe45f4aebe0f1820576e45b75483` generated production-target Git hooks for both; both were CANCELED by Ignore Build Step. Historical frontend-only main SHA `c5fe115daa72e92b4f814ee502405225e1b3dc79` recorded Web READY and API CANCELED. A merge of this frontend-only PR may auto-trigger Web production deployment; API is expected to be ignored based on historical evidence, but current exact ignore settings are not exposed. This is a release-impact warning, not authorization.
- **Preview:** branch-filtered Vercel Web/API deployment lists both return zero; no branch preview exists.
- **Exact-head checks:** combined GitHub status zero contexts; no workflow runs or PR reviews. NOT PASS. Node tests, Angular build, dependency audit, Playwright, rendered RTL/LTR, keyboard/screen-reader and physical Android/PWA remain NOT RUN. Desktop Commander is Offline.
- **Gates:** active session instruction prohibits CI trigger/retry. No merge or production deployment authorization. Keep PR Draft. If merge is later authorized, disclose possible automatic Web production deployment and obtain the separate deployment decision before merge.


## T18 — Mobile page-title live announcement regression — 2026-11-07

- **Branch / PR:** `master/t18-uiux-hardening-20261107` / PR #348 OPEN / DRAFT / UNMERGED; base `main` at `8f2e326fce39fe45f4aebe0f1820576e45b75483`.
- **Finding:** the old mobile page heading had a polite live announcement; after the page heading moved into `AbaMobileAppHeaderComponent`, the extracted `h1` no longer announced destination changes. This was a source-level accessibility regression, not a reproduced screen-reader incident.
- **Fix:** `frontend/src/app/shared/ui/aba-mobile-app-header.component.ts` now marks the dynamic page-title `h1` as `aria-live="polite" aria-atomic="true"`; no focus movement or navigation behavior changed.
- **Regression:** `frontend/src/app/mobile-app-header.spec.ts` adds the explicit page-title announcement guard. Header spec now has 8 authored declarations; **NOT RUN**.
- **Documentation:** `docs/UX_NESTED_SURFACE_INVENTORY.md` records the behavior and source/test baseline through `f5e6ba6feb8684effa93e6ece73c07707b7bbe85`.
- **Static readback:** 4 focused source assertions PASS (dynamic h1 live attributes, exact regression assertion, header test count, inventory evidence/count). This is static inspection, not execution.
- **Validation:** Node suite, Angular build, dependency audit, Playwright, rendered RTL/LTR, keyboard/screen-reader, responsive 360/390/412px and physical Android/PWA remain **NOT RUN**. No CI trigger/retry, preview, merge or deployment.
- **Next:** continue Home source review; then exact-head Candidate Ready packet refresh without promoting NOT RUN checks.


## T18 — Mobile account-menu sibling-action dismissal — 2026-11-07

- **Branch / PR:** `master/t18-uiux-hardening-20261107` / PR #348 OPEN / DRAFT / UNMERGED; base `main` at `8f2e326fce39fe45f4aebe0f1820576e45b75483`.
- **Finding:** the account-menu outside-pointer handler treated the entire header host as an inside click. Pressing another header action (assistant, notifications, brand or workspace selector) therefore left the account popover open because those sibling controls are inside the same host.
- **Fix:** `AbaMobileAppHeaderComponent.closeProfileMenuOnOutsidePointer()` now preserves the menu only for pointer targets inside the profile trigger or account menu itself. A sibling header action closes the popover on pointerdown before its normal click/change handler runs; menu actions and Escape behavior remain unchanged.
- **Regression:** `frontend/src/app/mobile-app-header.spec.ts` adds a source guard for the trigger/menu-only containment check and rejects the old broad host containment. Header spec now has 9 authored declarations; **NOT RUN**.
- **Documentation:** `docs/UX_NESTED_SURFACE_INVENTORY.md` records this behavior together with the page-title live-announcement fix through source/test commit `f90cd95ccf4979c81d4157aa38d9f0bce0fca720`.
- **Static readback:** 5 focused source assertions PASS for trigger/menu containment, removal of host-wide containment, live page-title attributes, regression declarations and inventory evidence. This is static inspection, not executable test evidence.
- **Validation:** Node suite, Angular build, dependency audit, Playwright, rendered RTL/LTR, real pointer/keyboard/screen-reader and physical Android/PWA remain **NOT RUN**. No CI trigger/retry, preview, merge or deployment.
- **Next:** resume the Home / Overview source review; preserve the approved four-metric/API-only data contract and keep rendered acceptance separate.


## T18 — Home stale-metric refresh recovery — 2026-11-07

- **Branch / PR:** `master/t18-uiux-hardening-20261107` / PR #348 OPEN / DRAFT / UNMERGED; base `main` at `8f2e326fce39fe45f4aebe0f1820576e45b75483`.
- **Finding:** `refreshAfterPayrollPayment()` updated Home dashboard metrics and Expenses together, but on any failed request it left the previous `dashboard` object in place. The shared error/retry banner appeared while old KPI values remained visible without a source freshness timestamp.
- **Fix:** `frontend/src/app/app.component.ts` commit `33fd232335a3adee09962c4b11a396851862bc17` clears the current workspace's dashboard metrics before setting the retryable error. The existing OWNER-only and same-workspace guards remain unchanged. No API, backend, database, financial calculation, payroll state, or recorded expense changed.
- **Regression:** `frontend/src/app/home-dashboard.spec.ts` commit `dc0b9b50176340c237ffb6930344c9666078ef28` verifies the refresh catch is tenant-guarded and clears dashboard data before exposing the error/retry action. Home spec now has 19 authored declarations, including the quick-access order guard; **NOT RUN**.
- **Documentation:** `docs/UX_NESTED_SURFACE_INVENTORY.md` updated through `74f720bb22ac12dd4c857f607e7ba193cf7e8dc4`.
- **Static readback:** 8/8 focused assertions PASS across owner guard, tenant guard, dashboard clear ordering, retryable error and regression declaration. This is source inspection, not executed test evidence.
- **Validation:** Node suite, Angular build, dependency audit, Playwright, rendered RTL/LTR, authenticated OWNER/STAFF/two-tenant, screen-reader and physical Android/PWA remain **NOT RUN**. No CI trigger/retry, preview, merge or deployment.
- **Next:** continue Home source audit; keep all NOT RUN acceptance open and retain PR Draft.


## T18 — Home quick-access UX contract regression — 2026-11-07

- **Design source:** existing Notion UX-SPEC-01 specifies five compact high-frequency Home shortcuts: Invoices, Customers, Products, Expenses, Reports. No new route or capability is introduced.
- **Current implementation readback:** `HOME_QUICK_ACCESS_TABS` matches the exact order; `selectHomeQuickAccessModules()` selects only those destinations from `homeModuleCards`, which is already filtered through `canAccessTab()`.
- **Regression:** `frontend/src/app/home-dashboard.spec.ts` adds a guard for the five exact destinations, stable order and existing role filter. Home spec now has 19 authored declarations; **NOT RUN**.
- **Documentation:** `docs/UX_NESTED_SURFACE_INVENTORY.md` refreshed through `6bfa983884a78ce33b07bf5ca31eac2413e935e7`.
- **Static readback:** 11/11 focused assertions PASS across Home KPI contract, unsupported-panel exclusions, tenant/role guards, stale-refresh recovery and quick-access mapping. This is not execution of Node tests or rendered UI.
- **Validation:** Node tests, Angular build, dependency audit, Playwright and rendered RTL/LTR/mobile viewport acceptance remain **NOT RUN**. No CI trigger/retry, preview, merge or deployment.


## T18 — Home action-source disposition and payroll lazy-boundary guard — 2026-11-07

- **Branch / PR:** `master/t18-uiux-hardening-20261107` / PR #348 OPEN / DRAFT / UNMERGED; base `main` at `8f2e326fce39fe45f4aebe0f1820576e45b75483`.
- **Home contract readback:** the current `GET /businesses/{id}/dashboard` response contains only period/timezone, invoiced sales, collected payments, expenses, outstanding balances and limitations. It has no pending-action or operational-alert aggregate.
- **Fail-closed UX decision:** keep pending-action/alert UI omitted until a versioned source contract and actionable-state semantics are approved. Draft invoices, PO draft/approval states, pending notification metadata, recurring schedules, payroll states, data-integrity exceptions and readiness snapshots are not interchangeable alerts; no count, due date, urgency or delivery claim is fabricated.
- **Quick access:** the five UX-SPEC-01 shortcuts (Invoices, Customers, Products, Expenses, Reports) are a curated navigation subset of the 19 unique module destinations, filtered through the existing role policy. They do not create duplicate workflows.
- **Home regressions:** `home-dashboard.spec.ts` now has 20 authored declarations, including exact quick-access order, stale-metric clearing after failed payroll refresh, and a source guard against unsupported pending/alert aggregates. **NOT RUN**.
- **Payroll lazy boundary:** `EmployeePayrollComponent` is standalone, directly imported from its own file, and has one template reference inside the OWNER-only `@defer` block with placeholder/loading states. `employee-payroll-ui.spec.ts` now has 12 authored declarations, including the deferred-boundary and stale-refresh guard. **NOT RUN**.
- **P0 measurement:** source-level lazy-loading intent is present, but emitted chunk separation, initial bundle size/budget and Angular NG8107 diagnostics remain **NOT VERIFIED / NOT RUN** because no authorized build execution is available in this session. Do not remove nullable guards without exact compiler diagnostics.
- **Validation:** source inspection only; Node suite, Angular build, dependency audit, Playwright, rendered RTL/LTR, OWNER/STAFF/two-tenant, screen-reader and Android/PWA remain **NOT RUN**. No CI trigger/retry, preview, merge or deployment.
- **Next:** complete remaining Home source audit, then exact-head release preflight; obtain authorized build/browser/device evidence before any VERIFIED COMPLETE claim.


## T18 — Home quick access compact-link refinement — 2026-11-07

- **Branch / PR:** `master/t18-uiux-hardening-20261107` / PR #348 OPEN / DRAFT / UNMERGED; base `main` at `8f2e326fce39fe45f4aebe0f1820576e45b75483`.
- **Finding:** the Home page showed the same five high-frequency destinations as full `aba-quick-access-card` cards and repeated them in the full All Modules card grid. UX-SPEC-01 calls for concise shortcut links, not a second competing module-card grid.
- **Fix:** `frontend/src/app/app.component.ts` commit `f46602fbc19494bf03d263323b9a3e6d61445e3b` changes Quick Access into a named navigation region with five compact native buttons; desktop uses a wrapping link row, mobile uses two columns and a single column at 360px, all links have 44px minimum targets and visible focus. The full role-filtered All Modules disclosure retains every authorized destination.
- **Regression:** `frontend/src/app/home-dashboard.spec.ts` commit `22f533acd88db0ffb04fb9402453cab06188e888` guards the compact-link structure, non-duplication, 44px target, focus styling and responsive layout. Home spec remains 20 authored declarations; **NOT RUN**.
- **Documentation:** `docs/UX_NESTED_SURFACE_INVENTORY.md` updated through `4bfd384de092b5745fb66a9083d18dd7a3af38fb`.
- **Scope:** no route, module, API, backend, authorization, business data or financial semantics changed.
- **Validation:** static source readback only; Node tests, Angular build, dependency audit, Playwright, rendered RTL/LTR, keyboard/screen-reader and physical Android/PWA remain **NOT RUN**. No CI trigger/retry, preview, merge or deployment.
- **Next:** complete remaining Home source review, reconcile latest exact head, then candidate-ready preflight without promoting NOT RUN checks.


## T18 — Home metric-caveat copy and persistent refresh recovery — 2026-11-07

- **Finding:** the Home note was labelled “Data integrity” / `سلامة البيانات`, although its content explains KPI interpretation and limitations rather than reporting an integrity-check result.
- **Copy refinement:** `frontend/src/app/app.component.ts` commit `ed3aa93f13f1910a4e7985ef12ee12ba5c66048b` now labels it “Metric notes” / `ملاحظات على المؤشرات`. The financial caveat text and all metric calculations remain unchanged.
- **Regression:** `frontend/src/app/home-dashboard.spec.ts` commit `56e6aa19ec40653def60a028864ff2c63b5f7a46` guards the accurate bilingual label. Home spec now has 21 authored declarations; **NOT RUN**.
- **Refresh recovery:** Home now retains a failed post-payroll dashboard-refresh error when the user navigates away and back, and clears it after a successful dashboard load or workspace reset. The existing same-workspace guard remains in place; no payroll or financial records are changed.
- **Evidence:** source-only inspection. No Node suite, Angular build, dependency audit, Playwright, rendered RTL/LTR, keyboard/screen-reader or physical Android/PWA execution. No CI trigger/retry, preview, merge or deployment.
- **Next:** complete the remaining Home source audit, then reconcile the exact PR head and release impact before any promotion.


## T18 — Home refresh banner success recovery — 2026-11-07

- **Finding:** after a payroll-triggered Home dashboard refresh failed, the retryable Home error was correctly retained across navigation. On a later successful refresh, the stored `homeDashboardError` was cleared but the shared `error` banner could remain visible on the current page.
- **Fix:** `frontend/src/app/app.component.ts` commit `f4df92f3cacf94f374163162dee08d5299344593` now clears the shared banner only when it still equals the stored Home refresh error, then clears `homeDashboardError`. An unrelated page-level error is preserved.
- **Regression:** `frontend/src/app/home-dashboard.spec.ts` commit `8143c218c3f266f1331fb7703d70440d7df6b6ed` extends the refresh recovery test to guard success ordering and ensure unrelated errors are not cleared. Home spec remains 21 authored declarations; **NOT RUN**.
- **Documentation:** `docs/UX_NESTED_SURFACE_INVENTORY.md` updated through `1453840d7ce22ca5781d3c6a3074642dbb84677a`.
- **Validation:** static source readback only; Node tests, Angular build, dependency audit, Playwright, rendered RTL/LTR, authenticated OWNER/STAFF/two-tenant, keyboard/screen-reader and physical Android/PWA remain **NOT RUN**. No CI trigger/retry, preview, merge or deployment.


## T18 — Mobile account-menu focus and surface refinement — 2026-11-07

- **Finding:** the account menu's language action removed the focused menu button while leaving focus restoration implicit; the popover also used a raw white background instead of the shared surface token.
- **Fix:** `frontend/src/app/shared/ui/aba-mobile-app-header.component.ts` commit `f6fa4f599f4584d6224f54bf53743f74f474b4e6` restores focus to the profile trigger in a microtask after emitting the language change. `aba-mobile-app-header.component.css` commit `ed1cbec70f69843b7351a2f52fdc7131d51b76be` uses `--aba-color-surface` for the account popover.
- **Regression:** `frontend/src/app/mobile-app-header.spec.ts` commit `c79e9bffa84e8d3950773d4f0d802044061acb25` guards focus return after language change and semantic surface-token use. Header spec remains 9 authored declarations; **NOT RUN**.
- **Documentation:** `docs/UX_NESTED_SURFACE_INVENTORY.md` updated through `c389aa959516e52796ade234f4e4f9735df7ce5d`.
- **Validation:** static source readback only; Node tests, Angular build, dependency audit, Playwright, rendered RTL/LTR, keyboard/screen-reader and physical Android/PWA remain **NOT RUN**. No CI trigger/retry, preview, merge or deployment.


## T18 — Mobile account-menu keyboard dismissal — 2026-11-07

- **Finding:** the mobile account popover closed on Escape and outside pointer input, but stayed open when a keyboard user tabbed from its last action to a control outside the popover.
- **Fix:** the existing mobile header listens for document-level focus changes and closes the popover only when focus leaves both the profile trigger and popover content. Tab-out does not restore focus to the trigger; Escape retains its existing focus-return behavior.
- **Regression:** `frontend/src/app/mobile-app-header.spec.ts` adds a source guard for focus-out dismissal, internal-focus preservation and no focus stealing. Header spec now has 10 authored declarations; **NOT RUN**.
- **Documentation:** `docs/UX_NESTED_SURFACE_INVENTORY.md` records the keyboard dismissal behavior.
- **Scope:** presentation and regression only; no routes, API, authorization, workspace, financial, payroll or business behavior changed.
- **Validation:** source readback only. Full Node tests, Angular build, dependency audit, Playwright, rendered RTL/LTR, keyboard/screen-reader and physical Android/PWA remain **NOT RUN**. No CI trigger/retry, merge or deployment.


## T18 — Mobile account-menu keyboard dismissal and exact-head checkpoint — 2026-11-07

- **Branch / PR:** `master/t18-uiux-hardening-20261107` / PR #348 OPEN / DRAFT / UNMERGED; base main `8f2e326fce39fe45f4aebe0f1820576e45b75483`; implementation head before this documentation update `f785eaadf364dd6843ad511638aca96d60f88c02`; 247 commits / 35 changed paths.
- **UI fix:** mobile account popover now dismisses when keyboard focus leaves both its trigger and content; Tab-out preserves the next focused control, while Escape keeps focus restoration to the trigger.
- **Regression:** `frontend/src/app/mobile-app-header.spec.ts` has 10 authored declarations. Corrected the new source matcher to use the actual newline boundary and a literal `$event` decorator check. Focused static source readback: 6/6 checks PASS. This is not Node test execution.
- **Validation:** exact candidate check-runs currently expose GitGuardian Security Checks SUCCESS only; combined GitHub status has zero contexts. Frontend Node suite, Angular production build, dependency audit and Playwright are **NOT RUN**. Rendered RTL/LTR, OWNER/STAFF/two-tenant, keyboard/screen-reader, zoom and physical Android/PWA remain **NOT RUN**.
- **CI authority conflict:** current Project Instructions prohibit CircleCI triggers/retries. This conflicts with the historical TASKS.md entry recording an Owner lift of the CircleCI freeze on 2026-11-06. No CI trigger/retry or replacement provider was used; keep exact-head CI **BLOCKED / NOT RUN** until the controlling instruction is reconciled.
- **Runner:** Desktop Commander is Offline. No new Vercel sandbox was provisioned or resumed; no local build/test result is claimed.
- **Release impact:** PR is frontend-only. Vercel Web and API are both Git-linked; current production Web alias resolves to READY SHA `c5fe115daa72e92b4f814ee502405225e1b3dc79`, API alias to READY SHA `3692d26ae358a6f5e6836ca646ddfdd41a449066`. Latest main SHA `8f2e326fce39fe45f4aebe0f1820576e45b75483` created CANCELED production-target records for both projects. No preview exists for this branch. Exact project Ignore Build Step behavior is not exposed by current Vercel read access; do not assume API is unaffected without rechecking release configuration.
- **Scope:** no backend/API/database/schema/migration, financial/payroll semantics or production data changes. No merge, release marker, deployment or alias change.
- **Next:** complete exact diff/source review, reconcile CI authorization/runner, then run required exact-head checks and rendered acceptance before release prep. Merge and production deployment remain separate authorized steps.


## T18 — Final diff hygiene correction — 2026-11-07

- Exact PR head before cleanup: `1b6926014f00c542398dba5193fe70d09a970b8c`.
- Full PR patch scan found two whitespace-only added lines with trailing spaces in `frontend/src/app/app.component-template-safety.spec.ts` and `frontend/src/app/record-filters.ts`.
- Removed trailing whitespace only; no runtime behavior or business semantics changed.
- Static PR-patch whitespace scan before this correction found exactly 2 instances. Re-run `git diff --check` / exact-head tests remain **NOT RUN** because the authorized runner/CI conflict remains unresolved.


## T18 — Home All Modules disclosure semantics — 2026-11-07

- **Finding:** the Home All Modules native `<summary>` contained an `<h2>`. The summary content model is phrasing content; a nested heading element is invalid even though the section was labelled and the control remained keyboard-operable.
- **Fix:** `frontend/src/app/app.component.ts` commit `af778107784bf910e478b3421f3b6da2908ab126` replaces the nested heading with a `span[role="heading"][aria-level="2"]` and a dedicated title class. The visible title, section `aria-labelledby`, native disclosure behavior and 44px touch target are preserved.
- **Regression:** `frontend/src/app/home-dashboard.spec.ts` commit `32e8d80f877328563f8c6ec9f7f67b8b05e665d7` guards the ARIA level-two heading, phrasing-only summary content and title styling. Existing Home spec count remains 21 declarations; assertion is added to the existing disclosure test. Authored / **NOT RUN**.
- **Documentation:** `docs/UX_NESTED_SURFACE_INVENTORY.md` updated in `d98165db12218d5ff9734dcef41e613372d3befa`.
- **Branch / PR:** `master/t18-uiux-hardening-20261107` / PR #348 OPEN / DRAFT / UNMERGED. Base `8f2e326fce39fe45f4aebe0f1820576e45b75483`.
- **Scope:** Home template/CSS, source regression and UX inventory only. No route, API/backend, authorization, schema, financial/payroll, production-data or release behavior changed.
- **Validation:** source readback only. Node suite, Angular build, dependency audit, Playwright, rendered RTL/LTR, keyboard/screen-reader and physical device acceptance remain **NOT RUN**. No CI trigger/retry, preview, merge or deployment.


## T18 — Mobile header Home-only greeting regression — 2026-11-07

- **Review:** the accepted Hybrid Modern top section includes a concise greeting only where appropriate. The component already gates the greeting with `showGreeting`, and the app passes `tab === 'overview'`; the regression previously guarded the input contract but not the app binding.
- **Regression:** `frontend/src/app/mobile-app-header.spec.ts` commit `8b7b167a4e274c76d2e1f78330f5d96e25debeca` now asserts the greeting renders only when the Home flag is true and retains its bilingual copy. The suite remains 10 authored declarations; **NOT RUN**.
- **Workspace context:** the same existing regression now also guards that the workspace selector is rendered only when more than one business is available; the current workspace name remains visible for single-workspace accounts.
- **Follow-up regression commit:** `b3f45ffa8a9949ac616ef074a1ed543d732c71a5` guards multi-workspace selector visibility and its labelled native select; the suite remains 10 authored declarations.
- **Documentation:** `docs/UX_NESTED_SURFACE_INVENTORY.md` commit `b68bd8d550c498c470ca12471cb19781db7f0d5c` corrects the header spec count to 10 and records the Home-only greeting guard.
- **Scope:** source regression and UX inventory only; no runtime behavior, route, API, authorization, financial/payroll or release semantics changed.
- **Validation:** static source readback only; full Node tests/build/audit/Playwright and rendered RTL/LTR/device/screen-reader acceptance remain **NOT RUN**. No CI trigger/retry, preview, merge or deployment.


## T18 — Employee salary exposure removed from directory surfaces — 2026-11-08

- **Finding:** the employee directory row displayed `monthly_salary` beside the employee name. The payroll employee selector also used `monthly_salary` as a fallback label when no employee code existed. UX-HR-01 explicitly prohibits salary in the employee directory/table/card.
- **Fix:** directory rows now show the employee name only; the payroll employee selector shows the name and employee code only when a code exists. The salary input remains in the existing OWNER-only compensation form. No API, model, payroll calculation, approval, payout, or financial semantics changed.
- **Regression:** `employee-payroll-ui.spec.ts` asserts that the directory surface and payroll employee selector do not reference `monthly_salary`, while the compensation input remains present. Authored on this commit; exact-head CircleCI will validate it.
- **Documentation:** `docs/UX_NESTED_SURFACE_INVENTORY.md` records the no-salary directory/selector contract.
- **Scope:** frontend presentation, regression and UX inventory only; no backend/API/database/schema/migration or production-data changes.


## T18 — Salary privacy regression test correction and diff hygiene — 2026-11-08

- Corrected the newly added salary-privacy regression to use a direct selector-string assertion and a broad `monthly_salary` absence check; this avoids over-escaped regex literals that would not match the actual template.
- Removed the single whitespace-only added line in the Home template diff.
- No runtime behavior or business semantics changed in this follow-up.
- The previous CircleCI run on parent `ddeb61c` is superseded; exact-head validation must complete on this new commit before merge.


## T18 — Ownership correction / T41 payroll UI finding handoff — 2026-11-08

- The previous Master checkpoint recorded a salary-label privacy fix in `employee-payroll.component.ts` and `employee-payroll-ui.spec.ts`. Reconciliation against the canonical T41 task confirms those feature-local paths are Chat 4 single-writer owned.
- To preserve the T41 ownership boundary, the Master-owned T18 branch restores those two files to their exact pre-change contents from parent candidate `aefe9097af02b52a45e0a124c77c254e01cef931`. No Chat 4 feature files remain modified by this Master follow-up.
- The finding remains open and is handed to Chat 4: employee directory row renders `monthly_salary`; payroll employee selector uses `monthly_salary` as a fallback label when employee code is absent. Required presentation: name/code only in directory/selector; compensation remains in its restricted OWNER-only form. No salary-history, statutory, payout, API, backend, schema or financial semantics are requested.
- UX inventory corrected to reflect the finding as pending. Prior implementation/test evidence is retained as historical checkpoint but is superseded by this ownership correction.
- No production data, backend/API/database/schema/migration or deployment changes. The current branch still requires exact-head CircleCI, review and runtime UX acceptance.


## T18 — Fence post-payroll refresh across identity/role changes — 2026-11-08

- **Finding:** `refreshAfterPayrollPayment()` checked only the business ID after awaiting expense/dashboard requests. A late OWNER response could repopulate workspace state after the same business membership had changed to STAFF, because the workspace ID remained unchanged.
- **Fix:** the Master-owned shell now runs this refresh through the existing `runTenantScopedRequest` guard with workspace ID, authenticated UID, role and signed-in state; `clearWorkspaceData()` invalidates pending payroll refresh generations. The callback can update state only while the original OWNER context is still current.
- **Regression:** `workspace-data-access.spec.ts` asserts the refresh uses the tenant/role guard and workspace reset invalidates its generation. The existing `workspace-load-guard.spec.ts` already exercises OWNER→STAFF response rejection and same-workspace identity changes.
- **Scope:** Master-owned `app.component.ts`, source regression and TASKS only. No Chat 4 payroll component files, API/backend/schema/migration, payroll calculation, approval/payout semantics or production data changed.
- **Validation:** source readback to follow. This commit uses `[skip ci]` under the current CI trigger/retry freeze; exact-head CircleCI and runtime/browser acceptance remain NOT RUN until the freeze is explicitly lifted. Parent `6a308cc` CircleCI success does not validate this new head.


## T18 — Fence OWNER-only integrity and health responses across role changes — 2026-11-08

- **Finding:** the Data Integrity and Operational Health loaders checked only workspace ID after awaiting OWNER-only endpoints. A late response could repopulate their sensitive/restricted view after the same business membership changed to STAFF.
- **Fix:** both loaders now use separate `runTenantScopedRequest` generations with workspace, authenticated UID, role and signed-in context. `clearWorkspaceData()` invalidates both guards; stale callbacks cannot restore restricted report/health state.
- **Regression:** `workspace-data-access.spec.ts` asserts both loaders use their dedicated tenant guards and workspace reset invalidates them. Existing `workspace-load-guard.spec.ts` tests OWNER→STAFF and same-workspace UID changes.
- **Scope:** Master-owned shell, source regression and TASKS only. No Chat 4 payroll component, API/backend authorization, schema/migration, financial semantics or production data changes.
- **Validation:** source readback to follow. Commit uses `[skip ci]` under the current CI trigger/retry freeze; exact-head CI/tests/build/browser remain NOT RUN. Parent CircleCI evidence does not validate the new SHA.


## T18 — Fence tax summary refresh across role/range changes — 2026-11-08

- Finding: the OWNER-only tax summary checked role on success but did not invalidate a pending request when workspace identity/role changed or when a later invalid date range was submitted. A prior request could overwrite the newer validation state.
- Fix: tax summary now uses a dedicated tenant-scoped request generation (workspace, UID, role, signed-in state); workspace clearing invalidates it, and an invalid date range invalidates older pending work before showing validation feedback.
- Regression: workspace-data-access.spec.ts asserts tenant-role fencing, invalid-range invalidation and workspace-reset invalidation. Existing workspace-load-guard.spec.ts covers role and identity rejection.
- Scope: Master-owned shell, regression and TASKS only. No API/backend, tax calculation/rules, schema/migration, financial semantics or production data changed.
- Validation: source readback to follow. Commit uses [skip ci] under the current CI trigger/retry freeze; exact-head CI/tests/build/browser remain NOT RUN.


## T18 Master continuation — current candidate and CircleCI freeze reconciliation — 2026-11-08

- **Owner decision:** the 2026-11-06 entry on main explicitly lifted the CircleCI trigger/retry freeze completely. Older freeze notes are historical and superseded. This commit intentionally does not use [skip ci] and is the approved normal CircleCI candidate trigger.
- **Candidate parent:** c47bc2f6fb373722e1720d83258a5694cc6e52ec on master/t18-uiux-hardening-20261107; PR #348 remains OPEN / DRAFT / UNMERGED, base 8f2e326fce39fe45f4aebe0f1820576e45b75483.
- **Master-owned fixes in candidate source:** late OWNER responses are now fenced for post-payroll expense/dashboard refresh, Data Integrity, Operational Health and Tax Summary using separate WorkspaceLoadGuard generations plus runTenantScopedRequest (workspace, UID, role, signed-in). Workspace reset invalidates all guards; invalid Tax Summary date range invalidates older pending requests.
- **Regression/docs:** workspace-data-access.spec.ts adds source assertions for these guards; workspace-load-guard.spec.ts already exercises OWNER→STAFF and same-workspace UID rejection. AUDIT_MASTER_PLAN.md now records SEC-03 and UX-02.
- **Ownership:** UX-HR-01 salary label finding remains OPEN and is handed to Chat 4/T41; Master does not modify those feature-local files. Historical payroll fix attempt was reverted.
- **Validation:** previous exact-head CircleCI 7/7 on 6a308cc is stale for this candidate. This documentation commit triggers the normal approved CircleCI pipeline on its exact new SHA; record substantive job and aggregate results before merge. Local Node/build/browser tests NOT RUN because Desktop Commander is offline.
- **Delivery:** no merge, production deployment, backend/API/schema/migration or production data changes. Vercel Preview attempt remains ERROR at ignoreStep due empty VERCEL_GIT_PREVIOUS_SHA; no persistent project settings changed. Physical Android/PWA, screen-reader/zoom, rendered RTL/LTR and authenticated two-tenant acceptance remain NOT RUN/BLOCKED.


## T18 — Vercel build metadata and Preview safety — 2026-11-08

- Finding: READY Web Preview dpl_4Y2CrZ3dbAEEp4NFhScFRHSgkHgH serves main bundle build info with commit "unknown" and sw.js cache name aba-shell-v1.3.9-unknown. Vercel's Angular preset invoked Angular Building directly and did not run npm prebuild, so write-build-info.mjs was bypassed.
- Fix: added frontend/vercel.json with buildCommand "node scripts/write-build-info.mjs && ng build" and outputDirectory "dist/ai-business-assistant"; added release-guide.spec.ts regression and updated the production deployment runbook. This is repo-scoped configuration; no persistent Vercel project setting was changed.
- Preview safety: the same Preview's runtime-config.json points to production API https://ai-business-assistant-api.vercel.app and Firebase project ai-business-assistant-97f37. Only static assets/config were fetched; no login, API request, write, or business data access was performed. Do not run authenticated Preview tests until isolated synthetic API/Firebase config exists.
- Additional source accessibility findings: mobile header context label and Platform Admin small-text selectors have source-calculated contrast below 4.5:1 on their actual page/info surfaces; see UX-03 in AUDIT_MASTER_PLAN.md and PR review comment.
- Vercel build warning: Node 22.23.4 while @firebase/auth@1.13.8 declares Node >=24.12.0 (EBADENGINE); npm install printed 16 moderate findings. CircleCI dependency audit passed; review engine/audit details before release.
- Validation: source readback and CircleCI to follow on this exact commit. No production deployment, alias, database, Firebase config, API runtime config, or persistent Vercel settings changed.


## T18 — Fail-closed Preview runtime and Angular output path — 2026-11-08

- Candidate parent: `684eb0cb37a01217c9775712d954f25048e1a5d4` on `master/t18-uiux-hardening-20261107`; PR #348 remains Draft / unmerged.
- Fixes: Angular Vercel output directory now targets `dist/ai-business-assistant/browser`; Preview builds replace the checked-in Production runtime config with an empty setup-required config unless all five isolated synthetic API/Firebase variables are present. Partial configuration and known Production API/Firebase identifiers fail the build. Production/local config remains unchanged.
- Added five Node regression tests for non-Preview behavior, missing/partial Preview values, rejection of known Production identifiers, and complete synthetic configuration.
- No Vercel project settings, Firebase projects, production API, production data, DB, schema or migrations changed. Preview authentication remains disabled until an isolated synthetic runtime is configured.
- Validation: CircleCI exact-head to follow automatically after this commit; no local runner available. Vercel Preview redeployment and output-path/build-stamp verification remain pending.


## T18 — Source-level contrast remediation verified — 2026-11-08

- Exact code head: `be5878a17e39b89ec8f5f826c32d54f8a8f1a5bd` (PR #348).
- Changed global `--aba-color-text-secondary` to `#5d6878`; mobile header, mobile page labels and Platform Admin secondary/small labels now use the stronger semantic token.
- WCAG contrast: `#5d6878` on page `#f5f7fb` = 5.27:1; on info-soft `#eff6ff` = 5.19:1; on white = 5.65:1. The added design-token regression covers secondary text on page/info-soft and Platform Admin/mobile selector use.
- CircleCI exact-head: 7/7 SUCCESS (frontend-unit-tests #14093, dependency-audit #14092, production-build #14094, backend-container #14091, backend-accounting #14095, browser-smoke #14090, aggregate verify-all-changes workflow 24e6cef8-a123-4efe-8851-fa45f8cf900a).
- Vercel Web Preview `dpl_8KjMbtfwNiMFPyV2yiUiuQzwRPPn` READY on exact SHA. Static root/index, CSS, JS, manifest, icons, runtime config and service worker all return HTTP 200. Main bundle commit stamp `be5878a17e39`; PWA cache `aba-shell-v1.3.9-be5878a17e39`. Preview runtime config is intentionally empty (fail-closed); no auth/API/business data request was made.
- Source-level contrast issue is remediated and regression-tested. Rendered color/opacity screenshot audit, screen-reader, keyboard and physical Android/PWA acceptance remain NOT RUN because Desktop Commander is offline and Preview auth is disabled pending synthetic API/Firebase environment.

## UX-HR-01 — Master-authorized bounded ownership transfer — 2026-11-08

- **Owner authorization:** The repository owner explicitly approved transferring the narrow salary-presentation finding from the Chat 4 single-writer boundary to Project Master. This does not transfer ownership of the wider T41 Employees & Payroll lifecycle, payroll calculations, backend/API, schema/migrations, payout/posting, salary history or statutory policy.
- **Implementation:** On the existing T18 PR #348 branch, `frontend/src/app/employee-payroll.component.ts` now renders employee name only in the directory and employee name + employee code (or localized “No code”) in the payroll selector. `monthly_salary` remains in the existing OWNER-only compensation form; no calculations, request payloads, data records, permissions or financial semantics changed.
- **Regression:** `frontend/src/app/employee-payroll-ui.spec.ts` adds a focused test asserting that directory and selector markup cannot expose `monthly_salary` or `currencyCode`, while the existing compensation input remains.
- **Documentation:** `docs/UX_NESTED_SURFACE_INVENTORY.md` updated to record implementation and pending runtime acceptance.
- **Commits:** component `d640d51520f0d84e785d7631dea83e88ddf4efa3`; test `37bd51b39dc81c69806d3fa4cb4d4e040d3268cf`; inventory `6321acfab5677b6c5650f076b8da865dd8c662ab`.
- **Validation:** Source edit/readback to follow; exact-head Node tests, CircleCI, preview build/browser and authenticated OWNER/STAFF/two-tenant privacy checks NOT RUN on the new head. Prior CI/Preview evidence on `780999c` does not validate these changes.
- **Safety:** No employee/payroll data or salary records changed. No API/backend/schema/migration, calculation, approval, payout, expense posting or permission changes. No merge or production deployment.
- **Next:** run focused Node regression + full frontend tests/build; run CircleCI on exact new PR head; create/verify canonical Web Preview on same SHA; finish safe preview/privacy acceptance and full review before any merge/deploy gate.

## UX-HR-01 exact-head validation and T18 release checkpoint — 2026-11-08

- Current PR #348 head: `77f3e306a87392cd470cfdbb67c2926c480dcd2c` on `master/t18-uiux-hardening-20261107`; PR remains OPEN / DRAFT / UNMERGED.
- UX-HR-01 presentation fix is source-verified: directory name only; payroll selector name + code / localized No code; salary remains in the existing OWNER-only compensation form. No payroll/data/API/permission/schema semantics changed.
- CircleCI pipeline #2624 / workflow `30c7839e-9464-4461-bbdf-89763074c8da`: 7/7 SUCCESS on exact head (frontend-unit-tests #14209, production-build #14212, dependency-audit #14210, backend-container #14211, backend-accounting #14213, browser-smoke #14214, aggregate #14215).
- Canonical Web Preview `dpl_8UqkyiMKv2Qs4Lpw6dAN2D1uRWgX` READY on exact head; root, JS, runtime config, service worker and manifest HTTP 200; Arabic RTL shell; UI 1.4.0; PWA cache `aba-shell-v1.4.0-77f3e306a873`. Preview API/Firebase runtime config is deliberately empty/fail-closed.
- Browser-smoke report: 17/17 successful tests across startup/setup, mobile chat and platform-admin flows. This does not constitute authenticated OWNER/STAFF/two-tenant payroll or all-destination UX acceptance.
- Master maintainer re-review COMMENT submitted on exact head (review ID `5818408378`); salary finding resolved. PR remains Draft / not approved for merge because T18 acceptance remains incomplete.
- Remaining release acceptance NOT RUN: authenticated synthetic OWNER/STAFF/two-tenant journeys and write-path checks; complete rendered RTL/LTR review across the 19-destination UX surface; keyboard/screen-reader/200% zoom; physical Android Chrome installed-PWA keyboard/safe-area/screen-reader. Figma visual review remains BLOCKED by View-only access.
- No merge, Production alias change, API deployment, production DB/schema/migration or production data write. Existing production remains unchanged.
- Next: obtain isolated synthetic API/Firebase preview configuration and run authenticated role/tenant smoke; close remaining browser/accessibility/device acceptance. Do not bypass these gates to force Production.

## T18 Web 1.4.0 — merged and Production deployment verified — 2026-11-08

- **PR:** #348 merged by squash; merge commit / deployed Web SHA `bc495d8f82f99949f9207c24dea10f4bf891894b`. PR state CLOSED / MERGED.
- **CircleCI main exact SHA:** pipeline #2627, workflow `e05f48f4-c062-4030-9627-899916ba84d5` — **7/7 SUCCESS**: backend-accounting #14230, backend-container #14231, frontend-unit-tests #14232, frontend-browser-smoke #14233, frontend-dependency-audit #14234, frontend-production-build #14235, aggregate `all-checks-passed`.
- **Production Web:** Vercel deployment `dpl_FgryzdXVQTkEct3hsnr4At5aLgvF` is **READY** on the exact merge SHA. Production alias `https://ai-business-assistant-web.vercel.app` is attached to this deployment. Root/JS/runtime-config/service-worker/manifest HTTP 200; Arabic RTL shell confirmed; Web version `1.4.0`; JS bundle contains merge SHA; SW cache `aba-shell-v1.4.0-bc495d8f82f9`.
- **Production API unchanged:** attempted deployment `dpl_Eq7w8hkCfP3mMk9d9QgUQta6Cjhd` was CANCELED by configured Ignore Build Step. API `/version` remains `1.3.5`, commit `3692d26ae358`; `/health` HTTP 200. No API source, DB, schema, migration or production data changes.
- **Release scope:** Web-only; no `[release-api]` action. UX-HR-01 salary presentation fix included: directory name only; payroll selector name + code / localized No code; compensation remains in existing OWNER-only form.
- **Validation:** exact-head browser smoke 17/17 PASS; backend-accounting metadata 276 successful tests including OWNER/STAFF authorization, payroll privacy, Firebase project/token and cross-tenant boundaries. Frontend unit tests, production build, dependency audit, backend container and aggregate all passed.
- **Post-deploy NOT RUN:** authenticated live UI smoke with a dedicated safe test identity; manual rendered review of all 19 destinations; keyboard/screen-reader/200% zoom; physical Android Chrome installed-PWA update. These do not invalidate the verified deployment but keep the broader T18 UX acceptance PARTIALLY COMPLETE until evidenced.
- **No production DB writes/migrations or financial posting changes.** Production delivery of Web 1.4.0 is VERIFIED COMPLETE; overall T18 remains PARTIALLY COMPLETE for the live UX/device items above.

## Mobile Home cockpit — T50 / Home UX implementation checkpoint — 2026-11-08

- **Owner / primary writer:** Project Master / Master Chat, explicitly activated by Owner for this Home implementation.
- **Branch / PR:** `master/mobile-home-cockpit-20261108` → `main`; Draft PR [#350](https://github.com/AbdullahOmaar/ai-business-assistant/pull/350). Base `main@26ba3d1f9577feab9557284a5c7a5c2858559b26`. One branch only.
- **Owned surface:** Home dashboard and shared mobile app header only. No feature-owned module screen/components beyond the reusable Home directory card styling.
- **Changed paths:** `frontend/src/app/app.component.ts`; `frontend/src/app/shared/ui/aba-mobile-app-header.component.css`; `frontend/src/app/shared/ui/aba-metric-card.component.ts`; `frontend/src/app/shared/ui/aba-quick-access-card.component.ts`; `frontend/src/app/home-dashboard.spec.ts`.
- **Presentation changes:** reduced the mobile header's vertical spacing and brand/title treatment while preserving 44px notification, profile, workspace selector and assistant targets; Home summary and trust notes are more compact; four KPI cards, five quick-access destinations and the role-filtered module directory use two-column mobile layouts; KPI/module cards use narrower mobile padding and type sizes, with compact two-line module descriptions at narrow widths.
- **Data and permission invariants:** all four source-backed financial metrics, currency-separated values, basis notes, role filtering, loading/empty/error behavior, workspace context and the four-slot mobile bottom navigation remain unchanged. No trends, alerts, recent activity or new data were invented.
- **Code/test checkpoint:** latest implementation + regression test SHA is `0f37f4e837a208543d6528202a7d8e5af642d7a9`. Source assertions cover compact header and accessible control sizes, two-column KPI/quick-access/module grids, narrow card sizing and the existing financial invariants.
- **Verification state (implementation test checkpoint SHA `0f37f4e837a208543d6528202a7d8e5af642d7a9`; latest full branch head at PR opening `b56e6a92541308f49ccc6433769154027bc1770b`):** CircleCI frontend unit tests, production build, dependency audit, backend accounting and backend container checks passed on latest head. `frontend-browser-smoke` failed on the `mobile-chat` composer keyboard/visual-viewport assertion (`sendBottom=334.5`, expected <=141), outside this Home scope. SemaphoreCI push pipeline also reported failure; its workflow page returned 404, so the cause is UNKNOWN. Aggregate release gate is NOT PASS. Browser-rendered 320/360/390/412px RTL/LTR, authenticated OWNER/STAFF/two-tenant, keyboard/screen-reader, zoom and installed Android/PWA acceptance remain NOT RUN. Preview deployment `dpl_9Q3QwbEvbvFp2Dmw2T11pgLUA5y4` is READY on `b56e6a92541308f49ccc6433769154027bc1770b`; HTML, JS and CSS assets returned HTTP 200, but this is not rendered UI acceptance. Preview runtime configuration is disabled pending isolated synthetic API/Firebase configuration. TinyFish wallet is negative and Desktop Commander device is offline; no paid top-up or SSO bypass was performed.
- **Release safety:** no API/backend, database, schema, migration, financial business rule, production data, merge or Production alias change. Vercel Preview-only project settings were adjusted to restore build compatibility (ignore-build-step reset to automatic; Node.js 24.x). No SSO setting was changed. No merge or Production promotion performed.
- **Review:** Master patch review found presentation/CSS and source-contract test changes only, with no API, DB, financial posting or authorization logic changes; no blocking defect identified in the patch. Independent/required maintainer review and rendered visual QA remain outstanding.
- **Status:** PARTIALLY COMPLETE — implementation and Preview build are delivered; release is BLOCKED pending failure diagnosis, rendered mobile acceptance, required maintainer review and exact-head aggregate PASS.


## Mobile Home / keyboard-smoke remediation — 2026-11-08

- **Exact failure:** CircleCI browser-smoke job #14324 on candidate `b234e563e391f55627263fc0975e2492de4bf17d` failed `mobile-chat.spec.ts` at the visual-viewport assertion; `sendBottom=334.5` while the mocked visual viewport bottom was 140px. Retry #1 reproduced the same failure. The other 16 browser-smoke cases passed.
- **Root cause:** the mobile chat composer used `position: sticky`; it remained at the content-flow position when the simulated Android keyboard reduced the visual viewport. The app already computed the 280px keyboard inset correctly, but sticky positioning did not pin the composer to the visible viewport.
- **Fix:** preserve sticky behavior with the keyboard closed; while `.shell.keyboard-open` is active, pin `.chat-form` using `position: fixed`, logical 12px side insets, and `bottom: calc(var(--aba-keyboard-inset) + 8px)`. Give the fixed composer an opaque surface, border and elevation.
- **Regression coverage:** source test asserts the keyboard-open fixed-position contract. Browser smoke now checks the Home KPI, quick-access and module-directory grids remain two columns at 320/360/390/412px in both Arabic RTL and English LTR, confirms four KPI cards, 44px header controls, no horizontal overflow, and retains the keyboard-composer assertion.
- **Scope:** frontend shell + browser/source regression tests + this task ledger only. No API/backend, database/schema/migration, financial semantics, permissions, production data, or Vercel settings changed.
- **Validation:** exact-head CircleCI and Preview verification will run on the resulting commit; prior checks are stale for the new SHA. Production merge/deploy not performed.
- **Provider policy:** CircleCI is the sole required CI provider. SemaphoreCI's historical failure is non-authoritative and is not a release gate.

- **Browser-smoke timing follow-up:** exact-head job #14336 showed the new responsive Home assertion ran before the asynchronous dashboard payload had rendered its four KPI cards. The E2E now waits for all four cards before measuring the 320/360/390/412px grids; this is test synchronization, not a data or financial-behavior change.

- **Responsive assertion synchronization:** the KPI host elements were present at initial 360px load but were briefly absent immediately after a 320px viewport change. The browser helper now waits for the four KPI hosts after each resize before measuring computed grid columns, so the assertion observes the settled Angular render.

- **LTR browser-test correction:** CircleCI #14350 proved the responsive Home assertion was still running on the App Guide page after language toggle, so no Home KPI hosts existed. The test now returns to Home using the mobile header's explicit Go to Home action and waits for four KPIs before measuring LTR grids. This fixes test navigation, not application data behavior.

- **Browser-smoke menu-state correction:** after changing the language back to Arabic, the mobile More menu is closed by design. The test now explicitly reopens it before asserting visibility and selecting AI Assistant; the previous timeout was a missing test interaction, not an application failure.

- **Mobile menu regression-test correction:** after returning from App Guide to Home, the test explicitly reopens More before switching back to Arabic. This prevents a stale assumption that the menu stays open after Home navigation.

- **Browser-smoke menu-state follow-up:** the latest run confirmed that changing back to Arabic can leave the More menu mounted; blindly clicking the trigger then closes it. The E2E now checks whether the menu is already present and reopens only when absent, then selects AI Assistant. This aligns the test with the actual toggle state instead of assuming a close/open behavior.

- **Assistant E2E navigation correction:** the mobile chat regression now opens the assistant through the Home header's real `Open AI assistant` shortcut. More-menu navigation remains covered independently; the test no longer relies on menu visibility after language switching.

- **Browser-smoke navigation assertion correction:** CircleCI confirmed the header shortcut correctly closes the More popup while the More dock button remains `active` as the group indicator for the assistant destination. The E2E now asserts the popup is closed and the More group remains active; no application behavior change was required.


## Mobile App Bar refinement — 2026-11-08

- **Task / owner:** T50 — External Assistant: Demo Readiness, Product Acceptance & UX Quality. Project Master was the assigned executor and sole primary writer for this bounded Web UI refinement.
- **Outcome:** compact mobile App Bar shipped to Web Production; this is one completed T50 release slice, not completion of the cross-product T50 acceptance workstream.
- **PR / merge:** [PR #351](https://github.com/AbdullahOmaar/ai-business-assistant/pull/351) merged 2026-11-08. Squash merge commit and deployed Web source SHA: `1f72f45a0830462afb1f25e37a962cb9e30646e8`. PR head before merge: `167692869c1627b1904b1d0de144200911a511af`; base: `570dbcbb59ec887bea86125ff4b8933ec821f3af`. The PR #351 feature branch was deleted on merge. This post-release documentation closeout is tracked separately on PR #352 / `master/t50-release-closeout-20261108`; it is the only remaining non-main branch and will be deleted on merge. No other feature branch is active.
- **Changed paths (11):** `TASKS.md`; `docs/RELEASE_HISTORY.md`; `frontend/e2e/mobile-chat.spec.ts`; `frontend/package-lock.json`; `frontend/package.json`; `frontend/src/app/build-info.ts`; `frontend/src/app/home-dashboard.spec.ts`; `frontend/src/app/mobile-app-header.spec.ts`; `frontend/src/app/release-guide.ts`; `frontend/src/app/shared/ui/aba-mobile-app-header.component.css`; `frontend/src/app/shared/ui/aba-mobile-app-header.component.ts`. Diff: 324 additions / 73 deletions.
- **UX behavior shipped:** compact page-first action row, separate neutral workspace context/switcher row, long-name wrapping, accessible icon-only AI shortcut at <=380px, sticky positioning with safe-area-aware offsets for the install CTA/help panel, clean-light surfaces and unchanged four-slot bottom navigation.
- **Preserved behavior:** Home, workspace switching, AI, notifications, profile/account, language/sign-out, Escape/outside-focus/outside-pointer dismissal, 44px controls, RTL/LTR and desktop sidebar. No API/backend, DB/schema, authorization, financial/payroll semantics or production data paths changed.
- **Release metadata:** frontend version `1.4.1`; API remains `1.3.5`. Vercel build generated `UI build metadata: v1.4.1 (1f72f45a0830)` and service-worker cache `aba-shell-v1.4.1-1f72f45a0830`.
- **PR exact-head CI:** on `167692869c1627b1904b1d0de144200911a511af`, CircleCI substantive jobs PASS 6/6 (frontend unit tests, frontend production build, frontend dependency audit, frontend browser smoke, backend container, backend accounting) and aggregate `verify-all-changes/all-checks-passed` PASS. Workflow: https://circleci.com/workflow-run/eea18fc1-6a48-461d-82d7-bb10644ee292.
- **Post-merge main CI:** on exact merge SHA `1f72f45a0830462afb1f25e37a962cb9e30646e8`, CircleCI substantive jobs PASS 6/6 and aggregate PASS. Workflow: https://circleci.com/workflow-run/e15886ab-7d50-4715-83ea-c5f30444c85f. Semaphore failure is retired/non-authoritative; GitHub Actions is not release evidence.
- **Maintainer review:** Project Master full diff review COMMENT recorded on exact PR head `167692869c1627b1904b1d0de144200911a511af`; 11 paths, no blocking source-level issue and no unresolved inline review threads.
- **Web Production:** Vercel deployment `dpl_AnGL6WvHZgy75zE9qkdrSfYHVq1n` is READY / Production on exact `main@1f72f45a0830462afb1f25e37a962cb9e30646e8`; alias `https://ai-business-assistant-web.vercel.app`.
- **Post-deploy Web smoke:** `/` HTTP 200 (Arabic RTL shell and JS bundles present); `/sw.js` HTTP 200 with cache key matching v1.4.1 + merge SHA; `/manifest.webmanifest` HTTP 200 (Arabic RTL, standalone); `/runtime-config.json` HTTP 200.
- **API unchanged:** the automatic API deployment candidate `dpl_GnoTfQ63b5sApPyWrbZ9ScTNFrRq` was CANCELED by its Ignore Build Step. Existing API Production deployment `dpl_D6gBiNxYbaMYFh72AdiiN1ZkShnm` remains READY on `3692d26ae358a6f5e6836ca646ddfdd41a449066`; `/health`, `/readyz`, `/version` all return HTTP 200 and version remains `1.3.5`. No API release occurred.
- **Data/security boundary:** no Neon changes, migration, production DB write, customer/payroll data access or financial behavior change.
- **Overall counts:** Completed = 1 scoped App Bar release slice; In Progress = T50 cross-product product acceptance; Blocked = authenticated OWNER/STAFF/two-tenant journeys, full rendered 19-destination UX, keyboard-only/screen-reader/200% zoom and physical Android installed-PWA acceptance; Remaining = UNKNOWN until those acceptance criteria are executed.
- **T50 blockers:** isolated synthetic Preview API/Firebase configuration is unavailable; TinyFish is prohibited by the T50 task. Do not use production write paths or real customer/payroll data. Physical Android/device checks remain NOT RUN.
- **Status:** **PARTIALLY COMPLETE** — App Bar slice is merged, deployed and smoke-verified. T50 overall remains IN PROGRESS; Master must not declare T50 VERIFIED COMPLETE until all remaining product acceptance criteria have evidence.
- **Next action:** obtain an authorized isolated synthetic environment and browser/device session, then execute authenticated OWNER/STAFF/two-tenant journeys, rendered 19-destination UX, keyboard/screen-reader/200% zoom and installed-PWA acceptance; route feature defects to their owning workstreams.


## Invoice UX polish — PR #360 — 2026-11-09

**Status: PARTIALLY COMPLETE / IN PROGRESS.** Owner authorized this Project Master session to implement the approved invoice-entry UX, preserve the existing app palette/fonts, fix invoice search icon spacing and selector font weight, show the frontend build date/time on startup, and carry this bounded Web-only change through merge and Production deployment. The authorization does not extend to unrelated PR #359.

- **Branch / PR:** `master/invoice-ux-polish-20261109` / [PR #360](https://github.com/AbdullahOmaar/ai-business-assistant/pull/360), Draft, open, unmerged.
- **Base:** `main@75c524084585e6aef35305ff833a8755a6879c49`.
- **Implementation paths:** `frontend/src/app/app.component.ts`, `frontend/src/app/invoice-draft-editor.component.ts`, `frontend/src/app/invoice-ui.spec.ts`; this ledger update is the fourth path.
- **Scope:** frontend presentation and source regression tests only. No API/backend/schema/database/migration, tax/discount, invoice calculations, payment allocation, posting, stock or other financial semantics.
- **UX:** invoice details + product/service lines + server-owned summary; existing invoice fields only (no invented issue/due dates); currency shown once at a time; responsive RTL/LTR; current design tokens/colors/font preserved. Search icon uses logical inline spacing and removes the browser's duplicate native decoration. Customer/type/filter controls use regular readable weight.
- **Startup release metadata:** display the generated `APP_BUILD_INFO.builtAt` in `Africa/Cairo` on the startup screen. Label it build date/time, not exact Vercel deployment time.
- **Previous exact-head CI:** `d1b18894d9d3f43b0330e163afcd8d876f68b773` failed frontend-unit-tests and frontend-browser-smoke. Review of existing assertions found the pending summary was incorrectly included in the saved `.server-summary` selector, the saved grand total omitted the currency suffix expected by the existing E2E contract, and one static assertion assumed an exact class attribute. These mismatches were corrected; old-head failures are stale and cannot be reused.
- **Current candidate before this ledger refresh:** `d40d5943ff68fa73d338bf95dfa7dbc03a336d50`; previous exact-head CircleCI on `1c8a39fd17b7f941a48133c546b168187a91e64b` showed frontend-unit-tests FAIL; frontend-production-build #15392, frontend-dependency-audit #15396, frontend-browser-smoke #15397, backend-accounting #15394, backend-container #15393 were pending. Source review found the existing generic `/<label>/` assertion; the invoice-number field now preserves one plain semantic label without changing layout. Re-run/verify all required jobs plus aggregate on the final exact PR head after this documentation commit. Semaphore failure is non-authoritative.
- **Review:** full maintainer source/diff review completed for the three implementation/test files; no secrets, scope drift, or API/financial behavior changes found; no blocking inline threads. Reconcile the final four-path diff after the ledger update.
- **Regression compatibility:** preserve the existing saved-summary accessible name `Invoice totals preview`; the pending summary has its own localized after-save label and remains outside the saved `.server-summary` selector.
- **Deployment preflight:** `frontend/vercel.json` build command stamps `APP_BUILD_INFO` before Angular build. Resolved Vercel team `team_jCzLnqPABe0EM86FWWUXrvTP` and Web project `prj_UcoIX8jpsUKlRIr7IHdq0C1mro0P`. Current Production deployment is READY: `dpl_4pJeCFuu88NptJtWghXcjMqvCTP4`, source `main@75c524084585e6aef35305ff833a8755a6879c49`; alias `ai-business-assistant-web.vercel.app` is attached and the project domain is verified. An earlier 403 came from using an incomplete team slug; explicit team ID readback now succeeds. After merge, verify the new exact SHA deployment and alias; promote only if auto-alias assignment did not occur.
- **Next action:** verify exact-head CircleCI and aggregate, resolve any failures, mark PR ready only when all gates pass, perform final four-path maintainer review, merge under the recorded Owner authorization, then verify the Web Production alias bundle includes the merged SHA/build metadata. Do not touch PR #359.

## Invoice UX validation-gate supersession — 2026-11-09

- The earlier PR #360 ledger note describing an active T18 CircleCI freeze is superseded by the permanent Owner directive in the Master Control Center and repository `AGENTS.md`, effective 2026-11-08. That directive explicitly lifts all prior session/task freezes; CircleCI remains the sole approved CI provider. No CI provider substitution is permitted.
- On exact candidate SHA `c2511a8d8832b986dce0b923830a048a8657e4f9`, GitHub status readback reports all six required CircleCI substantive jobs SUCCESS plus aggregate `verify-non-main/all-checks-passed` SUCCESS (7/7). Semaphore failure is retired/non-authoritative and excluded. GitHub Actions results are not release evidence.
- Full maintainer diff review covers all four PR paths. GitHub formal review submissions = 0 and inline review threads = 0; current Owner policy does not require a second reviewer by default for ordinary PRs. Effective repository branch-protection/ruleset enforcement remains UNKNOWN because settings readback is unavailable; do not claim protections are enabled.
- Local frontend test/build commands remain NOT RUN in this environment. CircleCI exact-head evidence is the authoritative validation evidence currently available.
- This checkpoint does not claim merge or deployment. Refresh exact head/status immediately before merge; merge only with the already-recorded Owner authorization and preserve the `[release-web]` release marker. Production deployment remains separately authorized and must be verified through Vercel after merge.

## Invoice UX release closeout — PR #360 — 2026-11-09

- **Status: MERGED / DEPLOYED / STATIC-SMOKE-VERIFIED.** PR [#360](https://github.com/AbdullahOmaar/ai-business-assistant/pull/360) was squash-merged after Owner authorization and exact-head validation. PR head: `a763ed7dda2c3ee3282a9b8c9dabf67fdf2da230`; merge commit and verified `main` SHA: `e2fffc5f13b1fe22d37ee4d78d75b4d883e31151`. Four paths; 255 additions / 119 deletions.
- **Pre-merge CircleCI:** pipeline #2796 / workflow `08131f6f-d965-4a44-8880-2f364079a5f9`, six substantive jobs + aggregate = 7/7 PASS on exact PR head.
- **Post-merge CircleCI:** pipeline #2797 / workflow `f857781e-bbe4-4693-af3f-0ede15aa5662`, six substantive jobs + `verify-main/all-checks-passed` = 7/7 PASS on exact merge SHA. All six jobs, including browser smoke #15417, individually confirmed SUCCESS.
- **Web Production:** Vercel deployment `dpl_CjXXuLVSdaSjyfbRetF29LS71gs5` is READY / Production on exact merge SHA; alias `ai-business-assistant-web.vercel.app` is attached. The generated frontend build timestamp in the live JS bundle is `2026-11-09T09:54:11.773Z`, displayed in `Africa/Cairo`.
- **Live static smoke:** `/`, `/sw.js`, and `/runtime-config.json` returned HTTP 200. The live JS bundle contains the new startup build-time label, invoice summary pending state, search logical spacing/icon position and Cairo timezone formatting. Service-worker cache: `aba-shell-v1.4.1-e2fffc5f13b1`. This does not claim authenticated sign-in or physical-device acceptance.
- **Scope:** Web UI only; no API/backend/schema/database/migration or financial behavior change. PR #359 remains separate and untouched.
- **Remaining evidence boundary:** local frontend test/build commands and physical Android/PWA acceptance were NOT RUN because the available Desktop Commander device is offline. CircleCI exact-head test/build/browser-smoke passed.
- **Security note:** an existing temporary shareable Vercel Protection Bypass remains attached to the production alias and expires 2026-11-10 05:26 Cairo. This release did not create or revoke it; Owner/Admin decision remains required. Do not copy its token into project records.
- **Overall:** this bounded invoice UX release is complete as a merged and deployed Web release. Do not mark T18/T50 or the wider product acceptance workstreams VERIFIED COMPLETE based on this slice.


## Owner-approved automatic GitHub → GitLab Free CI migration — 2026-11-10

- **Decision:** GitHub remains canonical for source, branches, PRs and release SHAs. GitLab Free is the intended automatic CI provider. CircleCI remains configured and is the current required transition gate until automatic GitLab triggering, exact-SHA validation, GitHub status reporting and enforceable merge control are verified. No CircleCI retirement, paid upgrade, public conversion, merge or deployment is authorized.
- **GitHub candidate:** Draft PR [#367](https://github.com/AbdullahOmaar/ai-business-assistant/pull/367), branch `ci/gitlab-manual-sha-20261110`. The prior manual `SOURCE_SHA` pipeline was replaced with a webhook-triggered design: GitLab `resolve-event` reads `TRIGGER_PAYLOAD`, extracts push `after` or `pull_request.head.sha`, then the pipeline fetches and verifies that exact GitHub SHA and reports `gitlab/automatic` status to it.
- **Changed paths:** `.gitlab-ci.yml`, `AGENTS.md`, `CONTRIBUTING.md`, `.github/pull_request_template.md`, `docs/PRODUCTION_DEPLOYMENT.md`, `README.md`, and this task ledger. GitLab runner-side `.gitlab-ci.yml` was updated separately on branch `ci/gitlab-manual-sha-20261110`; GitHub and GitLab copies were read back byte-identical (11,693 bytes) at the verification checkpoint.
- **GitLab candidate:** Draft MR [!350](https://gitlab.com/abdullahomarrefaat/ai-business-assistant/-/merge_requests/350), project `88667297`, branch `ci/gitlab-manual-sha-20261110`. Latest observed GitLab branch head before this task-ledger append: `892ee41271897084762ffe0f12aeefc7b0a63c35`.
- **Validation:** No GitLab CI Lint or real automatic webhook pipeline has run. The only observed GitLab pipeline remains the earlier `skipped` push pipeline for the manual-only config. GitHub exact-head combined status at the pre-ledger PR head `9142824a99fdf7ffb91edec23f892f898d866bda` reports CircleCI job failures and a retired Semaphore failure; no GitLab status is present. Do not retry unchanged CircleCI failures. Refresh the PR head and checks after this commit.
- **Merge control:** The repository is private on GitHub Free. Official GitHub documentation says protected branches are available for private repositories on Pro/Team/Enterprise, not Free. Merge control remains BLOCKED / NOT VERIFIED; no paid upgrade, public conversion or bypass is authorized.
- **Security:** A GitLab runner-registration credential was exposed in project metadata output during inspection. Treat it as compromised; Owner must rotate/reset it in GitLab Settings → CI/CD → Runners. Never reuse or copy the exposed value. The webhook Pipeline Trigger Token is a separate credential and must remain secret.
- **Remaining provider setup:** rotate the exposed runner-registration credential; create a GitLab Pipeline Trigger Token; configure the GitHub webhook for Push events (and optionally PR events only after separately proving the experimental PR delivery path) to the GitLab trigger endpoint pinned to `main` **after** the CI config MR is approved and merged. The CI config now refuses trigger pipelines unless the ref is protected GitLab `main`; this avoids executing candidate-branch config while Developers can push to that branch. Live readback confirms GitLab `main` is protected with `developers_can_push=false`, while the candidate branch remains `developers_can_push=true`. Add protected + masked GitLab variables `GITHUB_READ_TOKEN` (environment scope `source-fetch`, Contents read-only) and `GITHUB_STATUS_TOKEN` (environment scope `status-report`, Commit statuses read/write). Never paste tokens into chat.
- **Review/publication:** The GitHub policy change remains Draft. Full maintainer diff review and separate independent non-author review for canonical controlled policy publication remain outstanding. Notion Master Task Plan records the Owner decision; the mandatory execution standard and Agent Prompt Registry still need a reviewed, versioned policy update/readback.
- **Next:** complete independent review and explicit merge authorization for the CI config MR; after it is merged to protected GitLab `main`, configure the one-time trigger token/webhook and scoped variables (connector currently exposes no actions to perform those settings changes); run GitLab CI Lint and observe a real exact-SHA pipeline/status. Resolve the private GitHub Free merge-control blocker before CI retirement or any application PR merge.


## Owner decision supersession — automatic GitHub → GitLab Free CI — 2026-11-10

This later Owner decision explicitly supersedes the earlier manual-`SOURCE_SHA` execution mode. The Owner approved automatic GitHub Push + Pull Request webhook triggering of GitLab Free. GitHub remains canonical for code, PRs and exact source SHAs. GitLab extracts the event SHA, fetches/verifies the exact GitHub commit, executes validation and reports to that same SHA under `gitlab/automatic`. No manual SHA entry is required after one-time setup.

The implementation candidate remains Draft PR #367 / Draft GitLab MR !350 on `ci/gitlab-manual-sha-20261110`. The CI config is fail-closed to trigger pipelines on protected GitLab `main` only; the candidate branch cannot run the secret-bearing pipeline. CircleCI remains the current required transition gate until automatic GitLab trigger, exact-SHA full validation, GitHub status reporting and merge control are proven. No retirement, merge, production deploy, production DB operation, paid upgrade or repository-public conversion is authorized.

The direct webhook endpoint uses a GitLab Pipeline Trigger Token as a bearer credential. GitLab's trigger endpoint does not validate GitHub's HMAC webhook signature. The GitLab CI configuration ref must be protected with Maintainer-only push permission because jobs on it can access protected environment-scoped tokens. GitHub private Free merge enforcement remains BLOCKED / NOT VERIFIED until an enforceable solution is separately authorized and proven.


## Automatic GitLab CI source-review checkpoint — 2026-11-10 17:18 UTC

- **Owner decision:** Automatic GitHub Push + Pull Request webhook → GitLab Free Pipeline Trigger API; GitHub remains canonical. This supersedes the previous manual-`SOURCE_SHA` mode and the earlier CircleCI-only provider selection. CircleCI remains the transition fallback/current required gate until all cutover acceptance criteria are proven.
- **Critical defect found and fixed:** The previous `resolve-event` assumed GitHub webhook fields would be available as predefined GitLab CI variables. GitLab supplies the webhook JSON as the file-type `TRIGGER_PAYLOAD`; the pipeline now parses that file, validates canonical repository/base repository, extracts push/tag `after` or PR `head.sha`, validates the 40-character SHA, and exports resolved values through dotenv. Push and PR payload shapes passed synthetic parser smoke checks. This is not a GitLab CI Lint or real pipeline result.
- **Latest GitHub candidate head:** `0e9089286359e670686f08d86344389745c99a69`, PR #367 OPEN / DRAFT / UNMERGED.
- **Latest GitLab runner branch head:** `06a45e9099e86172bef7cd39593b3be11d9a7616`, MR !350 OPEN / DRAFT / UNMERGED. GitHub and GitLab `.gitlab-ci.yml` copies read back byte-identical at 13,671 bytes.
- **GitLab ref protection:** branch is protected, but live branch readback says `developers_can_push=true`. Restrict pushes to Maintainers only before enabling protected CI variables. The GitLab connector exposes no branch-protection mutation action; this remains Owner UI work.
- **Exact-head GitHub status:** six CircleCI job contexts FAILURE plus one retired Semaphore context FAILURE on the latest GitHub candidate head. No GitLab status. No retry; root causes UNKNOWN pending provider logs.
- **Pipeline evidence:** no webhook delivery, GitLab CI Lint, real automatic pipeline, exact-SHA validation or GitHub status report observed. Earlier GitLab pipeline remains a skipped push-source pipeline from the old manual-only workflow.
- **GitHub merge control:** private GitHub Free does not include protected branches per current official GitHub documentation; required status-check enforcement remains BLOCKED / NOT VERIFIED. No public conversion, paid upgrade or bypass authorized.
- **Independent review:** full maintainer diff review and independent non-author review for controlled policy changes remain pending. No merge, CircleCI retirement, production deployment or DB operation.
- **Security remediation:** rotate/reset the exposed GitLab runner-registration credential in GitLab UI. Keep Pipeline Trigger Token and GitHub PATs secret; never paste into chat.
- **Changed paths in PR:** `.gitlab-ci.yml`, `AGENTS.md`, `CONTRIBUTING.md`, `.github/pull_request_template.md`, `docs/PRODUCTION_DEPLOYMENT.md`, `README.md`, `TASKS.md`.


## CI webhook resolver review — latest source checkpoint

- GitHub branch latest candidate before this ledger append: `ee73e4933bf4ca1617ec753e4c700a65f6656465`; GitLab runner branch: `c1b18c4c51d6ba9b95d99ec17d4d45b3e6539b05`. Both PR #367 and MR !350 remain OPEN / DRAFT / UNMERGED.
- GitHub/GitLab `.gitlab-ci.yml` copies are byte-identical at 13,728 bytes. Resolver now reads GitLab's file-type `TRIGGER_PAYLOAD`, supports branch/tag push and PR payload shapes, validates canonical repository/base repository and full SHA, and writes non-empty dotenv values only.
- Synthetic parser smoke checks passed for push and PR payload examples. No GitLab CI Lint or actual webhook-triggered pipeline was run.
- GitLab branch is protected, but `developers_can_push=true`. Must change allowed push role to Maintainers only before creating protected variables or enabling webhook. Connector has no branch-protection mutation action; Owner UI required.
- Full PR diff source scan: seven changed paths; no literal credential/token values found. Maintainer self-review is recorded; independent non-author review for controlled policy publication remains pending.
- Latest GitHub candidate combined status: six CircleCI FAILURE contexts and one retired Semaphore FAILURE context. No retry; root causes UNKNOWN pending logs. No GitLab status or pipeline result.
- Notion Master Task Plan contains the Owner decision and latest webhook-payload correction checkpoint (readback verified).
- Private GitHub Free branch-protection/required-status enforcement remains BLOCKED / NOT VERIFIED; no paid upgrade/public conversion/bypass authorized. CircleCI remains the transition gate.
- No merge, CI retirement, production deployment, DB operation or paid provisioning.


## Direct webhook scope and GitLab project security checkpoint — 2026-11-10

- **Official trigger contract checked:** GitLab's current Free-tier trigger documentation explicitly supports direct webhook triggering for Push/Tag events and exposes the full webhook body through file-type `TRIGGER_PAYLOAD`. It does not document Pull Request events on this direct path. The resolver includes a Pull Request payload handler, but PR-event delivery through this endpoint remains experimental and unverified; do not claim it is operational until a real GitHub delivery and exact-SHA pipeline are observed.
- **Pipeline correction:** removed PR payload parsing and `refs/pull/<number>/head` fetch path. Resolver now validates the canonical repository, branch ref, non-deleted push and 40-character `after` SHA; source-fetch fetches that exact SHA and verifies `git rev-parse HEAD`.
- **Local source test:** exact resolver block executed against one valid branch-push payload and four invalid payloads (wrong repository, tag ref, deleted branch, malformed SHA). Valid payload accepted; all four invalid cases rejected; dotenv output verified. This is NOT GitLab CI Lint and NOT a real pipeline.
- **Exact config readback:** GitHub and GitLab `.gitlab-ci.yml` copies byte-identical at 12,449 bytes. GitHub PR #367 head `e7d42b721448fe795ddaf994661b41466f15fbfc`; GitLab MR !350 head `47936a98044e6b684ae27429f465dc08b1161613`. Both remain OPEN / DRAFT / UNMERGED.
- **GitLab visibility clarification:** project readback shows `visibility=private` and `public_jobs=true`. The API describes this flag as job-log public accessibility, but GitLab's pipeline-visibility documentation says non-member visibility settings do not apply to private projects. Actual unauthenticated job-log access is UNKNOWN; do not label this proven public exposure. Set `public_jobs=false` as defense-in-depth if available or verify unauthenticated access before credentials.
- **Existing critical branch trust gap:** GitLab CI-config branch is protected, but `developers_can_push=true`. Restrict push to Maintainers only before adding protected variables; otherwise a Developer could change CI configuration that runs with protected credentials.
- **Credential remediation:** project metadata readback exposed the runner-registration token again. Rotate/reset it in GitLab UI immediately; do not reuse or copy it. No token is reproduced here. The connector exposes no project-settings or protected-branch mutation action, so these changes remain Owner UI actions.
- **One-time setup still outstanding:** disable public job logs; restrict CI-config ref to Maintainers; rotate runner token; create trigger token; configure GitHub Pushes-only webhook; add protected/masked GitHub read/status variables with environment scopes `source-fetch` and `status-report`.
- **No operational CI evidence:** no webhook delivery, GitLab CI Lint, automatic pipeline, exact-SHA full validation or GitHub status report. The only GitLab pipeline remains the older skipped push-source pipeline. CircleCI stays active as transition fallback.
- **Latest exact GitHub head status:** six CircleCI failures and one retired Semaphore failure; no retry, root causes UNKNOWN pending provider logs. Private GitHub Free merge-control enforcement remains BLOCKED / NOT VERIFIED.
- **Review/delivery:** full maintainer diff review recorded; independent non-author review for controlled policy publication pending. No merge, CI retirement, production deployment, DB operation, paid upgrade or repository visibility change.


## GitLab artifact confidentiality hardening — 2026-11-10

- Added `artifacts:access: maintainer` to all five artifact definitions in `.gitlab-ci.yml`, including the source checkout artifact, to restrict artifact downloads to Maintainers/Owners. GitLab documents this setting as controlling UI/API artifact access; it does not restrict job logs or downstream job-token artifact access.
- GitHub/GitLab CI config copies were read back byte-identical at 12,564 bytes.
- **Visibility clarification:** `public_jobs=true` is returned by the API, but the project is private and GitLab docs state non-member pipeline visibility controls do not apply to private projects. Actual external job-log access is UNKNOWN. `artifacts:access: maintainer` still restricts artifact downloads; verify log access or set `public_jobs=false` as defense-in-depth.
- CI-config branch remains protected but `developers_can_push=true`; set push access to Maintainers only. Rotate the exposed runner-registration token. No settings changes could be performed with available GitLab connector actions.
- No webhook, pipeline, CI Lint, token variables, exact-SHA validation or GitHub status report configured/observed. CircleCI remains the transition gate.


## CI migration closeout checkpoint — 2026-11-10 20:20 Cairo time

- GitHub PR #367 is OPEN / DRAFT / UNMERGED; latest observed head before this ledger update: `fd4c02dc1da268852be077bcd1a588c4a6ef40ee`, base `e018c56640cc63573cdaec590fa5018148d5f662`; 7 changed paths, 474 additions / 109 deletions. No submitted review or review threads.
- GitLab MR !350 is OPEN / DRAFT / UNMERGED at `40ee1920932a13e2b264e4afd3f5b4df479d9b83`. GitHub/GitLab `.gitlab-ci.yml` copies are byte-identical at 12,564 bytes.
- Direct GitLab webhook contract verified against official docs: Push/Tag only, file-type `TRIGGER_PAYLOAD`; candidate additionally contains experimental PR payload parsing, but the PR delivery path is not documented by GitLab and remains unverified. No automatic status report is verified until a real trigger pipeline passes.
- Resolver source smoke test: one valid branch-push payload accepted; four invalid cases rejected (wrong repo, tag, deleted branch, malformed SHA). This is NOT GitLab CI Lint or a real pipeline.
- **Security blocker:** CI-config branch is protected but `developers_can_push=true`; restrict pushes to Maintainers before protected variables or webhook activation. The private project reports `public_jobs=true`, but actual unauthenticated job-log exposure is UNKNOWN under GitLab's private-project visibility rules; set false as defense-in-depth or verify access. Rotate/reset the previously exposed runner-registration token. No available connector action can perform these settings changes.
- No webhook, trigger token, GitHub PAT variables, CI Lint, automatic pipeline, exact-SHA full validation or GitHub status report configured/observed. GitLab pipeline history only contains the earlier skipped pipeline.
- Latest observed exact GitHub candidate status before this ledger update: six CircleCI FAILURE contexts and one retired Semaphore FAILURE; no retry, root causes UNKNOWN pending logs. CircleCI remains active as transition fallback/current gate.
- GitHub private Free does not support protected branches/required status checks; merge-control acceptance remains BLOCKED / NOT VERIFIED. No paid upgrade or repository-public conversion authorized.
- Full maintainer diff review recorded; independent non-author review for controlled knowledge publication pending. No merge, CircleCI retirement, production deployment, DB operation, paid provisioning or gate bypass.


## Source artifact minimization checkpoint — 2026-11-10

- Removed the fetched Git repository metadata directory from the GitLab source artifact after exact SHA verification and remote removal: source/.git is deleted and asserted absent before artifact upload. Downstream tests/builds need only the source tree; they do not need Git history or remote metadata.
- GitHub/GitLab .gitlab-ci.yml copies read back byte-identical at 12,660 bytes. GitLab runner branch/MR !350 head at this checkpoint: 8172ad3cb65d09a758c4f3d8fcedb82725caa6b9.
- GitHub PR #367 head before this TASKS-only checkpoint: 0c0316a1f4a9a4c5373cb7888d66984b26b02744, base e018c56640cc63573cdaec590fa5018148d5f662; OPEN / DRAFT / UNMERGED.
- No webhook, credentials, GitLab CI Lint, automatic pipeline, exact-SHA validation or GitHub status report. CircleCI remains the current transition gate; do not reuse older exact-SHA evidence.


## CI migration execution checkpoint — 2026-11-10 19:02 Cairo time

- GitHub PR #367 was OPEN / DRAFT / UNMERGED at head `2d8ff453b364a8f885bd42cac0595edb8d035213`, base `e018c56640cc63573cdaec590fa5018148d5f662`; 7 changed paths, +599/-109. GitLab MR !350 was OPEN / DRAFT / UNMERGED at `9414dd31fdc0b513fcdd3f74fa876e9b8bb0d27b`.
- GitHub and GitLab candidate `.gitlab-ci.yml` copies were read back byte-identical at 18,267 bytes. The resolver parses `TRIGGER_PAYLOAD`, validates exact SHA and repository/PR metadata, includes self-tests for 3 valid payload shapes and 7 invalid payloads, and rejects payloads above GitLab.com's documented 1 MiB file-variable limit.
- Added a fail-closed workflow rule: the secret-bearing pipeline runs only for `trigger` source on protected GitLab `main`. Live readback: `main` protected, `developers_can_push=false`; candidate branch protected but `developers_can_push=true`, and cannot execute this pipeline under the new rule.
- GitLab documents direct webhook triggers for Push/Tag events only. PR payload parsing exists but PR delivery through this endpoint is experimental and NOT VERIFIED. No webhook, trigger token, project variables, CI Lint, automatic pipeline, exact-SHA full validation or GitHub status report observed; pipeline history still has only the earlier skipped push pipeline.
- GitLab connector does not expose webhook, trigger-token, project-variable, runner-token rotation or branch-permission mutation actions. Runner-registration token rotation remains outstanding; do not reuse the exposed credential.
- Provider-policy candidate remains DRAFT pending independent non-author review and formal Owner publication/versioned readback. The currently published Operating Model still names CircleCI as the sole approved provider; CircleCI remains the required gate. Exact PR head status: six CircleCI FAILURE contexts and one retired Semaphore FAILURE. CircleCI is no longer frozen under the current Owner directive, but no unchanged retry was issued; root causes remain UNKNOWN because CircleCI logs are unavailable through the current connector.
- Full maintainer diff review refreshed; no literal credentials found in the seven-path PR diff. No submitted GitHub review or review threads. No merge, CI retirement, production deployment, DB operation, paid upgrade, repo visibility change or gate bypass.


## Owner-authorized CI provider cutover — 2026-11-11

- Owner instruction: stop CircleCI, use GitHub Actions only, and continue integration of eligible branches. No UI changes are in scope.
- Main baseline: `a211102f21fcafcad171f8f424936d70bb2ed8a4`. GitHub Actions run `42958084348` passed all six substantive jobs and the fail-closed `all-checks-passed` aggregate on that exact SHA.
- Effective default-branch ruleset `26009350` was updated and read back. It preserves deletion protection, non-fast-forward protection and Copilot review, and now requires GitHub Actions App (integration ID `15368`) check context `all-checks-passed` with strict up-to-date enforcement. No separate PR-approval count is currently enforced.
- GitHub repository webhook `703878632` (CircleCI endpoint `https://circleci.com/hooks/github`) was set inactive on 2026-11-11. CircleCI project schedules query returned an empty list. The webhook was disabled, not deleted, so it is reversible.
- This branch removes `.circleci/config.yml` and updates active operational CI guidance to GitHub Actions only. Dated historical logs and DRAFT ABA-KNOW files are retained as historical records and are not rewritten as approved policy.
- Remaining PRs at baseline: #359 (Backend code; API Production release coupled; protected-preview application smoke and separate API release authorization remain blockers), #365 (stale Draft CI migration, 27 commits / 12 paths, failed exact-head checks and diverged 124 commits behind; superseded by this focused cutover candidate and not safe to merge).
- No production deployment, database write/migration, financial semantics change, branch-protection bypass, CircleCI project deletion, or UI edit was performed. The GitHub webhook is paused, not deleted; `.circleci/config.yml` removal is pending PR #373 merge.
- Next: validate this focused cleanup PR on exact head using GitHub Actions only, complete maintainer diff review, merge normally if required checks pass; close stale #365 as superseded after replacement is merged. Then sync/revalidate #359 but do not merge/release API Production without its separate authorization and smoke gate.
- Status: IN PROGRESS — webhook pause and required-check enforcement VERIFIED; repository cleanup branch created and pending exact-head CI/review.


## T07 — Zero-cost authenticated API smoke path — 2026-11-11

- **Purpose:** remove the paid Browser Use / local-computer dependency without weakening T07's authenticated application smoke acceptance.
- **Implementation candidate:** PR #359, branch `feat/invoice-payment-currency-guard-20261109`; add a branch-scoped GitHub Actions job that runs only for this same-repository invoice release PR on standard free `ubuntu-latest`.
- **Changed paths planned:** `.github/workflows/ci.yml`, `scripts/release-smoke-authenticated-api.py`, and this task ledger. No application endpoint or financial behavior is changed by the smoke harness.
- **Safety:** Firebase web API key is read from the public runtime config; no repository secrets are used. The script creates two synthetic Firebase identities, two QA workspaces, one EGP draft invoice, edits it, reloads persisted state, and verifies the second tenant is denied access. It never issues/voids/posts an invoice, mutates payments/allocations, deletes data, sends messages, or accesses a DB directly. QA identities/workspaces/draft remain as synthetic records because hard deletion is not authorized.
- **Acceptance:** exact-head GitHub Actions run must show the new authenticated-api-smoke job SUCCESS and the fail-closed all-checks-passed aggregate SUCCESS. A failed/blocked provider call is NOT PASS; inspect the exact response and fix only if safe.
- **Current state before this candidate:** PR #359 head `f18cc746b2c87691445e52a1e456ccc33923c97d`; all six standard jobs, aggregate, GitGuardian and Greptile passed on that exact SHA. Main `a2b9c55dcb8758e109379c7857f882dc82a0ec58`. Production API health/readiness are 200; /version still reports v1.3.5 / `baed61476b1c`, older than main. Authenticated live smoke had not been run.
- **Disposition:** IN_PROGRESS; the runner-based authenticated smoke is added below and awaits exact-head execution. Merge and API deployment remain pending this evidence. Owner has explicitly requested merge and deployment; no gate is waived.


## T07 candidate API smoke correction — 2026-11-11

- Exact-head Greptile review identified a P1 flaw in the first runner-based smoke: it called the live Production API, which was running an older SHA, and the invoice reload URL did not match the actual API route. That earlier authenticated-api-smoke PASS is not evidence for candidate-code acceptance.
- Replaced the live API call with an in-process HTTP integration smoke against the exact checked-out PR head. The job applies candidate Alembic migrations to a disposable GitHub Actions PostgreSQL service, verifies the API /version reports the exact candidate SHA and /readyz is healthy, then exercises unauthenticated denial, two isolated test principals/workspaces, EGP draft create/edit/reload, invoice audit events, and cross-tenant invoice/workspace/audit denial.
- The test-only principal resolver is installed only through FastAPI dependency_overrides in the isolated test process; the production Firebase verifier is unchanged and remains separately covered by backend/tests/test_firebase_auth.py. This smoke does not claim a live Firebase/Production test.
- All smoke data is confined to the disposable CI database; no live Firebase identities, production database records, external messages, invoice issue/post/void, payment or deletion occur.
- Exact-head CI and Greptile review must rerun on the new commit. Merge/API release remains pending until the corrected job and all required exact-head checks pass and the current diff is reviewed.


## T07 candidate smoke runner correction — 2026-11-11

- The first exact-candidate runner attempt correctly applied migrations to its disposable PostgreSQL service but failed before API startup because Python did not include the backend package path when executing the script from the backend working directory. The script now inserts the repository backend directory explicitly before importing the FastAPI app.
- GitGuardian flagged the literal disposable PostgreSQL password in the workflow as a generic password. Replaced password auth with PostgreSQL's trust mode only for the isolated, ephemeral CI service; the service is not exposed beyond the GitHub-hosted job network and no database password is stored in source.
- Run 42977373366 on candidate 4d427c7f531df0370245c1986e9e3db75db0360d: standard frontend build, dependency audit, frontend unit tests, and backend container passed; authenticated-api-smoke failed with ModuleNotFoundError: app. No application/Production data was accessed. New exact-head run required after this correction.


## T07 disposable PostgreSQL auth correction — 2026-11-11

- Exact-head run 42977553790 on 3d498f55388d1697b211699cd5f86d200eeb9109 failed at migration startup because the service still required a password while DATABASE_URL had already been changed to passwordless. This was a workflow configuration mismatch; the candidate API smoke script itself did not execute.
- Updated the isolated PostgreSQL service to trust authentication within the ephemeral GitHub Actions service container only. No database password or real credential is stored. The service is destroyed at job completion.
- Rerun required on the new exact head.


## T07 candidate readiness harness correction — 2026-11-11

- Exact-head run 42977915528 on 836516ab08c7b918080227420a4fc27da0a4b44e passed PostgreSQL service startup and candidate Alembic migrations. The smoke then correctly received HTTP 503 from /readyz because readiness requires both a DB session factory and a configured trusted identity resolver.
- The smoke harness now installs its allowlisted test-only principal resolver on app.state as well as FastAPI dependency_overrides, so readiness exercises the same fail-closed prerequisite without introducing Firebase credentials or changing production auth code. The prior resolver is restored after the test.
- Candidate API smoke itself reached readiness and failed only at this harness setup check; no Production or live application data was accessed. New exact-head CI required.


## T07 public authenticated smoke evidence — 2026-11-11

- The original authenticated API smoke run 42976575719 on PR head ac384d243b4dce0214034320bf98338c21392f82 completed SUCCESS against the current public API alias. Its job log confirms Firebase authenticated signup, two workspace creates, EGP draft invoice create/edit/reload and cross-tenant read denial. It left two clearly named synthetic QA Firebase identities, two QA workspaces and one non-issued draft invoice as test records under the Owner's standing app-level write authorization. No issue/post/void, payment, allocation, deletion or external message occurred; generated passwords/tokens were not logged or saved.
- Public API runtime readback at 2026-11-11 07:17 UTC: /version reports API 1.3.5, commit baed61476b1c, environment production; /readyz returns 200 ready. This is the current public API path, not the candidate PR commit.
- Candidate-specific smoke is separate and runs the PR checkout with disposable PostgreSQL and a test-only principal resolver. Run 42978112267 on candidate 9b34d1103d102675c5d212a490b69cd818d029e1 passed DB migrations and readiness but failed at invoice detail reload with HTTP 404. The script now also checks the workspace invoice list and includes safe response details so the next run can isolate whether the detail route or persisted record is the cause. No live application data was touched by that candidate job.


## T07 candidate API route-prefix correction — 2026-11-11

- Exact-head candidate run 42978565115 on 922023551de4bb49ac275332bd88268f796ca537 passed migrations/readiness and reached the new persistence checks, then returned HTTP 404 on invoice list reload.
- Route inspection confirmed extended API endpoints are mounted under /api/v1/businesses/{business_id}; the invoice detail/list and audit paths therefore require business_id in the path, not as a query parameter. The candidate smoke now uses the actual router prefix for invoice list/detail and audit reads, matching the public API route contract. No business API route or production code was changed.
- Prior public API smoke 42976575719 remains successful against the current public alias; candidate-local smoke must pass separately on exact SHA before merge.


## T07 smoke route follow-through — 2026-11-11

- Final route review found two remaining cross-tenant/audit re-read calls still referenced the old query-param paths after the primary candidate invoice paths were corrected. Updated those calls to reuse the verified business-scoped router paths; no application API code changed.
- This is a test-harness-only correction; exact-head CI rerun is required.


## T18 mobile dock scroll-clearance follow-up — 2026-11-11

- **Branch:** `master/t18-mobile-ux-accessibility-20261111`
- **Base synced:** `main@72a067149562af495d54e35f1a490b218117f333` (merge-sync retained the prior branch history; no force-push).
- **Scope:** frontend presentation + source regression test + UX documentation only.
- **Change:** at widths ≤760px, reserve 132px plus device safe-area inset at the workspace main-region end; add matching sidebar safe-area padding and 12px scroll margins for common interactive controls.
- **Regression:** `frontend/src/app/design-system.spec.ts` asserts the main-region scroll runway and safe-area rules.
- **Candidate head before PR creation:** `52ddf1b9970733c416e7fce2f1bba1326fa35ed9` (CSS, regression test and documentation read back from this exact branch state).
- **Quality:** exact-head GitHub Actions, frontend unit tests/build and rendered viewport QA are pending; the legacy Semaphore status is not the Owner-selected CI provider. Physical Android installed-PWA, screen-reader, high-contrast and 200% zoom remain NOT RUN.
- **Disposition:** IN_PROGRESS. No API/backend, auth/tenant, database, financial semantics, merge or deployment changes.


## T18 shared-component mobile polish — 2026-11-11

- **PR:** [#378](https://github.com/AbdullahOmaar/ai-business-assistant/pull/378) — keep Draft / unmerged.
- **Branch:** `master/t18-mobile-ux-accessibility-20261111`; base `main@72a067149562af495d54e35f1a490b218117f333`; parent candidate `1329478231dbf1f453950881db6bd2ff9dcfcf75`.
- **Scope:** mobile header context, module-directory card readability/pressed feedback, shared section-count badge, Platform Admin metadata, Release Guide badge/footnote, source regression and UX docs.
- **Changes:** improve mobile workspace label/name readability without duplicating the app version; stabilize two-line module descriptions and disable press transforms under reduced motion; make section counts neutral/readable; raise mobile Platform Admin metadata to 12px; improve Release Guide badge wrapping and footnote readability.
- **Regression:** extend `frontend/src/app/shared-ui-responsive.spec.ts` for the above presentation contracts.
- **Validation:** NOT RUN on the resulting candidate until exact-head GitHub Actions completes. Parent SHA evidence is stale after this commit.
- **Acceptance still open:** rendered all-19-destination RTL/LTR, authenticated OWNER/STAFF/two-tenant, keyboard-only/screen-reader, high-contrast/200% zoom, and physical Android Chrome/installed-PWA. No API/backend/auth/tenant/DB/schema/financial/inventory/payroll behavior changed. No merge or deployment.


## T18 tablet workspace header follow-up — 2026-11-11

- Exact-head browser artifact 43004805040 exposed the 768px RTL workspace name wrapping into a very narrow column. This is now addressed on the same PR #378 branch with a tablet-only 2-column workspace bar and release metadata on its own row; the <=760px mobile override remains unchanged.
- Added source regression coverage in `frontend/src/app/shared-ui-responsive.spec.ts`. New exact-head CI and 768px screenshot review are required after this follow-up commit.
- No navigation, business-switching, auth, tenant, API, DB, financial or production behavior changes.


## T18 shared mobile/tablet UX — exact-head verification — 2026-11-11

- **PR:** [#378](https://github.com/AbdullahOmaar/ai-business-assistant/pull/378), OPEN / DRAFT / UNMERGED.
- **Branch:** `master/t18-mobile-ux-accessibility-20261111`; base `main@72a067149562af495d54e35f1a490b218117f333`; verified candidate `44b6c2a8bf7ec245ffaba6257ef26db91a0929ec` (10 commits ahead, 0 behind).
- **Batch:** mobile workspace label/name typography; module-directory card two-line descriptions and reduced-motion-safe touch feedback; neutral section-count badges; Platform Admin metadata readability; Release Guide badge/footnote wrapping; 768px tablet workspace selector/name layout; source regression tests and UX ledger.
- **Exact-head CI:** run [43005416300](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/43005416300) — six substantive jobs + `all-checks-passed` SUCCESS. Frontend unit tests 413/413; browser smoke 21/21 (0 failures, 0 skipped, 0 errors); production build, dependency audit, backend accounting and backend container PASS. Authenticated API smoke SKIPPED (frontend-only).
- **Visual evidence:** exact-run screenshots inspected at 320px RTL and 768px RTL/LTR; 320px dock-clearance end state also inspected. The 768px business-name wrapping defect is corrected in the artifact.
- **Acceptance remaining:** all-19-destination rendered review, authenticated role/tenant journeys, full screen-reader/keyboard, high-contrast/200% zoom, physical Android Chrome/installed-PWA remain NOT RUN.
- **Safety:** no API/backend/auth/tenant/DB/schema/financial/inventory/payroll behavior changes. No merge, deployment, migration or production data mutation.
- **Note:** this ledger update changes the candidate SHA; rerun the exact-head workflow after the documentation commit before using the earlier run as final branch-head evidence.


## T18 maintainer diff-review correction — 2026-11-11

- Maintainer review of PR #378 found that the shared section header supports both its own `.aba-section-header__count` input and projected `.count` labels supplied by workspace pages.
- The neutral global badge rule now covers both forms through one explicit selector. Regression coverage asserts the component-owned class, the projected workspace count markup and the combined selector.
- No component markup, count value, business behavior, role/tenant, API or data changes.
- Exact-head GitHub Actions validation is pending on the resulting correction SHA; prior CI evidence applies only to parent commits.


## T18 documentation consistency correction — 2026-11-11

- Corrected the UX inventory's scope note to reflect the tablet-only CSS change in `app.component.ts`. The PR remains presentation/test/docs only; no app state, navigation, workspace switching, API/backend, auth/tenant, DB, financial, inventory or payroll behavior changes.
- This docs-only correction changes the candidate SHA; exact-head GitHub Actions validation is required again.


## T18 PR #378 exact-head artifact and CI closeout — 2026-11-11

- **Candidate reviewed:** `3c679129c7fd278a424f1ada3dfa67eb757eea7d`; PR #378 remains OPEN / DRAFT / UNMERGED, 14 commits ahead of `main@72a067149562af495d54e35f1a490b218117f333`, 0 behind.
- **Exact-head GitHub Actions:** run [43007471759](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/43007471759) completed SUCCESS. All six substantive jobs passed (`backend-accounting`, `frontend-browser-smoke`, `frontend-dependency-audit`, `frontend-production-build`, `frontend-unit-tests`, `backend-container`) and the fail-closed `all-checks-passed` aggregate passed. Frontend unit tests: 413/413; browser smoke: 21/21, 0 failed/skipped/errors. `authenticated-api-smoke` is SKIPPED because this is a frontend-only batch. The lone Semaphore failure status is retired/non-authoritative and is not a required gate.
- **Artifact review:** inspected exact-run artifact `frontend-browser-smoke-results` (artifact 13848782539; same head SHA). Reviewed Home captures at 320px and 390px RTL/LTR, 768px RTL/LTR, and the 320px RTL end-of-content dock-clearance state. The workspace name and selector remain side by side at 768px; the fixed mobile dock leaves a scrollable end-of-content runway. These selected Home screenshots are not the full 19-destination audit.
- **Scope / maintainer review:** all 11 changed paths are frontend presentation, source regression tests and UX documentation/TASKS only. No routes, navigation state, workspace switching behavior, API/backend, auth/authorization, tenant, DB/schema/migration, financial/accounting, invoice/payment, inventory, payroll or external-message behavior changed. No secrets or unrelated generated artifacts found in the PR diff.
- **Still NOT RUN / BLOCKED:** rendered RTL/LTR audit of all 19 destinations; full authenticated OWNER/STAFF/second-tenant journey; route-wide keyboard-only and screen-reader acceptance; high-contrast and 200% zoom; physical Android Chrome and installed-PWA install/update/offline acceptance. Active Copilot review gate has no recorded review yet; keep PR Draft.
- **Disposition:** CI and selected screenshot review PASS on this exact head; overall T18 acceptance remains PARTIALLY COMPLETE. No merge, deployment, migration or production data mutation.



## T18 route-sweep and exact-head verification — 2026-11-11

- **PR:** [#378](https://github.com/AbdullahOmaar/ai-business-assistant/pull/378), OPEN / DRAFT / UNMERGED.
- **Candidate verified:** `b6ee1b327214e1f1f50288c36cff3174f612e812`; branch `master/t18-mobile-ux-accessibility-20261111`, 22 commits ahead / 0 behind `main@72a067149562af495d54e35f1a490b218117f333`; 12 changed paths.
- **Exact-head GitHub Actions:** run [43030603920](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/43030603920) — all six substantive jobs and required `all-checks-passed` aggregate SUCCESS. Frontend unit tests 413/413; browser smoke 21/21 (0 failures, 0 skipped, 0 errors); production build, dependency audit, backend accounting and backend container PASS. Authenticated API smoke SKIPPED because this is a frontend-only batch.
- **Rendered route evidence:** browser artifact 13859029550 contains 72 route screenshots for all 18 OWNER workspace destinations at 390px and 1280px in Arabic RTL and English LTR. Visually reviewed the four contact sheets; no horizontal overflow or runtime errors in the route sweep. The separate authenticated Platform Admin E2E test also passed; it is not part of the 18 workspace destinations and has no screenshot in this artifact.
- **Fixture correction:** route audit now matches exact module-card titles (so “Invoices” is distinct from “Recurring invoices”) and returns empty synthetic employee/payroll lists; the prior red “Unexpected mocked API request” was a test-fixture gap, not a production API error. Final artifact confirms the Employees screen renders without that mock error.
- **Active ruleset readback:** repository ruleset 26009350 is active, strict and requires only `all-checks-passed` from GitHub Actions App 15368; deletion and non-fast-forward protections remain. Copilot review is no longer in the active ruleset following the Owner-authorized fallback recorded in the T18 Notion task.
- **Still NOT RUN / BLOCKED:** physical Android Chrome and installed-PWA install/update/offline acceptance; full keyboard-only and screen-reader review; high-contrast and 200% zoom; authenticated second-tenant journey. The Vercel Preview is READY on app-source SHA `6abf7268c8f6337efdc69c7257b6520e5cead98b`, but SSO blocks the available unauthenticated browser session; subsequent commits changed only E2E fixture/test code.
- **Disposition:** exact-head CI and the 18-destination rendered route sweep PASS. T18 remains PARTIALLY COMPLETE pending the device/accessibility/second-tenant acceptance. No merge, Production deployment, API deployment, migration or database mutation performed. This ledger update itself changes the candidate SHA; rerun exact-head Actions and refresh the Maintainer Diff Review before any merge decision.


## November 2026 Phase 1 — auth-shell responsive evidence — 2026-11-12

- **Branch:** `master/nov-2026-phase-1-ux-foundation`; reused the pre-existing branch because it was identical to `main@c508e918749f7eef7358023afcd92285ddae7601`; no duplicate branch created.
- **Scope:** one focused Playwright regression addition, UX inventory correction and this evidence ledger only. No UI styling, authentication semantics, API, tenant, database/schema/migration, financial or business behavior changed.
- **Live rendered evidence:** public login card is centered without scroll overflow at 390×844 RTL/LTR and 1280×800 RTL. The old inventory note about a vertical scrollbar was not reproducible and has been corrected. The mocked OWNER mobile journey now guards auth-shell no-overflow and centering at 360×800, 390×844 and 1280×800 RTL plus 390×844 LTR.
- **Validation:** the new Playwright assertions are authored but NOT RUN on this branch yet. Existing exact-head evidence from prior SHAs is not reused for the new candidate. No full test reruns were triggered during editing.
- **Delivery:** PR [#387](https://github.com/AbdullahOmaar/ai-business-assistant/pull/387) is OPEN / DRAFT / UNMERGED on the current Phase branch. Exact-head GitHub Actions is pending; refresh the full maintainer review and inspect the exact-run browser artifact before any merge consideration. No merge, deployment or production data mutation.


## November Phase 1 — PR #387 exact-head verification closeout — 2026-11-12

- **PR:** [#387](https://github.com/AbdullahOmaar/ai-business-assistant/pull/387) — READY FOR REVIEW / OPEN / UNMERGED.
- **Branch/head at validation:** `master/nov-2026-phase-1-ux-foundation@d44674970164451abc19de083e9af17671f1f2d6`; base `main@c508e918749f7eef7358023afcd92285ddae7601`.
- **Exact-head CI:** GitHub Actions run [43110073269](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/43110073269) — all six substantive jobs and required `all-checks-passed` aggregate SUCCESS. Browser smoke, frontend unit tests, dependency audit, production build, backend container and backend accounting passed. Authenticated API smoke SKIPPED as expected for this presentation/test/docs-only change.
- **Browser artifact:** exact-run artifact 13895947278 inspected. JUnit reports 21 tests, 0 failures, 0 skipped, 0 errors. The 390px English Customers capture confirms the heading renders on one line beside fixed mobile actions.
- **Maintainer review:** full five-file diff self-review refreshed on exact head `d44674970164451abc19de083e9af17671f1f2d6`; no source-level blocker, secrets, unrelated generated artifacts or out-of-scope behavior changes found. No unresolved inline review threads.
- **Ruleset:** active default-branch ruleset 26009350 is strict and requires only `all-checks-passed` from GitHub Actions App 15368; no separate PR-approval count is configured. Classic branch-protection API is unavailable to this integration; ruleset readback is authoritative. Legacy Semaphore context is retired/non-authoritative.
- **Disposition:** focused milestone validated and PR marked Ready for Review. Physical Android/PWA, authenticated second-tenant, keyboard/screen-reader, high-contrast and 200% zoom remain NOT RUN. No merge, deployment, API/DB/schema/migration or production data mutation. Explicit Owner merge approval remains required; Production deployment approval is separate.
- **Evidence freshness:** this ledger commit advances the PR head; rerun exact-head GitHub Actions and refresh the maintainer review before merge consideration. Do not reuse run 43110073269 for the new SHA.

## T50 — OWNER/STAFF invoice draft acceptance expansion — 2026-11-12

- **Status:** PARTIALLY COMPLETE / validation pending. This is an acceptance-coverage slice on the single November branch; it does not close T50.
- **Branch/base:** `master/nov-2026-phase-1-ux-foundation`, continuing from `c64376c48f402c58aa9b9afb206f722e35c7efd4`.
- **Coverage added:** OWNER 18-destination route sweep now checks computed `body` direction and the five viewport widths (360/390/430/768/1280) in RTL/LTR. STAFF Home + More menu role filtering is exercised at the same five widths in both languages, including hidden OWNER-only modules and no payment-record request. Platform Admin Overview + Users now use the same five-width RTL/LTR matrix with root/shell/body direction assertions.
- **Business journey regression:** mocked authenticated STAFF flow now creates a draft invoice, edits it through the same invoice ID, confirms the resulting status remains Draft and server-returned totals are displayed, and asserts the UI/API never issues, voids, or records a payment. All external identity/API requests are mocked; this is not a live authenticated or two-tenant acceptance test.
- **Backend service regression:** STAFF can create and replace a draft invoice with stable identity, updated lines/totals/notes and two audit events; STAFF issue/payment remains denied, while OWNER issue remains allowed.
- **Files:** `frontend/e2e/mobile-chat.spec.ts`, `frontend/e2e/platform-admin.spec.ts`, `backend/tests/test_services.py`, and this ledger.
- **Validation:** source/diff inspection only. Backend pytest, frontend unit suite, Playwright, production build, dependency/security audit and CI are **NOT RUN** on this candidate. Exact SHA gates remain outstanding. No PR opened for this test/acceptance-only increment under the 12-Nov Owner PR policy.
- **Runtime/device boundary:** authenticated isolated Preview, live two-tenant Owner/Staff journey, keyboard/screen-reader/200% zoom, and physical Android installed-PWA acceptance remain NOT RUN/BLOCKED. No production DB writes, migrations, merge or deployment.
- **CI policy:** repository `AGENTS.md` currently specifies GitHub Actions as sole CI, while the higher-level AIBA project instruction for this workspace specifies CircleCI-only. This unresolved authority conflict is recorded as **CONFLICTED**; no provider was triggered and neither status is treated as passing.
- **Next action:** resolve CI-provider authority, then run the consolidated required checks on the exact substantial candidate SHA and continue the isolated runtime/device acceptance. T50 remains IN_PROGRESS / PARTIALLY COMPLETE.


## T50 — authenticated synthetic owner journeys — 2026-11-12

- **Status:** PARTIALLY COMPLETE. Live UI acceptance is now complete for two independent synthetic OWNER accounts; STAFF provisioning and remaining accessibility/device acceptance are still blocked/not run.
- **Alpha journey:** through the normal public UI, created one synthetic Owner account, QA Workspace Alpha (EGP), customer T50 QA Customer Alpha, and draft invoice T50-QA-ALPHA-MWD0BNC8 totaling 1,250.00 EGP. Reopened and edited the same visible draft, then verified the updated description, Draft status, customer, quantity, unit price and total persisted. The UI report did not expose the invoice UUID, so exact database ID equality is not claimed.
- **Beta / tenant visibility:** logged out normally, created an independent synthetic Owner and QA Workspace Beta (EGP). Beta's workspace selector showed only Beta; Customers and Sales & Invoices showed no Alpha synthetic customer or invoice. This is UI-level isolation evidence, not a direct cross-tenant API denial test.
- **STAFF provisioning:** no normal UI invitation/membership route was visible in the More/account menus or Employees area. Source review of core_features_api.py confirms GET memberships, PATCH role and DELETE membership, but no POST/create-membership endpoint. STAFF membership and live STAFF journey remain BLOCKED until a supported creation flow exists; no direct API, SQL, admin shortcut or role spoofing used.
- **Public shell:** read-only browser inspection confirmed Arabic RTL sign-in shell and no horizontal overflow at 360×800 and 390×844; no console/runtime errors observed. Public API version 1.3.5 reports commit def95eb3f9f1030c8913b9bbd69ae15389aa8936. The 195×422 / 200%-zoom recheck was NOT RUN because Browser Use returned insufficient_credits; no paid top-up was made.
- **Candidate:** branch master/nov-2026-phase-1-ux-foundation@81310a830b5c1fe45b3e4accf37261db3aa445aa, 24 ahead / 0 behind main@0d28a6680a76800cdec90247cfa735ea87d3c2a9. No open PR; no merge/deployment. No Vercel Preview deployment exists for this branch in either Web or API project. Public Web alias remains READY on older SHA c508e918749f7eef7358023afcd92285ddae7601.
- **Validation:** source candidate 92ab753282b6290f101e8d73355bb1386f4544d4 (26 ahead / 0 behind) includes OWNER 18-destination, STAFF role-filter and Platform Admin responsive matrices across 360/390/430/768/1280 RTL/LTR; mocked STAFF draft create/edit UI regression; backend service-level STAFF draft/issue authorization regression; and an API integration regression proving STAFF can create/edit a draft but receives HTTP 403 on issue with invoice header/lines, audit, stock and payment counts unchanged. Source inspection only. Backend pytest, frontend unit, Playwright, build, security audit and exact-head CI are NOT RUN.
- **CI policy status: CONFLICTED / NOT RUN for this execution.** Canonical Notion MWOS and current GitHub `AGENTS.md` select GitHub Actions only; the active higher-priority AIBA project instructions supplied to this execution still require CircleCI only. ABA-KNOW-03 is DRAFT and also contains older CircleCI-frozen wording, so it is not used to resolve the conflict. CircleCI is unavailable in the connected tools; GitHub Actions cannot be triggered contrary to the active project instruction. Current candidate `5d7235fe6d8aa9dcb3b0c57b36858c54397bd450` has zero GitHub Actions check-runs and only a retired Semaphore failure status. Backend pytest, frontend unit, Playwright, build, security audit and aggregate CI remain NOT RUN; no PASS is claimed.
- **Safety:** no invoice issue/post/void/cancel, payment/allocation/settlement, external notification, destructive migration, production data mutation, merge or deployment occurred. Credentials were kept private and were not recorded.
- **Remaining:** supported STAFF membership path; authenticated STAFF and direct server-side tenant denial; full rendered 19-destination RTL/LTR audit on the candidate; screen-reader, 200% zoom/high-contrast and physical Android installed-PWA install/update/offline; consolidated exact-head tests/build/security/CI after provider authority is resolved. T50 remains IN_PROGRESS / PARTIALLY COMPLETE.


## T50 — governance and evidence reconciliation — 2026-11-12

- **Current branch/head:** `master/nov-2026-phase-1-ux-foundation@cfd533a3473be79d998a2fe9c31f793add16a7eb`; 28 commits ahead / 0 behind `main@0d28a6680a76800cdec90247cfa735ea87d3c2a9`; 17 changed paths in aggregate. This readback confirms the branch ref still points to this SHA.
- **PR disposition:** PR #387 is merged into main; PR #389 (Arabic typography-only) and PR #388 (CI docs-only) are closed unmerged under the Owner's no-standalone-small-PR policy. No open PR for the active November branch; no merge or deployment of the T50 candidate.
- **CI authority conflict:** canonical Notion MWOS and current repository `AGENTS.md` record Owner direction to retire CircleCI and require GitHub Actions `all-checks-passed`; the active AIBA project instructions governing this execution still say CircleCI ONLY. The two instruction layers conflict, and the DRAFT ABA-KNOW-03 file is not approval to resolve them. CircleCI is not available in the connected tools, and GitHub Actions is not triggered under the higher-priority project instruction. CI remains CONFLICTED / NOT RUN.
- **Exact-head validation:** current branch candidate `5d7235fe6d8aa9dcb3b0c57b36858c54397bd450` has zero GitHub Actions check-runs and zero workflow runs; combined status contains only a retired Semaphore failure. Backend pytest, frontend unit tests, Playwright, build, dependency/security audit and aggregate CI remain NOT RUN on this exact head. CI provider remains CONFLICTED / NOT RUN pending resolution of the project-instruction vs canonical MWOS/AGENTS mismatch.
- **Authenticated UI evidence remains:** Owner Alpha created QA Workspace Alpha, synthetic customer and draft invoice `T50-QA-ALPHA-MWD0BNC8` for 1,250.00 EGP, reopened/edited and verified visible persisted details. Independent Owner Beta created QA Workspace Beta; Beta selector and Customers/Sales & Invoices did not expose Alpha's synthetic records. This is UI visibility evidence only; direct cross-tenant API denial remains NOT RUN.
- **STAFF blocker remains:** normal UI has no invitation/membership creation route; source exposes GET/PATCH/DELETE membership operations but no POST/create-membership endpoint. No bypass/SQL/admin shortcut used. STAFF provisioning and live STAFF journey remain BLOCKED.
- **Remaining T50 acceptance:** full rendered 19-destination RTL/LTR audit on candidate; direct authenticated cross-tenant API denial; screen-reader and keyboard acceptance; 200% zoom/high-contrast; physical Android installed-PWA install/update/offline. Browser Use capacity is exhausted for this session and the authorized Android device is offline.
- **Safety/delivery:** no invoice issue/post/void/payment/settlement, external notification, migration, production-data mutation, new branch, PR, merge or deployment. T50 remains IN PROGRESS / PARTIALLY COMPLETE.
- **Next action:** obtain an explicit authoritative clarification that reconciles the CircleCI-only project instruction with the canonical GitHub Actions-only Owner decision; then run the selected approved provider on the exact candidate. Continue rendered/accessibility/device acceptance when browser/device capacity is available. Resolve STAFF membership through a separately approved product/security scope, not a test bypass.

## November 2026 Phase 1 — tablet-responsive workspace shell batch — 2026-11-12

- **Owner request:** complete Phase 1 in one coherent batch on the existing `master/nov-2026-phase-1-ux-foundation` branch. No new branch was created.
- **Gap addressed:** the shared workspace shell retained the full desktop sidebar from 761px through 900px, although the same range already used tablet-specific KPI and form layouts. This consumed a disproportionate share of tablet content width.
- **Implementation:** `frontend/src/design-system.css` now gives the workspace shell an 84px icon rail at 761–900px, keeps the complete module set scrollable, preserves the full navigation names for assistive technology and native hover titles, keeps the brand wordmark available to screen readers, and lets the shared sidebar/content layout token keep RTL and LTR content clear of the rail. The existing 760px phone dock and 901px+ desktop sidebar remain separate modes.
- **Regression coverage authored:** `frontend/src/app/design-system.spec.ts` checks the tablet breakpoint, compact layout and accessible names/tooltips. `frontend/e2e/mobile-chat.spec.ts` checks 761/768/820/900px and the 901px boundary in both RTL and LTR, no document overflow or sidebar/content overlap, retained workspace visibility, and keyboard activation of Home. The existing route sweep covers all 18 OWNER destinations at 360/390/430/768/1280px in RTL/LTR; the separate Platform Admin suite captures the 19th destination at the same widths.
- **Validation status:** the source and Playwright regressions are authored, not yet executed on this candidate. Local repository execution is unavailable in this environment. The active AIBA project instruction says **CircleCI ONLY**, while current repository/Notion governance selects GitHub Actions and the live workflow is GitHub Actions; CircleCI is retired and no CircleCI runner/connector is exposed here. This provider conflict is **BLOCKED / NOT RUN**; GitHub Actions was not substituted. Frontend unit, Playwright, build, dependency/security audit and exact-head CI are NOT RUN on this candidate.
- **Delivery/safety:** this is a source/test-only UX shell change. No API, role policy, authorization, tenant, database/schema/migration, financial behavior, merge or deployment change. No PR is opened before the required exact-head validation policy is resolved.
- **Disposition:** Phase 1 implementation has a concrete tablet UX improvement and expanded acceptance coverage, but is **IN PROGRESS / PARTIALLY COMPLETE** pending execution of the tests on the exact candidate and the remaining rendered/device/accessibility acceptance evidence.

## 2026-11-12 — Phase 1 merge and Greptile P2 closeout

- **Owner direction:** prioritize merging the November Phase 1 branch. PR [#391](https://github.com/AbdullahOmaar/ai-business-assistant/pull/391) was opened as the named exception to the ordinary substantial-outcome PR threshold; required technical gates remained enforced.
- **Merge verified:** PR #391 CLOSED / MERGED at 2026-11-12T05:58:30Z. Merge commit and new `main` SHA: `d650721786ddc0ce3f3c9b1010f7a7e5eb4fccdd`. PR head: `5d6a80c287c45defc29e7b97e4f95ad5dc03f10a`.
- **Exact-head CI:** GitHub Actions run [43164558730](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/43164558730) completed SUCCESS on PR head `5d6a80c287c45defc29e7b97e4f95ad5dc03f10a`. All six substantive jobs and required `all-checks-passed` aggregate PASS. Authenticated API smoke was skipped by its explicit workflow condition. GitGuardian Security Checks and Greptile review completed successfully.
- **Maintainer review:** full 17-path diff review recorded on PR #391 at exact head. A faulty ambiguous STAFF invoice assertion was corrected before CI.
- **Post-merge review finding:** Greptile identified that the new tablet icon rail was not described in the in-app feature catalogue, despite AGENTS.md requiring the catalogue to reflect user-visible behavior. This follow-up adds concise Arabic/English guidance for the 761–900px icon rail, hover labels, screen-reader names and scrolling in `frontend/src/app/release-guide.ts`.
- **Branch continuity:** GitHub automatically removed the merged head branch after merge. The same authorized November branch name was restored at the new main SHA `d650721786ddc0ce3f3c9b1010f7a7e5eb4fccdd`; all merged commits remain reachable from main. No new phase branch was created.
- **Validation for this follow-up:** catalogue text only; no new release version or API/DB/financial behavior. This follow-up commit is not yet CI-validated. It remains on the same November branch and will be bundled with the next coherent product outcome rather than opening a documentation-only PR.
- **Acceptance:** Phase 1 merge delivery is complete, but overall Phase 1 product acceptance remains PARTIALLY COMPLETE while full rendered 19-destination audit, screen-reader/keyboard, high-contrast/200% zoom, physical Android installed-PWA install/update/offline, direct authenticated cross-tenant API denial and STAFF live provisioning remain BLOCKED / NOT RUN.
- **Deployment:** no Vercel deployment was requested or performed. Merge does not imply production release.

- Browser-smoke follow-up: the mobile collapsed-form selector is strengthened against the global form display rule. Exact-head run [43168710539](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/43168710539) PASS on code SHA `0f0f6801deb969009c4e7ac39eec887888f19a9e`; the rendered E2E verifies collapsed/open/collapsed state, keyboard section navigation and the 195px RTL/LTR route sweep.


## 2026-11-12 — Shared record-screen foundation (Customers, Products, Suppliers, Purchasing)

- Added a reusable semantic record-table component with localized columns, loading/empty states, row-specific actions and keyboard focus.
- Replaced the four core module list-card layouts with structured records: Customers, Products & inventory, Suppliers, and Purchase orders. Desktop uses clear columns; phone layouts become labeled record cards instead of forcing horizontal scrolling.
- Standardized search toolbars and status/quantity/financial columns. Create forms and owner-only CSV imports are progressively disclosed so records are the primary content.
- Preserved contracts and side effects: no new product category/warehouse/valuation/COGS/AP fields, routes, APIs, schema, migrations, authorization changes or financial semantics. Purchase receiving remains Owner-only and uses the existing confirmation path for eligible approved/partially received orders.
- Changes remain on the existing November Phase 1 branch. No PR, merge or deployment. Exact-head consolidated GitHub Actions validation follows this coherent batch.
- Physical Android / installed-PWA, real screen-reader and live OWNER/STAFF/two-tenant acceptance remain separate gates.


## 2026-11-12 — Core operations screen consistency batch

- Extended the shared record-table presentation to Payments, Expenses, Recurring Invoice Schedules, Notifications, and the workspace Activity Log.
- Each screen now exposes a consistent labeled record model, desktop table/mobile cards, semantic headers, loading/empty states and retains its existing search, pagination, and create workflow.
- No payment allocation, expense posting, recurring execution, notification delivery, audit, or financial business logic was added or changed. Notification UI continues to disclose that actual delivery requires a configured provider and deployed worker.
- Existing November Phase 1 branch only; no PR, merge, deployment, schema or database changes.
- Exact-head consolidated validation and full rendered route audit remain pending.


## 2026-11-12 — Reporting and integrity screen foundation

- Standardized currency-separated operating result and tax summary into shared record tables.
- Converted read-only data-integrity findings into distinct tables for unlinked invoices and mismatched payment allocations, preserving separate currency-mismatch and customer-mismatch labels.
- No financial formula, report source, tax rule, allocation, or data mutation changed.
- No schema/API/database changes; no PR, merge, or deployment.


## 2026-11-12 — Record-table maintainer review follow-up

- Reviewed the combined 10-path November branch diff in staged scope after it crossed the 800 changed-line review-planning threshold.
- Removed duplicate loading/empty announcements where the shared table already owns those states (Notifications, Suppliers, Purchasing, Recurring, Reports, Taxes, Activity Log).
- Kept previously loaded rows visible during background refresh for Notifications, Recurring Schedules and Activity Log; first-load spinner remains owned by the table.
- No domain behavior, permissions, API, schema, database, financial semantics or deployment changes.
- Exact-head unit/build/browser/security validation remains NOT RUN for this candidate; the non-primary SemaphoreCI status is FAILURE and is not treated as approved GitHub Actions evidence.


## 2026-11-12 — HR and receivables-aging record screens

- Employee directory and payroll history now use the shared responsive record table; the employee directory deliberately excludes monthly salary, while compensation details remain in the owner-only payroll history.
- Existing employee edit/deactivate/prepare-pay actions and payroll edit/approve/in-app payout actions are preserved through row-action dispatch with existing status and busy guards.
- Receivables aging invoice findings now use a labeled record table; currency-specific summaries and human-review warnings remain separate.
- No payroll calculation, approval rule, payout semantics, expense posting, financial report formula, API/schema, or data changes.
- Exact-head unit/build/browser/security validation remains NOT RUN; no PR, merge, or deployment.


## 2026-11-12 — Platform Admin mobile data-grid batch

- Reviewed all six Platform Admin data tables: currency/status summary, workspace directory, workspace memberships, platform activity, global user directory and platform-role audit.
- Added localized per-cell labels and a phone layout that converts the five-column-plus data grids into readable record cards; compact summaries and memberships use the same labeled card treatment.
- Preserved semantic table markup for assistive technology and desktop, existing row actions, exact-search and pagination behavior, read-only financial summaries, and server-owned platform permissions.
- No API, role, authorization, tenant, identity, database, financial, or audit behavior changed.
- Exact-head tests/build/browser/security validation remain deferred until the coherent November UX batch is assembled; no PR, merge or deployment.


## 2026-11-12 — Invoice list single-layout cleanup

- Reviewed the invoice destination end-to-end: search, status/customer filters, owner-only export, draft editor, status-dependent actions, server-returned payment allocations/outstanding balances, payment progress and incremental loading.
- Removed a duplicate desktop invoice table that was permanently hidden by CSS; the existing rich invoice cards remain the single responsive presentation across desktop and phone, avoiding duplicated action markup that could drift.
- Raised invoice-card action targets to 44px on phone widths. Existing invoice status, print, pay, issue and void guards remain unchanged.
- No invoice calculations, payment/allocation semantics, API, schema, database, authorization, or financial behavior changed.
- Exact-head consolidated validation remains deferred until the November UX batch closes; no PR, merge or deployment.


- **Review correction:** updated the existing Platform Admin user-directory regression assertion from horizontal-scroll behavior to the new labeled-card mobile contract; the prior assertion would have failed after the intended layout change.


- **Maintainer review correction:** preserved the prior localized medium-date presentation for paid payroll records in the new shared table; malformed/missing timestamps render as an em dash rather than a raw ISO string.


## 2026-11-12 — Customer statement mobile record layout

- Reviewed the nested Customer Statement surface inside Customers: retained date-range filters, per-currency balance cards, event labels, source references, debit/credit/balance values, pagination and report limitations.
- Replaced its remaining horizontally scrolling six-column ledger with the shared semantic record table; phone widths render labeled transaction cards while desktop retains a structured table.
- Each debit, credit and balance value continues to carry its own currency code; no opening-balance, allocation, financial formula or ledger semantics changed.
- Added regression coverage for the shared table, localized event date, per-currency values, pagination and range limitations.
- No API, schema, database, authorization or data changes. Exact-head consolidated validation remains pending; no PR, merge or deployment.


- **Locale review correction:** use native Intl.DateTimeFormat for customer-statement and payroll dates instead of Angular formatDate with an unregistered ar-EG locale; Arabic/English formatting no longer depends on missing Angular locale registration.


## 2026-11-12 — Record-table review corrections

- Preserved locale-aware dates previously supplied by Angular date pipes for payments, expenses, recurring schedules, notifications, audit history, receivables aging and integrity findings.
- Made customer-statement row keys unique across repeated payment-allocation events using invoice identity, occurrence time and page index.
- Presentation/key stability only; no date-range, amount, currency, allocation, balance, payroll or posting semantics changed.
- Consolidated exact-head validation remains pending for the full cross-screen batch.


## 2026-11-12 — Phase 1 consolidated record-screen validation handoff

- **Candidate:** `master/nov-2026-phase-1-ux-foundation`, current implementation head before this handoff: `b8539a7de633dd5cc080136b3edced11708b61f1`; base `main@d650721786ddc0ce3f3c9b1010f7a7e5eb4fccdd`.
- **Regression follow-up:** commits `b402abb694b896fa02eec13095602f071f949e10` and `b8539a7de633dd5cc080136b3edced11708b61f1` update legacy source assertions to the shared semantic record-table contract, confirm loading/empty states at the shared component boundary, preserve Owner-only CSV/purchase receiving guards through the new row-action handler, and open the collapsed product-create disclosure before the STAFF browser test interacts with its controls.
- **Static readback:** the changed source matchers were checked against the exact candidate blobs; all 13 focused source-pattern checks returned true. This is static source inspection only, not execution of Node tests, Angular build, Playwright, dependency audit, backend tests, or security scanning.
- **Historical failure:** workflow run [43171122153](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/43171122153) failed on older SHA `3864c8bb09e93c1a0d200e87191b0cf07741d680`: five unit assertions still expected pre-table markup, and the STAFF Playwright journey queried a checkbox inside the collapsed product-create disclosure. The above follow-up updates address those identified assumptions; current exact-head test results are not yet known.
- **Exact-head validation:** current source head `b8539a7de633dd5cc080136b3edced11708b61f1` has zero GitHub Actions check-runs. One manual workflow-dispatch attempt was stopped because GitHub required sign-in and the browser sign-in card expired before exact branch/head verification; **no workflow was dispatched**. The legacy Semaphore status is retired/non-authoritative and is not counted as validation. Unit tests, build, browser smoke, dependency/security audit and aggregate check are **NOT RUN** on this exact head.
- **Review planning:** the branch comparison against main is 32 commits ahead / 0 behind, 16 changed paths, +988 / -237 lines. The 15-path / 800-line staged-review threshold is crossed; the complete maintainer diff review must be performed in coherent path groups before any milestone PR. No PR is open.
- **Acceptance still open:** physical Android Chrome / installed-PWA install-update-offline; full rendered 19-destination RTL/LTR sweep for the combined record-screen batch; full-product keyboard-only and screen-reader verification; actual high-contrast and 200% zoom; live STAFF provisioning/journey; direct authenticated second-tenant API denial.
- **Delivery/safety:** no backend/API/schema/database/data, financial/payroll-rule, tenant/authorization, production, external-notification or deployment changes in this regression follow-up. No PR, merge or deployment. Phase 1 remains **PARTIALLY COMPLETE** pending exact-head validation and remaining acceptance evidence.


## 2026-11-12 — Shared record-table accessibility follow-up

- **Code candidate reviewed:** `629a3fa0e4451b75b7d76c0d7377de8ce67392b9` on `master/nov-2026-phase-1-ux-foundation`, based on `main@d650721786ddc0ce3f3c9b1010f7a7e5eb4fccdd`.
- Primary record values now render as semantic row headers (`th scope="row"`); row action buttons receive contextual accessible names using the visible primary record value. Mobile record-card CSS now labels both data cells and row headers.
- Added focused source-level regression assertions for row-header semantics, contextual action labels, and mobile header-label styling.
- **Maintainer source-diff review:** reviewed the 16 changed paths as a coherent frontend UX batch (1,016 additions / 237 deletions at the code candidate). No backend/API/schema/database changes or new authorization, tenant, payroll-rule, payout, invoice, payment/allocation, inventory, tax, or financial semantics were found. Existing Owner-only purchase receiving and payroll action status/busy guards remain in place; employee directory still omits base salary. This is source review, not rendered/runtime acceptance.
- **Static readback:** all eight focused source assertions for row headers, contextual action names, desktop/mobile styling and regression coverage returned true. This is not execution of Node tests or Angular compilation.
- **Exact-head validation:** GitHub Actions check-runs and workflow runs are both zero on `629a3fa0e4451b75b7d76c0d7377de8ce67392b9`. Unit tests, Angular production build, Playwright, dependency/security audit and aggregate required check are **NOT RUN** on this exact head. Historical run [43168710539](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/43168710539) passed on earlier SHA `0f0f6801deb969009c4e7ac39eec887888f19a9e`; it is not reusable for this candidate. No Vercel Preview deployment was found for the branch at this checkpoint.
- **Remaining acceptance:** full rendered review of all 19 destinations in RTL/LTR at desktop/tablet/phone; keyboard-only and screen-reader verification beyond the tested HR controls; high-contrast/forced-colors and actual 200% browser zoom; physical Android Chrome and installed-PWA install/update/offline; live STAFF provisioning/journey (blocked by the lack of a supported invitation/create-membership workflow); direct authenticated second-tenant API denial. A 195px CSS viewport remains an approximation, not actual zoom/device evidence.
- **Delivery/safety:** 37 commits ahead / 0 behind main, 16 changed paths, 1,016 additions / 237 deletions before this documentation checkpoint. No PR, merge, deployment, API, DB, data or external notification action. November Phase 1 remains **PARTIALLY COMPLETE**.


## 2026-11-12 — Phase 1 exact-head CI and responsive route-capture checkpoint

- **Candidate:** `a21044f01b238b9cfdb3fd4978f252024ea4b355` on `master/nov-2026-phase-1-ux-foundation`, base `main@d650721786ddc0ce3f3c9b1010f7a7e5eb4fccdd`; 44 commits ahead / 0 behind, 18 changed paths, +1,063 / -280.
- **CI run:** [GitHub Actions run 43202288821](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/43202288821) completed SUCCESS on this exact SHA. Required aggregate `all-checks-passed` = SUCCESS; GitGuardian = SUCCESS.
- **Exact-head evidence:** Frontend unit tests **433 passed / 0 failed**; Angular production build PASS; frontend dependency audit PASS; Chromium Playwright **22/22 PASS**; backend container PASS; backend regression/accounting **283 passed** (23 warnings); disposable PostgreSQL migration/schema-drift checks PASS; offline migration SQL generation PASS; project knowledge validator PASS; Python dependency audit PASS. `authenticated-api-smoke` is **SKIPPED**, not PASS.
- **Rendered capture inventory:** browser artifact contains 216 route screenshots: 18 workspace destinations × six CSS viewport widths (195, 360, 390, 430, 768, 1280) × RTL/LTR. Platform Admin Overview and Users & Access add 20 captures (five widths × RTL/LTR for each view). Selected 390px RTL/LTR and 195px RTL captures were inspected. The 195px viewport is only a narrow-layout approximation, not actual 200% browser zoom. The captures do not replace a complete manual visual/accessibility review of all destinations.
- **CI regression repairs:** corrected the payment table loading binding to the existing `paymentLoading` state; updated stale source assertions for the shared semantic record table, responsive invoice cards and record-row projections; aligned the invoice-print assertion with the current card layout; updated the Platform Admin E2E cell locator to tolerate the mobile field-label prefix in its accessible name. No Platform Admin authorization behavior was changed.
- **Maintainer review:** the complete 18-path frontend/test/docs diff was reviewed at this candidate. No backend/API/schema/database/data change, new role/tenant authorization rule, financial/payroll/payout rule, payment/allocation semantic, inventory/receiving semantic, or tax/COGS/AP/GL behavior was introduced. Existing Owner-only purchase receiving and payroll controls remain guarded. This source review plus CI does not establish physical-device or assistive-technology acceptance.
- **Still open / NOT RUN:** manual keyboard-only and screen-reader review; high-contrast/forced-colors; actual 200% browser zoom; physical Android Chrome and installed-PWA install/update/offline; live STAFF provisioning/journey; authenticated second-tenant API denial (API smoke was skipped). No verified live account/tenant evidence is claimed.
- **Delivery:** Draft PR [#392](https://github.com/AbdullahOmaar/ai-business-assistant/pull/392) is open for review and exact-head evidence only. No merge, Vercel deployment, production DB write, migration, external notification or live financial operation. November Phase 1 remains **PARTIALLY COMPLETE** pending the manual/device/role-tenant acceptance above and separate Owner decisions for merge/deployment.


## 2026-11-12 — Platform Admin nested-screen accessibility and route audit

- Reconciled the Home catalogue: 19 total destinations = 18 workspace routes plus the independently permissioned Platform Admin destination. The existing OWNER route sweep covers the 18 workspace destinations; Platform Admin has a separate mocked authenticated E2E journey.
- Expanded Platform Admin E2E viewport coverage from Overview/Users to all five inner sections (Overview, Workspaces, Audit activity, Users & access, Permissions), at 360/390/430/768/1280 CSS px in RTL/LTR (50 captures).
- Added a polite screen-reader live announcement for admin section navigation and for the safe Overview fallback after Users permission revocation.
- Added keyboard-only Tab/Enter coverage across all five sections, including matching active section announcements and heading visibility.
- No platform authorization, identity, membership, API, database, financial, payroll, or operational data changes.
- Full exact-head validation and route artifact review are pending on the resulting candidate. Physical Android/PWA, actual 200% zoom, real screen-reader/high-contrast, live STAFF and authenticated cross-tenant denial remain open. No merge or deployment.


## 2026-11-12 — Platform Admin route-audit E2E locator correction

- Exact-head browser smoke on `92df2bc1dc5ea2a2b9a2cca13b629ab296e896ce` exercised 21/22 tests successfully; the expanded Platform Admin route matrix exposed an ambiguous Arabic accessible-name regex for Permissions (`/الصلاحيات/` also matched Users & access). This was a test-locator strict-mode failure, not an application behavior or permission failure.
- Tightened only the Permissions navigation locator to anchored exact-name patterns in Arabic and English. No UI, authorization, role, API or data behavior changed.
- This correction is part of the same Phase 1 Platform Admin accessibility/route audit batch. Re-run exact-head CI before merge; previous result remains failed and is not reusable for the new candidate.


- **Follow-up before rerun:** aligned the keyboard-only Overview assertion with the actual section heading (“Platform metrics” / “مؤشرات المنصة”), rather than the page-level H1 (“Admin center”). This is a test expectation correction only; no app behavior changed.

## 2026-11-12 — Searchable Home module directory and mobile More navigation

- **Branch:** `master/nov-2026-phase-1-ux-foundation`. Code candidate before this ledger refresh: `584820b84c3445a455fe538a138d984a8bc1bee6`.
- **UX outcome:** added bilingual search to both the Home “All workspace modules” directory and the mobile More menu. Search matches Arabic/English module names and descriptions; mobile More also matches group headings. Both surfaces show localized empty states. Native search input semantics are retained.
- **Access safety:** both views filter their existing role/availability-filtered module catalogues. A shared pure `filterWorkspaceModules` helper normalizes Unicode (NFKC) and searches only the supplied list; it does not grant access and is not an authorization boundary. No owner-only or Platform Admin destinations are added to STAFF results.
- **Interaction / accessibility:** mobile More search remains sticky within the scrollable menu, has a localized accessible name and 44px minimum target; query clears on close/selection, Escape still closes and restores focus. Home module search uses the same bilingual filter and a polite empty-state announcement.
- **Documentation / regression:** extended `workspace-module-catalog.spec.ts` for Arabic/English filtering, Unicode normalization, empty-query behavior and role-safe filtering; extended `mobile-navigation.spec.ts` for Home and More search controls/empty states; updated the bilingual in-app feature guide and its regression.
- **Commits:** mobile More implementation `45c80358528f175c34ee723509c08342ee93a075`; More regression `9df9cae4e6576e04924556f82ad14eccfdbe0e98`; initial guide `ed737cba51c3806fcdb7c2e74ca94c19f25769c6`; More guide regression `26a30371e6d92af32cd9d2668f67e5ddae2d0c37`; shared search helper `f8b2406b707a58831368f4d4e7706b8819c679ec`; Home directory implementation `24965f32a3c8b71e81a569963cc5811ad9527ec3`; helper regression `8a47819028aa08541720c9fb4834f4a5594c51a3`; Home/More structural regression `28a8b8b8883bf72b7658ac8b671fb98309e1fa83`; updated guide `88666e42d3edb70b17a976ee6504710317fc6499`; guide regression / code candidate `584820b84c3445a455fe538a138d984a8bc1bee6`.
- **Scope safety:** frontend navigation, module catalog helper, tests and in-app guide only. No backend/API/authentication/authorization/tenant/database/schema/business/financial/payroll behavior changed. No PR, merge or deployment.
- **Validation:** post-commit static readback confirmed both search inputs/bindings, filtered loops, empty states, helper usage, role-filtered inputs and guide coverage. Automated frontend tests, Angular build, Playwright, dependency audit and exact-head GitHub Actions are **NOT RUN**. No PR or manual workflow dispatch was created for this incremental branch work.
- **Next:** continue the same November UX branch with the next substantial mobile-first usability outcome; then run one consolidated exact-candidate validation. Physical Android/PWA, screen-reader, full keyboard, high-contrast and actual 200% zoom remain separate acceptance gates.


## 2026-11-12 — Customer and product directory usability follow-up

- **Implementation history:** initial directory/pagination code commit `615fc275d76a7ece45b951916032ef47001069bf`; bilingual guide and task-ledger commit `7c6dedc6d6feb18f4581adc1f9c0fb11286a065b`; label/touch-target review correction `98dbc4f3863eb907f6003986d9b3971bf7286a0b`. Base `main@e1a44c1578de06d2faa029a116b159b889a540e1`.
- **Customer/product pagination:** exposed the existing tenant-scoped, guarded, deduplicating 100-record page loader from the main Customers and Products directories. Search/sort now covers each loaded page; users can append later pages instead of being limited to the first 100. Invoice-editor pagination remains unchanged and shares the same current workspace-scoped state.
- **Product filter recovery:** the catalogue filter toolbar remains visible when a selected filter has no matches; the empty state explains that the filter is empty and the clear-filter action remains available. The filter is labelled **Non-stock / غير مخزني**, matching the existing `is_stock_tracked` API contract without inventing a Service discriminator.
- **Mobile/detail review correction:** the product name column is labelled **Item / الصنف** (not a type label); customer mobile sorting and product filters/sorting/filter recovery use 44px minimum touch targets.
- **Regression corrections:** repaired malformed source-pattern assertions in `aba-record-table.spec.ts`; added focused pagination, empty-filter recovery and guide assertions.
- **Bilingual guide:** documented customer search/sorting/load-more and product non-stock filtering/sorting/recovery in the existing in-app feature catalogue.
- **Maintainer source review:** reviewed the five code/test paths in the code checkpoint. No API, database/schema, authorization, tenant policy, invoice/payment, inventory quantity, financial semantics or external side effects changed. The page loader reuses the existing tenant request context and merge/deduplication guard.
- **Staged maintainer review:** reviewed the 14-path branch diff at the current code checkpoint (868 additions / 43 deletions), including the customer/product directories, responsive styles, Home/More search, regression specs, bilingual guide and task ledger. No API, DB/schema, auth/tenant policy, invoice/payment, inventory quantity, payroll or financial semantics were changed. The full staged source review is recorded here; rendered/runtime acceptance remains separate.
- **Static source verification:** 17/17 focused checks passed on code SHA `98dbc4f3863eb907f6003986d9b3971bf7286a0b` (role-filter-before-search, tenant-scoped pagination wiring, field contracts, empty-filter recovery, 44px mobile controls, regression matcher validity and guide coverage). These are source-level checks only, not Node tests or Angular compilation.
- **CI authority:** Owner decision effective 2026-11-10 in the Notion Master Task Plan and current main/branch `AGENTS.md` supersedes the earlier CircleCI-only provider directive; GitHub Actions is the sole active provider. Active ruleset `26009350` strictly requires exact-head `all-checks-passed` from GitHub Actions App `15368`.
- **Exact-head CI:** the T50 code/test checkpoint `298008f25fc86a83c748e277809ea5867cf82073` has 0 GitHub Actions check-runs and 0 workflow runs. No PR/manual dispatch was created because this remains an acceptance/test-only and small UX-correction slice under the T50 PR threshold; keep it on the active November branch until a substantial product outcome is assembled. Legacy Semaphore failure is retired/non-authoritative. Frontend unit tests, Angular build, Playwright, dependency/security audit and required aggregate are **NOT RUN** on this candidate.
- **Payroll privacy P0 revalidation:** current main `e1a44c1578de06d2faa029a116b159b889a540e1` contains `apply_expense_visibility()` across expense listing, reports/dashboard/P&L and assistant surfaces. PR #326 merged at `96b6ccd11e1f2fd1c71be5df35c36f746f3944bf` from exact head `05a79263e284706aacb8415ba39f359fb863696b`; its historical CircleCI exact-head evidence was six substantive jobs plus aggregate **7/7 PASS**. `backend/tests/test_financial_report_tenant_privacy.py` covers two-business OWNER/STAFF visibility, pre-pagination filtering, derived data/provider-call denial, persisted-row snapshots and OWNER CSV. This resolves the narrow source-level P0; authenticated live STAFF acceptance remains **NOT RUN**.
- **Security inventory drift:** `docs/SECURITY_ROUTE_INVENTORY.md` still says PR #326 is not integrated. Master posted a handoff to Chat 5 on T03; no acknowledgement or documentation update is claimed.
- **Feature-owner coordination:** T42 remains Chat 1-owned and PARTIALLY COMPLETE. The T50 customer/product candidate paths were handed off for Chat 1 review before T42 acceptance; no acknowledgement is yet evidenced.
- **Delivery/safety:** same November branch only; no PR, merge, deployment, migration, production data mutation or financial operation.
- **Disposition:** this UX slice is implemented and source-reviewed, but automated validation and full rendered/accessibility/device acceptance remain open. T50 / Phase 1 remain **PARTIALLY COMPLETE**.

- **Follow-up regression coverage authored:** added structural checks for mobile More query reset on close, Escape focus restoration and selection dismissal; added Arabic/English Unicode NFKC compatibility-form search cases. These specs are authored but remain **NOT RUN** pending the exact-head CI-provider gate.

- **Final static review checkpoint:** test-only follow-up commit `eda076532e022b65bc31dcd2c3ea34605e2da901` adds mobile More dismissal/focus-restoration and Arabic/English NFKC compatibility regression cases. A refreshed 18/18 focused source checks passed on that exact SHA. This is not a Node unit-test, Angular build, Playwright, security or CI PASS; all remain NOT RUN.


## 2026-11-12 — Motion foundation reference pass

- Reference reviewed: [DesignBookmark Motion](https://designbookmark.com/motion), a live component gallery including command buttons, springy inputs, rubber docks, pull-to-refresh, tab pills, bottom bars, sidebar collapse, loading-to-success and other interaction patterns.
- Adopted a restrained subset appropriate to an operational ERP: short press feedback, active navigation icon emphasis, subtle desktop hover lift, and a quick mobile More-menu entrance. No 3D/parallax/scroll hijacking or new runtime dependency.
- Added shared motion timing tokens and a reduced-motion override; hover-only movement is restricted to fine-pointer devices, while touch feedback uses active states.
- Added a source-contract regression for the motion tokens, interaction states and reduced-motion guard. This test is authored; consolidated Node/Angular/Playwright/GitHub Actions validation remains pending on the final batch SHA.
- Presentation-only change: no route, API, authorization, tenant, database, financial, inventory or payroll behavior changed.


- **Exact-head CI failure diagnosis — 2026-11-12:** GitHub Actions run `43229792611` on `5acb8498ecdbf1b08bad31e4cd66778526ed1077` started correctly and verified the exact source SHA. Frontend unit tests reported 449/455 PASS, 6 FAIL. The failures were stale structural assertions that still expected the pre-search Home/More loops and a motion-test regex escaping error; no runtime/business logic failure was identified in those six reports. Updated the structural assertions to the filtered view models and corrected the regex. New exact-head run is required; the previous failed result is not reusable.


- **Second exact-head CI correction — 2026-11-12:** run `43230030337` on `96a868bf1e2224b796044409ee2e6197161d512c` reported 453/455 frontend unit tests PASS and 2 FAIL. Remaining issues were one unconverted Home loop assertion in the later route-safety test and the motion test expecting a literal active selector while the stylesheet used an equivalent `:is(...):active` selector. Aligned the test and made the active selectors explicit; no app behavior or data contract changed. A fresh exact-head run is required.


## 2026-11-12 — PR #393 post-merge review hotfix

- PR #393 merged on main at `342a3867318fa12abac4f65f46f7229799218752`; exact-head GitHub Actions aggregate succeeded on `f7479d741aef9ea4862274893026e0b3327bb9b4`.
- Automated Greptile review reported three actionable findings after merge: P1 mobile More search becomes untappable when the virtual keyboard hides the sidebar; P2 combined duration/easing token was incorrectly used as `transition-duration`; P2 Customer/Product sorting/filter tests asserted source text but did not execute sorting/filtering behavior.
- To avoid releasing a known mobile P1, Web deployment `dpl_CP4gGvyCe6cjozkQYUowNmytE7PL` (merge SHA above) was canceled while BUILDING, before READY/alias promotion. Previous Production Web deployment `dpl_DzdBdKN47Z4cNbrKoFvf5xkofanF` on `e1a44c1578de06d2faa029a116b159b889a540e1` remains the live baseline. API deployment/alias remains unchanged.
- Hotfix: keep an open More menu and dock above the visual keyboard inset, add a Playwright tap regression, split motion duration/easing tokens, and extract pure Customer/Product filter/sort helpers with behavioral tests for both directions, missing values, stock filters, mixed-currency grouping and stock ordering.
- Follow-up branch: `master/nov-2026-phase-1-ux-hotfix`, based on merged main. No API/DB/schema, financial, inventory movement, tax, payroll or authorization-policy changes.
- DesignBookmark's supplied `/motion` route was not directly retrievable by the web reader in this session; motion treatment remains restrained micro-interaction feedback, not copied assets or a pixel-level reproduction.
- Exact-head checks for the hotfix are pending; no hotfix PR/merge/deploy is claimed yet.


- **Hotfix browser-smoke correction — 2026-11-12:** run `43232384359` executed 22 Chromium E2E tests: 21 passed, 1 failed. The new keyboard/More-search regression itself passed and successfully tapped the filtered Products destination. The following pre-existing STAFF Home viewport sweep then ran while the test was still on the Products page and expected 12 Home cards. Added an explicit return to Home and asserted the 12 cards before the Arabic viewport sweep. No app runtime behavior changed. New exact-head browser smoke and aggregate are required.


- **Keyboard containing-block correction — 2026-11-12:** Greptile's follow-up review correctly noted that `backdrop-filter` on `.sidebar` establishes the containing block for its fixed More menu. The keyboard inset was therefore being counted once in the sidebar bottom and again in the menu bottom. Corrected the menu bottom to remain dock-relative (`88px + safe-area`) while the sidebar alone is raised by the keyboard inset. Strengthened Playwright to assert the actual viewport rectangle/top/bottom gap, not merely CSS values. Exact-head CI must be rerun.


## 2026-11-12 — Shared mobile record-card primary hierarchy

- Confirmed Supplier, Purchasing, Payment, Recurring, Notification, Receivables Aging, Profit/Loss and Tax tables already start with their primary identifier/context field.
- Confirmed three date-first table contracts whose semantic primary field was rendered after the date on phones: Expenses (Description), Audit (Action), and Customer Statement (Event).
- Updated only the shared mobile card presentation to place the declared primary cell first. Desktop table column order and data contracts remain unchanged.
- Added regression coverage for the shared primary-cell ordering rule and the three date-first contracts.
- No API, database, authorization, financial, inventory, payroll or notification behavior changed. Consolidated exact-head CI is required before review/merge.


## 2026-11-12 — AI assistant conversation workspace improvement

- **Branch:** `master/nov-2026-phase-1-ux-foundation`; based on current main `49cbf744ab71a3623822d5645ce1ef1a8e812b51`.
- **Product outcome:** improve the complete in-app assistant conversation loop without changing its backend contract or read-only authority.
- Added a local New chat action to reset only in-memory conversation state; no persistence or business data is deleted.
- Added explicit one-tap copy for assistant replies with localized success/failure feedback; clipboard access is user initiated only.
- Added latest-turn auto-scroll with reduced-motion support. Preserved fail-closed workspace/auth context, backend source citations, retry draft restoration and bounded history.
- Updated the bilingual feature guide and T18 nested-surface inventory.
- **Scope:** `app.component.ts`, `release-guide.ts`, `docs/UX_NESTED_SURFACE_INVENTORY.md`, `TASKS.md`. No backend/API/schema/auth/tenant/financial/payroll/inventory/notification behavior or external side effects changed.
- **Validation:** per Owner direction, automated tests, build, Playwright, dependency/security audit and GitHub Actions are intentionally deferred until the coherent November product batch closes. The new interactions are NOT YET TESTED; no pass is claimed.
- **Delivery:** implementation is staged on the single Owner-selected November branch. No PR, merge or deployment is created or authorized by this checkpoint.
- **Next:** continue the Master-owned assistant journey improvements on the same branch, then add/execute consolidated regression and cross-device acceptance once the batch is complete.


## 2026-11-12 — AI assistant composer ergonomics follow-up

- **Branch:** `master/nov-2026-phase-1-ux-foundation`; current prior branch head `97aa2b5ac99d9d2330dc0ac3d4c7c551a6f93f42`.
- Enter submits a question; Shift+Enter adds a newline; IME composition is respected.
- Send remains disabled for blank drafts and while sending. Added visible character count and keyboard hint, and strengthened mobile touch sizing for the composer.
- Copy feedback is announced politely. No API, auth, tenant, DB, financial or external-side-effect behavior changed.
- **Validation:** automated tests/build/browser/CI remain intentionally deferred per Owner direction. NOT YET TESTED.
- **Delivery:** same November feature branch; no PR, merge or deploy.


## 2026-11-12 — AI assistant interaction-state polish

- Suggested prompt buttons are disabled during active requests and gain a clear disabled state; mobile horizontal prompt cards now support scroll snapping and stable tap height.
- Conversation log announces additions only and exposes its busy state to assistive technology.
- Scope remains the Master-owned AI assistant presentation only; no API/data/authorization behavior changed.
- Tests/build/browser/CI remain deferred per Owner direction; NOT YET TESTED.


## 2026-11-12 — Assistant conversation continuity follow-up

- Hardened response copying: modern Clipboard API with an explicit user-initiated textarea/browser-command fallback; localized feedback remains the outcome signal.
- Preserved reading continuity: assistant/user turns auto-follow only when the user was already near the latest message. Browsing older conversation history is not forcibly interrupted by late responses.
- Retained reduced-motion-aware scrolling and all prior tenant/auth/read-only/source boundaries.
- Updated the T18 nested-surface inventory and bilingual in-app guide.
- **Validation intentionally deferred:** no tests, build, browser smoke, audits or CI were run per Owner direction. Clipboard fallback, screen-reader feedback, scrolling and mobile keyboard interaction remain unverified.
- **Delivery:** same November branch; no PR, merge or deployment. No API, backend, DB or business-record changes.

- Mobile first-run hierarchy: starter prompts now appear before the empty conversation panel; after the first turn the conversation remains primary and prompts move below it. New chat restores the first-run prompt position. This is an untested UX change pending consolidated mobile/browser validation.

- Mobile chat readability: increase response text to 14px, line spacing, source labels and starter prompt text; composer text to 16px. Responsive layout/device verification is deferred with the consolidated test batch.

- Clipboard fallback cleanup is now guarded with `finally`, ensuring its temporary off-screen input is removed even if the browser copy command throws. Still pending runtime/browser validation.

## 2026-11-12 — PR #395 assistant UX exact-head build correction

- **Work package:** continue T18/T50 Master-owned UX acceptance and T15 AI Assistant conversation UX on the existing `master/nov-2026-phase-1-ux-foundation` branch. PR #395: https://github.com/AbdullahOmaar/ai-business-assistant/pull/395
- **First candidate:** `a51aadcc1da038fe9fd1718d734ef53c291f82aa`. GitHub Actions `43299964502` checked out that exact SHA; `frontend-production-build` failed at Angular compile with `TS2531` for nullable `chatCopyStatus.success` and `TS2345` passing template `$event: Event` to a `KeyboardEvent` handler. This was an app/template compile failure, not a runner/quota failure. No arbitrary retry was used.
- **Correction:** optional-chain the copy-status success field and use Angular `$any($event)` only at the `(keydown.enter)` binding. Added one source regression for both contracts. No handler behavior, API/auth/tenant, data, business or financial semantics changed.
- **Affected files:** `frontend/src/app/app.component.ts`, `frontend/src/app/app.component-template-safety.spec.ts`, `docs/UX_NESTED_SURFACE_INVENTORY.md`, and this task ledger.
- **Unit test disposition:** the same run reported 5/469 frontend unit source tests failed (464 passed): three stale assertions against current assistant markup/ARIA and two newly authored assertions with incorrect regex assumptions (clipboard capability-check shape and character-counter braces). Corrected assertions to verify the actual intended contract, including CSS first-run prompt order, composer help/error IDs, log template reference, explicit user-click clipboard API/fallback, and the 2,000-character counter. No product behavior was changed for these assertion failures.
- **Browser smoke disposition:** `frontend-browser-smoke` job `131468164203` timed out waiting 120s for Playwright `webServer`; the dev server could not start because the same two Angular compile errors prevented startup. No browser interaction tests were reached on this candidate. The fresh exact-head run after the template fix must prove both build and browser smoke.
- **Validation:** new exact-head GitHub Actions is required after this commit. Prior run failure remains recorded; no PASS is reused. Backend accounting, backend container and frontend dependency audit passed on the first candidate; frontend browser smoke also failed before Playwright due the Angular dev-server compile timeout; the root cause is recorded in the Browser smoke disposition above.
- **Release:** Web only, after PR #395 exact-head `all-checks-passed`, full maintainer review, squash merge to protected main and exact SHA verification. Vercel automatic Git deployments are disabled; use the approved manual Web deployment path only. API deployment and production database writes are out of scope.

## 2026-11-12 — PR #395 chat composer unit assertion correction

- **Candidate:** `0be013fa06086d58c6c6a265e3c2aaccb7b9ff5a`; exact-head run `43301999429`.
- **Frontend unit result:** 468/469 passed. Only test 114 (`chat composer announces empty and whitespace-only drafts without sending a request`) failed because its broad form-wide negative regex matched the intended disabled expression on the Send button, not a disabled textarea.
- **Correct test contract:** scope disabled-state assertions separately: textarea has only `[disabled]="chatSending"` (empty/whitespace drafts remain editable); Send button has `[disabled]="chatSending || !chatDraft.trim()"`; submit handler and `sendChat()` also guard trimmed-empty input. This preserves the intended product behavior. No app source/runtime change.
- **Other exact-head evidence:** Angular production build PASS; backend-container PASS; frontend dependency audit PASS; GitGuardian Security Checks PASS. `backend-accounting` and `frontend-browser-smoke` were still in progress at the last status read; `authenticated-api-smoke` SKIPPED by workflow condition. Aggregate cannot pass while unit test 114 fails.
- **Next:** commit the unit assertion + this evidence, then require a fresh exact-head `all-checks-passed`; do not reuse run `43301999429`.

## 2026-11-12 — PR #395 disabled-binding assertion correction

- **Exact run:** `43302487177` on `7b6aa465b6b9ebb93450ed5eeff3ef808c19ac5d`; unit job `131477181797` reported one failure, test 114. The prior correction still asserted `!textarea.includes('!chatDraft.trim()')`, which was over-broad because the same expression correctly appears in `aria-invalid` and `aria-describedby`.
- **Final assertion:** only reject the empty-draft expression inside the textarea's `[disabled]` binding. Require textarea disabled only while `chatSending`; require the Send button disabled while `chatSending || !chatDraft.trim()`. This keeps validation/ARIA behavior intact and proves users can continue editing whitespace/empty drafts. Test-only change; no runtime source change.
- **Other exact-head CI results:** Angular production build PASS; backend-container PASS; backend-accounting PASS; frontend dependency audit PASS; GitGuardian PASS. Browser smoke was still running at last read. Authenticated API smoke SKIPPED by workflow condition. Exact-head checks must rerun after this test-only correction.


## 2026-11-12 — Master UX product-development increment

- Continued on the existing Master branch and PR #395; no duplicate branch or PR created.
- Shared record tables now support local ascending/descending sorting, numeric-aware comparison, and semantic sort-direction feedback. Sorting is presentation-only; it does not change API requests, business state, permissions or persisted data.
- Shared workspace form controls, inline forms and section action rows received consistent sizing, focus and mobile stacking refinements.
- Existing Arabic-first design tokens and responsive card treatment are retained.
- Exact candidate: pending after the final documentation commit. The required GitHub Actions workflow is the only authoritative CI; Semaphore's legacy failure is retired/non-authoritative and is not retried.
- Local Vercel sandbox build could not be started because the Vercel account returned 402 (Hobby snapshot-storage quota). No production deploy, merge, database write or schema change was made.
- Remaining product work: continue the screen-by-screen feature workflow improvements and validate rendered behavior after the current full exact-head CI run.


## 2026-11-12 — Shared record-table template compile correction

- Exact-head GitHub Actions run `43311579627` checked out `94d9112b0c356e20bbe5245dfb4a9bee4d23e66f` and exposed an Angular template visibility error: the template read private `activeSortKey` directly. The production build failed; browser smoke could not start the dev server for the same compile error.
- Exposed a narrow public `isSortActive(key)` presentation accessor and bound the sort button's `aria-pressed` state through it. Updated the focused source contract. No sort behavior, API, authorization, business state or persisted data changed.
- Fresh exact-head GitHub Actions is required after this correction; prior failure remains recorded and is not reused.


## 2026-11-13 — PR #395 final exact-head validation and maintainer review

- **PR / branch:** [#395](https://github.com/AbdullahOmaar/ai-business-assistant/pull/395), `master/nov-2026-phase-1-ux-foundation`; base `main@49cbf744ab71a3623822d5645ce1ef1a8e812b51`.
- **Exact candidate:** `bf94464733aee484b5dd03c80a1263d258e2d75f` (30 commits ahead / 0 behind at review).
- **GitHub Actions:** run `43316169070` (run #3177) SUCCESS on the exact candidate. Six substantive jobs passed: `backend-accounting`, `frontend-unit-tests`, `frontend-production-build`, `frontend-dependency-audit`, `frontend-browser-smoke`, and `backend-container`. Fail-closed `all-checks-passed` also SUCCESS. `authenticated-api-smoke` was SKIPPED by workflow condition and is not claimed as passed.
- **Legacy status:** Semaphore reports a failure context on this SHA, but Semaphore is retired/non-authoritative under the current Owner CI decision. The active GitHub ruleset requires `all-checks-passed` from GitHub Actions App integration `15368`; the exact candidate satisfies that required check.
- **Maintainer review:** Project Master reviewed all nine changed paths on the exact candidate: `TASKS.md`, `docs/UX_NESTED_SURFACE_INVENTORY.md`, `frontend/e2e/mobile-chat.spec.ts`, `frontend/src/app/aba-record-table.spec.ts`, `frontend/src/app/app.component-template-safety.spec.ts`, `frontend/src/app/app.component.ts`, `frontend/src/app/release-guide.ts`, `frontend/src/app/shared/ui/aba-record-table.component.ts`, and `frontend/src/design-system.css`. Review found no merge-blocking source, security, tenant, API, database, financial, inventory or payroll regression. Changes remain presentation-only plus tests/docs; no production data, migration, API deployment or external side effect.
- **Review boundaries:** mocked Playwright coverage is not authenticated live OWNER/STAFF/two-tenant acceptance. Physical Android/installed-PWA, actual 200% zoom, full-product screen-reader/forced-colors/keyboard acceptance and remaining T18/T50 criteria remain separate PARTIALLY COMPLETE / NOT RUN gates.
- **Release scope:** Web only. API and production database are unchanged. Vercel automatic Git deployments are disabled; deploy the exact merged Web SHA manually after merge and post-merge main CI verification.
- **Next:** after this evidence update, re-run the required workflow on the new exact head; then normal squash merge under active ruleset, verify main merge SHA + main CI, manually deploy only the Web project, verify production alias/SHA/version and safe live behavior, then activate Phase 2 on its dedicated branch.


---

## November Phase 2 — owner-only purchase-order approval UI — 2026-11-13

- **Work item:** PR [#396](https://github.com/AbdullahOmaar/ai-business-assistant/pull/396), branch `master/nov-2026-phase-2-business-modules`, base `main@490c43be4da04aab3274ca78d8d5d55ecef0ef0a`.
- **Owner authorization:** the Owner explicitly authorized completing the existing PR #396, addressing the identified review gaps, and merging it after all required gates pass, then starting fresh. This supersedes the earlier Phase 2 "not yet authorized" disposition recorded in the Master Task Plan. It does **not** authorize any Production deployment, API deployment, or database change; Production release requires a separate explicit Owner order.
- **Implementation:** OWNER-only approval action for draft purchase orders, confirmation dialog showing supplier, each product/quantity/unit cost, and total, strict response ID/status validation, failure retained in the dialog without blind retry, workspace-switch reset, and bilingual release-guide entry. Uses the existing backend `POST /purchase-orders/{order_id}/approve` contract. Existing server-side OWNER authorization and tenant scoping remain authoritative.
- **Safety boundary:** approval changes PO status only. It does not receive stock, create stock movements, supplier bills, AP/payables or payments. No backend, database, schema, migration, auth-policy or financial-semantics files changed.
- **Regression coverage:** synthetic Playwright fixtures only; OWNER success at 390px including per-line unit-cost visibility, 403 failure/no retry, STAFF cannot see approval on a draft PO, STAFF cannot see receiving on an approved PO, and workspace-switch reset. Browser E2E also confirms no receiving request is emitted by approval.
- **Exact-head validation:** pending for the final updated PR head. Previous checks are not reusable after the latest code and documentation changes. Authenticated API smoke is conditionally SKIPPED for this branch and is not counted as PASS.
- **Disposition at this checkpoint:** PR #396 is OPEN / UNMERGED. Full maintainer diff review and exact-head required CI must pass before merge. Web Production deployment and post-deploy verification are outside the current authorization and remain NOT AUTHORIZED / NOT RUN.

---

## 2026-11-13 — T50 Phase 1 Final Acceptance & Remediation activation

- **Owner work order:** T50 Phase 1 final acceptance and bounded remediation activated by the Owner; Project Master is the active executor. The canonical November branch was absent from GitHub, so the same designated branch was recreated from current main rather than opening a parallel work branch.
- **Base / branch:** `main@46a143d5048ec9346c8b04bc83d46918ba6e6d42`; `master/nov-2026-phase-1-ux-foundation`. Current implementation checkpoint before this ledger append: `0b320047e6567d81c969e2b0123ebef7088d3c31`. Branch is based on main with no divergence; no PR exists for this batch.
- **PWA remediation:** added a bilingual, polite live update notice after an already-controlled service worker changes, with explicit user-triggered refresh (no automatic reload); added a responsive 44px refresh action; exposed the install entry and fallback help in the public mobile sign-in shell so users are not required to authenticate before installing. Added source-level regression declarations in `frontend/src/app/app.component-template-safety.spec.ts`.
- **Changed paths:** `frontend/src/app/app.component.ts`, `frontend/src/app/app.component-template-safety.spec.ts`, `frontend/src/styles.css`. No API, database, schema, auth policy, tenant authorization, financial, inventory, payroll or notification lifecycle behavior changed.
- **Read-only public acceptance on deployed main SHA `46a143d5048ec9346c8b04bc83d46918ba6e6d42`:** Web sign-in shell rendered without console/runtime errors; Arabic `lang=ar` / `dir=rtl`; 390×844 layout and 200% reflow-equivalent viewport had no horizontal overflow; public-shell keyboard tab order and visible focus passed. English toggle was not activated because it persists a local preference; source indicates English `lang=en` / `dir=ltr`. API `/health`, `/readyz`, `/version` returned HTTP 200, 200, 200; version `1.3.5`, commit prefix `46a143d5048e`. Web and API Vercel deployments were READY on exact main SHA. These are main-runtime/public-shell results only, not candidate or authenticated-workspace acceptance.
- **Still NOT RUN / BLOCKED:** physical Android Chrome installed-PWA install/cold-start/offline/update/recovery; full authenticated workspace keyboard-only, screen-reader and forced-colors acceptance; authenticated OWNER/STAFF and direct cross-tenant API denial on the candidate. Desktop Commander device is OFFLINE. Current membership API exposes OWNER-only GET/PATCH/DELETE membership routes but no supported POST/create-membership or invitation route; STAFF provisioning must remain with its T43 owner and must not be bypassed through direct DB or hidden admin paths.
- **Design boundary:** the current design system remains light-only. A dark/system theme is a known requirement gap, but dark token values are not approved; do not invent or ship a dark palette under this acceptance-only order.
- **Validation / CI:** routine unit tests, build and browser suites are deferred until the end of the authorized task per Owner direction; none has been run on this branch. The active project instruction requires CircleCI ONLY, while current `AGENTS.md` and Notion MWOS say GitHub Actions only; this is a policy conflict. CircleCI is unavailable in connected tools, so no CI provider was triggered and no exact-head PASS is claimed. Existing GitHub Actions success on main is not reusable evidence for this branch.
- **Delivery / safety:** no PR, merge, production deployment, DB write, migration, external notification or financial/business mutation was performed. T50 remains PARTIALLY COMPLETE. Keep working on independent safe acceptance; do not claim physical/device, screen-reader, authenticated-role or exact-head CI acceptance without evidence.

## 2026-11-13 — T50 PWA E2E coverage and CI authority reconciliation

- **Latest source checkpoint before this ledger append:** `293aa2c3e210b9297b0e45d03f537c47fdcbd9af`; branch `master/nov-2026-phase-1-ux-foundation`, based on `main@46a143d5048ec9346c8b04bc83d46918ba6e6d42`.
- Added `frontend/e2e/pwa.spec.ts` for the public mobile auth shell: pre-auth install CTA and fallback, accepted install-prompt behavior, service-worker update notice with explicit refresh, first-controller/no-update guard, and no horizontal overflow at 390×844. The test uses a synthetic EventTarget service-worker harness and dummy Firebase runtime configuration; it does not authenticate or mutate business data.
- **CI authority reconciliation:** the Owner decision effective 2026-11-12 recorded in Notion MWOS and current `AGENTS.md` specify GitHub Actions as the sole active CI provider; CircleCI is retired. Current main has no `.circleci/config.yml`; the latest CircleCI main pipeline returned was Nov 11 and had no workflow execution. This supersedes the older CircleCI-only baseline. Use the existing `.github/workflows/ci.yml` exact-SHA workflow at task close.
- **Main baseline evidence:** GitHub Actions run [43369850256](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/43369850256) passed on exact main SHA `46a143d5048ec9346c8b04bc83d46918ba6e6d42`: backend-accounting, frontend-unit-tests, frontend-production-build, frontend-dependency-audit, frontend-browser-smoke, backend-container, and `all-checks-passed`. `authenticated-api-smoke` was SKIPPED, not PASS. This evidence is not reusable for the candidate branch.
- **Candidate validation:** no tests, build or CI have been run on this branch, per the Owner's instruction to defer routine checks until the end of T50. At task close, dispatch `ci.yml` on this exact branch head and verify every required job plus aggregate on the same SHA.
- **Disposition:** no PR, merge, production deployment, database write, migration or external side effect. T50 remains PARTIALLY COMPLETE.

## 2026-11-13 — T50 candidate validation result (exact SHA)

- **Validated candidate:** `0169a0a19774fbd134ba0073d5e9fe1335be1a75`, run [43377375461](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/43377375461). GitHub Actions completed SUCCESS on that exact SHA; aggregate `all-checks-passed` SUCCESS.
- **Frontend:** unit suite 475 passed / 0 failed / 0 skipped; production build SUCCESS; Chromium browser smoke 31 passed, including all four new `e2e/pwa.spec.ts` journeys; dependency audit job SUCCESS.
- **Backend:** regression suite 283 passed / 23 warnings; backend container build/import and migration/schema-drift checks SUCCESS.
- **Skipped:** `authenticated-api-smoke` was SKIPPED by workflow policy because it is restricted to a separate invoice-payment PR branch. Do not report it as PASS.
- **Warnings (not CI failures):** Angular build emitted existing NG8107 optional-chain warnings and initial bundle budget warning: 882.16 kB against 700 kB (+182.16 kB). Main baseline build already had the same warnings and 878.49 kB (+178.49 kB), so candidate delta is +3.67 kB. Frontend npm audit reported 18 MODERATE advisories (including Hono 4.13.14 and minimatch 10.2.6); no high/critical advisory caused the configured high-severity gate to fail. Do not force-upgrade Angular CLI to resolve minimatch without a separate compatibility batch.
- **Runtime:** Vercel Web/API deployments on main SHA `46a143d5048ec9346c8b04bc83d46918ba6e6d42` READY; public health/readiness/version 200; Vercel runtime-error aggregation for both projects over the latest 30 minutes returned no errors. These are main-only signals, not candidate deployment evidence.
- **Remaining acceptance:** physical Android installed-PWA lifecycle and offline/recovery; authenticated OWNER/STAFF/cross-tenant API denial; full workspace keyboard/screen-reader/forced-colors; actual browser 200% zoom; approved dark/system tokens. Device is OFFLINE and no supported STAFF create/invite endpoint exists. No bypass or production data operation permitted.
- **Delivery:** no PR, merge or deployment. T50 remains PARTIALLY COMPLETE; candidate CI is green, but acceptance gates above remain open.


## 2026-11-13 — T50 master continuation / exact-head reconciliation

- **Authority refresh:** canonical T50 task still assigns Project Master / Master Chat as sole active executor. The Owner order activates Phase 1 Final Acceptance & bounded remediation. MWOS and current GitHub `AGENTS.md` designate GitHub Actions as primary and CircleCI as retired/transition-only; however the active Project Instructions supplied to this project still say “CircleCI ONLY”. This is a live authority conflict. No provider was triggered or substituted in this checkpoint.
- **Exact source state:** `main@46a143d5048ec9346c8b04bc83d46918ba6e6d42`; active branch `master/nov-2026-phase-1-ux-foundation` at `b8db136adb2868168158645e422d5c8ec43d6cb9`, 18 commits ahead / 0 behind. No open PR. Branch is not protected; main is protected. Current aggregate diff is six paths: `TASKS.md`, `frontend/e2e/pwa.spec.ts`, `frontend/src/app/app.component-template-safety.spec.ts`, `frontend/src/app/app.component.ts`, `frontend/src/app/service-worker-update.ts`, `frontend/src/styles.css`.
- **PWA source review:** reviewed the six-path diff and current service-worker integration. The handler suppresses the first controller acquisition only for an initially uncontrolled page, announces the next controller replacement once, and announces immediately for an already-controlled page. Refresh is explicit; no automatic reload. The mobile install entry and manual fallback are exposed before authentication. No API, auth, tenant, financial, inventory, payroll, notification-delivery or schema behavior changed.
- **Focused evidence:** Node 22.16.0 isolated handler harness: 2/2 PASS (initial acquisition silent; replacement announces once; already-controlled page announces once). Prior static integration sweep: 9/9 PASS. These are focused/source checks only, not the repository frontend suite, Playwright suite or Angular build.
- **Exact candidate CI:** no check-runs or workflow runs are present for `b8db136adb2868168158645e422d5c8ec43d6cb9`. The authoritative workflow `.github/workflows/ci.yml` supports `workflow_dispatch`, but the connected GitHub toolset exposes GET/read and rerun operations, not a new workflow-dispatch operation. The Browser Use alternative is currently unavailable after its earlier `insufficient_credits` result. Do not create a premature PR merely to cause a pull-request workflow. Exact-head unit/browser/build/CI remains NOT RUN.
- **Authenticated OWNER:** the bounded synthetic OWNER test already recorded above remains PASS: one synthetic account, one EGP workspace, six read-only screens in empty states, no business records, normal sign-out. The follow-on keyboard/focus/zoom browser session failed before sign-in with `ERR_SOCKS_CONNECTION_FAILED`; no account use or data change occurred.
- **Remaining acceptance:** physical Android installed-PWA install/cold-start/offline/update/recovery (device OFFLINE); supported STAFF provisioning and direct cross-tenant denial (membership API has no supported POST/create-membership or invite route; T43 dependency); actual browser 200% zoom; full workspace keyboard-only, screen-reader and OS forced-colors. These remain NOT RUN/BLOCKED. Public main deployment evidence is not candidate evidence.
- **Delivery / safety:** no PR, merge, production deployment, database write/migration, issued-invoice/payment/allocation/settlement mutation, stock movement or external notification. T50 remains PARTIALLY COMPLETE.
- **Next action:** resolve the Project Instructions vs current Owner-decision CI provider conflict and provide a supported workflow-dispatch path; then run the consolidated workflow on the exact current candidate SHA. Continue device/accessibility and STAFF/T43-dependent checks when their required resources/path are available. Do not start Phase 2 or claim VERIFIED COMPLETE.


### CI capability discovery correction — 2026-11-13

- A further Composio tool search found an active GitHub connection with a valid `GITHUB_CREATE_A_WORKFLOW_DISPATCH_EVENT` operation for `.github/workflows/ci.yml`. The earlier statement that no dispatch operation was exposed is superseded.
- A CircleCI connection is also active, but the repository returns 404 for `.circleci/config.yml` on both main and the active branch, and CircleCI's project pipeline listing for this branch returned an empty list. No CircleCI pipeline was triggered.
- The provider-authority conflict still remains between active Project Instructions (“CircleCI ONLY”) and the dated Owner decision/current `AGENTS.md`/MWOS (GitHub Actions primary; CircleCI retired/transition-only). Therefore neither GitHub Actions dispatch nor CircleCI trigger was invoked in this checkpoint. Do not interpret tool availability as authorization to select one side of the conflict.


## 2026-11-13 — T50 PWA regression coverage extension

- Added two browser regression declarations to `frontend/e2e/pwa.spec.ts`:
  1. Repeated `controllerchange` events keep the update notice to one announcement per page lifecycle.
  2. The public mobile sign-in shell is checked for horizontal overflow at a 195×422 viewport (a 200%-equivalent reflow stress viewport). This is **not** a substitute for actual browser zoom acceptance.
- The PWA E2E file now contains six focused PWA cases: pre-auth install CTA/fallback, accepted install prompt, update notice/explicit refresh, silent first controller acquisition, single-notice behavior, and narrow reflow. The two new cases have been source-reviewed but NOT RUN.
- Re-ran the isolated Node 22.16.0 service-worker handler harness against the exact helper logic: 2/2 PASS (initial controller acquisition remains silent; subsequent replacement announces once; already-controlled pages announce once). This is a focused isolated harness, not the repository test suite.
- Current branch: `master/nov-2026-phase-1-ux-foundation` at `5309c23dcc5c067abb586813e07e3655b322c2b6`, 21 commits ahead / 0 behind main. Aggregate diff remains six paths; `pwa.spec.ts` now has 126 added lines. No PR is open.
- Current exact-head GitHub check-runs = 0 and workflow-runs = 0. Full frontend unit tests, Playwright, Angular build and CI remain NOT RUN on this head.
- **CI policy remains fail-closed:** active Project Instructions require CircleCI ONLY and ABA-KNOW-03 says not to introduce GitHub Actions as a replacement; CircleCI remains frozen until its owner restriction is lifted. The later Notion MWOS / current `AGENTS.md` decision says GitHub Actions only, so the sources conflict. A GitHub workflow-dispatch capability is technically available, but no provider was triggered because that would violate the active no-substitution/freeze constraints. CircleCI config is absent on main and branch; its branch pipeline listing is empty.
- Remaining acceptance: physical Android PWA install/cold-start/offline/update/recovery (device OFFLINE); authenticated OWNER/STAFF/cross-tenant API denial (STAFF provisioning depends on T43's missing supported invitation/membership route); actual browser 200% zoom, full workspace keyboard-only, screen-reader and OS forced-colors. The 195×422 regression check does not close these criteria.
- No PR, merge, deployment, database write, migration, business record mutation or external notification. T50 remains PARTIALLY COMPLETE.


### Explicit PWA refresh-action coverage — 2026-11-13

- Extended the existing “new service worker” Playwright case to click the visible **Refresh now / تحديث الآن** action, wait for the main-frame navigation, and confirm the public sign-in screen is restored after reload. This covers the user action rather than only checking that the button is visible.
- This is source-reviewed only; the Playwright suite remains NOT RUN on the current candidate. The narrow 195×422 viewport remains a responsive reflow stress check, not actual 200% browser zoom.
- Current source head before this ledger update: `c2f8c99748cce3520b3ac40cdb7f3d8ac44375dd`. No additional application paths changed; only the existing PWA E2E test file was extended. No CI/PR/merge/deployment/DB action.


### Master diff review and exact candidate reconciliation — 2026-11-13

- Performed a full line-level review of all six changed paths against current main: `TASKS.md`, `frontend/e2e/pwa.spec.ts`, `frontend/src/app/app.component-template-safety.spec.ts`, `frontend/src/app/app.component.ts`, `frontend/src/app/service-worker-update.ts`, and `frontend/src/styles.css`. The application diff is bounded to the PWA install/update shell, service-worker update handler, accessible update notice/forced-colors styles, and focused source/E2E regression declarations. No backend/API/schema/auth/tenant/financial/inventory/payroll paths are changed.
- Reviewed the new refresh-action E2E step: it waits for main-frame navigation after the explicit user click and then checks the public sign-in heading. Source review only; Playwright has not run on this candidate.
- Current branch head before this ledger append: `a8cdfac0f66569b846b99f50bae336cbd79c11e1`; current main `46a143d5048ec9346c8b04bc83d46918ba6e6d42`; 23 commits ahead / 0 behind. No open PR. Work branch is unprotected; main is protected. Exact-head check-runs/workflow-runs remain empty.
- Rechecked current main `backend/app/core_features_api.py`: membership endpoints are OWNER-only GET list, PATCH role change and DELETE removal; no POST/create-membership or invitation route is present. Current production deployment docs also state there is no safe user-directory/invitation workflow. T43 remains the proper owner; do not use direct DB or hidden admin paths to provision STAFF.
- Current T50 status remains PARTIALLY COMPLETE. Full frontend unit, Playwright, Angular build and exact-head CI remain NOT RUN. The isolated Node 22.16.0 handler harness passed 2/2; this is not a full repository test.
- No PR, merge, deployment, database write, migration, business record mutation or external notification.


## 2026-11-13 — Exact-head CI acceptance result (supersedes prior NOT RUN checkpoint)

- **CI authority resolution:** the approved Owner decision recorded in MWOS (2026-11-10), reinforced by current main `AGENTS.md` (2026-11-12), makes GitHub Actions the sole active CI provider and retires CircleCI. This supersedes the older CircleCI-only provider note in this ledger and the DRAFT ABA-KNOW-03 text. No CircleCI pipeline was triggered.
- **Exact candidate:** `master/nov-2026-phase-1-ux-foundation@27e2c57b3cc89ec64a7f98aacb1288f04b7ff23b`.
- **Workflow:** `ci.yml`, workflow run [43389824781](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/43389824781), event `workflow_dispatch`, completed 2026-11-13 08:04:16 UTC. The workflow verified the exact source SHA. All six standard jobs and the aggregate `all-checks-passed` are SUCCESS:
  - `backend-accounting`: PASS; 283 pytest tests passed, 23 warnings; `pip-audit`: no known vulnerabilities.
  - `frontend-unit-tests`: PASS; 477/477, zero failed/skipped.
  - `frontend-production-build`: PASS; initial bundle 882.22 kB, exceeding 700 kB warning budget by 182.22 kB.
  - `frontend-dependency-audit`: PASS; npm audit reports 18 moderate advisories, no high/critical gate failure. Lockfile review shows the identified Hono/minimatch packages are development-only dependencies; no forced breaking upgrade was applied.
  - `frontend-browser-smoke`: PASS; 33/33 Playwright cases, including all six PWA tests and the explicit update-refresh action.
  - `backend-container`: PASS; image build and FastAPI import checks passed.
  - `all-checks-passed`: PASS; all six standard jobs were success.
  - `authenticated-api-smoke`: SKIPPED by branch-dispatch policy (`REQUIRE_API_SMOKE=false)); do not describe it as PASS.
- **Non-blocking warnings retained:** Angular NG8107 optional-chain warnings (13 in the build output); npm EBADENGINE for `@firebase/auth@1.13.8` requiring Node >=24.12 while CI uses Node 22.23.4; 18 moderate npm advisories in development dependency chains; initial bundle budget exceeded. Main baseline at the same build configuration was 878.49 kB; this candidate is 882.22 kB (+3.73 kB). No warning was silently waived or force-fixed in this PWA scope.
- This CI evidence is exact for `27e2c57...`. This documentation append advances the branch; rerun the approved workflow on the new ledger head before calling that new head the exact candidate.
- Remaining acceptance remains: physical Android installed-PWA install/cold-start/offline/update/recovery (device offline); actual browser 200% zoom; full workspace keyboard-only, screen reader and OS forced-colors; authenticated OWNER/STAFF/two-tenant API smoke (STAFF provisioning blocked by no supported POST/invitation route; T43 dependency). Candidate not deployed. No PR/merge/production release.
- T50 remains PARTIALLY COMPLETE.


### Browser-emulated forced-colors regression — 2026-11-13

- Added a seventh PWA browser case using Playwright `page.emulateMedia({ forcedColors: 'active' })`. It verifies the update notice and refresh button remain visible and receive non-transparent system foreground/background/border colors in forced-colors mode.
- This is browser-emulated forced-colors coverage for the PWA notice only. It does not replace OS-level forced-colors acceptance across the full workspace or real assistive-technology testing.
- The prior exact-head run on `5157cab8168be3951d8f5cc83635881dd8252b23` completed SUCCESS: all six standard jobs + aggregate PASS; 477 frontend unit, 33 browser, 283 backend tests passed; API smoke skipped by branch-dispatch policy. The new forced-colors test is not yet run; CI must be repeated on the final ledger head.
- Current code head before this ledger append: `bcd74a9ae1a7dc96d64e30900803dc60d34534ec`. No backend/API/schema/financial/tenant changes.


---

## 2026-11-13 — T50 PWA failed-update cache isolation

- **Source commit:** `c0bffc7efbfbecf473f7f18dd18eff4b74f3fb03` on the existing November branch; PR #397 remains the single candidate.
- **Defect fixed:** old and installing Service Workers shared the same `aba-shell-v1.3.9-unknown` Cache Storage name. If the new worker failed while precaching a required JS/CSS asset, its install catch deleted that shared cache and could remove the still-active worker's offline shell.
- **Implementation:** candidate worker now uses a distinct `aba-shell-v1.3.9-unknown-v2` cache namespace. A failed install deletes only the new candidate cache; the previously active cache remains available. Activation cleanup now removes only obsolete caches beginning with the AIBA-owned `aba-shell-` prefix, preserving unrelated origin caches.
- **Regression coverage:** `frontend/src/app/service-worker-cache.spec.ts` now models multiple named Cache Storage entries and adds executable cases for (1) preserving the old app shell/runtime config when a candidate asset fails, and (2) deleting only obsolete AIBA caches during activation while preserving unrelated origin caches. Existing complete-shell, failed-root, online/offline runtime-config and API-bypass tests remain.
- **Changed source paths:** `frontend/public/sw.js`, `frontend/src/app/service-worker-cache.spec.ts`. No API/auth/tenant, DB/schema/migration, financial, inventory, payroll or external side-effect behavior changed.
- **Validation:** source transformation/static assertions completed; repository tests and CI have not yet been observed on the final ledger head. Exact-head GitHub Actions run is required; prior PR #397 run 43393529545 is stale after this source change.
- **Delivery/safety:** no merge, deployment, DB write or migration. Keep PR #397 Draft pending exact-head validation and the remaining physical-device/authenticated/accessibility acceptance gates.


## 2026-11-13 — Owner CI authority supersession and T50 exact-head result

- **Owner decision:** GitHub Actions is the sole active and authoritative AIBA CI provider. This supersedes all older CircleCI-only, CircleCI fallback/parallel-gate, and “no GitHub Actions replacement” wording in historical task notes and attached DRAFT knowledge. CircleCI is retired; Semaphore is retired/non-authoritative; GitLab CI is inactive. Do not trigger CircleCI for AIBA acceptance.
- **Authoritative workflow:** `.github/workflows/ci.yml`; require all six substantive jobs and fail-closed `all-checks-passed` SUCCESS on the exact candidate SHA. Skipped jobs are never PASS. This does not waive maintainer diff review, provider-enforced protections, explicit Owner merge authorization, separate deployment authorization, or product acceptance.
- **T50 candidate before this ledger update:** branch `master/nov-2026-phase-1-ux-foundation`, SHA `350ba85211faaf798265b7685c2525033ec43ff0`; PR #397 OPEN / DRAFT / UNMERGED; 9 changed paths.
- **Exact-head GitHub Actions run:** [43425172967](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/43425172967) completed SUCCESS after verifying the exact SHA:
  - `backend-accounting`: 283 passed / 23 warnings; Python pip-audit no known vulnerabilities.
  - `frontend-unit-tests`: 483 passed / 0 failed.
  - `frontend-production-build`, `frontend-dependency-audit`, and `backend-container`: SUCCESS.
  - `frontend-browser-smoke`: 34 passed / 0 failed across Chromium and mobile Chromium, including seven PWA cases.
  - `all-checks-passed`: SUCCESS.
  - `authenticated-api-smoke`: SKIPPED by workflow condition; not PASS.
- Full Maintainer Diff Review COMMENT remains recorded on exact SHA `350ba852...`, review 5890991197; no open review threads. It is not formal approval or merge authorization.
- Non-failing warnings remain: Angular NG8107 optional-chain warnings; initial bundle 882.22 kB vs 700 kB warning budget (+182.22 kB; main baseline 878.49 kB); 18 moderate npm advisories; Firebase Auth package declares Node >=24.12 while CI runner uses Node 22.23.4. No forced dependency upgrades were applied.
- Remaining acceptance: physical Android installed-PWA lifecycle NOT RUN (authorized device offline); STAFF provisioning and authenticated STAFF/cross-tenant denial BLOCKED by missing supported membership/invitation route (T43 dependency); full workspace keyboard-only, screen-reader, OS forced-colors and actual browser 200% zoom NOT RUN. Browser-emulated PWA notice forced-colors and 195x422 reflow are narrower checks only.
- Candidate has no Vercel Preview; Production remains on main. No merge, deployment, DB write/migration, financial/inventory/payroll mutation or external side effect.
- This ledger update advances the branch to a new SHA; the previous exact-head CI result remains valid only for `350ba852...`. Run the authoritative GitHub Actions workflow on the new exact head before using that new SHA as a validated candidate. T50 remains PARTIALLY COMPLETE.


## 2026-11-13 — T50 exact-head CI and full Maintainer Diff Review completed

- **Exact candidate:** `master/nov-2026-phase-1-ux-foundation@32987c420077502e01f11a7909ed82d0665149b8`; PR #397 OPEN / DRAFT / UNMERGED; 10 changed paths; 778 additions / 17 deletions.
- **Authoritative GitHub Actions run:** [43439330648](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/43439330648) completed SUCCESS on the exact candidate SHA; aggregate `all-checks-passed` SUCCESS.
  - `frontend-unit-tests`: 484 passed / 0 failed.
  - `frontend-browser-smoke`: 34 passed / 0 failed.
  - `backend-accounting`: 283 passed / 23 warnings; pip-audit no known vulnerabilities.
  - `frontend-production-build`, `frontend-dependency-audit`, `backend-container`: SUCCESS.
  - `authenticated-api-smoke`: SKIPPED by branch condition; not PASS.
- **Full Project Master Maintainer Diff Review:** COMMENT review 5892690095 recorded against exact head `32987c420077502e01f11a7909ed82d0665149b8`; all 10 changed paths reviewed; no blocking correctness/security issue identified; zero open review threads. COMMENT is not formal approval or merge authorization.
- CI authority: GitHub Actions is sole active AIBA CI provider; CircleCI retired. No CircleCI pipeline was triggered.
- Non-blocking warnings retained: Angular NG8107 optional-chain warnings; initial bundle 882.22 kB vs 700 kB budget (+182.22 kB; main baseline 878.49 kB); 18 moderate npm advisories; `@firebase/auth@1.13.8` declares Node >=24.12 while CI uses Node 22.23.4. High-severity dependency audit passed. No forced dependency upgrades.
- Remaining acceptance: physical Android installed-PWA install/cold-start/offline/update/recovery NOT RUN (authorized device offline); STAFF provisioning and authenticated STAFF/cross-tenant denial BLOCKED by missing supported membership/invitation route (T43 dependency); full workspace keyboard-only, screen-reader, OS forced-colors and actual browser 200% zoom NOT RUN. Browser-emulated forced-colors is limited to the PWA update notice; 195×422 is a reflow stress viewport, not actual zoom.
- Candidate has no Vercel Preview; Production remains on main. No merge, deployment, DB write or migration. T50 remains PARTIALLY COMPLETE; PR #397 stays Draft/unmerged pending remaining acceptance and applicable Owner release decision.


---

## 2026-11-14 — T50 Phase 1 localization/PWA batch: exact-head CI and remediation

- **Validated candidate before this ledger append:** `master/nov-2026-phase-1-ux-foundation@3fcf8aa035110562f3000b32f554f0e5b2551eed`; PR #397 OPEN / DRAFT / UNMERGED; 56 changed paths.
- **Failure remediation:** prior exact-head run [43516549328](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/43516549328) identified three brittle source-contract assertions that expected the old inline `app.labels.unknownStatus` call after the localization helper had expanded it to bilingual dictionary text, plus two E2E tests that selected the language toggle by locale-dependent visible copy. Updated the assertions to match the dictionary-backed source and changed the two browser journeys to use the stable `.language-toggle` control.
- **Exact-head GitHub Actions run:** [43534620949](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/43534620949) completed SUCCESS on exact SHA `3fcf8aa035110562f3000b32f554f0e5b2551eed`; aggregate `all-checks-passed` SUCCESS:
  - `frontend-unit-tests`: 490 passed / 0 failed.
  - `frontend-browser-smoke`: 34 passed / 0 failed.
  - `backend-accounting`: 283 passed / 23 warnings.
  - `frontend-production-build`, `frontend-dependency-audit`, `backend-container`: SUCCESS.
  - `authenticated-api-smoke`: SKIPPED by workflow condition; not PASS.
- **Localization integrity:** Arabic and English JSON dictionaries each contain 1,574 non-empty keys; key sets match exactly. The localization unit suite validates placeholder parity and statically referenced UI keys.
- **Current build/security warnings (non-failing):** Angular NG8107 optional-chain warnings; initial browser bundle 754.24 kB against the 700 kB warning budget (+54.24 kB); `@firebase/auth@1.13.8` declares Node >=24.12.0 while GitHub Actions currently uses Node 22.23.4; npm audit reports 18 moderate advisories, while `npm audit --audit-level=high` passes. No forced dependency upgrade, budget relaxation, or CI runtime change was made in this batch.
- **CI authority:** GitHub Actions is the sole active AIBA CI provider. A legacy `ci/semaphoreci/push: Pipeline` failure status remains visible in combined status but Semaphore is retired/non-authoritative per the current Owner decision; it is not used as a gate and was not retried. CircleCI was not triggered.
- **T43 blocker recheck:** current main's membership API exposes owner-authorized membership listing and existing role/removal operations, but no supported POST/create-membership or invitation route was found. The T43 canonical page remains PARTIALLY COMPLETE / merge BLOCKED. No direct database or hidden-admin workaround was used.
- **Remaining product acceptance:** physical Android Chrome installed-PWA install/cold-start/offline/update/recovery NOT RUN (authorized device offline); full workspace keyboard-only, screen-reader, OS forced-colors and actual browser 200% zoom NOT RUN; authenticated STAFF provisioning and direct cross-tenant denial BLOCKED by T43's missing supported identity workflow. Dark/system theme remains a documented gap and no palette is approved.
- **Production/runtime:** Vercel Web and API production aliases are both READY on `main@46a143d5048ec9346c8b04bc83d46918ba6e6d42`; PR #397 candidate has no verified Preview deployment and is not deployed. No merge, production deployment, DB write/migration, business-record mutation, or external side effect was performed.
- **Disposition:** T50 remains PARTIALLY COMPLETE, not VERIFIED COMPLETE. Keep PR #397 Draft/unmerged pending the current full Maintainer Diff Review and the remaining device/accessibility/identity acceptance. This ledger append advances the branch to a new SHA; run GitHub Actions again on the new exact head before treating that new SHA as validated.

## 2026-11-14 — Dashboard interaction and workflow shortcuts (product implementation)
- **Scope:** Existing dashboard UX and entry points only; reuse existing invoices and expenses workflows, existing role visibility, and existing design tokens. No API, database, financial semantics, stock, payroll, or authorization policy changes.
- **Delivered:** Dashboard KPI cards now navigate to their corresponding existing module destinations (invoiced sales → invoices, collected payments → payments, expenses → expenses, outstanding balances → invoices) and expose keyboard activation. Added dashboard quick actions: Create invoice opens the existing draft editor; Expenses opens the existing expense-entry workflow. Added responsive two-column desktop / single-column mobile presentation with focus-visible and reduced-motion states.
- **Files:** `frontend/src/app/app.component.ts`, `frontend/src/styles.css`.
- **Commits:** `aee454e5f6b3e73841e7e53ecb6face9d0d1ca56`, `502c8a2c5c8a90825244a52df69e6cc79620e548`, `886a3d75a0afe2f914a51d27be5c86153d2438a3`, `941ec49f5be5a6e75c6cfc89aeb80e5a29f4e050`.
- **Validation:** Application tests/build/CI NOT RUN in this product implementation batch per Owner test-economy direction and current user request to prioritize product progress. No visual/device claim is made.
- **Disposition:** Implementation is committed to the existing November branch. PR #397 remains OPEN / DRAFT / UNMERGED. Production deployment and business-data changes were not performed.


## 2026-11-14 — Dashboard quick-create workflow improvement
- Added role-aware dashboard shortcuts for existing Customer and Product creation forms. Selecting either shortcut opens the correct module and expands its existing create form immediately; users can still collapse it normally.
- Reuses existing authenticated API workflows, current OWNER/STAFF tab visibility and existing validation. No new route, API, schema, financial, stock or authorization semantics were introduced.
- Source: `frontend/src/app/app.component.ts`; commit `e0c7ba6d40094f2c077179a25fb39aba78a99e74`.
- Validation: automated tests/build/CI intentionally NOT RUN in this product batch per Owner test-economy policy and current user direction. No merge, deployment or business-data mutation.


## 2026-11-17 — Owner-approved Mobile UX Modernization (Hybrid / Balanced)
- **Decision:** Owner approved Modern Hybrid visual direction and Balanced information density. Canonical workstream: [Notion Mobile UX Modernization](https://app.notion.com/p/41b9320b90fb81faa4a3fdfbf449ad22).
- **Baseline:** reuse `docs/UX_DESIGN_SYSTEM.md` and the 19-destination / nested-surface inventory in `docs/UX_NESTED_SURFACE_INVENTORY.md`. Existing mobile header, role-aware dock/More, responsive record cards, KPI foundation and RTL/LTR rules remain; this is a refinement, not a rebuild.
- **Implemented shared-card foundation:** aligned shared card radius token to 16px; improved generic card content wrapping; added a subtle teal-to-blue KPI accent and balanced mobile KPI rhythm; refined module-directory quick-access card sizing and spacing; added focused source assertions.
- **Files:** `frontend/src/styles.css`, `frontend/src/app/shared/ui/aba-card.component.ts`, `frontend/src/app/shared/ui/aba-metric-card.component.ts`, `frontend/src/app/shared/ui/aba-quick-access-card.component.ts`, `frontend/src/app/design-tokens.spec.ts`.
- **Commits:** `854752e02ba87f76f535e17988c3a3fd6b8bcfd4`, `6f80b78e80f7621f5dae64dd66fe9df6fcd6631f`, `6f0663fdef042cb8bf6c5fbdbfe5a4a9a14f8258`, `7a880eed2b636c6dcb5e129ae99d67badb855180`, `d379d830f1a25b6df3d8ce8279d796743854eae3`, `f5428f4ef64a109aa208288d292871e636ca687a`.
- **Parallel Inventory Ledger:** Chat 1 feature-local UI and Chat 2 backend/API tests are present in the active branch diff. MASTER retains shared API client, app shell, localization and task-ledger integration; no shared ownership was taken from either chat.
- **Branch:** `master/nov-2026-phase-1-runtime-qa@f5428f4ef64a109aa208288d292871e636ca687a`; main `560f3b402bfd265f8509dcbbdd1ed5988e72efbe`; compare 24 ahead / 0 behind. No open PR found in the latest repository search.
- **Validation:** focused unit tests, full frontend suite, build, browser smoke and GitHub Actions NOT RUN yet. No rendered/device acceptance, physical Android/PWA, authenticated role/tenant, screen-reader, forced-colors or actual 200% zoom claim. No merge, deployment, API/schema/database or business-semantic change.
- **Disposition:** shared-card foundation IMPLEMENTED; Mobile UX Modernization and Inventory Movement Ledger remain IN PROGRESS pending the remaining screen/form/filter/state review, integration and exact-head acceptance.


## 2026-11-17 — Mobile UX Modernization milestone 1: phone controls and record cards
- Extended the approved design-system layer: phone inputs/selects/textareas now use 48px minimum height and 16px text at <=760px; shared buttons/sort controls retain 44px minimum targets; mobile dashboard-period and record-card geometry use balanced padding/radius while every record field remains present.
- Added focused source assertions for phone control sizing, record-card geometry and sort target sizing.
- **Additional files:** `frontend/src/design-system.css`, `frontend/src/app/design-tokens.spec.ts`.
- **Additional commits:** `8b8bab37e6f7bcadaf02d30fad45358f1a13c174`, `c5d0c63369356af7da77884e30446e331195a2c9`, `2c708fb6b10ee424eb914eed9da66c76ddda8c4f`.
- **Current head before this ledger append:** `2c708fb6b10ee424eb914eed9da66c76ddda8c4f`; branch remains based on current main. The ledger append itself advances the branch and does not validate the resulting SHA.
- **Validation:** focused tests, browser rendering, full suite/build/CI NOT RUN. The CSS/source assertions are implementation evidence only; physical Android/PWA, screen-reader, forced-colors and actual 200% zoom remain NOT RUN.
- **Disposition:** MUX-01 shared-card foundation and the MUX-03 phone-control foundation IMPLEMENTED. Remaining per-destination record/form/filter/navigation/state review and integrated acceptance remain IN PROGRESS.


## 2026-11-17 — Mobile UX + Inventory Ledger integration checkpoint
- **Mobile UX:** Owner-approved Hybrid / Balanced. Shared card radius, KPI hierarchy, quick-access spacing, 48px mobile fields, 16px mobile input text, 44px touch targets and labeled record-card rhythm are implemented in the shared design system.
- **Ledger integration:** MASTER added typed authenticated `ApiService.inventoryMovements` with bounded pagination and product / movement type / reference type filters; mounted the feature-local ledger inside the existing Products workspace (no new route/tab); passed active business, auth subject, OWNER/STAFF role, products, locale and loader.
- **Localization:** Arabic/English dictionary keys added for the ledger and reference filters, including observed stock-count reference labels.
- **Files added/changed by MASTER in this integration slice:** `frontend/src/app/api.service.ts`, `frontend/src/app/app.component.ts`, `frontend/src/app/app.component-template-safety.spec.ts`, `frontend/public/i18n/ar.json`, `frontend/public/i18n/en.json`, plus the shared card/design-system files recorded above.
- **Backend evidence in branch:** Chat 2's six focused inventory movement API tests and disposable-PostgreSQL idempotency schema test are present. Existing T39 receiving API suite already covers partial/full receipt, STAFF denial, foreign-tenant denial, rollback, replay/conflict and concurrent same-key behavior. These tests are source evidence only; execution NOT VERIFIED.
- **Current branch before this ledger append:** `master/nov-2026-phase-1-runtime-qa@ef810310ffe9a5f4975069f3a9d4b5f333958fba`; main `560f3b402bfd265f8509dcbbdd1ed5988e72efbe`; compare 66 ahead / 0 behind. Latest open-PR search returned none. This TASKS append advances the branch and does not validate the resulting SHA.
- **Feature-local Chat 1 acceptance blockers:** quantity formatting currently converts decimal strings to JS Number and caps at 3 fraction digits (precision loss risk); component still contains inline Arabic fallback/label strings that violate localization source policy; reference filter list must include observed `stock_count` or document exclusion. These are handed back to Chat 1 in Notion; MASTER will not overwrite its feature-local component/spec while Chat 1 is active.
- **Validation:** frontend focused tests, localization suite, build, browser smoke, backend API tests, disposable PostgreSQL tests and exact-head GitHub Actions NOT RUN. Physical Android/PWA, authenticated OWNER/STAFF/second-tenant, screen reader, forced-colors and actual 200% zoom NOT RUN.
- **Disposition:** shared mobile foundation and shell/API/localization integration IMPLEMENTED; Inventory Ledger and Mobile UX Modernization remain IN PROGRESS until Chat 1 precision/localization fixes, focused test execution, remaining route review and exact-head acceptance. No merge, deployment, DB/schema/migration, production data or financial-semantic change.


## 2026-11-17 — Final master checkpoint for this execution batch
- **Observed pre-checkpoint head:** `b4736aebcf9f7781f19cc34201efbd2a22f4a480`; compare to main `560f3b402bfd265f8509dcbbdd1ed5988e72efbe`: 67 ahead / 0 behind.
- **Source validation only:** Arabic and English dictionaries parse as valid JSON and contain matching 1,798 flattened translation keys, including ledger reference filters and observed stock-count reference labels. Typed API query and existing Products-tab mount are present.
- **Open feature-local Chat 1 fixes:** `formatQuantity` still uses JS Number + 3 fractional digits (precision risk); Arabic fallback/labels remain inline in component source (localization policy failure); `stock_count` label exists in dictionaries but is not yet in the component's referenceTypes list. Notion T42 contains the explicit handoff. Chat 1 remains active owner; MASTER did not overwrite its component/spec.
- **Source review dispositions:** MUX-04 mobile header/dock/More and MUX-05 shared feedback states are N/A for rebuilding because the existing primitives already provide the reviewed behaviors; physical/rendered acceptance remains NOT RUN. MUX-02 shared record-table mobile cards preserve all fields and actions; per-destination review remains open.
- **Checks:** no unit tests, localization test, build, browser smoke, backend tests, PostgreSQL tests or exact-head CI run in this batch. No merge/deploy/DB/schema/migration or business-data mutation.
- **Status:** Mobile UX Modernization and Inventory Movement Ledger remain IN PROGRESS / PARTIALLY COMPLETE. Do not claim acceptance or parent completion while Chat 1 fixes and exact-head gates remain open.


## CI evidence readback — candidate 020577c869fa843466abb0d4227dce9f3719a402
- GitHub Actions `actions/runs?head_sha=020577c869fa843466abb0d4227dce9f3719a402` returned `total_count=0`.
- Commit combined status returned one `ci/semaphoreci/push: Pipeline = failure`. Branch AGENTS.md explicitly states GitHub Actions is the sole active CI provider and Semaphore is not authoritative; therefore this failure is recorded as non-authoritative context, not as the GitHub Actions result and not as a PASS.
- No GitHub Actions workflow run, required `all-checks-passed` result or exact-head CI evidence exists for this candidate. No PR opened because feature-local precision/localization acceptance remains open.


## Correction — Chat 1 ledger source fixes resolved — 2026-11-17
- Chat 1 has completed the feature-local fixes that were listed as open in the prior checkpoint: decimal quantities are parsed from the source string with BigInt for the integer portion and localized digits/separators; sign detection uses the decimal string; no inline Arabic UI copy remains; dictionary-backed reference labels include `stock_count`.
- The component source-contract suite now has 17 tests, including exact decimal precision, dictionary-backed labels, stock-count references and no-inline-Arabic policy. The final assertion corrections are in `c38bab45262947d150bb3824ba24218f5a2d32db`.
- **Observed pre-correction head:** `c38bab45262947d150bb3824ba24218f5a2d32db`; main `560f3b402bfd265f8509dcbbdd1ed5988e72efbe`; compare 73 ahead / 0 behind; no open PR.
- GitHub Actions `actions/runs?head_sha=c38bab45262947d150bb3824ba24218f5a2d32db` returned zero runs. Combined status reports only a Semaphore failure; AGENTS.md defines GitHub Actions as the sole active CI provider, so Semaphore is non-authoritative. No exact-head GitHub Actions PASS exists.
- **Disposition:** feature-local source blockers RESOLVED; test execution and integrated acceptance remain NOT RUN. Next milestone is a Draft PR to trigger the mandatory exact-head GitHub Actions workflow, followed by fixing only affected failures and completing route/device/accessibility acceptance.

## Exact-head CI success — candidate e59054b0498d986fca9a210dcf27e94b81e353bf
- Draft PR [#401](https://github.com/AbdullahOmaar/ai-business-assistant/pull/401) exact-head GitHub Actions run [#44017963531](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/44017963531) completed SUCCESS on `e59054b0498d986fca9a210dcf27e94b81e353bf`.
- SUCCESS: frontend-unit-tests, frontend-production-build, frontend-dependency-audit, backend-accounting, backend-container, aggregate `all-checks-passed`.
- `authenticated-api-smoke` SKIPPED as expected for this scope. Browser smoke remains intentionally removed per Owner decision. The non-authoritative Semaphore status remains FAILURE; AGENTS.md says GitHub Actions is the sole active CI provider.
- PR #401 remains DRAFT / UNMERGED. Physical Android/installed-PWA, authenticated OWNER/STAFF/second-tenant, route-by-route rendered RTL/LTR, screen reader, forced-colors and actual 200% zoom remain NOT RUN. Do not claim full product acceptance or merge.
- This TASKS documentation append advances the PR head; exact-head GitHub Actions must run again on the new SHA before any merge decision.


## Mobile UX + Inventory Ledger milestone — exact-head CI success — 2026-11-17
- **Active outcome:** Owner-approved Modern Hybrid / Balanced mobile foundation plus read-only Inventory Movement Ledger, integrated inside the existing Products workspace.
- **MUX-01:** shared card surfaces, 16px radius, KPI accent/hierarchy, quick-access card treatment; established compact card dimensions retained after CI review.
- **MUX-02:** shared record-card layout preserves all fields; Chat 1 added exact decimal-string price/stock sorting, customer search reset/filtered refresh, and 44px Customer/Product editor close targets locked while save is in progress.
- **MUX-03:** phone inputs/selects/textareas 48px minimum and 16px text; shared button/sort targets 44px; existing filter semantics retained.
- **MUX-04 / MUX-05:** N/A for rebuilding; existing mobile header/dock/More and shared feedback-state primitives reviewed and retained. Rendered acceptance remains separate.
- **MUX-06:** Ledger typed authenticated GET client, product/type/reference filters, bounded pagination, Arabic/English labels, read-only UI, exact decimal-string display, reference types including stock_count. Backend test sources present.
- **MUX-07:** route/device/accessibility acceptance remains NOT RUN; physical Android/PWA, authenticated OWNER/STAFF/second-tenant, screen reader, forced-colors and actual 200% zoom require QA evidence not available in this run.
- **Exact-head CI SUCCESS:** [GitHub Actions run #44018433390](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/44018433390) on `63bc39ed5b60e075ad49cc6aca15770aab1579e1`. frontend-unit-tests, frontend-production-build, frontend-dependency-audit, backend-accounting, backend-container and aggregate `all-checks-passed` all SUCCESS. `authenticated-api-smoke` SKIPPED as expected; browser smoke intentionally removed per Owner decision.
- **PR:** [#401](https://github.com/AbdullahOmaar/ai-business-assistant/pull/401) DRAFT / UNMERGED. No production deploy, DB/schema/migration, financial semantic or production-data change.
- **This TASKS append advances the PR head; exact-head GitHub Actions must rerun on the new SHA before any merge decision. Keep Draft until rendered/device/accessibility acceptance is complete.**


## Latest exact-head CI + acceptance disposition — candidate eb4adbe4de1c3ebcbd5fc29194e80ac760e97d44
- [GitHub Actions run #44018644216](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/44018644216) SUCCESS on exact SHA `eb4adbe4de1c3ebcbd5fc29194e80ac760e97d44`: frontend-unit-tests, frontend-production-build, frontend-dependency-audit, full backend-accounting pytest against disposable PostgreSQL, backend-container and aggregate `all-checks-passed` all SUCCESS.
- `authenticated-api-smoke` SKIPPED as expected; browser smoke intentionally removed per Owner decision. Semaphore status remains non-authoritative per AGENTS.md.
- **MUX-07 BLOCKED / NOT RUN:** physical Android/installed-PWA, authenticated OWNER/STAFF/second-tenant live journeys, screen-reader, forced-colors and actual 200% zoom cannot be established in this execution environment. Source review + CI do not substitute. Unblock requires a physical device/PWA session, test memberships and assistive-technology QA evidence from Owner/QA.
- PR [#401](https://github.com/AbdullahOmaar/ai-business-assistant/pull/401) remains DRAFT / UNMERGED. Mobile UX workstream and T18/T39/T42 remain PARTIALLY COMPLETE / IN PROGRESS until MUX-07 acceptance is supplied.
- This TASKS append advances the PR head; rerun exact-head GitHub Actions on the new SHA before any merge decision. Keep Draft.


## Final exact-head CI confirmation — 2026-11-17
- [GitHub Actions run #44018838925](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/44018838925) SUCCESS on exact PR head `60115994d6f98ec16fcb5cafc986c4eca6969a63`.
- frontend-unit-tests, frontend-production-build, frontend-dependency-audit, full backend-accounting pytest (including disposable PostgreSQL schema/idempotency tests), backend-container and aggregate `all-checks-passed` all SUCCESS. `authenticated-api-smoke` SKIPPED; browser smoke remains intentionally removed.
- PR #401 remains DRAFT / UNMERGED because MUX-07 physical/rendered/accessibility/authenticated acceptance is BLOCKED / NOT RUN. No merge/deploy.
- This final TASKS evidence update advances the PR head; exact-head GitHub Actions must run again on the new docs-only SHA. Keep Draft.


## Latest PR exact-head verification — candidate ddbaf3176e000267832961241043edbcbf690618
- [GitHub Actions run #44019028533](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/44019028533) completed SUCCESS on exact head `ddbaf3176e000267832961241043edbcbf690618`.
- SUCCESS: frontend-unit-tests, frontend-production-build, frontend-dependency-audit, full backend-accounting pytest (including disposable PostgreSQL tests), backend-container and aggregate `all-checks-passed`. `authenticated-api-smoke` SKIPPED; browser smoke intentionally removed per Owner decision.
- PR #401 remains DRAFT / UNMERGED because MUX-07 physical/rendered/accessibility/authenticated acceptance is BLOCKED / NOT RUN. No merge or deployment.
- This final evidence append advances the PR head; exact-head GitHub Actions must rerun on the resulting docs-only SHA. Keep Draft.



## MASTER closeout checkpoint — 2026-11-17 (pre-documentation head f0d7e7d16c1b1b0f1bcf66841b207175f84ed32a)

- PR [#401](https://github.com/AbdullahOmaar/ai-business-assistant/pull/401) is OPEN / DRAFT / UNMERGED on `master/nov-2026-phase-1-runtime-qa`; base `main@560f3b402bfd265f8509dcbbdd1ed5988e72efbe`. No merge or production release.
- Exact-head GitHub Actions [#44065162410](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/44065162410) SUCCESS: frontend Node tests 555/555, Angular production build, frontend dependency audit at configured `npm audit --audit-level=high`, backend accounting/regression 324/324 against disposable PostgreSQL, backend container and aggregate `all-checks-passed`. `authenticated-api-smoke` SKIPPED; browser smoke intentionally removed per Owner decision. Semaphore failure is non-authoritative under AGENTS.md.
- Exact-head Vercel Web Preview deployment `dpl_6GQYFDbUAYvJHLdFqUsuh9c2quLN` READY for the same SHA: https://ai-business-assistant-r6acm7opi-thepresidentabdo-9110s-projects.vercel.app. A read-only Browser Use check on the immediately preceding Preview redirected to Vercel Login/SSO before Angular rendered. No credentials or SSO bypass used; the current exact-head authenticated UI has not been inspected.
- Vercel's Preview install emitted an npm summary of 18 moderate vulnerabilities. The GitHub audit passed only its configured HIGH threshold; this is not a zero-moderate result. Track and triage moderate advisories separately; no forced upgrades made.
- MUX source review pass 1/2 covered shared record-table semantics/mobile labeled cards, shared state messages, customer/product directory/profile/editor, invoice cards, payments/expenses, customer statement, reports/tax, audit, notifications, suppliers, recurring schedules, integrity, operational health, purchasing, employee/payroll and Platform Admin. Mobile source foundations include 48px inputs with 16px text, 44px buttons, one-column forms/filters, RTL/LTR, keyboard focus scroll margins, reduced motion and forced-colors focus. This is source review, not rendered/device acceptance.
- One feature-local accessibility/localization issue found in `frontend/src/app/purchasing-workspace.component.ts`: root landmark hard-codes English `aria-label="Purchase order workspace"`. Recorded to T39 for Chat 2; Master did not edit Chat 2-owned file.
- T18 MUX-02/03 source review is substantially complete for primary record/list/form/filter surfaces; MUX-02 retains the T39 landmark follow-up. MUX-07 rendered/authenticated/device/accessibility acceptance remains BLOCKED / NOT RUN pending authorized Vercel SSO, Android/installed-PWA, OWNER/STAFF/second-tenant identities, screen-reader, forced-colors and actual 200% zoom evidence.
- T42 remains PARTIALLY COMPLETE. T39 remains PARTIALLY COMPLETE; T37 financial semantics remain DRAFT / NOT APPROVED. T45 remains NOT STARTED / NOT ACTIVE and read-only discovery only until its explicit activation gates pass.
- Notion T18, T39 and T42 records and PR #401 description were refreshed with current exact-head evidence. No backend runtime, financial semantics, schema/migration, live DB, production data or external messaging changed.
- This TASKS documentation update advances the PR head; exact-head GitHub Actions and a matching Preview must be re-established for the resulting SHA. Keep PR #401 Draft until required acceptance evidence is recorded.


## BUG-01 — tax report uses business-local IANA date boundaries — 2026-11-19

- **Branch:** `master/nov-2026-phase-1-runtime-qa`; implementation parent `1df9afd2e170bd83dccfad17471681ddf8fe9623`.
- **Source change:** `backend/app/extended_api.py` now reads the authorized business timezone and reuses the existing `_day_bounds` helper to build UTC half-open bounds from inclusive local dates. Currency separation, saved invoice tax snapshots and existing workspace authorization are preserved.
- **Regression:** `backend/tests/test_business_tenant_boundaries.py` sets the workspace timezone to `America/Los_Angeles` and covers the UTC instants immediately before/at the local start and end boundaries. The expected report includes local October dates only.
- **Status:** [قيد المراجعة] — implementation committed; consolidated exact-head CI and backend regression are still required. No production runtime or database changes.
- **Next:** proceed to BUG-02 only after this candidate's targeted regression is validated; BUG-02 remains gated by the T37 financial-semantics approval boundary.


## MASTER execution checkpoint — REP-20261119-002 — 2026-11-19

- **Active branch:** `master/nov-2026-phase-1-runtime-qa`; PR #407 head `987b99edf7a4a1aa894537829d0256f7ea6c0c7a`.
- **BUG-01 — [تم التحقق]:** the business-local IANA date-boundary implementation and its regression are included at this exact head. GitHub Actions run [#44566640675](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/44566640675) completed SUCCESS on the exact SHA. The backend PostgreSQL regression suite reported **325 passed**; frontend full regression, frontend production build, frontend and backend dependency audits, backend container/import, authenticated API smoke and aggregate `all-checks-passed` all completed successfully. This validates the candidate code/CI only; it does not constitute production-rendered QA.
- **BUG-02 — [قيد التنفيذ ضمن نطاق معتمد]:** Owner approved a phased Credit Notes policy on 2026-11-19. Stage 1 issuance-only is APPROVED TO IMPLEMENT with immutable OWNER issuance from approved returns, audit/idempotency, tenant/customer/currency checks, no mutation of historical invoice/payment/allocation records, and tax-bearing invoices blocked until tax allocation is separately reviewed. Stage 2 receivable application and Stage 3 cash refunds remain DEFERRED behind separate phase gates. T37 remains PARTIALLY COMPLETE overall; no blanket financial-contract approval.
- **BUG-03 — [متبقي]:** Demo session endpoint has no demonstrated distributed rate-limit implementation. Do not add a process-local limiter that silently resets across serverless instances. First select an approved shared enforcement primitive and test its fail-closed behavior; preserve the existing disabled-by-default configuration.
- **BUG-04 — [متبقي]:** payroll approval currently enforces a different-owner approver than creator. Changing this is a payroll separation-of-duties policy change, not a cosmetic bug fix. Keep the existing guard until the policy explicitly authorizes a safe single-owner alternative with audit/control requirements.
- **BUG-05 — [قيد التحقق]:** purchase-order list now fetches all lines for the requested page in one tenant-scoped query, groups them by order, and preserves deterministic line ordering and remaining-quantity output. Added a regression that creates three orders and asserts exactly one PurchaseOrderLine SELECT. Await exact-head CI.
- **BUG-06 — [تم التحقق]:** customer statement events are now unioned and date-filtered in SQL; per-currency running balances use a window function; count, page and latest balances are queried in SQL before response serialization. Currency mismatches remain visible but non-applying; issued Stage-1 credit notes remain excluded from AR balances and explicitly listed as a limitation. Exact-head CI #44574297152 passed.
- **BUG-07 — [قيد التنفيذ]:** slice 1 moved the 51,271-byte root stylesheet into `app.component.css`; slice 2 extracted the Audit Events workspace into a standalone component with parent-owned state and event outputs. `app.component.ts` is now 262,105 bytes (from 317,642). Exact-head CI #44577925196 passed: 568 frontend tests, production build, backend 336 tests, PostgreSQL migration/schema checks, authenticated API smoke, containers, audits and aggregate gate. Further feature/template extraction remains open.
- **BUG-08 — [متبقي / BLOCKED]:** recurring-invoice generation and external notification delivery require approved idempotency, retry, provider, secret, and operational contracts. Existing schedule/queue metadata is not proof of worker delivery. Do not activate external messaging or recurring invoice creation without those contracts and authorization.
- **QA-GATE:** physical Android/installed-PWA, screen-reader, forced-colors, actual 200% zoom, production-rendered authenticated OWNER/STAFF/second-tenant journeys and isolated restore drill remain NOT RUN/BLOCKED. The currently connected Desktop Commander device is offline; no authorized physical device session is available in this run. Do not infer these gates from CI.
- **Sequence:** BUG-01 is closed by exact-head evidence. BUG-02 Stage 1 is now authorized and is the next ordered implementation item; Stage 2/3 remain deferred. Continue on the existing active branch, reconcile the closed/unmerged PR #312 without reopening or merging it wholesale, and keep exact-head validation/release gates. No production write, merge or deployment is authorized until gates pass.


## BUG-03 — shared distributed rate limit for public demo session — 2026-11-19

- **Implementation:** `backend/app/demo_auth_api.py` now applies an atomic Redis REST fixed-window counter before Firebase user lookup or custom-token minting. Client identity is hashed; the implementation trusts the platform's `x-real-ip` header and does not parse arbitrary `X-Forwarded-For` chains.
- **Fail-closed behavior:** demo login still remains disabled by default. When explicitly enabled, missing/invalid shared Redis configuration or an unavailable limiter returns HTTP 503; there is no in-memory/serverless-instance fallback. Requests over the configured threshold return HTTP 429 with `Retry-After`.
- **Configuration:** `DEMO_RATE_LIMIT_REDIS_URL` and `DEMO_RATE_LIMIT_REDIS_TOKEN` are required when demo login is enabled. Optional `DEMO_RATE_LIMIT_MAX_REQUESTS` defaults to 5; `DEMO_RATE_LIMIT_WINDOW_SECONDS` defaults to 60. Limits are validated (1–100 requests, 1–3600 seconds). See `backend/README.md`.
- **Regression:** `backend/tests/test_demo_auth_api.py` covers disabled-by-default behavior, successful mocked shared-counter flow, platform-super-admin rejection, missing shared limiter fail-closed behavior, and threshold rejection / Retry-After.
- **Exact-head CI:** GitHub Actions run [#44567739139](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/44567739139) SUCCESS on `04d9fb2b686b04595ac8f99d608ac22d421df676`; backend regression **327 passed, 23 warnings**; frontend unit tests/build, frontend/backend dependency audits, authenticated API smoke, backend container and `all-checks-passed` SUCCESS.
- **Status:** [قيد المراجعة] — code and mocked Redis contract are CI-verified, but live Redis provider credentials/configuration have not been provisioned or exercised. Do not enable public demo login in a deployed environment until the shared limiter environment variables are configured and the provider connection is smoke-tested.
- **Next ordered item:** BUG-02 remains the next item in the original order and remains blocked by T37 / financial-semantics approval. BUG-03 was advanced as the next independently safe item without changing that gate.


## Owner decision checkpoint — Credit Notes phased authorization — 2026-11-19

- **Authority:** explicit Product Owner decision recorded in canonical Notion T37: https://app.notion.com/p/4089320b90fb81708c5cc14a1b74580b.
- **Approved scope:** Stage 1 only — immutable credit-note issuance from an OWNER-approved sales return, linked to the original issued invoice/customer/business/currency/source lines; reason required; server-derived totals; tenant/customer/currency checks; optional reason; transactional audit; idempotent duplicate protection; no rewriting original invoice/payment/allocation history.
- **Tax guard:** tax-bearing invoices/returns remain blocked until line-level tax allocation/reversal receives its own review and validation. Stage 1 has no tax-report, filing, receivable-application, cash, refund, payment-reallocation or GL/journal side effects.
- **Deferred:** Stage 2 (apply credit to receivables) and Stage 3 (cash refunds) require separate phase-gate decisions and acceptance evidence. Other T37 financial domains remain deferred.
- **PR #312:** current state rechecked as CLOSED / UNMERGED / Draft, head `564dfacd5b518006468deb7d53fde16a38896c27`. Its body and diff include multiple phases (credit applications, cash refunds and tax/report effects). A policy comment was added; do not reopen or merge this PR wholesale. Isolate only Stage 1 work after full source/diff/branch-base reconciliation.
- **Issue #79:** remains the canonical Feature 31 tracker. Its requirements align with the approved issuance-only slice but full refunds/application/reporting remain gated.
- **Current workstream:** keep the single active branch `master/nov-2026-phase-1-runtime-qa` and PR #407. No new branch, production data write, live migration, merge, deployment or version bump as part of this policy decision.
- **Validation status:** policy/documentation update only. No Stage 1 source implementation or tests were run in this checkpoint; exact-head CI, security review, migration/rollback review and release evidence remain NOT RUN for any new Stage 1 candidate.
- **Next action:** inspect current active-branch Feature 31 models/routes/migrations and compare the full PR #312 diff; isolate the smallest Stage 1-only implementation and add the required focused tests before broader validation.


## Credit Notes Stage 1 implementation + validation checkpoint — 2026-11-19

- **Policy:** Stage 1 issuance-only remains the sole approved phase. Stage 2 receivable application and Stage 3 cash refunds are deferred. Tax-bearing invoices remain blocked. No tax, AR, payment, cash, refund, stock valuation, GL or reporting side effects are introduced.
- **Implementation:** backend `CreditNote` model and additive Alembic revision `0008_credit_notes`; OWNER-only issuance from an OWNER-approved return; same-business invoice/customer/source-line checks; invoice-derived currency/customer; server-reconciled positive amount; tax guard; audit event; unique one-note-per-return protection; tenant-scoped return and credit-note reads. The original invoice and payment/allocation records are not mutated.
- **Frontend:** bilingual issuance workspace integrated under Invoices; return draft, owner approval, owner-only note issuance, and read-only history. Arabic/English strings live in locale dictionaries and dates use LocalizationService formatting. No receivable-application or cash-refund controls.
- **Tests:** focused backend issuance tests and frontend boundary tests added. Initial exact-head run #44571075880 found a frontend locale assertion; run #44571444616 then found two frontend test issues (stale copy assertions and date-pipe policy). Both were corrected; locale keys were added; the service-worker cache and release metadata were normalized.
- **Versioning:** candidate version promotion is explicitly deferred. Frontend remains at 1.6.0 and backend API/package at 1.5.0 until release gates pass. No production release or version bump is claimed.
- **Latest candidate:** PR #407 remains OPEN / UNMERGED on active branch `master/nov-2026-phase-1-runtime-qa`, latest head `766d8da5aec17f5634067f3458a7ebced53a8858`. Exact-head GitHub Actions run for this SHA is not yet visible; prior exact-head CI has backend accounting, disposable PostgreSQL migration/smoke, container/import, dependency audits and frontend production build passing, but frontend unit suite was failing before the fixes. Do not reuse those earlier passes as proof for the new head.
- **Release gates still required:** latest exact-head aggregate CI including frontend unit suite; independent diff/security review; migration SQL/rollback review; production-rendered OWNER/STAFF/second-tenant journeys; Android/PWA, accessibility/forced-colors/200% zoom; backup/restore drill. No merge, live migration, production write, deployment or version promotion before all applicable gates pass.
- **PR #312 / Issue #79:** PR #312 remains CLOSED / UNMERGED and is not merged wholesale because it contains deferred Stage 2/3 and tax/report behavior. Issue #79 remains the Feature 31 tracker and carries the phased owner decision.

- **Inventory boundary clarification:** the existing OWNER approval of a sales return already records a stock movement for stock-tracked lines. Stage 1 reuses this existing return behavior; credit-note issuance itself creates no additional stock movement and writes only the credit-note record plus audit event. No stock valuation/COGS or GL posting is authorized.


## BUG-05 — batched purchase-order list line loading — 2026-11-19

- Replaced the per-order `PurchaseOrderLine` query loop in `list_purchase_orders` with one page-scoped query using the same `business_id` and `purchase_order_id IN (...)` filters.
- Grouped fetched lines by order ID in memory; preserved order-level pagination, deterministic `purchase_order_id, id` line ordering, and the existing `remaining_quantity` calculation/response shape.
- Added `test_purchase_order_list_batches_lines_in_one_tenant_scoped_query`: three orders, exactly one SELECT against purchase-order lines, tenant predicate present, and unchanged response contents.
- Status: implementation committed on active PR #407 branch; exact-head CI pending. No query-plan/production performance claim is made until validated on PostgreSQL. No deployment.


## BUG-06 — SQL-side customer statement — exact-head PASS — 2026-11-19

- Replaced application-memory invoice/allocation loading, sorting, running-balance computation and pagination with a tenant-scoped SQL `UNION ALL` event CTE.
- Applied business-local date boundaries to both event sources before counting/paging.
- Computed running balances with a SQL window partitioned by currency and ordered by `occurred_at, event_type, source_id`; latest per-currency balances are also selected in SQL.
- Preserved same-currency allocations as balance credits. Currency-mismatch allocations remain visible under the payment currency, carry `affects_balance=false`, and do not change balances.
- Pagination is applied in SQL; total count and final balances are computed over the full filtered period, not just the page. Output timestamps are normalized to UTC ISO strings; decimal zeros preserve the prior `0` string representation.
- Stage 1 credit notes are explicitly excluded from customer statement receivable balances; no receivable application is implied before Stage 2 approval.
- Regression tests cover business-local date boundary, issued-only invoices, currency separation, mismatch non-application, running balances across pagination, and SQL-side LIMIT/OFFSET.
- **Exact-head CI:** run [#44574297152](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/44574297152) SUCCESS on `c5b79eeb7b2845705b8b597976870ec1252a4ae3`; backend **336 passed, 23 warnings**, frontend **565 passed**, build, disposable PostgreSQL migration/schema drift, authenticated API smoke, backend container/import, dependency audits, project knowledge and all-checks-passed SUCCESS.


## BUG-07 — staged root component extraction, slice 1 — 2026-11-19

- Extracted the existing 51,271-byte `styles` template literal from `frontend/src/app/app.component.ts` into `frontend/src/app/app.component.css` and changed Angular metadata to `styleUrl: './app.component.css'`.
- Verified byte-for-byte equality between the old template-literal contents and the new CSS file. No selector, declaration, media query or style ordering was intentionally changed.
- Updated the root template-safety test fixture to concatenate the TypeScript source and extracted stylesheet, preserving the existing selector/responsive-style assertions.
- File size reduced from 317,642 bytes to 266,391 bytes (51,251-byte reduction). Remaining work is staged extraction of presentation/feature modules; no broad rewrite.
- **Slice 1 validation:** exact-head GitHub Actions run [#44576491066](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/44576491066) SUCCESS on `839d6a40807f13af9948dec00e002952b9ea38eb`; frontend **565 passed**, frontend production build PASS, backend **336 passed / 23 warnings**, PostgreSQL migrations/schema drift, authenticated API smoke, backend container/import, dependency audits, project knowledge and all-checks-passed SUCCESS. This verifies the stylesheet extraction only; remaining root component extractions are not complete.


## BUG-07 — audit workspace extraction, slice 2 — exact-head PASS — 2026-11-19

- Extracted the audit tab's filter form, event table, error state and pagination into `frontend/src/app/audit-events-workspace.component.ts`.
- The root component retains tenant/role guarded data loading, audit load guard, event state and row/column mapping; the new component receives readonly inputs and emits action/target filter changes and page requests. No direct API dependency was added to the presentation component.
- Preserved all action/target options and localization keys. Added responsive filter/pagination styles and focused component-boundary tests.
- Updated template safety and employee UX tests to assert the moved audit options/loading state in the extracted component.
- Root component size is now 262,105 bytes (317,642 baseline); stylesheet and audit view are separate artifacts.
- **Exact-head CI:** run [#44577925196](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/44577925196) SUCCESS on `de715347f8e2fa0b153d1ae21bb1b8c0decad366`; frontend **568 passed**, build PASS, backend **336 passed / 23 warnings**, migrations/schema drift, API smoke, container/import, dependency audits, project knowledge and all-checks-passed SUCCESS.
- Status: slice 2 verified; BUG-07 remains in progress for additional bounded extractions.


## P2 follow-up — demo rate-limit counter retention — 2026-11-20

- **Finding:** `demo_rate_limit_counters` has no TTL, expiry, or pruning path. Distinct client-IP hashes can therefore leave persistent rows indefinitely.
- **Evidence:** Codex review on PR #407, inline finding [P2 — Expire persisted demo rate-limit counters](https://github.com/AbdullahOmaar/ai-business-assistant/pull/407#discussion_r4639485639).
- **Scope:** documentation/tracking only. No application code, model, migration, or database change is included in this follow-up.
- **Runtime qualification:** migration 0009 was applied to Production on 2026-11-20 at 09:28 EET and verified by Alembic revision `0009_demo_rate_limit_counters`; the table exists. No live row growth or storage growth has been observed/reported yet.
- **Status:** FOLLOW-UP / NOT IMPLEMENTED. This remains an unresolved follow-up, not an accepted risk. Evaluate bounded retention or cleanup in a separately reviewed task before enabling sustained public demo traffic.
- **Acceptance:** define retention semantics, cleanup strategy and index/storage impact; test concurrency and cleanup safety; keep rate limiting fail-closed.


## Release status — PR #407 production deployment handoff — 2026-11-20

- **Merge:** PR [#407](https://github.com/AbdullahOmaar/ai-business-assistant/pull/407) was squash-merged to `main` as `f95180e42c5c38b83f98e25505a43ea0e755234e` on 2026-11-20. The required GitHub Actions workflow passed all 10 jobs on the exact PR candidate SHA `d8d45c34ed4ee64c956bc8cdbfba4fcfb0aa3514` (workflow run [#3683](https://github.com/AbdullahOmaar/ai-business-assistant/actions/runs/44696832128)). The merge-SHA combined status separately reports a legacy SemaphoreCI failure; SemaphoreCI is inactive/non-authoritative under the current CI policy and is not represented as green.
- **WEB production:** READY / Current on merge SHA `f95180e42c5c38b83f98e25505a43ea0e755234e` (verified deployment status).
- **API production:** still serves commit `560f3b402bfd265f8509dcbbdd1ed5988e72efbe` (API version `1.5.0`). The PR #407 merge did not complete the API release because its merge title lacked the API release marker. This documentation commit carries `[release-api]` and is intended to trigger the API production build; **API deployment/promotion is NOT YET VERIFIED and must not be reported complete** until the resulting production deployment SHA/status is observed.
- **Production migrations:** revisions `0008_credit_notes` and `0009_demo_rate_limit_counters` were applied on 2026-11-20 at 09:28 EET; production Alembic revision was verified as `0009_demo_rate_limit_counters`.
- **Open follow-ups:** [#408 — floor cumulative return allocations at prior approved amount](https://github.com/AbdullahOmaar/ai-business-assistant/issues/408); [#402 — rendered/mobile/accessibility acceptance](https://github.com/AbdullahOmaar/ai-business-assistant/issues/402); [#79 — Credit Notes Stage 2/3](https://github.com/AbdullahOmaar/ai-business-assistant/issues/79). These remain open; Stage 2/3 remain deferred and are not authorized by the Stage 1 issuance approval.
- **Acceptance not run:** post-deploy runtime journey checks, production-rendered visual checks, installed/mobile acceptance and accessibility/screen-reader/forced-colors/200% zoom checks remain **NOT RUN**. A successful build/deployment status does not satisfy these gates.

### Vercel release-marker convention

- The API and WEB Vercel projects use an Ignored Build Step keyed to the latest commit message. A release-affecting commit or final merge title must contain the matching literal marker: `[release-api]` for API changes, `[release-web]` for WEB changes, or both when both projects must build.
- The configured step exits non-zero when its matching marker is present (allowing Vercel to build); without the marker it exits zero and Vercel skips/cancels the deployment. Therefore **include the required marker in the final squash-merge title as well as the release commit message**. A marker buried only in a PR body or an earlier commit is insufficient when the Vercel step inspects `git log -1 --pretty=%B`.
- This is a deployment-coupling requirement, not proof of release completion. Always verify the resulting project deployment is READY/Current on the intended commit and then run the applicable post-deploy acceptance checks.


## P1 UX coherence batch — frontend implementation — 2026-11-20

- Owner-reviewed live UI scope: grouped and independently scrollable desktop navigation; compact sortable invoice table with 10-row pagination; mobile title/actions/search corrections; aligned startup release metadata; consistency pass for icons, stock/number formatting, CSV disclosure and duplicate headings.
- Desktop and mobile navigation use the same role-filtered workspace module catalogue. The mobile bottom tab bar and grouped More sheet remain; **the mobile More sections-search control is removed** per the latest Owner steering.
- Invoice list reuses the existing authenticated invoices endpoint and API client limit/offset capability. Backend contract: `GET /api/v1/businesses/{business_id}/invoices?limit=...&offset=...` (backend default 50, max 200); frontend client default limit 100. No backend/API contract extension is needed. Client pagination is 10 rows over the loaded pages; the existing load-more offset flow remains available for larger workspaces.
- Invoice presentation adds count-only 3-up summary cards (no cross-currency monetary aggregation), count-backed status filter chips, compact density, sortable columns with exact decimal comparison, and an RTL-aware invoice detail slide-over using the existing read-only invoice-detail endpoint. The drawer displays persisted line items and server-returned subtotal/discount/tax/total fields and reuses existing role-gated invoice actions. No ETA/tax authority labels or new fiscal/financial semantics were introduced.
- Mobile header actions now have localized accessible names and visible affordances; title wrapping and logical search-icon spacing are corrected for RTL/LTR. Startup version/build metadata is grouped inside the boot card; the global loading label is suppressed before workspace initialization.
- Typography/accent direction: Cairo headings, Tajawal body, teal accent #0D9488 with high-contrast primary/focus colors. No new paid service, credential, auth, tenant, security, schema, migration or backend change.
- Tests added/updated: invoice decimal sorting, stable sorting, pagination boundaries, status counts, invoice UI source-contract checks for chips/summary/detail drawer/RTL-LTR/existing limit-offset API; existing Playwright specs cover startup RTL/LTR and desktop sidebar scroll/click. The current CI workflow does not execute Playwright E2E; those browser specs are **NOT RUN** and are not claimed as PASS.
- Exact-head GitHub Actions validation is pending for the integrated candidate. The current PR/CI evidence and review status are tracked in PR #412; do not infer a PASS from this ledger snapshot. Physical Android/PWA, screen reader, forced-colors and 200% zoom remain **NOT RUN** (Phase 4). No merge or deployment is included in this batch.

- Current PR #412 review status: fresh @codex review requests were blocked by the Codex usage limit; no completed review. Playwright E2E and physical Android/PWA/screen-reader/forced-colors/200% zoom checks remain NOT RUN. PR remains Draft; no merge/deploy.
