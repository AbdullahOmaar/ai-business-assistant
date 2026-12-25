export type WorkspaceModuleTab =
  | 'overview' | 'customers' | 'products' | 'invoices' | 'payments' | 'expenses'
  | 'employees' | 'assistant' | 'reports' | 'taxes' | 'audit' | 'integrity'
  | 'release-guide' | 'platform-admin' | 'suppliers' | 'purchases' | 'recurring'
  | 'notifications' | 'health' | 'team';

const OWNER_ONLY_TABS = new Set<WorkspaceModuleTab>([
  'payments', 'employees', 'taxes', 'audit', 'integrity', 'health', 'team',
]);

export function canAccessWorkspaceTab(
  tab: WorkspaceModuleTab,
  role: string | null | undefined,
  platformAdminAvailable: boolean,
): boolean {
  if (OWNER_ONLY_TABS.has(tab)) return role === 'owner';
  if (tab === 'platform-admin') return platformAdminAvailable;
  return true;
}


const MOBILE_MORE_TABS = new Set<WorkspaceModuleTab>([
  'products', 'payments', 'expenses', 'employees', 'assistant', 'reports',
  'audit', 'platform-admin', 'release-guide', 'suppliers', 'purchases',
  'recurring', 'notifications', 'health', 'integrity', 'taxes', 'team',
]);

/** Whether the mobile More navigation item should be active for the current tab. */
export function isMobileMoreTab(tab: WorkspaceModuleTab): boolean {
  return MOBILE_MORE_TABS.has(tab);
}


/** Canonical client-side mapping from workspace destinations to server-resolved modules.
 * This controls presentation only; API/service entitlement checks remain authoritative.
 */
export type WorkspaceEntitlementKey = 'invoices' | 'inventory' | 'accounting' | 'catalog';
export type WorkspaceEntitlementSnapshot = {
  features?: Partial<Record<WorkspaceEntitlementKey, { enabled?: boolean } | undefined>>;
} | null | undefined;

const WORKSPACE_ENTITLEMENT_REQUIREMENTS: Partial<Record<WorkspaceModuleTab, readonly WorkspaceEntitlementKey[]>> = {
  invoices: ['invoices'],
  recurring: ['invoices'],
  products: ['catalog'],
  suppliers: ['catalog', 'inventory'],
  purchases: ['catalog', 'inventory'],
  payments: ['accounting', 'invoices'],
  expenses: ['accounting'],
  reports: ['accounting', 'invoices'],
  taxes: ['accounting', 'invoices'],
  integrity: ['accounting', 'invoices'],
};

/** Core workspace tabs stay available; governed modules fail closed until resolved ON. */
export function hasWorkspaceModuleEntitlement(
  tab: WorkspaceModuleTab,
  snapshot: WorkspaceEntitlementSnapshot,
): boolean {
  const required = WORKSPACE_ENTITLEMENT_REQUIREMENTS[tab] ?? [];
  if (required.length === 0) return true;
  if (!snapshot?.features) return false;
  return required.every(key => snapshot.features?.[key]?.enabled === true);
}

/** Exposed for table-driven coverage and future admin/catalogue consistency checks. */
export function workspaceEntitlementRequirements(
  tab: WorkspaceModuleTab,
): readonly WorkspaceEntitlementKey[] {
  return WORKSPACE_ENTITLEMENT_REQUIREMENTS[tab] ?? [];
}
