type TranslationKeyMap = Readonly<Record<string, string>>;

const AUDIT_ACTION_KEYS: TranslationKeyMap = {
  "invoice.issued": "audit.actions.m_1dgwo7k",
  "invoice.created": "audit.actions.m_s89hy1",
  "invoice.draft_updated": "audit.actions.m_1h1mtay",
  "invoice.voided": "audit.actions.m_1b7zju0",
  "payment.recorded": "audit.actions.m_1fzpn4c",
  "expense.created": "audit.actions.m_1eswv36",
  "customer.created": "audit.actions.m_7ayrnh",
  "product.created": "audit.actions.m_w0ko2p",
  "stock.movement_recorded": "audit.actions.m_1jl8qoq",
  "supplier.created": "audit.actions.m_n1vp0a",
  "customer.updated": "audit.actions.m_1j81wf0",
  "customer.deactivated": "audit.actions.m_11zlj4h",
  "product.updated": "audit.actions.m_bu5930",
  "product.deactivated": "audit.actions.m_8y4ee1",
  "purchase_order.created": "audit.actions.m_1ghnskj",
  "purchase_order.approved": "audit.actions.m_xyjlem",
  "purchase_order.received": "audit.actions.m_5cn0in",
  "sales_return.created": "audit.actions.m_6u7t2s",
  "sales_return.approved": "audit.actions.m_kb0bxp",
  "recurring_invoice_schedule.created": "audit.actions.m_xaohcb",
  "data_import.completed": "audit.actions.m_rs4k6j",
  "pricing_rule.created": "audit.actions.m_yytv5x",
  "notification.queued": "audit.actions.m_13n1z3d",
  "membership.role_changed": "audit.actions.m_l1k3nf",
  "membership.removed": "audit.actions.m_1tlmi9r",
  "employee.created": "audit.actions.m_5gb65j",
  "employee.updated": "audit.actions.m_s6fn06",
  "payroll.created": "audit.actions.m_9py368",
  "payroll.updated": "audit.actions.m_fwgers",
  "payroll.approved": "audit.actions.m_471o6f",
  "payroll.paid": "audit.actions.m_a3700r",
  "setting.created": "audit.actions.m_fcyscwa",
  "setting.updated": "audit.actions.m_3ayfbuy",
  "setting.deleted": "audit.actions.m_7kq2x9v",
  "cashbox.opened": "audit.actions.m_c3b1a01",
  "cashbox.deposit": "audit.actions.m_c3b1a02",
  "cashbox.withdrawal": "audit.actions.m_c3b1a03",
  "cashbox.closed": "audit.actions.m_c3b1a04",
  "department.created": "audit.actions.m_c8d101",
  "department.updated": "audit.actions.m_c8d102",
  "org_team.created": "audit.actions.m_c8d103",
  "org_team.updated": "audit.actions.m_c8d104",
  "employee.assigned": "audit.actions.m_c8d105",
  "membership.assigned": "audit.actions.m_c8d106",
  "invoice.bulk_voided": "audit.actions.m_c8b201",
  "purchase_order.bulk_cancelled": "audit.actions.m_c8b202",
  "customer.bulk_deactivated": "audit.actions.m_c8b203",
  "product.bulk_deactivated": "audit.actions.m_c8b204",
  "business.deleted": "audit.actions.m_j0lw40",
  "business.exported": "audit.actions.m_jlt81r",
  "account.deleted": "audit.actions.m_8lnrmq",
  "platform.business.activated": "audit.actions.m_1yeuyii",
  "platform.business.deactivated": "audit.actions.m_19x7oma",
  "platform.user_role.granted": "audit.actions.m_1g5x0l2",
  "platform.user_role.revoked": "audit.actions.m_1a0g454",
  // 3A-958 D1: actions the trail actually writes (C4 orders, C5 count
  // sessions and transfers, C6 summaries, payroll payments, transport
  // entitlements, membership invitations, assistant executions) that
  // had no label, so the log showed the raw English action name.
  "order.created": "audit.actions.m_d1a01",
  "order.updated": "audit.actions.m_d1a02",
  "order.confirmed": "audit.actions.m_d1a03",
  "order.cancelled": "audit.actions.m_d1a04",
  "order.converted": "audit.actions.m_d1a05",
  "stock.count_opened": "audit.actions.m_d1a06",
  "stock.counted": "audit.actions.m_d1a07",
  "stock.count_closed": "audit.actions.m_d1a08",
  "stock.transfer_recorded": "audit.actions.m_d1a09",
  "purchase_order.cancelled": "audit.actions.m_d1a10",
  "purchase_order.updated": "audit.actions.m_d1a11",
  "credit_note.issued": "audit.actions.m_d1a12",
  "membership.invitation_created": "audit.actions.m_d1a13",
  "membership.invitation_accepted": "audit.actions.m_d1a14",
  "membership.invitation_revoked": "audit.actions.m_d1a15",
  "product.reorder_point_set": "audit.actions.m_d1a16",
  "payroll.payment_recorded": "audit.actions.m_d1a17",
  "transport.entitlement_confirmed": "audit.actions.m_d1a18",
  "transport.entitlement_dismissed": "audit.actions.m_d1a19",
  "summary.generated": "audit.actions.m_d1a20",
  "summary.read": "audit.actions.m_d1a21",
  "assistant.action_executed": "audit.actions.m_d1a22",
  "assistant.opt_out_created": "audit.actions.m_d1a23",
  "assistant.opt_out_deleted": "audit.actions.m_d1a24",
  // 3A-257 C7: HR lifecycle actions + the T51 self-approval.
  "hr.shift_updated": "audit.actions.m_c7a01",
  "hr.attendance_registered": "audit.actions.m_c7a02",
  "hr.attendance_approved": "audit.actions.m_c7a03",
  "hr.attendance_rejected": "audit.actions.m_c7a04",
  "hr.absence_recorded": "audit.actions.m_c7a05",
  "hr.attendance_link_rotated": "audit.actions.m_c7a06",
  "hr.leave_recorded": "audit.actions.m_c7a07",
  "hr.leave_requested": "audit.actions.m_c7a08",
  "hr.leave_approved": "audit.actions.m_c7a09",
  "hr.leave_rejected": "audit.actions.m_c7a10",
  "payroll.self_approved": "audit.actions.m_c7a11",
  "mcp.tool_called": "audit.actions.m_d4a01",
  "business.switched": "audit.actions.m_d6a01",
  "rate_limit.exceeded": "audit.actions.m_d6a02"
};

const AUDIT_TARGET_KEYS: TranslationKeyMap = {
  "invoice": "audit.targets.m_1nfhuv2",
  "payment": "audit.targets.m_p9fxzd",
  "expense": "audit.targets.m_q7obp1",
  "customer": "audit.targets.m_1uow5er",
  "product": "audit.targets.m_13rez2z",
  "supplier": "audit.targets.m_1ec9f70",
  "stock_movement": "audit.targets.m_1yixbf5",
  "purchase_order": "audit.targets.m_zu2vq6",
  "sales_return": "audit.targets.m_1b010yp",
  "recurring_invoice_schedule": "audit.targets.m_3pds34",
  "import_job": "audit.targets.m_g2eok7",
  "pricing_rule": "audit.targets.m_9ckn2u",
  "business": "audit.targets.m_1evo6p1",
  "business_setting": "audit.targets.m_aqfwqav",
  "cashbox_entry": "audit.targets.m_c3b1a05",
  "cashbox_closing": "audit.targets.m_c3b1a06",
  "department": "audit.targets.m_c8d107",
  "team": "audit.targets.m_c8d108",
  "notification": "audit.targets.m_1cj9t7u",
  "business_membership": "audit.targets.m_1ygj3zy",
  "membership": "audit.targets.m_5zgvw5",
  "employee": "audit.targets.m_13tf6tx",
  "payroll": "audit.targets.m_xby7uc",
  // 3A-958 D1: targets the trail actually writes that had no label.
  "business_invitation": "audit.targets.m_d1t01",
  "stock_transfer": "audit.targets.m_d1t02",
  "stock_count_session": "audit.targets.m_d1t03",
  "customer_order": "audit.targets.m_d1t04",
  "credit_note": "audit.targets.m_d1t05",
  "assistant_confirmation_opt_out": "audit.targets.m_d1t06",
  // 3A-257 C7: HR targets.
  "attendance_record": "audit.targets.m_c7t01",
  "leave_request": "audit.targets.m_c7t02",
  "business_shift": "audit.targets.m_c7t03",
  "attendance_link": "audit.targets.m_c7t04"
};

export function auditActionLabel(action: string): string {
  return AUDIT_ACTION_KEYS[action] || action;
}

export function auditTargetLabel(target: string): string {
  return AUDIT_TARGET_KEYS[target] || target;
}

/** 3A-958 D1: the actor identity the log displays. `actor_subject` is
 * an opaque provider subject — often an email — and must never render
 * raw: the display name is the part before "@" (or the subject itself
 * when it has none), and the role comes from the business's own
 * memberships, resolved by the shell. */
export function auditActorShortName(subject: string | null | undefined): string {
  if (!subject) return '—';
  const localPart = subject.split('@')[0];
  return localPart || '—';
}
