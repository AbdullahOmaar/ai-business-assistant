import { Injectable } from '@angular/core';
import { AuthService } from './auth.service';
import { isDefinitiveNoWriteHttpStatus } from './api-request-error';

export interface ReleaseInfo { version: string; commit: string; environment: string; }

export interface TenantIdentityProfile {
  business_id: string;
  display_name_ar: string | null;
  display_name_en: string | null;
  brand_mark: 'monogram' | 'spark' | 'store' | 'briefcase';
  theme_preset: 'modern-hybrid' | 'ocean' | 'forest' | 'warm';
  show_platform_name: boolean;
  version: number;
  updated_at: string | null;
}

export interface Business {
  id: string;
  name: string;
  currency_code: string;
  locale: string;
  timezone: string;
  role?: string;
}
export interface BusinessInvitation {
  id: string; email: string; role: 'staff';
  status: 'pending' | 'accepted' | 'revoked' | 'expired';
  expires_at: string; created_at: string | null;
}
export interface BusinessInvitationCreated extends BusinessInvitation { token: string; }
export interface BusinessMembership { id: string; business_id: string; role: 'owner' | 'staff'; created_at: string | null; }
export interface WorkspaceMembership { id: string; user_subject: string; role: 'owner' | 'staff'; created_at: string | null; }
export interface Customer { id: string; name: string; email?: string | null; phone?: string | null; address?: string | null; notes?: string | null; created_at?: string | null; }
export interface Product { id: string; name: string; sku?: string | null; description?: string | null; unit?: string | null; second_unit_name?: string | null; conversion_factor?: string | null; unit_price: string; currency_code?: string; is_stock_tracked: boolean; stock_quantity?: string | null; reorder_point?: string | null; created_at?: string | null; }
// 3A-255 C5: 'transfer' joins the movement types — a transfer posts
// two movements (out -q, then in +q) with the same reference id.
export type StockMovementType = 'opening' | 'receipt' | 'sale' | 'return' | 'adjustment' | 'transfer';
export interface StockMovementRecord {
  id: string; product_id: string; movement_type: StockMovementType; quantity_delta: string;
  reason: string | null; reference_type: string | null; reference_id: string | null;
  created_by_subject: string | null; created_at: string;
  product: { id: string; name: string; sku: string | null; unit: string | null };
}
export interface StockMovementPage {
  items: StockMovementRecord[]; limit: number; offset: number; has_more: boolean;
}
export interface Invoice { id: string; invoice_number: string; status: string; currency_code: string; total: string; subtotal?: string; discount_total?: string; tax_total?: string; customer_id?: string | null; allocated_payments?: string; outstanding_amount?: string; issue_date?: string | null; created_at?: string | null; due_date?: string | null;
  // 3A-920 step 4: operational transport block fields (never the wage).
  driver_employee_id?: string | null; transport_trips?: number | null; transport_from?: string | null; transport_to?: string | null; transport_entitlement_status?: string | null; }
export interface InvoiceDetail extends Invoice {
  notes?: string | null;
  driver_name?: string | null;
  // Owner-only on the server: the snapshotted wage, the proposed amount,
  // and the payroll record a confirmed proposal created.
  transport_trip_wage?: string | null; transport_entitlement_amount?: string | null; transport_entitlement_payroll_id?: string | null;
  lines: Array<{ id: string; product_id: string | null; description: string; quantity: string; sold_unit?: string | null; conversion_factor?: string | null; unit_price: string; line_total: string }>;
}
/** A customer order (3A-923 C4): a pre-invoice document. Never moves
    stock and never posts financially; conversion creates a draft
    invoice through the ordinary invoice machinery. */
export interface CustomerOrderLine {
  id: string; product_id: string | null; description: string; quantity: string;
  sold_unit?: string | null; conversion_factor?: string | null;
  unit_price: string; line_total: string;
}
export interface CustomerOrder {
  id: string; business_id: string; customer_id?: string | null; customer_name?: string | null;
  order_number: string; status: 'draft' | 'confirmed' | 'fulfilled' | 'cancelled';
  currency_code: string; discount_rate: string; tax_rate: string;
  subtotal: string; discount_total: string; tax_total: string; total: string;
  notes?: string | null;
  driver_employee_id?: string | null; driver_name?: string | null;
  transport_trips?: number | null; transport_from?: string | null; transport_to?: string | null;
  converted_invoice_id?: string | null;
  invoice_id?: string; invoice_number?: string;
  created_at?: string | null;
  lines: CustomerOrderLine[];
}
/** A count session (3A-255 C5): the system quantity is frozen at
    open, the counted quantity is entered per product, and the
    variance is COMPUTED (counted - system), never typed. Closing
    posts one adjustment movement per non-zero variance. */
export interface StockCountLine {
  id: string; product_id: string; product_name?: string | null;
  system_quantity: string; counted_quantity?: string | null;
  variance?: string | null; reason?: string | null; skipped?: boolean;
}
export interface StockCountSession {
  id: string; business_id: string; status: 'open' | 'closed'; note?: string | null;
  opened_by_subject?: string | null; opened_at?: string | null;
  closed_at?: string | null; closed_by_subject?: string | null;
  lines: StockCountLine[];
  report?: { lines_counted: number; variances_posted: number; total_variance: string; skipped: number };
}
/** One stock transfer (3A-255 C5): two paired 'transfer' movements
    (out -q, then in +q) sharing this header's id as reference, so
    the business-wide total is preserved. Names are free text — no
    locations table by design. */
export interface StockTransfer {
  id: string; business_id: string; product_id: string; product_name?: string | null;
  quantity: string; from_name: string; to_name: string; reason?: string | null;
  created_at?: string | null;
}
/** One row of the read-only low-stock signal (3A-255 C5): a product
    whose current stock is at or under its own reorder point. */
export interface LowStockItem {
  product_id: string; name: string; stock_quantity: string;
  reorder_point: string; state: 'out_of_stock' | 'running_low';
}
/** One row of the driver's trips table in the employee profile (3A-920 step 6). */
export interface DriverTripRow {
  invoice_id: string; invoice_number: string; issue_date: string | null;
  customer_name: string | null; trips: number | null; unit_name: string;
  trip_wage: string | null; due: string | null; paid: string; remaining: string | null;
  entitlement_status: 'proposed' | 'confirmed' | 'dismissed' | 'cancelled';
  payroll_id: string | null; currency_code: string;
}
/** A proposed driver entitlement waiting in the payroll queue (3A-920 step 4). */
export interface TransportEntitlement {
  invoice_id: string; invoice_number: string; issue_date: string | null;
  driver_employee_id: string; driver_name: string | null; trips: number;
  unit_name: string; trip_wage: string | null; amount: string | null; currency_code: string;
}
export interface SalesReturn {
  id: string; business_id: string; invoice_id: string; status: 'draft' | 'approved' | 'rejected';
  reason: string | null; total: string; currency_code: string; created_at: string;
}
export interface CreditNote {
  id: string; business_id: string; sales_return_id: string; invoice_id: string; customer_id: string;
  credit_note_number: string; currency_code: string; total: string; created_by_subject: string; created_at: string;
}
export interface PaymentAllocation { invoice_id: string; amount: string; }
export interface Payment { id: string; amount: string; currency_code: string; received_at: string; customer_id?: string | null; method?: string | null; reference?: string | null; allocations: PaymentAllocation[]; }
export interface Expense { id: string; category: string; description: string; amount: string; currency_code: string; incurred_at: string; vendor_name?: string | null; reference?: string | null; created_at?: string | null; }
export interface EmployeeRecord {
  id: string; business_id: string; employee_code: string | null; name: string; email: string | null;
  phone: string | null; department: string | null; job_title: string | null; is_driver: boolean;
  wage_basis: string; trip_wage: string | null; monthly_salary: string;
  is_active: boolean; created_at: string | null; updated_at: string | null;
}
export interface EmployeePayrollRecord {
  id: string; business_id: string; employee_id: string; employee_name: string; period: string;
  trips: number | null; work_days: number | null;
  base_salary: string; allowances: string; bonuses: string; deductions: string; net_pay: string;
  // 3A-920 step 5: partial-payment progress from the payments ledger.
  paid_amount?: string; remaining_amount?: string;
  status: 'draft' | 'approved' | 'paid'; expense_id: string | null; approved_by_subject: string | null;
  approved_at: string | null; paid_by_subject: string | null; paid_at: string | null; created_at: string | null;
}
// C7 (3A-257): HR employee lifecycle — mirrors app.hr_api.
export interface HrShift { start_time: string; end_time: string; }
export interface HrAttendanceRecord {
  id: string; business_id: string; employee_id: string; employee_name: string;
  work_date: string; status: 'pending' | 'approved' | 'rejected' | 'absent';
  source: 'qr' | 'owner'; check_in_at: string | null;
  decided_by_subject: string | null; decided_at: string | null; created_at: string | null;
}
export interface HrLeaveRequest {
  id: string; business_id: string; employee_id: string; employee_name: string;
  leave_type: 'annual' | 'sick' | 'unpaid'; start_date: string; end_date: string;
  days: number; note: string | null; status: 'pending' | 'approved' | 'rejected';
  source: 'qr' | 'owner'; decided_by_subject: string | null; decided_at: string | null;
  created_at: string | null;
}
export interface HrLeaveBalance {
  employee_id: string; employee_name: string; year: number;
  annual_limit: number; annual_carryover: number; annual_used: number; annual_remaining: number;
  sick_limit: number | null; sick_used: number; sick_remaining: number | null;
  unpaid_used: number;
}
export interface HrQrLink { token: string | null; path: string | null; }
export interface HrAbsenceSummary {
  period: string;
  employees: Array<{ employee_id: string; employee_name: string; absent_days: number }>;
}
export interface AttendancePageData {
  business_name: string; date: string; shift: HrShift | null;
  employees: Array<{ id: string; name: string }>;
}
export interface MoneyTotal { currency_code: string; count?: number; total: string; }
export interface ProfitLossRow { currency_code: string; revenue: string; revenue_invoice_count: number; approved_return_total: string; approved_return_count: number; expenses: string; expense_count: number; operating_result_before_cost_of_goods: string; }
export interface ProfitLossReport { period: { type: string; start_date: string | null; end_date: string | null; timezone: string }; revenue_basis: string; currencies: ProfitLossRow[]; limitations: string[]; }

export interface ReceivablesAgingBucket { bucket: 'not_due' | '1_30_days' | '31_60_days' | '61_90_days' | 'over_90_days' | 'no_due_date'; outstanding_amount: string; }
export interface ReceivablesAgingCurrencySummary { currency_code: string; buckets: ReceivablesAgingBucket[]; total_outstanding: string; }
export interface ReceivablesAgingInvoice { invoice_id: string; invoice_number: string; customer_id: string | null; currency_code: string; due_date: string | null; invoice_total: string; allocated_payments: string; outstanding_amount: string; aging_bucket: ReceivablesAgingBucket['bucket']; days_overdue: number | null; customer_link_missing: boolean; }
export interface ReceivablesAgingWarning { invoice_id: string; invoice_number: string; type: 'payment_currency_mismatch' | 'allocations_exceed_invoice_total'; invoice_currency?: string; mismatched_allocations_amount?: string; invoice_total?: string; allocated_payments?: string; excess_allocated?: string; }
export interface AuditEvent {
  id: string; business_id: string; actor_subject: string | null; action: string;
  target_type: string; target_id: string | null; change_summary: string | null; created_at: string | null;
}
export interface AuditEventPage { items: AuditEvent[]; total: number; limit: number; offset: number; }
export interface ReceivablesAgingReport { as_of_date: string; source: string; currency_policy: string; invoice_count: number; by_currency: ReceivablesAgingCurrencySummary[]; invoices: ReceivablesAgingInvoice[]; data_quality_warnings: ReceivablesAgingWarning[]; limitations: string[]; }
export interface CustomerStatementEvent { occurred_at: string; event_type: string; source_id: string; reference: string | null; invoice_id?: string; currency_code: string; debit: string; credit: string; affects_balance: boolean; balance: string; }
export interface CustomerStatement { customer: { id: string; name: string }; items: CustomerStatementEvent[]; total: number; limit: number; offset: number; balances_by_currency: Record<string, string>; limitations: string[]; }

export interface TaxSummaryReport { period: { start_date: string | null; end_date: string | null }; source: string; currencies: Array<{ currency_code: string; tax_total: string; invoice_count: number }>; limitations: string[]; }
export interface PlatformAdminOverview {
  generated_at: string;
  businesses: { total: number; active: number; inactive: number };
  users: { distinct_subjects: number; memberships: number };
  invoices: { count: number; by_currency_and_status: Array<{ currency_code: string; status: string; count: number; total: string }> };
  payments: { count: number; by_currency: Array<{ currency_code: string; count: number; total: string }> };
  audit_events: { count: number };
  limitations: string[];
}
export interface PlatformSystemStatus {
  status: 'healthy' | 'degraded';
  checked_at: string;
  release: { version: string; commit: string; environment: string };
  dependencies: { database: 'healthy' | 'unavailable' | 'unconfigured'; identity_verifier: 'configured' | 'unconfigured' };
  limitations: string[];
}
export interface PlatformBusiness {
  id: string; name: string; currency_code: string; locale: string; timezone: string;
  contact_email?: string | null; phone?: string | null; is_active: boolean;
  created_at: string | null; updated_at: string | null; member_count: number;
}
export interface PlatformMembership {
  id: string; user_subject: string; role: 'owner' | 'staff'; created_at: string | null;
}
export interface PlatformBusinessPage {
  items: PlatformBusiness[]; total: number; limit: number; offset: number;
  sort_by: 'created_at' | 'name' | 'members'; sort_order: 'asc' | 'desc';
}
export interface PlatformBusinessDetails {
  business: PlatformBusiness;
  memberships: PlatformMembership[];
  limitations: string[];
}
export interface PlatformAuditEvent {
  id: string; business_id: string; business_name: string; actor_subject: string | null;
  action: string; target_type: string; target_id: string | null;
  change_summary: string | null; created_at: string | null;
}
export interface PlatformAuditEventPage { items: PlatformAuditEvent[]; total: number; limit: number; offset: number; }

export type PlatformRole = 'platform_viewer' | 'workspace_operator' | 'user_manager';
export interface PlatformAdminAccess {
  is_platform_admin: boolean;
  is_platform_super_admin: boolean;
  subject: string;
  roles: string[];
  permissions: string[];
}
export interface PlatformAdminUser {
  uid: string; subject: string; display_name: string; email: string;
  email_verified: boolean; disabled: boolean; created_at: string | null;
  last_sign_in_at: string | null; is_platform_super_admin: boolean; roles: string[];
  memberships: Array<{ business_id: string; business_name: string; role: 'owner' | 'staff' }>;
}
export interface PlatformAdminUsersPage {
  items: PlatformAdminUser[]; limit: number; next_page_token: string | null;
  has_more: boolean; search_mode: 'exact_email_or_uid' | 'cursor_pagination'; limitations: string[];
}
export interface PlatformRoleAuditEvent {
  id: string; actor_subject: string; action: string; target_subject: string;
  role: PlatformRole; reason: string; created_at: string | null;
}
export interface PlatformRoleAuditEventPage {
  items: PlatformRoleAuditEvent[]; total: number; limit: number; offset: number;
}

export interface PlatformPlan {
  id: string; plan_key: string; version: number; name_ar: string; name_en: string;
  status: 'draft' | 'published' | 'retired'; is_default_trial: boolean; price_amount: string | null; currency_code: string | null;
  features: Record<string, boolean>; limits: Record<string, number>;
  published_at: string | null; created_at: string | null; updated_at: string | null;
}
export interface PlatformPlansPage { items: PlatformPlan[]; limit: number; }
export interface PlatformBusinessEntitlements {
  business_id: string; business_name: string;
  assignment: { id: string; plan_id: string; plan_key: string | null; plan_version: number | null; status: string; effective: boolean; starts_at: string; ends_at: string | null; trial_ends_at: string | null } | null;
  features: Record<string, { enabled: boolean; killed: boolean }>;
  limits: Record<string, number>;
}

export interface DataIntegrityInvoice { invoice_id: string; invoice_number: string; status: string; total: string; currency_code: string; created_at: string | null; }
export interface DataIntegrityAllocation { allocation_id: string; payment_id: string; payment_reference: string | null; payment_customer_id: string | null; payment_currency: string; invoice_id: string; invoice_number: string; invoice_customer_id: string | null; invoice_currency: string; allocated_amount: string; }
export interface OperationalHealth { status: string; checked_at: string; database_connected: boolean; migration_table_available: boolean; migration_revision: string | null; ai_configured: boolean; notification_delivery_configured: boolean; recurring_invoice_worker_configured: boolean; }

export interface NotificationRecord { id: string; kind: string; title: string; body: string; status: string; deduplication_key: string; scheduled_at: string | null; created_at: string | null; read_at?: string | null; sent_at?: string | null; }

// 3A-256 C6: a scheduled summary is a Notification row (kind='scheduled_summary')
// delivered in-app (status='sent' at generation); read_at is the bell's
// read marker (null until the notification center marks it read) and
// payload is the generated brief snapshot the CSV download renders.
export interface ScheduledSummary { id: string; kind: string; title: string; body: string; status: string; deduplication_key: string; scheduled_at: string | null; sent_at: string | null; read_at: string | null; created_at: string | null; payload?: Record<string, unknown> | null; }
export interface GenerateSummaryResult { generated: boolean; reason: string | null; summary: ScheduledSummary | null; }

export interface Supplier { id: string; name: string; email?: string | null; phone?: string | null; address?: string | null; is_active: boolean; }

export interface PurchaseOrderLine { id: string; product_id: string; quantity: string; unit_cost: string; received_quantity: string; remaining_quantity: string; }
export interface PurchaseOrderInput {
  supplier_id: string;
  order_number: string;
  currency_code: string;
  lines: Array<{ product_id: string; quantity: string; unit_cost: string }>;
}
export interface PurchaseOrder { id: string; supplier_id: string; order_number: string; status: string; currency_code: string; total: string; created_at: string | null; lines: PurchaseOrderLine[]; }
export interface PurchaseOrderDetail extends Omit<PurchaseOrder, 'lines'> {
  supplier: Supplier;
  lines: Array<PurchaseOrderLine & { product: Pick<Product, 'id' | 'name' | 'sku' | 'unit'> | null }>;
}
export interface PurchaseOrderReceipt {
  id: string; product_id: string; movement_type: string; quantity_delta: string;
  reason: string | null; reference_type: string; reference_id: string;
  created_by_subject: string; created_at: string | null;
  product: Pick<Product, 'id' | 'name' | 'sku' | 'unit'> | null;
}
export interface PurchaseOrderActivity {
  id: string; actor_subject: string; action: string; target_type: string; target_id: string;
  change_summary: string | Record<string, unknown> | null; created_at: string | null;
}
export interface PurchaseOrderPage<T> { items: T[]; limit: number; offset: number; }

export interface RecurringInvoiceSchedule { id: string; customer_id: string | null; interval_days: number; timezone: string; next_run_at: string; is_active: boolean; created_at: string | null; }

export interface DataIntegrityReport {
  generated_at: string; read_only: boolean;
  unlinked_issued_invoices: { total: number; items: DataIntegrityInvoice[] };
  currency_mismatched_allocations: { total: number; items: DataIntegrityAllocation[] };
  customer_mismatched_allocations: { total: number; items: DataIntegrityAllocation[] };
  limit: number; offset: number; warning: string;
}

export interface Dashboard {
  period: { start_date: string | null; end_date: string | null; timezone: string };
  invoiced_sales: MoneyTotal[];
  collected_payments: MoneyTotal[];
  expenses: MoneyTotal[];
  outstanding_balances: MoneyTotal[];
}
// `mode` is returned by the API so the UI can disclose the free, non-generative fallback.
export interface ChatReply { answer: string; sources: Array<{ type: string; id: string; date: string | null; invoice_number?: string; category?: string }>; model?: string; grounding?: string; mode?: 'local-fallback' | 'generative'; suggestions?: SettingSuggestion[]; proposal?: AssistantProposalView; conversation_id?: string; }


// Assistant execution (Slice 1 API, Slice 2 UI): one proposal binds a
// closed-list action to its exact payload; sensitive actions need a second
// owner approval (or the owner's stored opt-out) inside 5 minutes.
export interface AssistantProposalView {
  id: string; business_id: string; action: string; effective_action: string;
  payload: Record<string, unknown>; payload_hash: string; status: string;
  requires_second_approval: boolean; requester_subject: string;
  approver_subject: string | null; approved_at: string | null;
  executed_at: string | null; expires_at: string; created_at: string;
  result: { target_type: string; target_id: string } | null;
  execution_note: string | null;
}
export interface AssistantExecutionResult { target_type: string; target_id: string; [key: string]: unknown; }
export interface SettingSuggestion {
  setting_key: string; current_value: string | null; proposed_value: string;
  is_financial: boolean; requires_confirmation: boolean; reason: string;
}

// Slice 4 — assistant persistence, morning brief and conversation settings.
// client can keep the thread going across turns and resume it from history.
export interface ChatReply { answer: string; sources: Array<{ type: string; id: string; date: string | null; invoice_number?: string; category?: string }>; model?: string; grounding?: string; mode?: 'local-fallback' | 'generative'; conversation_id?: string; }

// Slice 4 — assistant persistence, morning brief and conversation settings.
// deleteSetting and the opt-out/proposal client methods to this file on its
export interface BusinessSettingItem { id: string; setting_key: string; setting_value: string; updated_at: string | null; }
// D7 — one resolved feature state per registered flag, from
// GET /api/v1/businesses/{business_id}/features (tier default +
// per-business override + per-flag kill switch, resolved server-side).
// Feature keys are explicit so the client contract stays aligned with
// the server's canonical registry; unknown keys must not silently pass.
export interface BusinessFeatureState { enabled: boolean; killed: boolean; }
export interface BusinessFeatures {
  business_id: string;
  size_tier: string;
  features: {
    hr: BusinessFeatureState;
    ledger: BusinessFeatureState;
    byok: BusinessFeatureState;
    durable_engine: BusinessFeatureState;
    transport: BusinessFeatureState;
    mcp: BusinessFeatureState;
    invoices: BusinessFeatureState;
    inventory: BusinessFeatureState;
    catalog: BusinessFeatureState;
    accounting: BusinessFeatureState;
  };
}
// The resumed-card state chip needs only the proposal's identity, action
// and CURRENT status — the full proposal card is Slice 2's UI.
export interface AssistantProposalSummary { id: string; action: string; effective_action: string; status: string; expires_at: string | null; }
export interface AssistantConversationMessage { id: string; conversation_id: string; role: 'user' | 'assistant'; content: string; proposal_id: string | null; proposal: AssistantProposalSummary | null; created_at: string | null; }
export interface AssistantConversationSummary { id: string; business_id: string; user_subject: string; title: string | null; created_at: string | null; updated_at: string | null; message_count?: number; }
export interface AssistantConversationDetail extends AssistantConversationSummary { messages: AssistantConversationMessage[]; }
export interface AssistantBriefOverdue { invoice_id: string; invoice_number: string; customer_name: string | null; currency_code: string; total: string; outstanding: string; days_overdue: number; due_date: string; }
export interface AssistantBriefLowStock { product_id: string; name: string; stock_quantity: string; state: 'out_of_stock' | 'running_low'; }
export interface AssistantBriefRecurring { schedule_id: string; customer_name: string | null; next_run_at: string | null; interval_days: number; }
export interface AssistantBriefGrowth { currency_code: string; current_total: string; previous_total: string; change_pct: number | null; current_window: { start_date: string; end_date: string }; previous_window: { start_date: string; end_date: string }; }
export interface AssistantBrief { generated_at: string; business_timezone: string; date: string; enabled: boolean; dialect: string; summary: string | null; overdue_invoices: AssistantBriefOverdue[]; low_stock: AssistantBriefLowStock[]; recurring_due_tomorrow: AssistantBriefRecurring[]; sales_growth: AssistantBriefGrowth[]; low_stock_threshold: number; limitations: string[]; }
export interface AssistantOptOut { id: string; business_id: string; user_subject: string; action: string; created_at: string | null; }
export interface AssistantWhatsappLink { id: string; business_id: string; user_subject: string; phone_masked: string; status: string; linked_at: string | null; revoked_at: string | null; created_at: string | null; }
export interface AssistantWhatsappLinkCode { code: string; expires_at: string | null; }
export interface AssistantWhatsappStatus { channel_enabled: boolean; }
// 3A-961 D5 — customer BYOK keys: the key itself is never returned;
// the UI shows fingerprint + last 4 chars + status + dates only.
export interface ByokKeyView { id: string; business_id: string; provider: string; status: 'active' | 'rotated' | 'revoked'; key_fingerprint: string; key_last4: string; created_at: string; updated_at: string; }
// Wave A DRN-015 — the durable-run view the approval surface
// lists. `status` is the DERIVED status ("waiting_for_approval"
// when a running run has 2 steps done); `stored_status` is the row
// status. The approve path takes the row `id` (despite the
// `{run_id}` path name — see durable_runs_api._find_run).
export interface DurableRunView { id: string; business_id: string; workflow: string; run_id: string | null; period: string; status: string; stored_status: string; model_tier: string; cost_basis: string; key_id: string | null; estimated_cost_cents: number | null; steps_completed: number; result: string | null; error: string | null; requester_subject: string; requester_role: string; created_at: string; updated_at: string; }
export interface ByokModelTier { tier: 'standard' | 'premium'; provider: string; model: string; }
export interface ByokToggleResult { enabled: boolean; }
export interface ByokKeyVerifyResult { ok: boolean; model_count: number; }

export class ApiRequestError extends Error {
  constructor(message: string, readonly status: number) {
    super(message);
    this.name = 'ApiRequestError';
  }

  get definitiveNoWrite(): boolean {
    return isDefinitiveNoWriteHttpStatus(this.status);
  }
}

export type InvoiceLineInput =
  | { product_id: string; quantity: string; description?: string; unit?: string }
  | { description: string; quantity: string; unit_price: string };

@Injectable({ providedIn: 'root' })
export class ApiService {
  private readonly pendingReceiptKeys = new Map<string, { fingerprint: string; key: string }>();
  constructor(private readonly auth: AuthService) {}

  async releaseInfo(): Promise<ReleaseInfo> {
    const config = await this.auth.getRuntimeConfig();
    const base = (config.apiBaseUrl || '').trim().replace(/\/$/, '');
    if (!base || base.includes('YOUR-BACKEND')) throw new Error('The backend URL is not configured.');
    const response = await fetch(base + '/version', { headers: { 'Accept': 'application/json' }, cache: 'no-store' });
    if (!response.ok) throw new Error(`Backend version endpoint returned ${response.status}.`);
    return await response.json() as ReleaseInfo;
  }

  async createDemoSession(tenantSlot: 'A' | 'B'): Promise<{
    id_token: string; refresh_token: string; expires_in: number; local_id: string; email: string;
  }> {
    if (tenantSlot !== 'A' && tenantSlot !== 'B') throw new Error('Choose an isolated demo workspace.');
    const config = await this.auth.getRuntimeConfig();
    const base = (config.apiBaseUrl || '').trim().replace(/\/$/, '');
    if (!base || base.includes('YOUR-BACKEND')) throw new Error('The backend URL is not configured.');
    const controller = new AbortController();
    const timeoutId = setTimeout(() => controller.abort(), 15_000);
    try {
      const response = await fetch(base + '/api/v1/demo/session', {
        method: 'POST',
        headers: { 'Accept': 'application/json', 'Content-Type': 'application/json' },
        body: JSON.stringify({ tenant_slot: tenantSlot }),
        cache: 'no-store',
        signal: controller.signal,
      });
      if (!response.ok) {
        let message = 'Demo sign-in is temporarily unavailable.';
        try {
          const payload = await response.json();
          if (typeof payload.detail === 'string') message = payload.detail;
        } catch { /* Keep the safe fallback for non-JSON provider responses. */ }
        throw new ApiRequestError(message, response.status);
      }
      const payload = await response.json() as {
        id_token?: unknown; refresh_token?: unknown; expires_in?: unknown; local_id?: unknown; email?: unknown;
      };
      if (typeof payload.id_token !== 'string' || !payload.id_token.trim() ||
          typeof payload.refresh_token !== 'string' || !payload.refresh_token.trim() ||
          !Number.isFinite(Number(payload.expires_in)) || Number(payload.expires_in) <= 0 ||
          typeof payload.local_id !== 'string' || !payload.local_id.trim() ||
          typeof payload.email !== 'string' || !payload.email.trim()) {
        throw new Error('Demo sign-in returned an invalid session.');
      }
      return { id_token: payload.id_token, refresh_token: payload.refresh_token,
        expires_in: Number(payload.expires_in), local_id: payload.local_id, email: payload.email };
    } catch (error) {
      if ((error as { name?: string } | null)?.name === 'AbortError') {
        throw new Error('Demo sign-in timed out. Check your connection and retry.');
      }
      throw error;
    } finally {
      clearTimeout(timeoutId);
    }
  }

  private async request<T>(path: string, method = 'GET', body?: unknown, extraHeaders: Record<string, string> = {}, timeoutMs = 15_000): Promise<T> {
    const config = await this.auth.getRuntimeConfig();
    const base = (config.apiBaseUrl || '').trim().replace(/\/$/, '');
    if (!base || base.includes('YOUR-BACKEND')) {
      throw new Error('The backend URL is not configured in runtime-config.json.');
    }
    const token = await this.auth.idToken();
    const controller = new AbortController();
    const timeoutId = setTimeout(() => controller.abort(), timeoutMs);
    try {
      let response: Response;
      try {
        response = await fetch(base + path, {
          method,
          headers: {
            'Authorization': `Bearer ${token}`,
            'Content-Type': 'application/json',
            'Accept': 'application/json',
            ...extraHeaders
          },
          body: body === undefined ? undefined : JSON.stringify(body),
          signal: controller.signal
        });
      } catch (error) {
        const timedOut = (error as { name?: string } | null)?.name === 'AbortError';
        const detail = error instanceof Error ? error.message : '';
        throw new Error(timedOut
          ? 'API_CONNECTION_FAILED: The request timed out. Check the connection and retry.'
          : `API_CONNECTION_FAILED: ${detail}`);
      }
      if (!response.ok) {
        let message = `Request failed (${response.status}).`;
        try {
          const payload = await response.json();
          if (typeof payload.detail === 'string') message = payload.detail;
        } catch { /* response body may be empty or unavailable */ }
        throw new ApiRequestError(message, response.status);
      }
      if (response.status === 204) return undefined as T;
      try {
        // Keep the abort timer active while the response body is being read too.
        return await response.json() as T;
      } catch (error) {
        if ((error as { name?: string } | null)?.name === 'AbortError') {
          throw new Error('API_CONNECTION_FAILED: The response timed out. Check the connection and retry.');
        }
        throw error;
      }
    } finally {
      clearTimeout(timeoutId);
    }
  }

  /** Unauthenticated twin of request() for the public surfaces
   *  (C7's QR attendance page): no identity exists to send — the
   *  URL token is the capability — so no Authorization header is
   *  attached and no sign-in is required. */
  private async requestPublic<T>(path: string, method = 'GET', body?: unknown): Promise<T> {
    const config = await this.auth.getRuntimeConfig();
    const base = (config.apiBaseUrl || '').trim().replace(/\/$/, '');
    if (!base || base.includes('YOUR-BACKEND')) {
      throw new Error('The backend URL is not configured in runtime-config.json.');
    }
    const controller = new AbortController();
    const timeoutId = setTimeout(() => controller.abort(), 15_000);
    try {
      let response: Response;
      try {
        response = await fetch(base + path, {
          method,
          headers: { 'Content-Type': 'application/json', 'Accept': 'application/json' },
          body: body === undefined ? undefined : JSON.stringify(body),
          signal: controller.signal
        });
      } catch (error) {
        const timedOut = (error as { name?: string } | null)?.name === 'AbortError';
        const detail = error instanceof Error ? error.message : '';
        throw new Error(timedOut
          ? 'API_CONNECTION_FAILED: The request timed out. Check the connection and retry.'
          : `API_CONNECTION_FAILED: ${detail}`);
      }
      if (!response.ok) {
        let message = `Request failed (${response.status}).`;
        try {
          const payload = await response.json();
          if (typeof payload.detail === 'string') message = payload.detail;
        } catch { /* response body may be empty or unavailable */ }
        throw new ApiRequestError(message, response.status);
      }
      if (response.status === 204) return undefined as T;
      return await response.json() as T;
    } finally {
      clearTimeout(timeoutId);
    }
  }

  private async requestBlob(path: string): Promise<{ blob: Blob; response: Response }> {
    const config = await this.auth.getRuntimeConfig();
    const configuredBase = (config.apiBaseUrl || '').trim();
    const base = configuredBase.endsWith('/') ? configuredBase.slice(0, -1) : configuredBase;
    if (!base || base.includes('YOUR-BACKEND')) {
      throw new Error('The backend URL is not configured in runtime-config.json.');
    }
    const token = await this.auth.idToken();
    const controller = new AbortController();
    const timeoutId = setTimeout(() => controller.abort(), 15_000);
    try {
      let response: Response;
      try {
        response = await fetch(base + path, {
          headers: { 'Authorization': `Bearer ${token}`, 'Accept': 'text/csv' },
          cache: 'no-store',
          signal: controller.signal
        });
      } catch (error) {
        const timedOut = (error as { name?: string } | null)?.name === 'AbortError';
        const detail = error instanceof Error ? error.message : '';
        throw new Error(timedOut
          ? 'API_CONNECTION_FAILED: The request timed out. Check the connection and retry.'
          : `API_CONNECTION_FAILED: ${detail}`);
      }
      if (!response.ok) {
        let message = `Request failed (${response.status}).`;
        try {
          const payload = await response.json();
          if (typeof payload.detail === 'string') message = payload.detail;
        } catch { /* response body may be empty */ }
        throw new Error(message);
      }
      try {
        // Keep the abort timer active while the CSV body is being read too.
        // The body is consumed here so the read stays inside the bound;
        // the response is returned alongside for its headers.
        const blob = await response.blob();
        return { blob, response };
      } catch (error) {
        if ((error as { name?: string } | null)?.name === 'AbortError') {
          throw new Error('API_CONNECTION_FAILED: The response timed out. Check the connection and retry.');
        }
        throw error;
      }
    } finally {
      clearTimeout(timeoutId);
    }
  }

  private async requestCsv<T>(path: string, csvText: string, idempotencyKey?: string): Promise<T> {
    const config = await this.auth.getRuntimeConfig();
    const base = (config.apiBaseUrl || '').trim().replace(/\/$/, '');
    if (!base || base.includes('YOUR-BACKEND')) throw new Error('The backend URL is not configured in runtime-config.json.');
    const token = await this.auth.idToken();
    const controller = new AbortController();
    const timeoutId = setTimeout(() => controller.abort(), 15_000);
    try {
      let response: Response;
      try {
        response = await fetch(base + path, {
          method: 'POST',
          headers: { 'Authorization': `Bearer ${token}`, 'Content-Type': 'text/csv', 'Accept': 'application/json', ...(idempotencyKey ? { 'Idempotency-Key': idempotencyKey } : {}) },
          body: csvText,
          signal: controller.signal
        });
      } catch (error) {
        const timedOut = (error as { name?: string } | null)?.name === 'AbortError';
        const detail = error instanceof Error ? error.message : '';
        throw new Error(timedOut
          ? 'API_CONNECTION_FAILED: The request timed out. Check the connection and retry.'
          : `API_CONNECTION_FAILED: ${detail}`);
      }
      if (!response.ok) {
        let message = `Request failed (${response.status}).`;
        try {
          const payload = await response.json();
          if (typeof payload.detail === 'string') message = payload.detail;
          else if (payload.detail?.message) message = payload.detail.message;
        } catch { /* response body may be empty */ }
        throw new Error(message);
      }
      try {
        // Keep the abort timer active while the response body is being read too.
        return await response.json() as T;
      } catch (error) {
        if ((error as { name?: string } | null)?.name === 'AbortError') {
          throw new Error('API_CONNECTION_FAILED: The response timed out. Check the connection and retry.');
        }
        throw error;
      }
    } finally {
      clearTimeout(timeoutId);
    }
  }

  previewProductCsv(businessId: string, csvText: string): Promise<{
    entity_type: string; row_count: number; valid: boolean;
    errors: Array<{ row: number; field: string; code: string; max_length?: number; first_row?: number }>;
    write_performed: boolean;
  }> {
    return this.requestCsv(
      `/api/v1/businesses/${encodeURIComponent(businessId)}/imports/products.csv/preview`, csvText
    );
  }

  importProductCsv(businessId: string, csvText: string, idempotencyKey: string): Promise<{
    id: string; entity_type: string; status: string; row_count: number; created_at: string;
  }> {
    return this.requestCsv(
      `/api/v1/businesses/${encodeURIComponent(businessId)}/imports/products.csv`, csvText, idempotencyKey
    );
  }


  previewCustomerCsv(businessId: string, csvText: string): Promise<{
    entity_type: string; row_count: number; valid: boolean;
    errors: Array<{ row: number; field: string; code: string; max_length?: number; first_row?: number }>;
    write_performed: boolean;
  }> {
    return this.requestCsv(
      `/api/v1/businesses/${encodeURIComponent(businessId)}/imports/customers.csv/preview`, csvText
    );
  }

  importCustomerCsv(businessId: string, csvText: string, idempotencyKey: string): Promise<{
    id: string; entity_type: string; status: string; row_count: number; created_at: string;
  }> {
    return this.requestCsv(
      `/api/v1/businesses/${encodeURIComponent(businessId)}/imports/customers.csv`, csvText, idempotencyKey
    );
  }

  platformAdminAccess(): Promise<PlatformAdminAccess> {
    return this.request<PlatformAdminAccess>('/api/v1/platform-admin/access');
  }

  platformPlans(): Promise<PlatformPlansPage> {
    return this.request<PlatformPlansPage>('/api/v1/platform-admin/plans');
  }

  platformCreatePlan(body: {
    plan_key: string; name_ar: string; name_en: string;
    features: Record<string, boolean>; limits: Record<string, number>; reason: string;
  }): Promise<PlatformPlan> {
    return this.request<PlatformPlan>('/api/v1/platform-admin/plans', 'POST', body);
  }

  platformUpdatePlan(planId: string, body: {
    name_ar?: string; name_en?: string; features?: Record<string, boolean>;
    limits?: Record<string, number>; price_amount?: string | null;
    currency_code?: string | null; reason: string;
  }): Promise<PlatformPlan> {
    return this.request<PlatformPlan>(
      `/api/v1/platform-admin/plans/${encodeURIComponent(planId)}`, 'PATCH', body
    );
  }

  platformPublishPlan(planId: string, reason: string): Promise<PlatformPlan> {
    return this.request<PlatformPlan>(
      `/api/v1/platform-admin/plans/${encodeURIComponent(planId)}/publish`, 'POST', { reason }
    );
  }

  platformSetDefaultTrialPlan(planId: string, reason: string): Promise<PlatformPlan> {
    return this.request<PlatformPlan>(
      `/api/v1/platform-admin/plans/${encodeURIComponent(planId)}/default-trial`, 'POST', { reason }
    );
  }

  platformAssignPlan(businessId: string, body: {
    plan_id: string; status: 'trialing' | 'active' | 'paused' | 'expired';
    starts_at?: string; ends_at?: string; trial_ends_at?: string; reason: string;
  }): Promise<{ assignment_id: string; business_id: string; plan_id: string; status: string; is_current: boolean }> {
    return this.request(
      `/api/v1/platform-admin/businesses/${encodeURIComponent(businessId)}/plan`, 'POST', body
    );
  }

  platformBusinessEntitlements(businessId: string): Promise<PlatformBusinessEntitlements> {
    return this.request<PlatformBusinessEntitlements>(
      `/api/v1/platform-admin/businesses/${encodeURIComponent(businessId)}/entitlements`
    );
  }

  platformSetFeatureOverride(businessId: string, featureKey: string, enabled: boolean | null, reason: string): Promise<{ changed: boolean; active: boolean; feature_key: string }> {
    return this.request(
      `/api/v1/platform-admin/businesses/${encodeURIComponent(businessId)}/feature-overrides/${encodeURIComponent(featureKey)}`,
      'PUT', { enabled, reason }
    );
  }

  platformSetLimitOverride(businessId: string, limitKey: string, value: number | null, reason: string): Promise<{ changed: boolean; active: boolean; limit_key: string }> {
    return this.request(
      `/api/v1/platform-admin/businesses/${encodeURIComponent(businessId)}/limit-overrides/${encodeURIComponent(limitKey)}`,
      'PUT', { value, reason }
    );
  }

  platformAdminUsers(filters: { q?: string; page_token?: string; limit?: number } = {}): Promise<PlatformAdminUsersPage> {
    const params = new URLSearchParams();
    for (const [key, value] of Object.entries(filters)) {
      if (value !== undefined && value !== '') params.set(key, String(value));
    }
    return this.request<PlatformAdminUsersPage>(`/api/v1/platform-admin/users?${params.toString()}`);
  }

  platformAdminChangeUserRole(uid: string, body: { role: PlatformRole; active: boolean; reason: string }): Promise<{
    changed: boolean; active: boolean; role: PlatformRole; message: string;
  }> {
    return this.request(
      `/api/v1/platform-admin/users/${encodeURIComponent(uid)}/roles`, 'POST', body
    );
  }

  platformRoleAuditEvents(filters: { limit?: number; offset?: number } = {}): Promise<PlatformRoleAuditEventPage> {
    const params = new URLSearchParams();
    for (const [key, value] of Object.entries(filters)) {
      if (value !== undefined) params.set(key, String(value));
    }
    return this.request<PlatformRoleAuditEventPage>(
      `/api/v1/platform-admin/role-audit-events?${params.toString()}`
    );
  }

  platformAdminOverview(): Promise<PlatformAdminOverview> {
    return this.request<PlatformAdminOverview>('/api/v1/platform-admin/overview');
  }

  platformAdminSystemStatus(): Promise<PlatformSystemStatus> {
    return this.request<PlatformSystemStatus>('/api/v1/platform-admin/system-status');
  }

  platformBusinesses(filters: {
    q?: string; status?: 'all' | 'active' | 'inactive';
    sort_by?: 'created_at' | 'name' | 'members'; sort_order?: 'asc' | 'desc';
    limit?: number; offset?: number;
  } = {}): Promise<PlatformBusinessPage> {
    const params = new URLSearchParams();
    for (const [key, value] of Object.entries(filters)) {
      if (value !== undefined && value !== '') params.set(key, String(value));
    }
    return this.request<PlatformBusinessPage>(`/api/v1/platform-admin/businesses?${params.toString()}`);
  }

  platformBusinessDetails(businessId: string): Promise<PlatformBusinessDetails> {
    return this.request<PlatformBusinessDetails>(
      `/api/v1/platform-admin/businesses/${encodeURIComponent(businessId)}`
    );
  }

  businessIdentity(businessId: string): Promise<TenantIdentityProfile> {
    return this.request<TenantIdentityProfile>(`/api/v1/businesses/${encodeURIComponent(businessId)}/identity`);
  }

  platformBusinessIdentity(businessId: string): Promise<TenantIdentityProfile> {
    return this.request<TenantIdentityProfile>(`/api/v1/platform-admin/businesses/${encodeURIComponent(businessId)}/identity`);
  }

  platformUpdateBusinessIdentity(businessId: string, body: {
    display_name_ar: string | null; display_name_en: string | null;
    brand_mark: TenantIdentityProfile['brand_mark']; theme_preset: TenantIdentityProfile['theme_preset'];
    show_platform_name: boolean; expected_version: number; reason: string;
  }): Promise<TenantIdentityProfile> {
    return this.request<TenantIdentityProfile>(
      `/api/v1/platform-admin/businesses/${encodeURIComponent(businessId)}/identity`, 'PATCH', body
    );
  }
  platformBusinessStatus(businessId: string, body: { is_active: boolean; reason: string }): Promise<{
    business: PlatformBusiness; changed: boolean; message: string;
  }> {
    return this.request<{ business: PlatformBusiness; changed: boolean; message: string }>(
      `/api/v1/platform-admin/businesses/${encodeURIComponent(businessId)}/status`, 'PATCH', body
    );
  }

  platformAuditEvents(filters: {
    action?: string; actor_subject?: string; business_id?: string; created_after?: string; created_before?: string;
    limit?: number; offset?: number;
  } = {}): Promise<PlatformAuditEventPage> {
    const params = new URLSearchParams();
    for (const [key, value] of Object.entries(filters)) {
      if (value !== undefined && value !== '') params.set(key, String(value));
    }
    return this.request<PlatformAuditEventPage>(`/api/v1/platform-admin/audit-events?${params.toString()}`);
  }

  platformAuditEventsCsv(filters: {
    action?: string; actor_subject?: string; business_id?: string; created_after?: string; created_before?: string;
    limit?: number;
  } = {}): Promise<{ blob: Blob; truncated: boolean; rowCount: number }> {
    const params = new URLSearchParams();
    for (const [key, value] of Object.entries(filters)) {
      if (value !== undefined && value !== '') params.set(key, String(value));
    }
    return this.requestBlob(`/api/v1/platform-admin/audit-events/export.csv?${params.toString()}`).then(({ blob, response }) => ({
      blob,
      truncated: response.headers.get('X-Export-Truncated') === 'true',
      rowCount: Number(response.headers.get('X-Export-Row-Count') || 0)
    }));
  }

  createBusinessInvitation(businessId: string, email: string): Promise<BusinessInvitationCreated> {
    return this.request<BusinessInvitationCreated>(
      `/api/v1/businesses/${encodeURIComponent(businessId)}/invitations`, 'POST', { email },
    );
  }
  businessInvitations(businessId: string): Promise<BusinessInvitation[]> {
    return this.request<BusinessInvitation[]>(`/api/v1/businesses/${encodeURIComponent(businessId)}/invitations`);
  }
  businessMemberships(businessId: string): Promise<WorkspaceMembership[]> {
    return this.request<WorkspaceMembership[]>(`/api/v1/businesses/${encodeURIComponent(businessId)}/memberships`);
  }
  revokeBusinessInvitation(businessId: string, invitationId: string): Promise<void> {
    return this.request<void>(
      `/api/v1/businesses/${encodeURIComponent(businessId)}/invitations/${encodeURIComponent(invitationId)}`, 'DELETE',
    );
  }
  acceptBusinessInvitation(token: string): Promise<BusinessMembership> {
    return this.request<BusinessMembership>('/api/v1/invitations/accept', 'POST', { token });
  }

  listBusinesses(): Promise<Business[]> {
    return this.request<Business[]>('/api/v1/businesses', 'GET', undefined, {}, 30_000);
  }
  createBusiness(body: { name: string; currency_code: string }): Promise<Business> {
    return this.request<Business>('/api/v1/businesses', 'POST', body);
  }
  activateBusinessSession(businessId: string): Promise<Business> {
    // D6: switching the active business is an audited server-side
    // event (business.switched). The caller never blocks on it.
    return this.request<Business>(
      `/api/v1/businesses/${encodeURIComponent(businessId)}/session/active`, 'POST', {},
    );
  }
  dashboard(businessId: string): Promise<Dashboard> {
    // The backend applies the default 30-day window using the business's timezone.
    return this.request<Dashboard>(
      `/api/v1/businesses/${encodeURIComponent(businessId)}/dashboard`
    );
  }

  receivablesAging(businessId: string, asOfDate?: string): Promise<ReceivablesAgingReport> {
    const params = new URLSearchParams();
    if (asOfDate) params.set('as_of', asOfDate);
    const query = params.toString();
    return this.request<ReceivablesAgingReport>(
      `/api/v1/businesses/${encodeURIComponent(businessId)}/reports/receivables-aging${query ? `?${query}` : ''}`
    );
  }
  profitLoss(businessId: string, period: '30d' | 'month' | 'all' | 'custom', startDate?: string, endDate?: string): Promise<ProfitLossReport> {
    const params = new URLSearchParams({ period });
    if (startDate) params.set('start_date', startDate);
    if (endDate) params.set('end_date', endDate);
    return this.request<ProfitLossReport>(`/api/v1/businesses/${encodeURIComponent(businessId)}/profit-loss?${params.toString()}`);
  }
  customers(businessId: string, offset = 0, limit = 100, search = ''): Promise<Customer[]> {
    const params = new URLSearchParams({ limit: String(Math.min(200, Math.max(1, limit))), offset: String(Math.max(0, offset)) });
    if (search.trim()) params.set('q', search.trim().slice(0, 120));
    return this.request<Customer[]>(`/api/v1/businesses/${encodeURIComponent(businessId)}/customers?${params.toString()}`);
  }
  customer(businessId: string, customerId: string): Promise<Customer> {
    return this.request<Customer>(`/api/v1/businesses/${encodeURIComponent(businessId)}/customers/${encodeURIComponent(customerId)}`);
  }
  createCustomer(businessId: string, body: { name: string; email?: string; phone?: string; address?: string; notes?: string }): Promise<Customer> {
    return this.request<Customer>(`/api/v1/businesses/${encodeURIComponent(businessId)}/customers`, 'POST', body);
  }
  updateCustomer(businessId: string, customerId: string, body: Partial<Pick<Customer, 'name' | 'email' | 'phone' | 'address' | 'notes'>>): Promise<Customer> {
    return this.request<Customer>(`/api/v1/businesses/${encodeURIComponent(businessId)}/customers/${encodeURIComponent(customerId)}`, 'PATCH', body);
  }
  products(businessId: string, offset = 0, limit = 100): Promise<Product[]> {
    const params = new URLSearchParams({
      limit: String(Math.min(200, Math.max(1, limit))),
      offset: String(Math.max(0, offset)),
    });
    return this.request<Product[]>(`/api/v1/businesses/${encodeURIComponent(businessId)}/products?${params.toString()}`);
  }
  inventoryMovements(
    businessId: string,
    query: { productId?: string; movementType?: StockMovementType; referenceType?: string; limit?: number; offset?: number } = {},
  ): Promise<StockMovementPage> {
    const limit = Number.isFinite(query.limit) ? Math.trunc(query.limit as number) : 50;
    const offset = Number.isFinite(query.offset) ? Math.trunc(query.offset as number) : 0;
    const params = new URLSearchParams({
      limit: String(Math.min(200, Math.max(1, limit))),
      offset: String(Math.max(0, offset)),
    });
    if (query.productId) params.set('product_id', query.productId);
    if (query.movementType) params.set('movement_type', query.movementType);
    if (query.referenceType) params.set('reference_type', query.referenceType);
    return this.request<StockMovementPage>(
      `/api/v1/businesses/${encodeURIComponent(businessId)}/inventory/movements?${params.toString()}`,
    );
  }
  product(businessId: string, productId: string): Promise<Product> {
    return this.request<Product>(`/api/v1/businesses/${encodeURIComponent(businessId)}/products/${encodeURIComponent(productId)}`);
  }
  updateProduct(
    businessId: string,
    productId: string,
    // 3A-255 C5: the reorder point is an owner-only inventory control
    // on the same PATCH surface.
    body: Partial<Pick<Product, 'name' | 'sku' | 'description' | 'unit' | 'second_unit_name' | 'conversion_factor' | 'reorder_point'>>,
  ): Promise<Product> {
    return this.request<Product>(
      `/api/v1/businesses/${encodeURIComponent(businessId)}/products/${encodeURIComponent(productId)}`,
      'PATCH',
      body,
    );
  }
  createProduct(businessId: string, body: {
    name: string; unit_price: string; is_stock_tracked: boolean; opening_quantity?: string;
    sku?: string; description?: string; unit?: string;
  }): Promise<Product> {
    return this.request<Product>(`/api/v1/businesses/${encodeURIComponent(businessId)}/products`, 'POST', body);
  }
  operationsHealth(businessId: string): Promise<OperationalHealth> {
    return this.request<OperationalHealth>('/api/v1/businesses/' + encodeURIComponent(businessId) + '/operations/health');
  }

  expenses(businessId: string): Promise<Expense[]> {
    return this.request<Expense[]>(`/api/v1/businesses/${encodeURIComponent(businessId)}/expenses?limit=100&offset=0`);
  }
  employees(businessId: string): Promise<EmployeeRecord[]> {
    return this.request<EmployeeRecord[]>(
      `/api/v1/businesses/${encodeURIComponent(businessId)}/employees?limit=200&offset=0`
    );
  }
  createEmployee(businessId: string, body: {
    name: string; monthly_salary: string; employee_code?: string; email?: string;
    phone?: string; department?: string; job_title?: string; is_driver?: boolean;
    wage_basis?: string; trip_wage?: string | null;
  }): Promise<EmployeeRecord> {
    return this.request<EmployeeRecord>(
      `/api/v1/businesses/${encodeURIComponent(businessId)}/employees`, 'POST', body
    );
  }
  updateEmployee(businessId: string, employeeId: string, body: {
    name?: string; monthly_salary?: string; employee_code?: string | null; email?: string | null;
    phone?: string | null; department?: string | null; job_title?: string | null; is_active?: boolean;
    is_driver?: boolean; wage_basis?: string; trip_wage?: string | null;
  }): Promise<EmployeeRecord> {
    return this.request<EmployeeRecord>(
      `/api/v1/businesses/${encodeURIComponent(businessId)}/employees/${encodeURIComponent(employeeId)}`, 'PATCH', body
    );
  }
  payroll(businessId: string, period?: string): Promise<EmployeePayrollRecord[]> {
    const params = new URLSearchParams({ limit: '200', offset: '0' });
    if (period) params.set('period', period);
    return this.request<EmployeePayrollRecord[]>(
      `/api/v1/businesses/${encodeURIComponent(businessId)}/payroll?${params.toString()}`
    );
  }
  createPayroll(businessId: string, employeeId: string, body: {
    period: string; allowances?: string; bonuses?: string; deductions?: string;
    trips?: number; work_days?: number;
  }): Promise<EmployeePayrollRecord> {
    return this.request<EmployeePayrollRecord>(
      `/api/v1/businesses/${encodeURIComponent(businessId)}/employees/${encodeURIComponent(employeeId)}/payroll`, 'POST', body
    );
  }
  updatePayroll(businessId: string, payrollId: string, body: {
    allowances?: string; bonuses?: string; deductions?: string;
  }): Promise<EmployeePayrollRecord> {
    return this.request<EmployeePayrollRecord>(
      `/api/v1/businesses/${encodeURIComponent(businessId)}/payroll/${encodeURIComponent(payrollId)}`, 'PATCH', body
    );
  }
  approvePayroll(businessId: string, payrollId: string, body?: { confirm_self_approval?: boolean }): Promise<EmployeePayrollRecord> {
    return this.request<EmployeePayrollRecord>(
      `/api/v1/businesses/${encodeURIComponent(businessId)}/payroll/${encodeURIComponent(payrollId)}/approve`, 'POST', body ?? {}
    );
  }
  // C7 (3A-257): HR surface — owner-only, gated server-side by the
  // hr feature switch (a designed 422 while off).
  hrShift(businessId: string): Promise<HrShift | null> {
    return this.request<HrShift | null>(
      `/api/v1/businesses/${encodeURIComponent(businessId)}/hr/shift`
    );
  }
  updateHrShift(businessId: string, body: { start_time: string; end_time: string }): Promise<HrShift> {
    return this.request<HrShift>(
      `/api/v1/businesses/${encodeURIComponent(businessId)}/hr/shift`, 'PUT', body
    );
  }
  hrAttendance(businessId: string, workDate?: string): Promise<HrAttendanceRecord[]> {
    const query = workDate ? `?work_date=${encodeURIComponent(workDate)}` : '';
    return this.request<HrAttendanceRecord[]>(
      `/api/v1/businesses/${encodeURIComponent(businessId)}/hr/attendance${query}`
    );
  }
  approveHrAttendance(businessId: string, recordId: string): Promise<HrAttendanceRecord> {
    return this.request<HrAttendanceRecord>(
      `/api/v1/businesses/${encodeURIComponent(businessId)}/hr/attendance/${encodeURIComponent(recordId)}/approve`, 'POST', {}
    );
  }
  rejectHrAttendance(businessId: string, recordId: string): Promise<HrAttendanceRecord> {
    return this.request<HrAttendanceRecord>(
      `/api/v1/businesses/${encodeURIComponent(businessId)}/hr/attendance/${encodeURIComponent(recordId)}/reject`, 'POST', {}
    );
  }
  recordHrAbsence(businessId: string, body: { employee_id: string; date: string }): Promise<HrAttendanceRecord> {
    return this.request<HrAttendanceRecord>(
      `/api/v1/businesses/${encodeURIComponent(businessId)}/hr/attendance/absences`, 'POST', body
    );
  }
  hrAbsenceSummary(businessId: string, period?: string): Promise<HrAbsenceSummary> {
    const query = period ? `?period=${encodeURIComponent(period)}` : '';
    return this.request<HrAbsenceSummary>(
      `/api/v1/businesses/${encodeURIComponent(businessId)}/hr/absence-summary${query}`
    );
  }
  hrQr(businessId: string): Promise<HrQrLink> {
    return this.request<HrQrLink>(
      `/api/v1/businesses/${encodeURIComponent(businessId)}/hr/attendance/qr`
    );
  }
  regenerateHrQr(businessId: string): Promise<HrQrLink> {
    return this.request<HrQrLink>(
      `/api/v1/businesses/${encodeURIComponent(businessId)}/hr/attendance/qr/regenerate`, 'POST', {}
    );
  }
  hrLeave(businessId: string, statusFilter?: string): Promise<HrLeaveRequest[]> {
    const query = statusFilter ? `?status=${encodeURIComponent(statusFilter)}` : '';
    return this.request<HrLeaveRequest[]>(
      `/api/v1/businesses/${encodeURIComponent(businessId)}/hr/leave${query}`
    );
  }
  createHrLeave(businessId: string, body: {
    employee_id: string; leave_type: string; start_date: string; end_date: string; note?: string;
  }): Promise<HrLeaveRequest> {
    return this.request<HrLeaveRequest>(
      `/api/v1/businesses/${encodeURIComponent(businessId)}/hr/leave`, 'POST', body
    );
  }
  approveHrLeave(businessId: string, requestId: string): Promise<HrLeaveRequest> {
    return this.request<HrLeaveRequest>(
      `/api/v1/businesses/${encodeURIComponent(businessId)}/hr/leave/${encodeURIComponent(requestId)}/approve`, 'POST', {}
    );
  }
  rejectHrLeave(businessId: string, requestId: string): Promise<HrLeaveRequest> {
    return this.request<HrLeaveRequest>(
      `/api/v1/businesses/${encodeURIComponent(businessId)}/hr/leave/${encodeURIComponent(requestId)}/reject`, 'POST', {}
    );
  }
  hrLeaveBalances(businessId: string, year?: number): Promise<HrLeaveBalance[]> {
    const query = year ? `?year=${year}` : '';
    return this.request<HrLeaveBalance[]>(
      `/api/v1/businesses/${encodeURIComponent(businessId)}/hr/leave/balances${query}`
    );
  }
  // C7 (3A-257): the public QR attendance surface — NO auth token
  // (employees have no login; the per-business token is the
  // capability). Uses requestPublic, never the signed-in request().
  attendancePage(token: string): Promise<AttendancePageData> {
    return this.requestPublic<AttendancePageData>(
      `/api/v1/attendance/${encodeURIComponent(token)}`
    );
  }
  attendanceCheckIn(token: string, employeeId: string): Promise<HrAttendanceRecord> {
    return this.requestPublic<HrAttendanceRecord>(
      `/api/v1/attendance/${encodeURIComponent(token)}/check-in`, 'POST', { employee_id: employeeId }
    );
  }
  attendanceLeaveRequest(token: string, body: {
    employee_id: string; leave_type: string; start_date: string; end_date: string; note?: string;
  }): Promise<HrLeaveRequest> {
    return this.requestPublic<HrLeaveRequest>(
      `/api/v1/attendance/${encodeURIComponent(token)}/leave-requests`, 'POST', body
    );
  }
  payPayroll(businessId: string, payrollId: string, confirmPeriod: string): Promise<EmployeePayrollRecord> {
    return this.request<EmployeePayrollRecord>(
      `/api/v1/businesses/${encodeURIComponent(businessId)}/payroll/${encodeURIComponent(payrollId)}/pay`, 'POST', { confirm_period: confirmPeriod }
    );
  }
  recordPayrollPayment(businessId: string, payrollId: string, amount: string): Promise<EmployeePayrollRecord> {
    return this.request<EmployeePayrollRecord>(
      `/api/v1/businesses/${encodeURIComponent(businessId)}/payroll/${encodeURIComponent(payrollId)}/payments`,
      'POST', { amount }
    );
  }
  transportEntitlements(businessId: string): Promise<TransportEntitlement[]> {
    return this.request<TransportEntitlement[]>(
      `/api/v1/businesses/${encodeURIComponent(businessId)}/transport-entitlements`
    );
  }
  confirmTransportEntitlement(businessId: string, invoiceId: string, period?: string): Promise<EmployeePayrollRecord & { invoice_id: string }> {
    return this.request<EmployeePayrollRecord & { invoice_id: string }>(
      `/api/v1/businesses/${encodeURIComponent(businessId)}/transport-entitlements/${encodeURIComponent(invoiceId)}/confirm`,
      'POST', period ? { period } : {}
    );
  }
  driverTrips(businessId: string, employeeId: string): Promise<DriverTripRow[]> {
    return this.request<DriverTripRow[]>(
      `/api/v1/businesses/${encodeURIComponent(businessId)}/employees/${encodeURIComponent(employeeId)}/driver-trips`, 'GET'
    );
  }
  dismissTransportEntitlement(businessId: string, invoiceId: string): Promise<{ invoice_id: string; status: string }> {
    return this.request<{ invoice_id: string; status: string }>(
      `/api/v1/businesses/${encodeURIComponent(businessId)}/transport-entitlements/${encodeURIComponent(invoiceId)}/dismiss`,
      'POST', {}
    );
  }
  createExpense(businessId: string, body: {
    category: string; description: string; amount: string; currency_code: string;
    incurred_at: string; vendor_name?: string; reference?: string;
  }): Promise<Expense> {
    return this.request<Expense>(`/api/v1/businesses/${encodeURIComponent(businessId)}/expenses`, 'POST', body);
  }
  payments(businessId: string, offset = 0, limit = 100): Promise<Payment[]> {
    const query = offset > 0 ? `?limit=${limit}&offset=${offset}` : `?limit=${limit}`;
    return this.request<Payment[]>(`/api/v1/businesses/${encodeURIComponent(businessId)}/payments${query}`);
  }
  createPayment(businessId: string, body: {
    amount: string; currency_code: string; idempotency_key: string; customer_id: string;
    allocations?: Array<{ invoice_id: string; amount: string }>;
    method?: string; reference?: string;
  }): Promise<Payment> {
    return this.request<Payment>(`/api/v1/businesses/${encodeURIComponent(businessId)}/payments`, 'POST', body);
  }
  invoices(businessId: string, offset = 0, limit = 100): Promise<Invoice[]> {
    const query = offset > 0 ? `?limit=${limit}&offset=${offset}` : `?limit=${limit}`;
    return this.request<Invoice[]>(`/api/v1/businesses/${encodeURIComponent(businessId)}/invoices${query}`);
  }
  createInvoice(businessId: string, body: {
    invoice_number: string; currency_code: string; customer_id?: string; lines: InvoiceLineInput[];
    discount_rate?: number | string; tax_rate?: number | string; notes?: string | null;
    driver_employee_id?: string | null; transport_trips?: number | null;
    transport_from?: string | null; transport_to?: string | null;
  }): Promise<Invoice> {
    return this.request<Invoice>(`/api/v1/businesses/${encodeURIComponent(businessId)}/invoices`, 'POST', body);
  }
  createAndIssueInvoice(businessId: string, body: {
    invoice_number: string; currency_code: string; customer_id: string;
    lines: InvoiceLineInput[];
  }): Promise<Invoice> {
    return this.request<Invoice>(
      `/api/v1/businesses/${encodeURIComponent(businessId)}/invoices/issue`, 'POST', body
    );
  }
  issueInvoice(businessId: string, invoiceId: string): Promise<Invoice> {
    return this.request<Invoice>(
      `/api/v1/businesses/${encodeURIComponent(businessId)}/invoices/${encodeURIComponent(invoiceId)}/issue`, 'POST', {}
    );
  }
  invoiceDetail(businessId: string, invoiceId: string): Promise<InvoiceDetail> {
    return this.request<InvoiceDetail>(
      `/api/v1/businesses/${encodeURIComponent(businessId)}/invoices/${encodeURIComponent(invoiceId)}`
    );
  }
  salesReturns(businessId: string, status?: SalesReturn['status'], offset = 0, limit = 100): Promise<{ items: SalesReturn[]; limit: number; offset: number }> {
    const params = new URLSearchParams({ limit: String(limit), offset: String(offset) });
    if (status) params.set('status', status);
    return this.request<{ items: SalesReturn[]; limit: number; offset: number }>(
      `/api/v1/businesses/${encodeURIComponent(businessId)}/sales-returns?${params.toString()}`
    );
  }
  createSalesReturn(businessId: string, body: {
    invoice_id: string; reason?: string; lines: Array<{ invoice_line_id: string; quantity: string }>;
  }): Promise<SalesReturn> {
    return this.request<SalesReturn>(
      `/api/v1/businesses/${encodeURIComponent(businessId)}/sales-returns`, 'POST', body
    );
  }
  approveSalesReturn(businessId: string, returnId: string): Promise<Pick<SalesReturn, 'id' | 'invoice_id' | 'status' | 'total' | 'created_at'>> {
    return this.request<Pick<SalesReturn, 'id' | 'invoice_id' | 'status' | 'total' | 'created_at'>>(
      `/api/v1/businesses/${encodeURIComponent(businessId)}/sales-returns/${encodeURIComponent(returnId)}/approve`,
      'POST', {}
    );
  }
  creditNotes(businessId: string, offset = 0, limit = 100): Promise<{ items: CreditNote[]; limit: number; offset: number }> {
    const params = new URLSearchParams({ limit: String(limit), offset: String(offset) });
    return this.request<{ items: CreditNote[]; limit: number; offset: number }>(
      `/api/v1/businesses/${encodeURIComponent(businessId)}/credit-notes?${params.toString()}`
    );
  }
  issueCreditNote(businessId: string, returnId: string): Promise<CreditNote> {
    return this.request<CreditNote>(
      `/api/v1/businesses/${encodeURIComponent(businessId)}/sales-returns/${encodeURIComponent(returnId)}/credit-note`,
      'POST', {}
    );
  }
  updateDraftInvoice(businessId: string, invoiceId: string, body: {
    invoice_number: string; currency_code: string; customer_id?: string; lines: InvoiceLineInput[];
    discount_rate?: number | string; tax_rate?: number | string; notes?: string | null;
    driver_employee_id?: string | null; transport_trips?: number | null;
    transport_from?: string | null; transport_to?: string | null;
  }): Promise<Invoice> {
    return this.request<Invoice>(
      `/api/v1/businesses/${encodeURIComponent(businessId)}/invoices/${encodeURIComponent(invoiceId)}`, 'PATCH', body
    );
  }
  voidInvoice(businessId: string, invoiceId: string, reason: string): Promise<Invoice> {
    return this.request<Invoice>(
      `/api/v1/businesses/${encodeURIComponent(businessId)}/invoices/${encodeURIComponent(invoiceId)}/void`,
      'POST', { reason }
    );
  }
  duplicateInvoice(businessId: string, invoiceId: string): Promise<Invoice> {
    return this.request<Invoice>(
      `/api/v1/businesses/${encodeURIComponent(businessId)}/invoices/${encodeURIComponent(invoiceId)}/duplicate`,
      'POST', {}
    );
  }
  // 3A-923 C4: customer orders — a pre-invoice document (see the
  // CustomerOrder interface). The server prices every line from the
  // catalogue; the client never sends a unit price for product lines.
  customerOrders(businessId: string, offset = 0, limit = 100): Promise<CustomerOrder[]> {
    const query = offset > 0 ? `?limit=${limit}&offset=${offset}` : `?limit=${limit}`;
    return this.request<CustomerOrder[]>(`/api/v1/businesses/${encodeURIComponent(businessId)}/orders${query}`);
  }
  createCustomerOrder(businessId: string, body: {
    order_number: string; currency_code: string; customer_id?: string; lines: InvoiceLineInput[];
    discount_rate?: number | string; tax_rate?: number | string; notes?: string | null;
    driver_employee_id?: string | null; transport_trips?: number | null;
    transport_from?: string | null; transport_to?: string | null;
  }): Promise<CustomerOrder> {
    return this.request<CustomerOrder>(`/api/v1/businesses/${encodeURIComponent(businessId)}/orders`, 'POST', body);
  }
  updateCustomerOrder(businessId: string, orderId: string, body: {
    order_number: string; currency_code: string; customer_id?: string; lines: InvoiceLineInput[];
    discount_rate?: number | string; tax_rate?: number | string; notes?: string | null;
    driver_employee_id?: string | null; transport_trips?: number | null;
    transport_from?: string | null; transport_to?: string | null;
  }): Promise<CustomerOrder> {
    return this.request<CustomerOrder>(
      `/api/v1/businesses/${encodeURIComponent(businessId)}/orders/${encodeURIComponent(orderId)}`, 'PATCH', body
    );
  }
  confirmCustomerOrder(businessId: string, orderId: string): Promise<CustomerOrder> {
    return this.request<CustomerOrder>(
      `/api/v1/businesses/${encodeURIComponent(businessId)}/orders/${encodeURIComponent(orderId)}/confirm`, 'POST', {}
    );
  }
  cancelCustomerOrder(businessId: string, orderId: string): Promise<CustomerOrder> {
    return this.request<CustomerOrder>(
      `/api/v1/businesses/${encodeURIComponent(businessId)}/orders/${encodeURIComponent(orderId)}/cancel`, 'POST', {}
    );
  }
  convertCustomerOrder(businessId: string, orderId: string): Promise<CustomerOrder> {
    return this.request<CustomerOrder>(
      `/api/v1/businesses/${encodeURIComponent(businessId)}/orders/${encodeURIComponent(orderId)}/convert`, 'POST', {}
    );
  }
  // 3A-255 C5: inventory count sessions, transfers, low stock. The
  // server computes every variance; the client only enters counted
  // quantities. Opening / counting / closing and transfers are
  // owner-only on the server; reads are member-level.
  openCountSession(businessId: string, body: { note?: string | null }): Promise<StockCountSession> {
    return this.request<StockCountSession>(`/api/v1/businesses/${encodeURIComponent(businessId)}/count-sessions`, 'POST', body);
  }
  countSessions(businessId: string, offset = 0, limit = 100): Promise<StockCountSession[]> {
    const query = offset > 0 ? `?limit=${limit}&offset=${offset}` : `?limit=${limit}`;
    return this.request<StockCountSession[]>(`/api/v1/businesses/${encodeURIComponent(businessId)}/count-sessions${query}`);
  }
  countSession(businessId: string, sessionId: string): Promise<StockCountSession> {
    return this.request<StockCountSession>(`/api/v1/businesses/${encodeURIComponent(businessId)}/count-sessions/${encodeURIComponent(sessionId)}`);
  }
  recordCounts(businessId: string, sessionId: string, body: {
    counts: Array<{ product_id: string; counted_quantity: string; reason?: string | null }>;
  }): Promise<StockCountSession> {
    return this.request<StockCountSession>(
      `/api/v1/businesses/${encodeURIComponent(businessId)}/count-sessions/${encodeURIComponent(sessionId)}/count`, 'POST', body);
  }
  closeCountSession(businessId: string, sessionId: string): Promise<StockCountSession> {
    return this.request<StockCountSession>(
      `/api/v1/businesses/${encodeURIComponent(businessId)}/count-sessions/${encodeURIComponent(sessionId)}/close`, 'POST', {});
  }
  createTransfer(businessId: string, body: {
    product_id: string; quantity: string; from_name: string; to_name: string; reason?: string | null;
  }): Promise<StockTransfer> {
    return this.request<StockTransfer>(`/api/v1/businesses/${encodeURIComponent(businessId)}/transfers`, 'POST', body);
  }
  transfers(businessId: string, offset = 0, limit = 100): Promise<StockTransfer[]> {
    const query = offset > 0 ? `?limit=${limit}&offset=${offset}` : `?limit=${limit}`;
    return this.request<StockTransfer[]>(`/api/v1/businesses/${encodeURIComponent(businessId)}/transfers${query}`);
  }
  lowStock(businessId: string): Promise<LowStockItem[]> {
    return this.request<LowStockItem[]>(`/api/v1/businesses/${encodeURIComponent(businessId)}/low-stock`);
  }
  auditEvents(businessId: string, filters: { limit?: number; offset?: number; action?: string; target_type?: string; actor_subject?: string; start_at?: string; end_at?: string }): Promise<AuditEventPage> {
    const params = new URLSearchParams();
    for (const [key, value] of Object.entries(filters)) {
      if (value !== undefined && value !== '') params.set(key, String(value));
    }
    return this.request<AuditEventPage>(`/api/v1/businesses/${encodeURIComponent(businessId)}/audit-events?${params.toString()}`);
  }

  // 3A-958 D1: the business-level audit export mirrors the list
  // endpoint's filters; the server caps rows and reports truncation.
  auditEventsCsv(businessId: string, filters: { action?: string; target_type?: string; actor_subject?: string; start_at?: string; end_at?: string; limit?: number } = {}): Promise<{ blob: Blob; truncated: boolean; rowCount: number }> {
    const params = new URLSearchParams();
    for (const [key, value] of Object.entries(filters)) {
      if (value !== undefined && value !== '') params.set(key, String(value));
    }
    return this.requestBlob(`/api/v1/businesses/${encodeURIComponent(businessId)}/audit-events/export.csv?${params.toString()}`).then(({ blob, response }) => ({
      blob,
      truncated: response.headers.get('X-Export-Truncated') === 'true',
      rowCount: Number(response.headers.get('X-Export-Row-Count') || 0)
    }));
  }

  customerStatement(
    businessId: string,
    customerId: string,
    offset = 0,
    fromDate?: string,
    toDate?: string,
  ): Promise<CustomerStatement> {
    const params = new URLSearchParams({ limit: '50', offset: String(offset) });
    if (fromDate) params.set('from_date', fromDate);
    if (toDate) params.set('to_date', toDate);
    return this.request<CustomerStatement>(`/api/v1/businesses/${encodeURIComponent(businessId)}/customers/${encodeURIComponent(customerId)}/statement?${params.toString()}`);
  }

  taxSummary(businessId: string, startDate?: string, endDate?: string): Promise<TaxSummaryReport> {
    const params = new URLSearchParams();
    if (startDate) params.set('start_date', startDate);
    if (endDate) params.set('end_date', endDate);
    const query = params.toString();
    return this.request<TaxSummaryReport>('/api/v1/businesses/' + encodeURIComponent(businessId) + '/reports/tax-summary' + (query ? '?' + query : ''));
  }

  notifications(businessId: string): Promise<NotificationRecord[]> {
    return this.request<NotificationRecord[]>('/api/v1/businesses/' + encodeURIComponent(businessId) + '/notifications?limit=100');
  }
  createNotification(businessId: string, body: { kind: string; title: string; body: string; deduplication_key: string; scheduled_at?: string }): Promise<NotificationRecord> {
    return this.request<NotificationRecord>('/api/v1/businesses/' + encodeURIComponent(businessId) + '/notifications', 'POST', body);
  }

  // 3A-256 C6: scheduled summaries — lazy generation, list, detail,
  // read-all and CSV download (all member-level; see summaries_api.py).
  summaries(businessId: string): Promise<ScheduledSummary[]> {
    return this.request<ScheduledSummary[]>('/api/v1/businesses/' + encodeURIComponent(businessId) + '/summaries');
  }
  summary(businessId: string, summaryId: string): Promise<ScheduledSummary> {
    return this.request<ScheduledSummary>('/api/v1/businesses/' + encodeURIComponent(businessId) + '/summaries/' + encodeURIComponent(summaryId));
  }
  generateSummary(businessId: string): Promise<GenerateSummaryResult> {
    return this.request<GenerateSummaryResult>('/api/v1/businesses/' + encodeURIComponent(businessId) + '/summaries/generate', 'POST', {});
  }
  markSummariesRead(businessId: string): Promise<{ marked: number }> {
    return this.request<{ marked: number }>('/api/v1/businesses/' + encodeURIComponent(businessId) + '/summaries/read-all', 'POST', {});
  }
  downloadSummaryCsv(businessId: string, summaryId: string): Promise<Blob> {
    return this.requestBlob('/api/v1/businesses/' + encodeURIComponent(businessId) + '/summaries/' + encodeURIComponent(summaryId) + '.csv').then(({ blob }) => blob);
  }

  suppliers(businessId: string): Promise<Supplier[]> {
    return this.request<Supplier[]>('/api/v1/businesses/' + encodeURIComponent(businessId) + '/suppliers?limit=100');
  }
  createSupplier(businessId: string, body: { name: string; email?: string; phone?: string; address?: string }): Promise<Supplier> {
    return this.request<Supplier>('/api/v1/businesses/' + encodeURIComponent(businessId) + '/suppliers', 'POST', body);
  }
  purchaseOrders(businessId: string): Promise<PurchaseOrder[]> {
    return this.request<PurchaseOrder[]>('/api/v1/businesses/' + encodeURIComponent(businessId) + '/purchase-orders?limit=100');
  }
  purchaseOrderDetail(businessId: string, orderId: string): Promise<PurchaseOrderDetail> {
    return this.request<PurchaseOrderDetail>(
      '/api/v1/businesses/' + encodeURIComponent(businessId) + '/purchase-orders/' + encodeURIComponent(orderId)
    );
  }
  createPurchaseOrder(businessId: string, body: PurchaseOrderInput): Promise<PurchaseOrder> {
    return this.request<PurchaseOrder>('/api/v1/businesses/' + encodeURIComponent(businessId) + '/purchase-orders', 'POST', body);
  }
  updatePurchaseOrder(businessId: string, orderId: string, body: PurchaseOrderInput): Promise<PurchaseOrder> {
    return this.request<PurchaseOrder>(
      '/api/v1/businesses/' + encodeURIComponent(businessId) + '/purchase-orders/' + encodeURIComponent(orderId),
      'PUT',
      body,
    );
  }
  cancelPurchaseOrder(businessId: string, orderId: string): Promise<Pick<PurchaseOrder, 'id' | 'order_number' | 'status' | 'currency_code' | 'total'>> {
    return this.request(
      '/api/v1/businesses/' + encodeURIComponent(businessId) + '/purchase-orders/' + encodeURIComponent(orderId) + '/cancel',
      'POST',
    );
  }
  duplicatePurchaseOrder(businessId: string, orderId: string): Promise<Omit<PurchaseOrder, 'lines'>> {
    return this.request<Omit<PurchaseOrder, 'lines'>>(
      '/api/v1/businesses/' + encodeURIComponent(businessId) + '/purchase-orders/' + encodeURIComponent(orderId) + '/duplicate',
      'POST',
    );
  }
  purchaseOrderReceipts(businessId: string, orderId: string, offset = 0, limit = 50): Promise<PurchaseOrderPage<PurchaseOrderReceipt>> {
    const params = new URLSearchParams({ limit: String(Math.min(200, Math.max(1, limit))), offset: String(Math.max(0, offset)) });
    return this.request<PurchaseOrderPage<PurchaseOrderReceipt>>(
      '/api/v1/businesses/' + encodeURIComponent(businessId) + '/purchase-orders/' + encodeURIComponent(orderId) + '/receipts?' + params.toString()
    );
  }
  purchaseOrderActivity(businessId: string, orderId: string, offset = 0, limit = 50): Promise<PurchaseOrderPage<PurchaseOrderActivity>> {
    const params = new URLSearchParams({ limit: String(Math.min(200, Math.max(1, limit))), offset: String(Math.max(0, offset)) });
    return this.request<PurchaseOrderPage<PurchaseOrderActivity>>(
      '/api/v1/businesses/' + encodeURIComponent(businessId) + '/purchase-orders/' + encodeURIComponent(orderId) + '/activity?' + params.toString()
    );
  }
  approvePurchaseOrder(businessId: string, orderId: string): Promise<Omit<PurchaseOrder, 'lines'>> {
    return this.request<Omit<PurchaseOrder, 'lines'>>(
      '/api/v1/businesses/' + encodeURIComponent(businessId) + '/purchase-orders/' + encodeURIComponent(orderId) + '/approve',
      'POST'
    );
  }
  private receiptOperationKey(businessId: string, orderId: string, lines: Array<{ line_id: string; quantity: string }>): string {
    const storageKey = 'aiba:receipt:' + businessId + ':' + orderId;
    const fingerprint = JSON.stringify([...lines]
      .map(line => ({ line_id: line.line_id, quantity: String(line.quantity).trim() }))
      .sort((left, right) => left.line_id.localeCompare(right.line_id) || left.quantity.localeCompare(right.quantity)));
    let saved = this.pendingReceiptKeys.get(storageKey);
    try {
      const raw = sessionStorage.getItem(storageKey);
      if (raw) {
        const parsed = JSON.parse(raw) as { fingerprint?: unknown; key?: unknown };
        if (typeof parsed.fingerprint === 'string' && typeof parsed.key === 'string') {
          saved = { fingerprint: parsed.fingerprint, key: parsed.key };
        }
      }
    } catch { /* session storage may be unavailable; keep the in-memory retry key */ }
    if (saved?.fingerprint === fingerprint) return saved.key;

    const bytes = new Uint8Array(16);
    crypto.getRandomValues(bytes);
    bytes[6] = (bytes[6] & 0x0f) | 0x40;
    bytes[8] = (bytes[8] & 0x3f) | 0x80;
    const hex = [...bytes].map(value => value.toString(16).padStart(2, '0')).join('');
    const key = hex.slice(0, 8) + '-' + hex.slice(8, 12) + '-' + hex.slice(12, 16) + '-' + hex.slice(16, 20) + '-' + hex.slice(20);
    const next = { fingerprint, key };
    this.pendingReceiptKeys.set(storageKey, next);
    try { sessionStorage.setItem(storageKey, JSON.stringify(next)); } catch { /* in-memory retry key remains available */ }
    return key;
  }

  receivePurchaseOrder(businessId: string, orderId: string, lines: Array<{ line_id: string; quantity: string }>): Promise<PurchaseOrder> {
    const storageKey = 'aiba:receipt:' + businessId + ':' + orderId;
    const idempotencyKey = this.receiptOperationKey(businessId, orderId, lines);
    return this.request<PurchaseOrder>(
      '/api/v1/businesses/' + encodeURIComponent(businessId) + '/purchase-orders/' + encodeURIComponent(orderId) + '/receive',
      'POST',
      { lines },
      { 'Idempotency-Key': idempotencyKey },
    ).then(result => {
      this.pendingReceiptKeys.delete(storageKey);
      try { sessionStorage.removeItem(storageKey); } catch { /* session storage may be unavailable */ }
      return result;
    });
  }
  recurringSchedules(businessId: string): Promise<RecurringInvoiceSchedule[]> {
    return this.request<RecurringInvoiceSchedule[]>('/api/v1/businesses/' + encodeURIComponent(businessId) + '/recurring-invoices?limit=100');
  }
  createRecurringSchedule(businessId: string, body: { customer_id?: string | null; interval_days: number; timezone: string; next_run_at: string }): Promise<RecurringInvoiceSchedule> {
    return this.request<RecurringInvoiceSchedule>('/api/v1/businesses/' + encodeURIComponent(businessId) + '/recurring-invoices', 'POST', body);
  }

  dataIntegrity(businessId: string, offset = 0): Promise<DataIntegrityReport> {
    const params = new URLSearchParams({ limit: '50', offset: String(offset) });
    return this.request<DataIntegrityReport>(
      '/api/v1/businesses/' + encodeURIComponent(businessId) + '/reports/data-integrity?' + params.toString()
    );
  }
  chat(businessId: string, message: string, history: Array<{ role: 'user' | 'assistant'; content: string }>, conversationId?: string): Promise<ChatReply> {
    const body: { message: string; history: Array<{ role: 'user' | 'assistant'; content: string }>; conversation_id?: string } = { message, history };
    if (conversationId) body.conversation_id = conversationId;
    return this.request<ChatReply>(
      `/api/v1/businesses/${encodeURIComponent(businessId)}/assistant/chat`, 'POST', body
    );
  }
  // Slice 4 — assistant persistence, morning brief, conversation settings.
  getBrief(businessId: string): Promise<AssistantBrief> {
    return this.request<AssistantBrief>(
      `/api/v1/businesses/${encodeURIComponent(businessId)}/assistant/brief`
    );
  }
  listConversations(businessId: string): Promise<AssistantConversationSummary[]> {
    return this.request<AssistantConversationSummary[]>(
      `/api/v1/businesses/${encodeURIComponent(businessId)}/assistant/conversations`
    );
  }
  createConversation(businessId: string, title?: string): Promise<AssistantConversationSummary> {
    return this.request<AssistantConversationSummary>(
      `/api/v1/businesses/${encodeURIComponent(businessId)}/assistant/conversations`, 'POST', { title: title ?? null }
    );
  }
  getConversation(businessId: string, conversationId: string): Promise<AssistantConversationDetail> {
    return this.request<AssistantConversationDetail>(
      `/api/v1/businesses/${encodeURIComponent(businessId)}/assistant/conversations/${encodeURIComponent(conversationId)}`
    );
  }
  listSettings(businessId: string): Promise<BusinessSettingItem[]> {
    return this.request<BusinessSettingItem[]>(
      `/api/v1/businesses/${encodeURIComponent(businessId)}/settings`
    );
  }
  // D7: the resolved feature states for this business — the single
  // source of truth for what the UI renders (tier defaults +
  // per-business overrides + the per-flag kill switch).
  features(businessId: string): Promise<BusinessFeatures> {
    return this.request<BusinessFeatures>(
      `/api/v1/businesses/${encodeURIComponent(businessId)}/features`
    );
  }
  // Assistant execution (Slice 2): proposals, approvals, opt-outs.
  private assistantBase(businessId: string): string {
    return `/api/v1/businesses/${encodeURIComponent(businessId)}/assistant`;
  }
  createProposal(businessId: string, action: string, payload: Record<string, unknown>): Promise<AssistantProposalView> {
    return this.request<AssistantProposalView>(
      `${this.assistantBase(businessId)}/proposals`, 'POST', { action, payload }
    );
  }
  getProposal(businessId: string, proposalId: string): Promise<AssistantProposalView> {
    return this.request<AssistantProposalView>(
      `${this.assistantBase(businessId)}/proposals/${encodeURIComponent(proposalId)}`
    );
  }
  approveProposal(businessId: string, proposalId: string, payloadHash: string): Promise<AssistantProposalView> {
    return this.request<AssistantProposalView>(
      `${this.assistantBase(businessId)}/proposals/${encodeURIComponent(proposalId)}/approve`, 'POST', { payload_hash: payloadHash }
    );
  }
  executeProposal(businessId: string, proposalId: string): Promise<AssistantProposalView & { result: AssistantExecutionResult }> {
    return this.request<AssistantProposalView & { result: AssistantExecutionResult }>(
      `${this.assistantBase(businessId)}/proposals/${encodeURIComponent(proposalId)}/execute`, 'POST', {}
    );
  }
  cancelProposal(businessId: string, proposalId: string): Promise<AssistantProposalView> {
    return this.request<AssistantProposalView>(
      `${this.assistantBase(businessId)}/proposals/${encodeURIComponent(proposalId)}/cancel`, 'POST', {}
    );
  }
  createOptOut(businessId: string, action: string): Promise<AssistantOptOut> {
    return this.request<AssistantOptOut>(
      `${this.assistantBase(businessId)}/confirmation-opt-outs`, 'POST', { action }
    );
  }
  deleteOptOut(businessId: string, action: string): Promise<void> {
    return this.request<void>(
      `${this.assistantBase(businessId)}/confirmation-opt-outs/${encodeURIComponent(action)}`, 'DELETE'
    );
  }
  listOptOuts(businessId: string): Promise<AssistantOptOut[]> {
    return this.request<AssistantOptOut[]>(`${this.assistantBase(businessId)}/confirmation-opt-outs`);
  }

  // WhatsApp channel (W-foundation): linking is managed from the app
  // only — create a 10-minute code, list the caller's links (numbers
  // masked server-side), revoke a link.
  createWhatsappLinkCode(businessId: string): Promise<AssistantWhatsappLinkCode> {
    return this.request<AssistantWhatsappLinkCode>(
      `${this.assistantBase(businessId)}/whatsapp/link-codes`, 'POST', {}
    );
  }
  listWhatsappLinks(businessId: string): Promise<AssistantWhatsappLink[]> {
    return this.request<AssistantWhatsappLink[]>(`${this.assistantBase(businessId)}/whatsapp/links`);
  }
  getWhatsappStatus(businessId: string): Promise<AssistantWhatsappStatus> {
    return this.request<AssistantWhatsappStatus>(`${this.assistantBase(businessId)}/whatsapp/status`);
  }
  revokeWhatsappLink(businessId: string, linkId: string): Promise<void> {
    return this.request<void>(
      `${this.assistantBase(businessId)}/whatsapp/links/${encodeURIComponent(linkId)}`, 'DELETE'
    );
  }

  // Conversational setup (B7): the user applies a setting suggestion
  // themselves, through the existing owner-only settings endpoints.
  updateSetting(businessId: string, key: string, value: string): Promise<{ setting_key: string; setting_value: string }> {
    return this.request<{ setting_key: string; setting_value: string }>(
      `/api/v1/businesses/${encodeURIComponent(businessId)}/settings/${encodeURIComponent(key)}`, 'PUT', { setting_value: value }
    );
  }
  deleteSetting(businessId: string, key: string): Promise<void> {
    return this.request<void>(
      `/api/v1/businesses/${encodeURIComponent(businessId)}/settings/${encodeURIComponent(key)}`, 'DELETE'
    );
  }

  // 3A-961 D5 — customer BYOK keys (owner-only): add/rotate/revoke/
  // verify a provider key, toggle the byok.enabled master switch,
  // list the model behind each tier. The key is sent once on add or
  // rotate and never comes back — list/detail carry fingerprint +
  // last 4 chars only.
  listByokKeys(businessId: string): Promise<ByokKeyView[]> {
    return this.request<ByokKeyView[]>(
      `/api/v1/businesses/${encodeURIComponent(businessId)}/byok-keys`
    );
  }
  listByokModelTiers(businessId: string): Promise<ByokModelTier[]> {
    return this.request<ByokModelTier[]>(
      `/api/v1/businesses/${encodeURIComponent(businessId)}/byok-keys/model-tiers`
    );
  }
  toggleByok(businessId: string, enabled: boolean): Promise<ByokToggleResult> {
    return this.request<ByokToggleResult>(
      `/api/v1/businesses/${encodeURIComponent(businessId)}/byok-keys/toggle`, 'POST', { enabled }
    );
  }
  addByokKey(businessId: string, provider: string, apiKey: string): Promise<ByokKeyView> {
    return this.request<ByokKeyView>(
      `/api/v1/businesses/${encodeURIComponent(businessId)}/byok-keys`, 'POST', { provider, key: apiKey }
    );
  }
  rotateByokKey(businessId: string, keyId: string, apiKey: string): Promise<ByokKeyView> {
    return this.request<ByokKeyView>(
      `/api/v1/businesses/${encodeURIComponent(businessId)}/byok-keys/${encodeURIComponent(keyId)}/rotate`, 'POST', { key: apiKey }
    );
  }
  revokeByokKey(businessId: string, keyId: string): Promise<ByokKeyView> {
    return this.request<ByokKeyView>(
      `/api/v1/businesses/${encodeURIComponent(businessId)}/byok-keys/${encodeURIComponent(keyId)}/revoke`, 'POST', {}
    );
  }
  verifyByokKey(businessId: string, keyId: string): Promise<ByokKeyVerifyResult> {
    return this.request<ByokKeyVerifyResult>(
      `/api/v1/businesses/${encodeURIComponent(businessId)}/byok-keys/${encodeURIComponent(keyId)}/verify`, 'POST', {}
    );
  }
  // Wave A DRN-015 — durable-run approval surface (the approval
  // mechanism stays the existing API; these are the list + approve
  // calls the assistant settings panel rides on).
  listDurableRuns(businessId: string): Promise<DurableRunView[]> {
    return this.request<DurableRunView[]>(
      `/api/v1/businesses/${encodeURIComponent(businessId)}/durable-runs`
    );
  }
  approveDurableRun(businessId: string, runId: string, decision: 'approved' | 'changes'): Promise<DurableRunView> {
    return this.request<DurableRunView>(
      `/api/v1/businesses/${encodeURIComponent(businessId)}/durable-runs/${encodeURIComponent(runId)}/approve`, 'POST', { decision }
    );
  }
}
