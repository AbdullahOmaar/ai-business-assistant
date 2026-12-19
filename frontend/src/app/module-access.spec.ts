import test from 'node:test';
import assert from 'node:assert/strict';
import { canAccessWorkspaceTab, isMobileMoreTab } from './module-access.ts';

test('workspace owners can access owner-only modules', () => {
  for (const tab of ['payments', 'employees', 'taxes', 'audit', 'integrity', 'health', 'team'] as const) {
    assert.equal(canAccessWorkspaceTab(tab, 'owner', false), true, tab);
  }
});

test('staff cannot access owner-only modules through direct navigation', () => {
  for (const tab of ['payments', 'employees', 'taxes', 'audit', 'integrity', 'health', 'team'] as const) {
    assert.equal(canAccessWorkspaceTab(tab, 'staff', true), false, tab);
  }
});

test('platform admin visibility follows the explicit availability flag', () => {
  assert.equal(canAccessWorkspaceTab('platform-admin', 'owner', false), false);
  assert.equal(canAccessWorkspaceTab('platform-admin', 'staff', false), false);
  assert.equal(canAccessWorkspaceTab('platform-admin', 'staff', true), true);
});

test('ordinary workspace modules remain available to staff', () => {
  for (const tab of ['overview', 'customers', 'products', 'invoices', 'expenses', 'assistant', 'reports', 'suppliers', 'purchases', 'recurring', 'notifications', 'release-guide'] as const) {
    assert.equal(canAccessWorkspaceTab(tab, 'staff', false), true, tab);
  }
});


test('mobile More active state covers every secondary tab and excludes primary tabs', () => {
  for (const tab of [
    'products', 'payments', 'expenses', 'employees', 'assistant', 'reports',
    'audit', 'platform-admin', 'release-guide', 'suppliers', 'purchases', 'team',
    'recurring', 'notifications', 'health', 'integrity', 'taxes',
  ] as const) {
    assert.equal(isMobileMoreTab(tab), true, tab);
  }
  for (const tab of ['overview', 'customers', 'invoices'] as const) {
    assert.equal(isMobileMoreTab(tab), false, tab);
  }
});


test('newly plan-governed modules fail closed until the server entitlement snapshot grants them', async () => {
  const { hasWorkspaceModuleEntitlement } = await import('./module-access.ts');
  const governed = ['invoices', 'recurring', 'products', 'suppliers', 'purchases', 'payments', 'expenses', 'reports', 'taxes', 'integrity'] as const;
  for (const tab of governed) {
    assert.equal(hasWorkspaceModuleEntitlement(tab, null), false, tab);
    assert.equal(hasWorkspaceModuleEntitlement(tab, { features: {} }), false, tab);
  }
  const allOff = { features: {
    invoices: { enabled: false }, inventory: { enabled: false }, accounting: { enabled: false }, catalog: { enabled: false },
  } };
  for (const tab of governed) assert.equal(hasWorkspaceModuleEntitlement(tab, allOff), false, tab);
});

test('module entitlements require every source module for aggregate workspaces', async () => {
  const { hasWorkspaceModuleEntitlement } = await import('./module-access.ts');
  const invoiceOnly = { features: { invoices: { enabled: true }, inventory: { enabled: false }, accounting: { enabled: false } } };
  const accountingAndInvoices = { features: { invoices: { enabled: true }, inventory: { enabled: false }, accounting: { enabled: true } } };
  assert.equal(hasWorkspaceModuleEntitlement('invoices', invoiceOnly), true);
  assert.equal(hasWorkspaceModuleEntitlement('payments', invoiceOnly), false);
  assert.equal(hasWorkspaceModuleEntitlement('reports', accountingAndInvoices), true);
  assert.equal(hasWorkspaceModuleEntitlement('products', accountingAndInvoices), false);
  const catalogOnly = { features: { catalog: { enabled: true }, inventory: { enabled: false } } };
  assert.equal(hasWorkspaceModuleEntitlement('products', catalogOnly), true);
  assert.equal(hasWorkspaceModuleEntitlement('products', { features: { inventory: { enabled: true } } }), false);
  const inventoryWithoutCatalog = { features: { catalog: { enabled: false }, inventory: { enabled: true } } };
  assert.equal(hasWorkspaceModuleEntitlement('suppliers', inventoryWithoutCatalog), false);
  assert.equal(hasWorkspaceModuleEntitlement('purchases', inventoryWithoutCatalog), false);
  const catalogAndInventory = { features: { catalog: { enabled: true }, inventory: { enabled: true } } };
  assert.equal(hasWorkspaceModuleEntitlement('suppliers', catalogAndInventory), true);
  assert.equal(hasWorkspaceModuleEntitlement('purchases', catalogAndInventory), true);
  assert.equal(hasWorkspaceModuleEntitlement('expenses', accountingAndInvoices), true);
});

test('core workspace entry points remain available when paid-module entitlements are unresolved or OFF', async () => {
  const { hasWorkspaceModuleEntitlement } = await import('./module-access.ts');
  for (const tab of ['overview', 'customers', 'assistant', 'employees', 'notifications', 'team', 'platform-admin'] as const) {
    assert.equal(hasWorkspaceModuleEntitlement(tab, null), true, tab);
    assert.equal(hasWorkspaceModuleEntitlement(tab, { features: {} }), true, tab);
  }
});
