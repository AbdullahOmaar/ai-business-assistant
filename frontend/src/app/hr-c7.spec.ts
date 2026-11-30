// C7 (3A-257 + T51 3A-260) — the HR employee lifecycle frontend:
// pins the seams of the resolved feature states (D7: GET
// /api/v1/businesses/{id}/features), the API surface (incl. the
// UNAUTHENTICATED public attendance calls), the payroll workspace's
// HR pane + sole-owner confirmation flow, the public attendance
// page, the app shell's /attendance/<token> routing, the settings
// panel block, and ar/en parity for every new catalog key.
// Behavior against the real API is covered by
// backend/tests/test_hr_api.py + test_feature_switches.py.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import test from 'node:test';

const appDirectory = dirname(fileURLToPath(import.meta.url));
const read = (name: string) => readFileSync(resolve(appDirectory, name), 'utf8');
const hrSettings = read('hr-settings.ts');
const apiService = read('api.service.ts');
const payrollComponent = read('employee-payroll.component.ts');
const attendancePage = read('attendance-page.component.ts');
const appComponent = read('app.component.ts');
const assistantWorkspace = read('assistant-workspace.component.ts');
const auditLabels = read('audit-labels.ts');
const publicDirectory = resolve(appDirectory, '../../public/i18n');
const arabic = JSON.parse(readFileSync(resolve(publicDirectory, 'ar.json'), 'utf8'));
const english = JSON.parse(readFileSync(resolve(publicDirectory, 'en.json'), 'utf8'));

test('feature-switch helper mirrors the backend resolver contract', () => {
  // D7: the HR display decision moved OUT of this module — it comes
  // from the resolved feature states (GET .../features), which the
  // backend resolver computes (tier default + override + kill
  // switch). This module now only reads the stored rows (tier +
  // leave numbers); pin its exact keys and expressions here, and
  // pin the new seam in the components.
  assert.ok(hrSettings.includes("HR_ENABLED_SETTING_KEY = 'hr.enabled'"));
  assert.ok(hrSettings.includes("COMPANY_SIZE_TIER_SETTING_KEY = 'company.size_tier'"));
  assert.ok(hrSettings.includes("LEAVE_ANNUAL_DAYS_SETTING_KEY = 'hr.leave_annual_days'"));
  assert.ok(hrSettings.includes("LEAVE_CARRYOVER_DAYS_SETTING_KEY = 'hr.leave_carryover_days'"));
  assert.ok(hrSettings.includes("LEAVE_SICK_DAYS_SETTING_KEY = 'hr.leave_sick_days'"));
  // The settings-row mirror is GONE — no component may decide HR
  // from the stored row anymore.
  assert.ok(!hrSettings.includes('hrEnabledFromSettings'), 'the settings-row mirror must be deleted');
  // The tier falls back to small on anything unrecognized.
  assert.ok(hrSettings.includes("SIZE_TIERS = ['small', 'medium', 'large']"));
  assert.ok(hrSettings.includes("? stored : 'small'"));
  // Leave days: blank/invalid -> null (the backend default applies).
  assert.ok(hrSettings.includes('parsed >= 0 && parsed <= 366 ? parsed : null'));
  // The new seam: the api service exposes the resolved states, and
  // both components read hr.enabled (and the kill flag) from it.
  assert.ok(apiService.includes('features(businessId: string)'));
  assert.ok(apiService.includes('/features'));
  assert.ok(payrollComponent.includes('this.api.features(businessId)'));
  assert.ok(payrollComponent.includes('featureStates.features.hr.enabled'));
  assert.ok(assistantWorkspace.includes('this.api.features(requestContext.workspaceId)'));
  assert.ok(assistantWorkspace.includes('features.features.hr.enabled'));
  assert.ok(assistantWorkspace.includes('features.features.hr.killed'));
});

test('api service exposes the HR surface and the payroll self-approval body', () => {
  for (const method of [
    'hrShift(', 'updateHrShift(', 'hrAttendance(', 'approveHrAttendance(',
    'rejectHrAttendance(', 'recordHrAbsence(', 'hrAbsenceSummary(', 'hrQr(',
    'regenerateHrQr(', 'hrLeave(', 'createHrLeave(', 'approveHrLeave(',
    'rejectHrLeave(', 'hrLeaveBalances(', 'features(',
  ]) {
    assert.ok(apiService.includes(method), `missing api method: ${method}`);
  }
  assert.ok(apiService.includes("confirm_self_approval?: boolean"));
  assert.ok(apiService.includes('/hr/attendance/qr/regenerate'));
  assert.ok(apiService.includes('/hr/leave/balances'));
});

test('public attendance calls never go through the signed-in request path', () => {
  assert.ok(apiService.includes('requestPublic'), 'requestPublic helper missing');
  const page = apiService.slice(apiService.indexOf('attendancePage('));
  assert.ok(page.includes('requestPublic'), 'attendancePage must use requestPublic');
  const checkIn = apiService.slice(apiService.indexOf('attendanceCheckIn('));
  assert.ok(checkIn.includes('requestPublic'), 'attendanceCheckIn must use requestPublic');
  // requestPublic itself must not attach an Authorization header.
  const helper = apiService.slice(
    apiService.indexOf('private async requestPublic'),
    apiService.indexOf('private async requestBlob'),
  );
  assert.ok(!helper.includes('Authorization'), 'requestPublic must not send credentials');
  assert.ok(!helper.includes('idToken'), 'requestPublic must not require sign-in');
});

test('payroll workspace renders the HR pane only while the feature is on', () => {
  assert.ok(payrollComponent.includes('@if (hrEnabled)'));
  assert.ok(payrollComponent.includes('data-mobile-pane="hr"'));
  // D7: the pane's switch comes from the resolved feature states,
  // never from the stored settings row.
  assert.ok(payrollComponent.includes('this.api.features(businessId)'));
  assert.ok(payrollComponent.includes('featureStates.features.hr.enabled'));
  assert.ok(!payrollComponent.includes('hrEnabledFromSettings'), 'the settings-row mirror must not be used');
  assert.ok(payrollComponent.includes('loadHr(businessId)'));
  // The pane carries the shift form, the QR link, today's attendance
  // with decisions, absence recording and the leave surface.
  for (const seam of [
    'saveHrShift()', 'regenerateHrQr()', 'decideHrAttendance(record,',
    'recordHrAbsence()', 'createHrLeave()', 'decideHrLeave(request,',
  ]) {
    assert.ok(payrollComponent.includes(seam), `missing HR seam: ${seam}`);
  }
});

test('sole-owner flow: a four-eyes 409 opens an explicit confirmation step', () => {
  assert.ok(payrollComponent.includes("failure.includes('different owner')"));
  assert.ok(payrollComponent.includes('selfApprovalCandidate'));
  assert.ok(payrollComponent.includes('confirmSelfApproval()'));
  assert.ok(payrollComponent.includes('{ confirm_self_approval: true }'));
  assert.ok(payrollComponent.includes("t('hrCenter.selfApproval.explain')"));
  assert.ok(payrollComponent.includes("t('hrCenter.selfApproval.confirm')"));
});

test('public attendance page: token-driven, designed invalid state, pending semantics', () => {
  assert.ok(attendancePage.includes("selector: 'aba-attendance-page'"));
  assert.ok(attendancePage.includes('invalidLink'));
  assert.ok(attendancePage.includes("status === 404"));
  assert.ok(attendancePage.includes("t('hrCenter.page.invalidTitle')"));
  assert.ok(attendancePage.includes("t('hrCenter.page.checkedIn')"));
  assert.ok(attendancePage.includes('attendanceCheckIn(this.token'));
  assert.ok(attendancePage.includes('attendanceLeaveRequest(this.token'));
});

test('app shell routes /attendance/<token> outside the signed-in shell', () => {
  assert.ok(appComponent.includes('attendanceToken'));
  assert.ok(appComponent.includes('/^\\/attendance\\/([^/]+)$/'));
  assert.ok(appComponent.includes('<aba-attendance-page'));
  assert.ok(appComponent.includes('AttendancePageComponent'));
});

test('settings panel carries the HR switch, the size tier and the leave numbers', () => {
  for (const seam of [
    'toggleHr($any($event.target).checked)', 'changeSizeTier($any($event.target).value)',
    'changeLeaveDays(leaveAnnualDaysKey', 'changeLeaveDays(leaveCarryoverDaysKey',
    'changeLeaveDays(leaveSickDaysKey', 'HR_ENABLED_SETTING_KEY',
    'COMPANY_SIZE_TIER_SETTING_KEY',
    // D7: the killed flag + its designed note; the toggle re-reads
    // the resolved states after the PUT instead of trusting the
    // checkbox.
    'hrKilled', "t('hrCenter.settings.killedHint')", 'featureStates.features.hr.enabled',
  ]) {
    assert.ok(assistantWorkspace.includes(seam), `missing settings seam: ${seam}`);
  }
  assert.ok(assistantWorkspace.includes("t('hrCenter.settings.title')"));
  assert.ok(assistantWorkspace.includes("t('hrCenter.settings.enable')"));
});

test('audit labels cover the C7 actions and targets', () => {
  for (const action of [
    'hr.shift_updated', 'hr.attendance_registered', 'hr.attendance_approved',
    'hr.attendance_rejected', 'hr.absence_recorded', 'hr.attendance_link_rotated',
    'hr.leave_recorded', 'hr.leave_requested', 'hr.leave_approved',
    'hr.leave_rejected', 'payroll.self_approved',
  ]) {
    assert.ok(auditLabels.includes(`"${action}"`), `missing audit action: ${action}`);
  }
  for (const target of ['attendance_record', 'leave_request', 'business_shift', 'attendance_link']) {
    assert.ok(auditLabels.includes(`"${target}"`), `missing audit target: ${target}`);
  }
});

function flatten(value: unknown, prefix = ''): string[] {
  if (value && typeof value === 'object') {
    return Object.entries(value as Record<string, unknown>)
      .flatMap(([key, child]) => flatten(child, prefix ? `${prefix}.${key}` : key));
  }
  return [prefix];
}

test('hr catalog namespace has exact ar/en parity and non-empty values', () => {
  const arKeys = flatten(arabic.hrCenter, 'hrCenter').sort();
  const enKeys = flatten(english.hrCenter, 'hrCenter').sort();
  assert.deepEqual(arKeys, enKeys);
  const lookup = (root: Record<string, unknown>, path: string) =>
    path.split('.').reduce<unknown>((node, part) => (node as Record<string, unknown>)?.[part], root);
  for (const key of arKeys) {
    assert.ok(String(lookup(arabic, key) ?? '').trim(), `empty ar value: ${key}`);
    assert.ok(String(lookup(english, key) ?? '').trim(), `empty en value: ${key}`);
  }
});

test('every hr key referenced by the components exists in both catalogs', () => {
  const lookup = (root: Record<string, unknown>, path: string) =>
    path.split('.').reduce<unknown>((node, part) => (node as Record<string, unknown>)?.[part], root);
  const referenced = new Set<string>();
  for (const source of [payrollComponent, attendancePage, assistantWorkspace]) {
    for (const match of source.matchAll(/t\('(hrCenter\.[a-zA-Z0-9_.]+)'\)/g)) {
      referenced.add(match[1]);
    }
  }
  // Dynamically composed keys (status/type/tier suffixes).
  for (const status of ['pending', 'approved', 'rejected', 'absent']) {
    referenced.add(`hrCenter.attendance.status.${status}`);
  }
  for (const type of ['annual', 'sick', 'unpaid']) referenced.add(`hrCenter.leave.type.${type}`);
  for (const status of ['pending', 'approved', 'rejected']) referenced.add(`hrCenter.leave.status.${status}`);
  for (const tier of ['small', 'medium', 'large']) referenced.add(`hrCenter.settings.tier.${tier}`);
  assert.ok(referenced.size > 30, `expected a broad key set, got ${referenced.size}`);
  for (const key of referenced) {
    assert.ok(lookup(arabic, key), `missing ar key: ${key}`);
    assert.ok(lookup(english, key), `missing en key: ${key}`);
  }
});

test('C7 audit label keys exist in both catalogs', () => {
  for (const id of [
    'm_c7a01', 'm_c7a02', 'm_c7a03', 'm_c7a04', 'm_c7a05', 'm_c7a06',
    'm_c7a07', 'm_c7a08', 'm_c7a09', 'm_c7a10', 'm_c7a11',
  ]) {
    assert.ok(arabic.audit.actions[id], `missing ar audit action ${id}`);
    assert.ok(english.audit.actions[id], `missing en audit action ${id}`);
  }
  for (const id of ['m_c7t01', 'm_c7t02', 'm_c7t03', 'm_c7t04']) {
    assert.ok(arabic.audit.targets[id], `missing ar audit target ${id}`);
    assert.ok(english.audit.targets[id], `missing en audit target ${id}`);
  }
});
