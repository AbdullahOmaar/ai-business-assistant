// 3A-256 C6 step 3 — scheduled management summaries: pins the API
// contract (five member-level methods + the read marker), the shell's
// bell-badge wiring (lazy generation, unread = read_at null, refresh on
// summariesRead, reset on workspace clear), the notification-center
// section (schedule editor, summaries list, download, mark-read on
// entry), ar/en parity for the new i18n namespace, the release-guide
// entry, and the C6 ISO-date rider on count sessions. Backend behavior
// (due-date math, idempotent generation, no backfill, payroll secrecy,
// CSV rendering, member access) is covered by
// backend/tests/test_scheduled_summaries.py and the route-matrix test.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import test from 'node:test';

const appDirectory = dirname(fileURLToPath(import.meta.url));
const apiService = readFileSync(resolve(appDirectory, 'api.service.ts'), 'utf8');
const shell = readFileSync(resolve(appDirectory, 'app.component.ts'), 'utf8');
const workspace = readFileSync(resolve(appDirectory, 'notifications-workspace.component.ts'), 'utf8');
const inventory = readFileSync(resolve(appDirectory, 'inventory-count.component.ts'), 'utf8');
const releaseGuide = readFileSync(resolve(appDirectory, 'release-guide.ts'), 'utf8');
const publicDirectory = resolve(appDirectory, '../../public/i18n');
const arabic = JSON.parse(readFileSync(resolve(publicDirectory, 'ar.json'), 'utf8'));
const english = JSON.parse(readFileSync(resolve(publicDirectory, 'en.json'), 'utf8'));

const summaryKeys = [
  'title', 'description', 'enabled', 'enabledOn', 'enabledOff', 'frequency',
  'daily', 'weekly', 'time', 'weekday', 'monday', 'tuesday', 'wednesday',
  'thursday', 'friday', 'saturday', 'sunday', 'save', 'saved', 'ownerOnly',
  'unread', 'read', 'download', 'empty', 'loading', 'bellWithCount',
];

test('api.service exposes the five scheduled-summary methods', () => {
  for (const method of [
    'summaries(businessId: string): Promise<ScheduledSummary[]>',
    'summary(businessId: string, summaryId: string): Promise<ScheduledSummary>',
    'generateSummary(businessId: string): Promise<GenerateSummaryResult>',
    'markSummariesRead(businessId: string): Promise<{ marked: number }>',
    'downloadSummaryCsv(businessId: string, summaryId: string): Promise<Blob>',
  ]) {
    assert.ok(apiService.includes(method), 'expected api method ' + method);
  }
  assert.ok(apiService.includes("'/summaries/generate'"));
  assert.ok(apiService.includes("'/summaries/read-all'"));
  assert.ok(apiService.includes("'.csv'"));
});

test('scheduled summary contract carries the bell read marker and no salary fields', () => {
  const summaryType = apiService.match(/export interface ScheduledSummary \{[^}]+\}/)?.[0] ?? '';
  assert.ok(summaryType, 'the scheduled summary contract must remain discoverable');
  assert.match(summaryType, /read_at: string \| null/);
  assert.match(summaryType, /sent_at: string \| null/);
  assert.match(summaryType, /scheduled_at: string \| null/);
  assert.match(summaryType, /payload\?: Record<string, unknown> \| null/);
  assert.doesNotMatch(summaryType, /salary|payroll|wage/i);
  const resultType = apiService.match(/export interface GenerateSummaryResult \{[^}]+\}/)?.[0] ?? '';
  assert.match(resultType, /generated: boolean/);
  assert.match(resultType, /summary: ScheduledSummary \| null/);
});

test('shell generates summaries off the critical path and counts only unread summaries', () => {
  const generateAt = shell.indexOf('const summaryGenerationPromise = this.api.generateSummary(id)');
  const listAt = shell.indexOf('this.api.summaries(id).catch(() => [])', generateAt);
  assert.ok(generateAt > 0 && listAt > generateAt, 'summary generation and list reads start without awaiting generation');
  assert.doesNotMatch(shell.slice(generateAt, listAt), /await this\.api\.generateSummary\(id\)/);
  assert.match(shell, /this\.unreadSummaryCount = summaries\.filter\(item => !item\.read_at\)\.length/);
  assert.match(shell, /this\.unreadSummaryCount = items\.filter\(item => !item\.read_at\)\.length/);
  assert.match(shell, /\[unreadSummaryCount\]="unreadSummaryCount"/);
  assert.match(shell, /\(summariesRead\)="refreshUnreadSummaryCount\(\)"/);
  assert.match(shell, /private clearWorkspaceData\(\): void \{[\s\S]*?this\.unreadSummaryCount = 0;/);
});

test('notification center shows the summaries section before the manual list', () => {
  const summariesAt = workspace.indexOf("ui.scheduledSummaries.title");
  const manualAt = workspace.indexOf("ui.m_6wit46");
  assert.ok(summariesAt > 0 && manualAt > summariesAt, 'the summaries section must lead the notification center');
  assert.ok(workspace.includes("@Output() summariesRead = new EventEmitter<void>()"));
  assert.ok(workspace.includes("scheduled_summary: 'app.notificationKind.scheduled_summary'"));
});

test('opening the center marks delivered summaries read and refreshes the bell', () => {
  assert.ok(workspace.includes('await this.api.generateSummary(businessId).catch(() => null)'));
  assert.ok(workspace.includes('if (items.some(item => !item.read_at))'));
  assert.ok(workspace.includes('await this.api.markSummariesRead(businessId)'));
  assert.ok(workspace.includes('this.summariesRead.emit()'));
  assert.ok(workspace.includes("formatRecordDate(item.scheduled_at, 'date')"));
});

test('schedule editor is owner-only, covers the four keys, and defaults daily 08:00', () => {
  assert.ok(workspace.includes("@if (role() === 'owner')"));
  assert.ok(workspace.includes("if (!this.businessId() || this.role() !== 'owner') return;"));
  for (const key of [
    'summaries.schedule.enabled', 'summaries.schedule.frequency',
    'summaries.schedule.time', 'summaries.schedule.weekday',
  ]) {
    assert.ok(workspace.includes("'" + key + "'"), 'expected schedule key ' + key);
  }
  assert.ok(workspace.includes('this.scheduleEnabled = enabled === undefined ? true'));
  assert.ok(workspace.includes("this.scheduleFrequency = frequency === 'weekly' ? 'weekly' : 'daily'"));
  assert.ok(workspace.includes("? time.trim() : '08:00'"));
  assert.ok(workspace.includes("@if (scheduleFrequency === 'weekly')"));
  assert.ok(workspace.includes('await this.api.updateSetting(businessId, key, value)'));
  assert.ok(workspace.includes('this.scheduleSaved = true'));
});

test('summary download fetches the CSV blob under a dated filename', () => {
  assert.ok(workspace.includes('const blob = await this.api.downloadSummaryCsv(businessId, item.id)'));
  assert.ok(workspace.includes('URL.createObjectURL(blob)'));
  assert.ok(workspace.includes('anchor.download = `summary-${due}.csv`'));
  assert.ok(workspace.includes('[disabled]="downloadingSummaryId === item.id"'));
});

test('scheduled summaries i18n namespace has ar/en parity', () => {
  assert.deepEqual(Object.keys(arabic.ui.scheduledSummaries), summaryKeys);
  assert.deepEqual(Object.keys(english.ui.scheduledSummaries), summaryKeys);
  for (const key of summaryKeys) {
    assert.equal(typeof arabic.ui.scheduledSummaries[key], 'string', 'ar.' + key);
    assert.ok(arabic.ui.scheduledSummaries[key].length > 0, 'ar.' + key);
    assert.equal(typeof english.ui.scheduledSummaries[key], 'string', 'en.' + key);
    assert.ok(english.ui.scheduledSummaries[key].length > 0, 'en.' + key);
  }
  assert.equal(arabic.app.notificationKind.scheduled_summary, 'ملخص مجدول');
  assert.equal(english.app.notificationKind.scheduled_summary, 'Scheduled summary');
  assert.equal(arabic.release.catalog.m_s6d2k9, 'الملخصات المجدولة');
  assert.equal(english.release.catalog.m_s6d2k9, 'Scheduled summaries');
  assert.ok(arabic.release.catalog.m_s6d2ka.length > 0);
  assert.ok(english.release.catalog.m_s6d2ka.length > 0);
});

test('release guide lists scheduled summaries under notifications', () => {
  const sectionStart = releaseGuide.indexOf("id: 'notifications'");
  const sectionEnd = releaseGuide.indexOf("id: 'recurring'", sectionStart);
  assert.ok(sectionStart > 0 && sectionEnd > sectionStart);
  const section = releaseGuide.slice(sectionStart, sectionEnd);
  assert.ok(section.includes('release.catalog.m_s6d2k9'));
  assert.ok(section.includes('release.catalog.m_s6d2ka'));
  assert.ok(section.includes('3A-256 C6'));
});

test('C6 ISO rider: count-session dates render human-readably, not raw ISO', () => {
  assert.ok(inventory.includes("formatRecordDate(session.opened_at, 'date')"));
  assert.ok(!inventory.includes('{{ session.opened_at }}'), 'no raw ISO session date may remain');
  assert.ok(inventory.includes('formatRecordDate(value: string | null | undefined'));
  assert.ok(workspace.includes('formatRecordDate(value: string | null | undefined'));
});
