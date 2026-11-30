// Wave A batch 2 (3A-971) DRN-015 — the durable-run approval
// surface inside the assistant settings panel (the app's only
// settings surface; no new tab, no new screen): pins on the
// component seam (section, load wiring, approve action), the
// ApiService methods, and ar/en parity for the new i18n block.
// The approval mechanism itself is the existing API — this is a
// surface, not a new approval flow — and the backend contract
// (owner-only approve, 409 when the run no longer waits, the
// derived "waiting_for_approval" status) is covered by
// backend/tests/test_durable_runs.py.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import test from 'node:test';

const appDirectory = dirname(fileURLToPath(import.meta.url));
const component = readFileSync(resolve(appDirectory, 'assistant-workspace.component.ts'), 'utf8');
const apiService = readFileSync(resolve(appDirectory, 'api.service.ts'), 'utf8');
const publicDirectory = resolve(appDirectory, '../../public/i18n');
const arabic = JSON.parse(readFileSync(resolve(publicDirectory, 'ar.json'), 'utf8'));
const english = JSON.parse(readFileSync(resolve(publicDirectory, 'en.json'), 'utf8'));

test('settings panel renders the durable-runs section (owner-only)', () => {
  for (const key of [
    'ui.assistantSettings.durableRuns.title',
    'ui.assistantSettings.durableRuns.hint',
    'ui.assistantSettings.durableRuns.none',
    'ui.assistantSettings.durableRuns.costBasis',
    'ui.assistantSettings.durableRuns.steps',
    'ui.assistantSettings.durableRuns.approve',
    'ui.assistantSettings.durableRuns.requestChanges',
    'ui.assistantSettings.durableRuns.approved',
    'ui.assistantSettings.durableRuns.changesRequested',
    'ui.assistantSettings.durableRuns.statusWaiting',
    'ui.assistantSettings.durableRuns.statusRunning',
    'ui.assistantSettings.durableRuns.statusCompleted',
    'ui.assistantSettings.durableRuns.statusFailed',
    'ui.assistantSettings.durableRuns.statusCancelled',
  ]) {
    assert.ok(component.includes(`t('${key}')`), `missing template key: ${key}`);
  }
  // The whole section is owner-gated (the approval decision is the
  // owner's); it sits in the settings panel next to the BYOK block.
  assert.ok(component.includes("@if (isOwner) {\n            <div class=\"assistant-transport\">\n              <strong>{{ t('ui.assistantSettings.durableRuns.title') }}</strong>"));
  // The list shows period + workflow + status + cost basis + steps;
  // the status renders through the label mapper, never raw.
  assert.ok(component.includes("{{ run.period }} · {{ run.workflow }} · {{ durableRunStatusLabel(run.status) }}"));
  assert.ok(component.includes("{{ run.cost_basis }}"));
  assert.ok(component.includes("{{ run.steps_completed }}"));
  // The approve buttons show ONLY while the run waits for approval
  // (the API's own derived status) — a running/completed/failed
  // run has no decision to take.
  assert.ok(component.includes("@if (run.status === 'waiting_for_approval') {"));
  assert.ok(component.includes("(click)=\"approveDurableRun(run.id, 'approved')\""));
  assert.ok(component.includes("(click)=\"approveDurableRun(run.id, 'changes')\""));
  // Both buttons disable while any decision is in flight.
  assert.ok(component.includes('[disabled]="durableRunBusyId !== null"'));
  // No user-visible copy in source: all durable-runs copy lives in
  // the i18n catalog.
  assert.ok(!component.includes('التشغيلات الدائمة'));
  assert.ok(!component.includes('مستني الاعتماد'));
});

test('durable-run list loads with the settings panel (owner-only)', () => {
  // The list rides the settings load (one load); it is owner-only
  // like the BYOK list — everyone else gets an empty list.
  assert.ok(component.includes('durableRuns: this.isOwner ? await this.api.listDurableRuns(requestContext.workspaceId) : []'));
  assert.ok(component.includes('this.durableRuns = durableRuns;'));
});

test('approve posts the decision and reloads the list', () => {
  assert.ok(apiService.includes('listDurableRuns(businessId: string): Promise<DurableRunView[]>'));
  assert.ok(apiService.includes("approveDurableRun(businessId: string, runId: string, decision: 'approved' | 'changes'): Promise<DurableRunView>"));
  assert.ok(apiService.includes('/durable-runs/${encodeURIComponent(runId)}/approve'));
  assert.ok(component.includes('this.api.approveDurableRun(requestContext.workspaceId, runId, decision)'));
  // After the decision the list reloads so the run's new status
  // shows at once; the notice names the decision taken.
  assert.ok(component.includes('this.durableRuns = await this.api.listDurableRuns(requestContext.workspaceId);'));
  assert.ok(component.includes("? this.t('ui.assistantSettings.durableRuns.approved')"));
  assert.ok(component.includes(": this.t('ui.assistantSettings.durableRuns.changesRequested')"));
  // The approve path takes the row `id` (despite the `{run_id}`
  // path name — see durable_runs_api._find_run), never the
  // workflow run id.
  assert.ok(!component.includes('approveDurableRun(run.run_id'));
  assert.ok(apiService.includes('run_id: string | null'));
});

test('assistantSettings.durableRuns i18n keys are in exact ar/en parity', () => {
  const arKeys = Object.keys(arabic.ui.assistantSettings.durableRuns).sort();
  const enKeys = Object.keys(english.ui.assistantSettings.durableRuns).sort();
  assert.deepEqual(arKeys, enKeys);
  for (const key of arKeys) {
    assert.ok(typeof arabic.ui.assistantSettings.durableRuns[key] === 'string' && arabic.ui.assistantSettings.durableRuns[key].length > 0, `empty ar key: ${key}`);
    assert.ok(typeof english.ui.assistantSettings.durableRuns[key] === 'string' && english.ui.assistantSettings.durableRuns[key].length > 0, `empty en key: ${key}`);
  }
});
