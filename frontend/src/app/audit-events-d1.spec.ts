// 3A-958 D1 step 2 — the interactive activity log: pins the actor
// identity rule (short name + same-business role, never the raw
// subject), the completed audit label maps (every action/target the
// trail actually writes now has a label), ar/en parity for the new
// i18n keys, the api.service contract (actor/date filters + CSV
// export), the shell wiring (filters, export, read-only drill-down),
// and the release-guide entry. Backend behavior (filters, export
// columns/headers/truncation, owner-only access) is covered by
// backend/tests/test_audit_events_d1.py and the route-matrix test.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import test from 'node:test';
import { auditActionLabel, auditActorShortName, auditTargetLabel } from './audit-labels.ts';

const appDirectory = dirname(fileURLToPath(import.meta.url));
const apiService = readFileSync(resolve(appDirectory, 'api.service.ts'), 'utf8');
const shell = readFileSync(resolve(appDirectory, 'app.component.ts'), 'utf8');
const workspace = readFileSync(resolve(appDirectory, 'audit-events-workspace.component.ts'), 'utf8');
const labels = readFileSync(resolve(appDirectory, 'audit-labels.ts'), 'utf8');
const releaseGuide = readFileSync(resolve(appDirectory, 'release-guide.ts'), 'utf8');
const publicDirectory = resolve(appDirectory, '../../public/i18n');
const arabic = JSON.parse(readFileSync(resolve(publicDirectory, 'ar.json'), 'utf8'));
const english = JSON.parse(readFileSync(resolve(publicDirectory, 'en.json'), 'utf8'));

// Every action the backend writes that had no label before D1.
const newActionKeys = [
  'order.created', 'order.updated', 'order.confirmed', 'order.cancelled',
  'order.converted', 'stock.count_opened', 'stock.counted',
  'stock.count_closed', 'stock.transfer_recorded', 'purchase_order.cancelled',
  'purchase_order.updated', 'credit_note.issued',
  'membership.invitation_created', 'membership.invitation_accepted',
  'membership.invitation_revoked', 'product.reorder_point_set',
  'payroll.payment_recorded', 'transport.entitlement_confirmed',
  'transport.entitlement_dismissed', 'summary.generated', 'summary.read',
  'assistant.action_executed', 'assistant.opt_out_created',
  'assistant.opt_out_deleted',
];
const newTargetKeys = [
  'business_invitation', 'stock_transfer', 'stock_count_session',
  'customer_order', 'credit_note', 'assistant_confirmation_opt_out',
];
const auditLogKeys = [
  'from', 'to', 'actor', 'actorAll', 'export', 'exporting', 'exported',
  'exportedTruncated', 'open', 'dateRangeError',
];

test('auditActorShortName never renders the raw subject', () => {
  assert.equal(auditActorShortName(null), '—');
  assert.equal(auditActorShortName(''), '—');
  assert.equal(auditActorShortName('owner@example.com'), 'owner');
  assert.equal(auditActorShortName('matrix-owner-a'), 'matrix-owner-a');
  assert.equal(auditActorShortName('a.b+c@example.com'), 'a.b+c');
});

test('every action and target the trail writes has a label key', () => {
  for (const action of newActionKeys) {
    const key = auditActionLabel(action);
    assert.notEqual(key, action, action);
    assert.ok(key.startsWith('audit.actions.m_d1a'), action + ' -> ' + key);
    assert.ok(labels.includes(`"${action}": "${key}"`), action);
  }
  for (const target of newTargetKeys) {
    const key = auditTargetLabel(target);
    assert.notEqual(key, target, target);
    assert.ok(key.startsWith('audit.targets.m_d1t'), target + ' -> ' + key);
    assert.ok(labels.includes(`"${target}": "${key}"`), target);
  }
  // Unknown actions still fall back to the raw string — the maps must
  // stay complete so the fallback is never the visible path.
  assert.equal(auditActionLabel('no.such.action'), 'no.such.action');
});

test('D1 i18n keys have ar/en parity', () => {
  assert.deepEqual(Object.keys(arabic.ui.auditLog), auditLogKeys);
  assert.deepEqual(Object.keys(english.ui.auditLog), auditLogKeys);
  for (const key of auditLogKeys) {
    assert.ok(arabic.ui.auditLog[key].length > 0, 'ar.' + key);
    assert.ok(english.ui.auditLog[key].length > 0, 'en.' + key);
  }
  for (const key of [...newActionKeys.map((_, i) => 'm_d1a' + String(i + 1).padStart(2, '0')), ...newTargetKeys.map((_, i) => 'm_d1t' + String(i + 1).padStart(2, '0'))]) {
    assert.equal(typeof (arabic.audit.actions[key] ?? arabic.audit.targets[key]), 'string', 'ar.' + key);
    assert.equal(typeof (english.audit.actions[key] ?? english.audit.targets[key]), 'string', 'en.' + key);
    assert.ok((arabic.audit.actions[key] ?? arabic.audit.targets[key]).length > 0, 'ar.' + key);
    assert.ok((english.audit.actions[key] ?? english.audit.targets[key]).length > 0, 'en.' + key);
  }
  for (const key of ['m_d1g01', 'm_d1g02', 'm_d1g03', 'm_d1g04']) {
    assert.ok(arabic.release.catalog[key].length > 0, 'ar.' + key);
    assert.ok(english.release.catalog[key].length > 0, 'en.' + key);
  }
});

test('api.service exposes the actor/date filters and the CSV export', () => {
  assert.ok(apiService.includes('actor_subject?: string; start_at?: string; end_at?: string'));
  assert.ok(apiService.includes('auditEventsCsv(businessId: string, filters: { action?: string; target_type?: string; actor_subject?: string; start_at?: string; end_at?: string; limit?: number }'));
  assert.ok(apiService.includes("/audit-events/export.csv?${params.toString()}"));
  assert.ok(apiService.includes("response.headers.get('X-Export-Truncated') === 'true'"));
  assert.ok(apiService.includes("response.headers.get('X-Export-Row-Count')"));
});

test('shell wires the new filters, export, and drill-down', () => {
  assert.ok(shell.includes('[startDate]="auditStartDate"'));
  assert.ok(shell.includes('[endDate]="auditEndDate"'));
  assert.ok(shell.includes('[actor]="auditActor"'));
  assert.ok(shell.includes('[actors]="auditActorOptions"'));
  assert.ok(shell.includes('[exporting]="auditExporting"'));
  assert.ok(shell.includes('[exportNotice]="auditExportNotice"'));
  assert.ok(shell.includes('(exportRequested)="exportAuditEvents()"'));
  assert.ok(shell.includes('(openTarget)="openAuditTarget($event)"'));
  assert.ok(shell.includes("if (tab === 'audit') { void this.loadAuditEvents(0); void this.loadAuditActors(); }"));
  // The list passes the new filters with an inclusive end-of-day bound.
  assert.ok(shell.includes('actor_subject: this.auditActor.trim() || undefined'));
  assert.ok(shell.includes("`${this.auditStartDate}T00:00:00Z`"));
  assert.ok(shell.includes("`${this.auditEndDate}T23:59:59Z`"));
  // A reversed range is a handled message, never a server round-trip.
  assert.ok(shell.includes("this.t('ui.auditLog.dateRangeError')"));
  // The actor renders as short name + same-business role, never raw.
  assert.ok(shell.includes('auditActorShortName(subject)'));
  assert.ok(shell.includes("this.t(membership.role === 'owner' ? 'team.owner' : 'team.staff')"));
  assert.ok(!shell.includes('actor:item.actor_subject'));
  // Drill-down exists only where a viewer exists; anything else gets
  // no action at all — never a broken link.
  assert.ok(shell.includes("(item.target_type === 'invoice' || item.target_type === 'customer')"));
  assert.ok(shell.includes("await this.openInvoiceDetails(detail)"));
  assert.ok(shell.includes('await this.openCustomerStatementById(item.target_id)'));
  // The export downloads the filtered CSV and reports truncation.
  assert.ok(shell.includes("anchor.download = 'audit-events.csv'"));
  assert.ok(shell.includes("this.t('ui.auditLog.exportedTruncated', { count: result.rowCount })"));
});

test('workspace renders the new filters and forwards row actions', () => {
  assert.ok(workspace.includes('type="date" name="auditStartDate"'));
  assert.ok(workspace.includes('type="date" name="auditEndDate"'));
  assert.ok(workspace.includes('name="auditActor"'));
  assert.ok(workspace.includes("(click)=\"exportRequested.emit()\""));
  assert.ok(workspace.includes('(rowAction)="openTarget.emit($event)"'));
  assert.ok(workspace.includes('[disabled]="loading || exporting"'));
  assert.ok(workspace.includes('kind="info" [description]="exportNotice"'));
  for (const action of newActionKeys) {
    assert.ok(workspace.includes(`value="${action}"`), action);
  }
  for (const target of newTargetKeys) {
    assert.ok(workspace.includes(`value="${target}"`), target);
  }
});

test('release guide lists the interactive activity log', () => {
  const sectionStart = releaseGuide.indexOf("id: 'audit'");
  assert.ok(sectionStart > 0);
  assert.ok(releaseGuide.includes('titleKey: "release.catalog.m_d1g01"'));
  assert.ok(releaseGuide.includes('titleKey: "release.catalog.m_d1g03"'));
  assert.ok(releaseGuide.includes('detailKey: "release.catalog.m_d1g04"'));
});
