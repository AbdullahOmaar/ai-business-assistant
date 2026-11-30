import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import { expandDictionaryBackedProperties, expandTranslationCalls } from './localization-test-helpers.ts';

const app = expandTranslationCalls(
  readFileSync(new URL('./app.component.ts', import.meta.url), 'utf8')
  + '\n'
  + readFileSync(new URL('./app.component.css', import.meta.url), 'utf8')

  + '\n'
  + readFileSync(new URL('./audit-events-workspace.component.ts', import.meta.url), 'utf8')
);
const component = expandTranslationCalls(readFileSync(new URL('./employee-payroll.component.ts', import.meta.url), 'utf8'));
// 3A-351: the expenses list (and its loading description) moved into the
// deferred expenses workspace.
const expensesWorkspace = expandTranslationCalls(readFileSync(new URL('./expenses-workspace.component.ts', import.meta.url), 'utf8'));
// 3A-921 F1c: the payments loading description lives in the payments workspace now.
const paymentsWorkspace = expandTranslationCalls(readFileSync(new URL('./payments-workspace.component.ts', import.meta.url), 'utf8'));
// 3A-351: the notifications list (and its loading description) moved into
// the deferred notifications workspace too.
const notificationsWorkspace = expandTranslationCalls(readFileSync(new URL('./notifications-workspace.component.ts', import.meta.url), 'utf8'));
const recurringWorkspace = expandTranslationCalls(readFileSync(new URL('./recurring-workspace.component.ts', import.meta.url), 'utf8'));
const integrityWorkspace = expandTranslationCalls(readFileSync(new URL('./integrity-workspace.component.ts', import.meta.url), 'utf8'));
const api = readFileSync(new URL('./api.service.ts', import.meta.url), 'utf8');
const guide = expandDictionaryBackedProperties(readFileSync(new URL('./release-guide.ts', import.meta.url), 'utf8'));
const access = readFileSync(new URL('./module-access.ts', import.meta.url), 'utf8');
const catalogue = readFileSync(new URL('./workspace-module-catalog.ts', import.meta.url), 'utf8');

test('employee and payroll UI is wired to the owner-only workspace tab on desktop and mobile', () => {
  assert.match(app, /type Tab = [^;]*'employees'/);
  assert.match(catalogue, /tab: 'employees', mobileGroup: 'team-admin'/);
  assert.match(app, /WORKSPACE_MODULE_CATALOG\.filter\(module => this\.canAccessTab\(module\.tab\)\)/);
  assert.match(app, /get mobileMoreGroups\(\): readonly/);
  assert.match(access, /'employees'/);
  assert.match(access, /if \(OWNER_ONLY_TABS\.has\(tab\)\) return role === 'owner';/);
  assert.match(catalogue, /tab: 'employees', mobileGroup: 'team-admin'/);
  assert.match(app, /canAccessTab\(tab: Tab\): boolean/);
  assert.match(app, /canAccessWorkspaceTab\(tab, this\.business\?\.role, this\.platformAdminAvailable\)/);
  assert.match(app, /if \(!this\.canAccessTab\(tab\)\)/);
  assert.match(app, /get desktopNavigationGroups\(\): readonly/);
  assert.match(app, /get mobileMoreGroups\(\): readonly/);
  assert.match(app, /modules: accessibleModules\.filter\(module => module\.mobileGroup === group\.id\)/);
  assert.match(app, /<aba-employee-payroll \[businessId\]="business\.id"/);
});

test('employee workflows expose localized create, edit, deactivate, search, and payroll lifecycle controls', () => {
  for (const phrase of ['saveEmployee()', 'editEmployee(employee)', 'toggleEmployeeActive(employee)', 'preparePayroll(employee)', 'savePayroll()', 'approvePayroll(payroll)', 'payPayroll(payroll)']) {
    assert.ok(component.includes(phrase), `Missing UI action: ${phrase}`);
  }
  assert.match(component, /employeeSearch/);
  assert.match(component, /<aba-record-table \[ariaLabel\]="t\('جدول الموظفين'/);
  assert.match(component, /<aba-record-table \[ariaLabel\]="t\('سجل المرتبات'/);
  assert.match(component, /onEmployeeRecordAction\(\$event\)/);
  assert.match(component, /onPayrollRecordAction\(\$event\)/);
  assert.match(component, /formatPayrollPayoutDate\(payroll\.paid_at\)/);
  assert.match(component, /this\.localization\.formatDate\(value, \{ dateStyle: 'medium' \}\)/);
  assert.match(component, /t\('الموظفون والمرتبات', 'Employees & payroll'\)/);
  assert.match(component, /Net pay is calculated on the server/);
  assert.match(component, /A different owner must approve the payroll draft/);
  assert.match(component, /one linked Payroll expense/);
});

test('employee/payroll styles are component-local and responsive instead of relying on parent encapsulated CSS', () => {
  assert.match(component, /\.employee-panel\{min-width:0;background:var\(--aba-color-surface,#fff\);border:1px solid var\(--aba-color-border/);
  assert.match(component, /\.primary,\.secondary\{/);
  assert.match(component, /\.section-head\{/);
  assert.match(component, /\.list-row\{/);
  assert.match(component, /\.warning-notice\{/);
  assert.match(component, /@media\(max-width:760px\)/);
});

test('mobile HR is a task-based workspace while desktop retains the full workflow', () => {
  assert.match(component, /data-mobile-section]="mobileSection"/);
  assert.match(component, /class="mobile-hr-nav"/);
  for (const pane of ['employees', 'prepare', 'history']) {
    assert.ok(component.includes(`data-mobile-pane="${pane}"`), `missing mobile HR pane: ${pane}`);
    assert.ok(component.includes(`setMobileSection('${pane}')`));
  }
  for (const fragment of [
    'employeeFormOpen = false',
    'class="employee-form-shell" [class.is-open]="employeeFormOpen"',
    'aria-controls="employee-profile-form"',
    'this.employeeFormOpen = true',
    "this.mobileSection = 'prepare'",
    "this.mobileSection = 'history'",
    '@media(max-width:760px)',
    '.employee-panel[data-mobile-section="employees"]',
    'grid-template-columns:repeat(2,minmax(0,1fr))',
    '.employee-panel .employee-form-shell:not(.is-open) .employee-form{display:none}',
    '.employee-form{display:none;',
    '.mobile-hr-nav{display:grid',
  ]) assert.ok(component.includes(fragment), `missing mobile HR contract: ${fragment}`);
});

test('employee and payroll client methods use business-scoped API paths and never accept a client net-pay value', () => {
  assert.match(api, /employees\(businessId: string\): Promise<EmployeeRecord\[]>/);
  assert.match(api, /createEmployee\(businessId: string/);
  assert.match(api, /updateEmployee\(businessId: string, employeeId: string/);
  assert.match(api, /payroll\(businessId: string, period\?: string\)/);
  assert.match(api, /createPayroll\(businessId: string, employeeId: string/);
  assert.match(api, /approvePayroll\(businessId: string, payrollId: string, body\?: \{ confirm_self_approval\?: boolean \}\)/);
  assert.match(api, /payPayroll\(businessId: string, payrollId: string, confirmPeriod: string\)/);
  assert.match(api, /\/api\/v1\/businesses\/\$\{encodeURIComponent\(businessId\)\}\/employees/);
  const createPayrollStart = api.indexOf('createPayroll(');
  const updatePayrollStart = api.indexOf('updatePayroll(', createPayrollStart);
  assert.ok(createPayrollStart >= 0 && updatePayrollStart > createPayrollStart);
  assert.doesNotMatch(api.slice(createPayrollStart, updatePayrollStart), /net_pay/);
});

test('payroll period validation accepts a real YYYY-MM pattern instead of a literal backslash', () => {
  assert.ok(
    component.includes("if (!/^\\d{4}-(0[1-9]|1[0-2])$/.test(this.payrollPeriod))"),
    'Payroll period validation must match digits for the year',
  );
});

test('in-app feature catalogue documents employee/payroll permissions and one-time expense posting', () => {
  assert.match(guide, /id: 'employees-payroll'/);
  assert.match(guide, /متاح لمالك مساحة العمل فقط/);
  assert.match(guide, /A different owner must approve the draft/);
  assert.match(guide, /cannot be repeated/);
});


test('a successful payroll payment refreshes workspace data only for the same authenticated OWNER context', () => {
  assert.match(component, /@Output\(\) payrollPaid = new EventEmitter<void>\(\)/);
  const payStart = component.indexOf('async payPayroll(');
  assert.ok(payStart >= 0);
  assert.match(component.slice(payStart), /this\.payrollPaid\.emit\(\)/);
  assert.match(app, /\(payrollPaid\)="refreshAfterPayrollPayment\(\)"/);

  const refreshStart = app.indexOf('async refreshAfterPayrollPayment(): Promise<void>');
  // 3A-351: the CSV export moved out with the reports workspace; the next
  // method after the payroll refresh is the workspace-route applier.
  const refreshEnd = app.indexOf('\n  private applyInitialWorkspaceRoute()', refreshStart);
  assert.ok(refreshStart >= 0 && refreshEnd > refreshStart);
  const refresh = app.slice(refreshStart, refreshEnd);
  assert.match(refresh, /requestContext\.role !== 'owner'/);
  assert.match(refresh, /runTenantScopedRequest\(\s*this\.payrollRefreshGuard/);
  // 3A-351: expenses are owned by the expenses workspace now; the shell
  // refreshes only the dashboard here and bumps the tick that tells the
  // workspace to reload its list.
  assert.doesNotMatch(refresh, /this\.api\.expenses\(requestContext\.workspaceId\)/);
  assert.match(refresh, /this\.api\.dashboard\(requestContext\.workspaceId\)/);
  assert.match(refresh, /this\.dashboard = dashboard;/);
  assert.match(refresh, /this\.expensesRefreshTick\+\+;/);
  assert.match(expensesWorkspace, /changes\['refreshTick'\]/);
  assert.match(expensesWorkspace, /void this\.loadExpenses\(\);/);
  assert.match(refresh, /onError: error =>/);
  assert.match(refresh, /this\.dashboard = null;/);
  assert.match(refresh, /this\.homeDashboardError = this\.message\(error\);/);
  assert.match(refresh, /this\.error = this\.homeDashboardError;/);
  assert.match(refresh, /onFinally: \(\) => undefined/);
});


test('payroll payout wording describes an in-app record and never implies a bank transfer', () => {
  assert.match(component, /Record in-app payout/);
  assert.match(component, /Payout recorded in the app/);
  assert.match(component, /No bank transfer is sent/);
  assert.match(component, /Payout recorded/);
  assert.doesNotMatch(component, /Mark paid/);
  assert.match(component, /تسجيل الصرف داخل النظام/);
});


test('employee and payroll surfaces consume shared semantic status and control tokens', () => {
  for (const token of [
    '--aba-color-text-primary', '--aba-color-border', '--aba-color-text-tertiary',
    '--aba-color-primary', '--aba-color-on-primary', '--aba-color-primary-strong',
    '--aba-color-danger-text', '--aba-color-danger-soft', '--aba-color-success-text', '--aba-color-success-soft',
    '--aba-color-warning-text', '--aba-color-warning-soft', '--aba-color-info-text', '--aba-control-height',
  ]) assert.ok(component.includes(token), `missing shared payroll token: ${token}`);
  assert.match(component, /\.employee-panel\{min-width:0;background:var\(--aba-color-surface/);
  assert.match(component, /class="notice success-notice"/);
  assert.ok(component.includes('background:var(--aba-color-success-soft,#ecfdf5)'));
  assert.ok(component.includes('background:var(--aba-color-warning-soft,#fffbeb)'));
  assert.equal(component.includes(')beb'), false);
});


test('payroll section headings stack cleanly on narrow screens', () => {
  assert.match(component, /@media\(max-width:600px\)\{\.section-head\{display:grid;grid-template-columns:minmax\(0,1fr\);gap:8px\}/);
  assert.match(component, /\.section-head \.count\{justify-self:start\}/);
});


test('employee search distinguishes an empty directory from no matching results', () => {
  assert.match(component, /employeeSearch\.trim\(\) \? t\('لا يوجد موظفون مطابقون للبحث\.'/);
  assert.match(component, /No matching employees found/);
  assert.match(component, /No employees have been added yet/);
});


test('owner-only payroll view stays behind its deferred loading boundary', () => {
  const start = app.indexOf("@if (tab === 'employees' && business.role === 'owner') {");
  const end = app.indexOf("@if (tab === 'expenses')", start);
  assert.ok(start >= 0 && end > start);
  const block = app.slice(start, end);
  assert.match(block, /@defer \(when tab === 'employees' && business\.role === 'owner'\)/);
  assert.match(block, /@placeholder/);
  // 3A-371: the placeholder is the shared skeleton placeholder component (G4).
  assert.match(block, /<aba-defer-placeholder \[description\]/);
  assert.equal((app.match(/<aba-employee-payroll\b/g) || []).length, 1);
  assert.match(app, /import \{ EmployeePayrollComponent \} from '\.\/employee-payroll\.component';/);
  assert.match(component, /standalone: true/);
});


test('employee directory and payroll selector never expose base salary values', () => {
  const directoryStart = component.indexOf('get employeeTableRows()');
  const directoryEnd = component.indexOf('get payrollTableColumns()', directoryStart);
  assert.ok(directoryStart >= 0 && directoryEnd > directoryStart);
  const directory = component.slice(directoryStart, directoryEnd);
  assert.doesNotMatch(directory, /monthly_salary|currencyCode/);
  assert.ok(directory.includes('name:employee.name'));
  assert.ok(directory.includes("code:employee.employee_code||'—'"));

  const selectorStart = component.indexOf('<select name="payrollEmployeeId"');
  const selectorEnd = component.indexOf('</select>', selectorStart);
  assert.ok(selectorStart >= 0 && selectorEnd > selectorStart);
  const selector = component.slice(selectorStart, selectorEnd);
  assert.doesNotMatch(selector, /monthly_salary|currencyCode/);
  assert.match(selector, /employee\.name/);
  assert.match(selector, /employee\.employee_code \|\| t\('بدون كود', 'No code'\)/);

  // Compensation remains editable only inside the existing OWNER-only employee form.
  assert.match(component, /الراتب الشهري الأساسي/);
  assert.match(component, /name="employeeMonthlySalary"/);
  assert.match(component, /\[\(ngModel\)\]="employeeMonthlySalary"/);
});

test('mobile payroll keeps its period filter with history and restores focus after workspace transitions', () => {
  const toolsStart = component.indexOf('<div class="employee-tools">');
  const toolsEnd = component.indexOf('</div>', toolsStart);
  assert.ok(toolsStart >= 0 && toolsEnd > toolsStart);
  assert.doesNotMatch(component.slice(toolsStart, toolsEnd), /payrollFilterPeriod/);
  // 3A-920 step 4: the proposed-entitlements queue shares the history
  // pane and renders before the history section, so slice from the
  // history section itself, not from the first history-pane marker.
  const historyStart = component.indexOf('payroll-section payroll-history');
  const historyEnd = component.indexOf('</section>', historyStart);
  assert.ok(historyStart >= 0 && historyEnd > historyStart);
  const history = component.slice(historyStart, historyEnd);
  assert.match(history, /name="payrollFilterPeriod"/);
  assert.match(component, /@ViewChild\('prepareHeading'\)/);
  assert.match(component, /@ViewChild\('historyHeading'\)/);
  assert.match(component, /focusAfterViewChange\('prepare'\)/);
  assert.match(component, /focusAfterViewChange\('history'\)/);
  assert.match(component, /focusAfterViewChange\('employee-toggle'\)/);
  assert.match(component, /element\.focus\(\)/);
  assert.match(component, /#employeeFormToggle/);
});

test('employee table action heading and remaining record loading descriptions respect Arabic locale', () => {
  assert.match(component, /\[actionsHeading\]="t\('الإجراءات',\s*'Actions'\)"/);
  for (const fragment of [
    
    "[loadingDescription]=\"t('جارٍ تحميل سجل النشاط…', 'Loading activity log…')\"",
  ]) assert.ok(app.includes(fragment), 'missing localized record UX: '+fragment);
  // 3A-921 F1c: the payments loading description lives in the payments workspace now.
  assert.ok(paymentsWorkspace.includes('[loadingDescription]="t(\'جارٍ تحميل المدفوعات…\', \'Loading payments…\')"'), 'missing localized record UX: payments loading description');
  // 3A-351: the expenses loading description lives in the expenses workspace now.
  assert.ok(expensesWorkspace.includes("[loadingDescription]=\"t('جارٍ تحميل المصروفات…', 'Loading expenses…')\""),
    'missing localized record UX: expenses loading description');
  // 3A-351: the notifications loading description lives in the notifications workspace now.
  // 3A-376: the integrity allocation rows carry the payment/invoice
  // customer labels inside the integrity workspace now.
  assert.ok(integrityWorkspace.includes("t('عميل الدفعة:', 'Payment customer:')"),
    'missing localized record UX: payment customer label');
  assert.ok(integrityWorkspace.includes("t('عميل الفاتورة:', 'Invoice customer:')"),
    'missing localized record UX: invoice customer label');
  // 3A-376: the recurring loading description lives in the recurring workspace now.
  assert.ok(recurringWorkspace.includes("[loadingDescription]=\"t('جارٍ تحميل الجداول الدورية…', 'Loading recurring schedules…')\""),
    'missing localized record UX: recurring loading description');
  assert.ok(notificationsWorkspace.includes("[loadingDescription]=\"t('جارٍ تحميل الإشعارات…', 'Loading notifications…')\""),
    'missing localized record UX: notifications loading description');
});

// T18 Slice U12 (2026-11-22): payroll money cells join each amount to its
// currency with a non-breaking space, so the currency can never strand on
// its own line in a stacked record card. The additions expression may still
// wrap after the plus at 321-760px (the stacked card's accepted behaviour,
// same as the U02 amounts-intact batch rule); only the currency join is
// pinned here.
test('payroll money cells keep each amount joined to its currency', () => {
  const rowsStart = component.indexOf('get payrollTableRows()');
  const rowsEnd = component.indexOf('onEmployeeRecordAction(', rowsStart);
  assert.ok(rowsStart >= 0 && rowsEnd > rowsStart);
  const rows = component.slice(rowsStart, rowsEnd);
  for (const fragment of [
    'base:`${payroll.base_salary}\\u00A0${this.currencyCode}`',
    'additions:`${payroll.allowances} + ${payroll.bonuses}\\u00A0${this.currencyCode}`',
    'deductions:`${payroll.deductions}\\u00A0${this.currencyCode}`',
    'net:`${payroll.net_pay}\\u00A0${this.currencyCode}`',
  ]) assert.ok(rows.includes(fragment), `missing non-breaking currency join: ${fragment}`);
  assert.doesNotMatch(rows, /base_salary\} |allowances\} \+ .*bonuses\} |deductions\} |net_pay\} /);
});

test('employee and payroll text wraps on words, never mid-word', () => {
  assert.doesNotMatch(component, /overflow-wrap:anywhere/);
  const navStart = component.indexOf('.mobile-hr-nav button{');
  assert.ok(navStart >= 0);
  const navRule = component.slice(navStart, component.indexOf('}', navStart));
  assert.ok(navRule.includes('overflow-wrap:normal'), 'mobile HR buttons must wrap on words');
});

