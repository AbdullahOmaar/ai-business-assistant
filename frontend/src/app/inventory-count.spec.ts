// 3A-255 C5 step 3 — the «جرد المخزون» section inside the products
// tab: pins the workspace seam (data-owning component, products-tab
// placement after the movement ledger), the computed-variance rule
// (counted quantities are entered; the variance is never typed), the
// owner-only gates on every quantity change, and ar/en parity for the
// new i18n namespace. Backend behavior (session freeze, paired
// transfers, reorder thresholds, tenant isolation) is covered by
// backend/tests/test_inventory_count.py,
// backend/tests/test_inventory_transfers.py and
// backend/tests/test_inventory_acceptance.py.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import test from 'node:test';

const appDirectory = dirname(fileURLToPath(import.meta.url));
const component = readFileSync(resolve(appDirectory, 'inventory-count.component.ts'), 'utf8');
const shell = readFileSync(resolve(appDirectory, 'app.component.ts'), 'utf8');
const apiService = readFileSync(resolve(appDirectory, 'api.service.ts'), 'utf8');
const releaseGuide = readFileSync(resolve(appDirectory, 'release-guide.ts'), 'utf8');
const publicDirectory = resolve(appDirectory, '../../public/i18n');
const arabic = JSON.parse(readFileSync(resolve(publicDirectory, 'ar.json'), 'utf8'));
const english = JSON.parse(readFileSync(resolve(publicDirectory, 'en.json'), 'utf8'));

test('inventory section is a data-owning workspace (taxes pattern)', () => {
  assert.ok(component.includes("selector: 'aba-inventory-count'"));
  assert.ok(component.includes('readonly businessId = input.required<string>()'));
  assert.ok(component.includes('readonly userId = input.required<string>()'));
  assert.ok(component.includes('readonly signedIn = input.required<boolean>()'));
  assert.ok(component.includes('readonly products = input<readonly Product[]>([])'));
  assert.ok(component.includes('new WorkspaceLoadGuard()'));
  assert.ok(component.includes('runTenantScopedRequest('));
  assert.ok(component.includes('void this.loadAll()'));
  assert.ok(component.includes('this.inventoryLoadGuard.invalidate()'));
});

test('api.service exposes the nine inventory methods', () => {
  for (const method of [
    'openCountSession(businessId: string',
    'countSessions(businessId: string',
    'countSession(businessId: string',
    'recordCounts(businessId: string',
    'closeCountSession(businessId: string',
    'createTransfer(businessId: string',
    'transfers(businessId: string',
    'lowStock(businessId: string',
  ]) {
    assert.ok(apiService.includes(method), `missing api method: ${method}`);
  }
  assert.ok(apiService.includes('export interface StockCountSession {'));
  assert.ok(apiService.includes('export interface StockCountLine {'));
  assert.ok(apiService.includes('export interface StockTransfer {'));
  assert.ok(apiService.includes('export interface LowStockItem {'));
  assert.ok(apiService.includes('reorder_point?: string | null'));
  assert.ok(apiService.includes("'transfer'"));
  assert.ok(apiService.includes('/count-sessions'));
  assert.ok(apiService.includes('/transfers'));
  assert.ok(apiService.includes('/low-stock'));
});

test('variance is computed, never typed', () => {
  // The counts payload carries counted quantities + reasons only —
  // no variance field ever leaves the component.
  assert.ok(component.includes('counted_quantity: counted,'));
  assert.ok(component.includes('reason: draft?.reason?.trim() || line.reason || null,'));
  assert.doesNotMatch(component, /counts\.push\(\{[\s\S]{0,200}variance/);
  // The displayed variance is a client-side derivation of the
  // entered counted quantity (the server computes the authoritative
  // one at close); the close path saves counts first, then closes.
  assert.ok(component.includes('varianceOf(line:'));
  assert.ok(component.includes('Number(counted) - Number(line.system_quantity)'));
  assert.ok(component.includes('const saved = await this.saveCounts(session);'));
  assert.ok(component.includes('await this.api.closeCountSession(this.businessId(), session.id)'));
});

test('every quantity change is owner-gated; the low-stock signal is not', () => {
  // The reorder editor, the new-session button, the count/close
  // buttons and the transfer form all sit behind isOwner.
  assert.ok(component.includes('@if (isOwner) {'));
  assert.ok(component.includes("t('ui.inventory.reorderTitle')"));
  assert.ok(component.includes("t('ui.inventory.newSession')"));
  assert.ok(component.includes("t('ui.inventory.saveCounts')"));
  assert.ok(component.includes("t('ui.inventory.closeSession')"));
  assert.ok(component.includes("t('ui.inventory.saveTransfer')"));
  // The low-stock list and the sessions/transfers lists load for
  // every member — there is no owner gate on loadAll.
  assert.ok(component.includes('async loadAll(): Promise<void>'));
  assert.doesNotMatch(component, /loadAll\(\)[\s\S]{0,300}role\(\) !== 'owner'/);
  assert.ok(component.includes("get isOwner(): boolean {\n    return this.role() === 'owner';"));
});

test('shell renders it in the products tab, after the movement ledger, with no new tab', () => {
  assert.ok(shell.includes("import { InventoryCountComponent } from './inventory-count.component';"));
  assert.ok(shell.includes('InventoryMovementLedgerComponent, InventoryCountComponent,'));
  assert.ok(shell.includes('<aba-inventory-count'));
  assert.ok(shell.includes('[products]="products"'));
  assert.ok(shell.includes('[signedIn]="signedIn"'));
  const ledgerAt = shell.indexOf('<aba-inventory-movement-ledger');
  const countAt = shell.indexOf('<aba-inventory-count');
  assert.ok(ledgerAt > 0 && countAt > ledgerAt, 'inventory count must render after the movement ledger');
  assert.doesNotMatch(shell, /tab === 'inventory'/);
});

test('every inventory key used by the component exists in ar and en', () => {
  const used = new Set<string>();
  for (const match of component.matchAll(/t\('ui\.inventory\.([A-Za-z]+)'/g)) used.add(match[1]);
  assert.ok(used.size >= 30, `expected 30+ keys, got ${used.size}`);
  for (const key of used) {
    assert.ok(key in arabic.ui.inventory, `missing ar key: ${key}`);
    assert.ok(key in english.ui.inventory, `missing en key: ${key}`);
  }
  const arKeys = Object.keys(arabic.ui.inventory).sort();
  const enKeys = Object.keys(english.ui.inventory).sort();
  assert.deepEqual(arKeys, enKeys, 'ar/en inventory key sets must match');
  // The release-guide catalog entry rides the products section.
  assert.ok(releaseGuide.includes('release.catalog.m_cb27f7'));
  assert.ok(releaseGuide.includes('release.catalog.m_1f5326'));
  assert.ok(arabic.release.catalog.m_cb27f7, 'missing ar release key');
  assert.ok(english.release.catalog.m_cb27f7, 'missing en release key');
  assert.ok(arabic.release.catalog.m_1f5326, 'missing ar release key');
  assert.ok(english.release.catalog.m_1f5326, 'missing en release key');
});
