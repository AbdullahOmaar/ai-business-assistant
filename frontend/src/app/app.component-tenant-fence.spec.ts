import assert from 'node:assert/strict';
import test from 'node:test';
import { readFileSync } from 'node:fs';
import {
  isCurrentTenantRequest,
  WorkspaceLoadGuard,
  type TenantRequestContext,
} from './workspace-load-guard.ts';

function deferred<T>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>(res => { resolve = res; });
  return { promise, resolve };
}

async function applyIfCurrent<T>(
  pending: Promise<T>,
  guard: WorkspaceLoadGuard,
  requestVersion: number,
  requested: TenantRequestContext,
  getCurrent: () => TenantRequestContext,
): Promise<T | null> {
  const value = await pending;
  return isCurrentTenantRequest(guard, requestVersion, requested, getCurrent()) ? value : null;
}

const ownerAuditContext: TenantRequestContext = {
  workspaceId: 'business-a',
  userId: 'uid-a',
  role: 'owner',
  signedIn: true,
};

test('rejects a delayed Audit result after UID changes inside the same workspace', async () => {
  const guard = new WorkspaceLoadGuard();
  const requestVersion = guard.begin();
  const pending = deferred<string>();
  let current = { ...ownerAuditContext, userId: 'uid-a' };

  const result = applyIfCurrent(pending.promise, guard, requestVersion, ownerAuditContext, () => current);
  current = { ...current, userId: 'uid-b' };
  pending.resolve('old audit data');

  assert.equal(await result, null);
});

test('rejects a delayed Audit result after OWNER access is revoked in the same workspace', async () => {
  const guard = new WorkspaceLoadGuard();
  const requestVersion = guard.begin();
  const pending = deferred<string>();
  let current = { ...ownerAuditContext };

  const result = applyIfCurrent(pending.promise, guard, requestVersion, ownerAuditContext, () => current);
  current = { ...current, role: 'staff' };
  pending.resolve('owner-only audit data');

  assert.equal(await result, null);
});

test('rejects a delayed Customer Statement result after selected customer changes', async () => {
  const guard = new WorkspaceLoadGuard();
  const requestVersion = guard.begin();
  const requested: TenantRequestContext = { ...ownerAuditContext, customerId: 'customer-a' };
  const pending = deferred<string>();
  let current: TenantRequestContext = { ...requested };

  const result = applyIfCurrent(pending.promise, guard, requestVersion, requested, () => current);
  current = { ...current, customerId: 'customer-b' };
  pending.resolve('statement for customer-a');

  assert.equal(await result, null);
});

test('rejects delayed tenant data after sign-out or workspace reset', async () => {
  const guard = new WorkspaceLoadGuard();
  const requestVersion = guard.begin();
  const pending = deferred<string>();
  let current: TenantRequestContext = { ...ownerAuditContext };

  const result = applyIfCurrent(pending.promise, guard, requestVersion, ownerAuditContext, () => current);
  current = { ...current, signedIn: false, userId: null };
  guard.invalidate();
  pending.resolve('private tenant data');

  assert.equal(await result, null);
});

test('accepts a delayed response only while identity, role, workspace, and customer context match', async () => {
  const guard = new WorkspaceLoadGuard();
  const requestVersion = guard.begin();
  const requested: TenantRequestContext = { ...ownerAuditContext, customerId: 'customer-a' };
  const current = { ...requested };

  assert.equal(isCurrentTenantRequest(guard, requestVersion, requested, current), true);
  assert.equal(isCurrentTenantRequest(guard, requestVersion, requested, { ...current, workspaceId: 'business-b' }), false);
  assert.equal(isCurrentTenantRequest(guard, requestVersion, requested, { ...current, signedIn: false }), false);
  assert.equal(isCurrentTenantRequest(guard, requestVersion, requested, { ...current, userId: null }), false);
});


const appComponentSource = readFileSync(new URL('./app.component.ts', import.meta.url), 'utf8');

test('workspace restoration never waits for optional platform-admin access', () => {
  const sequences = appComponentSource.match(/await this\.loadBusinesses\(\);\s*this\.startNonCriticalStartupRequests\(\);/g) || [];
  assert.equal(sequences.length, 4, 'startup, password sign-in, demo sign-in, and retry restore workspaces independently');
  assert.doesNotMatch(appComponentSource, /await this\.checkPlatformAdminAccess\(\)/);
});


test('Home bootstrap overlaps independent reads and keeps summary generation off the critical path', () => {
  const start = appComponentSource.indexOf('async loadWorkspaceData(showGlobalLoading = true): Promise<void>');
  const end = appComponentSource.indexOf('async refreshAfterPayrollPayment(): Promise<void>', start);
  assert.ok(start >= 0 && end > start, 'workspace loader must be available for the performance contract');
  const loader = appComponentSource.slice(start, end);
  const firstFanOut = loader.indexOf('const [featureSnapshot, customerPage, settings, employeePage, identityProfile] = await Promise.all([');
  assert.ok(firstFanOut >= 0, 'entitlements and independent workspace reads must share the first fan-out');
  for (const request of ['featureSnapshotPromise', 'this.api.customers(id)', 'this.api.listSettings(id)', 'this.api.employees(id)', 'this.api.businessIdentity(id)']) {
    assert.ok(loader.indexOf(request, firstFanOut) >= 0, request + ' must start in the first parallel wave');
  }
  assert.doesNotMatch(loader, /await this\.api\.generateSummary\(id\)/,
    'advisory summary generation must not delay the Home critical path');
  assert.match(loader, /summaryGenerationPromise\.then\(generated =>/,
    'the unread badge is refreshed after background generation');
  assert.match(loader, /this\.error = '';/,
    'a successful protected workspace load clears a stale startup timeout banner');
});

test('Home restores a UID-scoped non-privileged shell before membership refresh and clears stale banners on refresh success', () => {
  assert.match(appComponentSource, /this\.staleWorkspaceCacheActive = this\.restoreCachedWorkspace\(\);[\s\S]*?this\.listBusinessesWithTimeoutRetry\(requestVersion, requestUid\)/);
  assert.match(appComponentSource, /this\.loading = !this\.staleWorkspaceCacheActive;/);
  assert.match(appComponentSource, /await this\.loadBusinesses\(\);\s*this\.startNonCriticalStartupRequests\(\);/);
  assert.match(appComponentSource, /this\.persistWorkspaceHomeCache\(\);/);
  assert.match(appComponentSource, /this\.staleWorkspaceCacheActive && !this\.isDefinitiveAuthFailure\(error\)/);
  assert.match(appComponentSource, /clearWorkspaceHomeCache\(window\.sessionStorage, previousUid\)/);
});


test('workspace membership resolves before optional admin and release metadata requests', () => {
  const loader = appComponentSource.slice(
    appComponentSource.indexOf('async loadBusinesses(): Promise<void>'),
    appComponentSource.indexOf('private async listBusinessesWithTimeoutRetry('),
  );
  assert.match(loader, /this\.business = chosen;[\s\S]*?this\.loading = false;[\s\S]*?void this\.loadWorkspaceData\(false\);/);
  const startup = appComponentSource.slice(
    appComponentSource.indexOf('private startNonCriticalStartupRequests(): void'),
    appComponentSource.indexOf('private async checkPlatformAdminAccess(): Promise<void>'),
  );
  assert.match(startup, /void this\.checkPlatformAdminAccess\(\);[\s\S]*?void this\.loadApiVersion\(\);/);
  const onInit = appComponentSource.slice(
    appComponentSource.indexOf('ngOnInit(): void'),
    appComponentSource.indexOf('ngOnDestroy(): void'),
  );
  assert.doesNotMatch(onInit, /void this\\.loadApiVersion\\(\\);/);
});

test('Home background hydration does not re-enable the global startup overlay', () => {
  assert.match(appComponentSource, /async loadWorkspaceData\(showGlobalLoading = true\): Promise<void>/);
  assert.match(appComponentSource, /this\.loading = showGlobalLoading && !this\.staleWorkspaceCacheActive;/);
});

test('mobile header receives the active tenant identity rather than the platform default', () => {
  assert.match(appComponentSource, /get tenantWorkspaceName\(\): string/);
  assert.match(appComponentSource, /return localized\?\.trim\(\) \|\| this\.business\?\.name \|\| ''/);
  assert.match(appComponentSource, /\[workspaceName\]="tenantWorkspaceName"/);
  assert.match(appComponentSource, /\[brandMark\]="tenantMarkText"/);
  assert.match(appComponentSource, /\[showPlatformName\]="tenantIdentity\?\.show_platform_name \?\? true"/);
});
