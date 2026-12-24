import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import { expandDictionaryBackedProperties, expandTranslationCalls } from './localization-test-helpers.ts';

const appSource = expandTranslationCalls(
  readFileSync(new URL('./app.component.ts', import.meta.url), 'utf8')
  + '\n'
  + readFileSync(new URL('./app.component.css', import.meta.url), 'utf8')
);
const apiSource = readFileSync(new URL('./api.service.ts', import.meta.url), 'utf8');
const backendSource = readFileSync(new URL('../../../backend/app/core_features_api.py', import.meta.url), 'utf8');
const metricCardSource = readFileSync(new URL('./shared/ui/aba-metric-card.component.ts', import.meta.url), 'utf8');
const skeletonSource = expandTranslationCalls(readFileSync(new URL('./shared/ui/aba-skeleton.component.ts', import.meta.url), 'utf8'));
const mobileHeaderCssSource = readFileSync(new URL('./shared/ui/aba-mobile-app-header.component.css', import.meta.url), 'utf8');
const mobileHeaderSource = expandTranslationCalls(readFileSync(new URL('./shared/ui/aba-mobile-app-header.component.ts', import.meta.url), 'utf8'));
const quickAccessCardSource = expandTranslationCalls(readFileSync(new URL('./shared/ui/aba-quick-access-card.component.ts', import.meta.url), 'utf8'));
const moduleCatalogSource = expandDictionaryBackedProperties(readFileSync(new URL('./workspace-module-catalog.ts', import.meta.url), 'utf8'));

// 3A-351: the Home (overview) tab lives in the deferred overview workspace
// now — its template, styles and module-directory search moved with it, so
// the Home slice is read from that component. The dashboard data itself
// (loadWorkspaceData, refreshAfterPayrollPayment, clearWorkspaceData, setTab)
// stays in the shell and is still asserted on appSource below.
const overviewSource = expandTranslationCalls(readFileSync(new URL('./overview-workspace.component.ts', import.meta.url), 'utf8'));
const home = overviewSource;

test('Home keeps the canonical four source-backed metrics and currency-separated rows', () => {
  for (const field of ['invoiced_sales', 'collected_payments', 'expenses', 'outstanding_balances']) {
    assert.ok(home.includes('dash.' + field), 'expected source-backed metric ' + field);
  }
  assert.equal(home.split('<aba-metric-card class="metric-card-action" role="button" tabindex="0"').length - 1, 4,
    'the four KPI cards remain keyboard-operable navigation controls');
  assert.equal(home.split('(keydown.enter)="navigate.emit(').length - 1, 4,
    'each KPI card supports Enter activation');
  assert.equal(home.split('(keydown.space)="$event.preventDefault(); navigate.emit(').length - 1, 4,
    'each KPI card supports Space activation');

  assert.match(home, /item\.currency_code/);
  assert.equal(home.split('<bdi dir="ltr">{{ item.total }} {{ item.currency_code }}</bdi>').length - 1, 4,
    'each currency amount must retain its LTR number/code order inside an isolated bidi run');
  assert.equal(home.split('<bdi dir="ltr">{{ item.count }}</bdi>').length - 1, 3,
    'only the three source-backed metric counts are rendered and isolated');

  assert.match(home, /item\.count/);
  const outstandingStart = home.indexOf("dash.outstanding_balances");
  const outstandingEnd = home.indexOf("</aba-metric-card>", outstandingStart);
  const outstandingCard = home.slice(outstandingStart, outstandingEnd);
  assert.doesNotMatch(outstandingCard, /item\.count/,
    'the API does not return an outstanding-balance count');
});

test('Home KPI cards render visible localized labels separately from projected values', () => {
  const labels = [
    ['المبيعات بالفواتير', 'Invoiced sales'],
    ['التحصيلات', 'Collected payments'],
    ['المصروفات', 'Expenses'],
    ['المبالغ المستحقة', 'Outstanding balances'],
  ];
  for (const [arabic, english] of labels) {
    const localizedCall = "t('" + arabic + "', '" + english + "')";
    assert.ok(home.includes('<span metricLabel>{{ ' + localizedCall + ' }}</span>'),
      english + ' must remain a visible localized metric label');
    assert.ok(home.includes('[attr.aria-label]="' + localizedCall + '"'),
      english + ' must also provide the matching accessible name');
  }
  assert.ok(metricCardSource.includes('ng-content select="[metricLabel]"'));
  assert.ok(metricCardSource.includes('<ng-content />'),
    'amounts, counts and basis notes must flow into the value slot, not the label slot');
});

test('Home reports the backend business-local period without generating a client date window', () => {
  assert.match(home, /dash\.period\.start_date/);
  assert.match(home, /dash\.period\.end_date/);
  assert.match(home, /dash\.period\.timezone/);
  assert.ok(home.includes('<bdi dir="ltr">{{ dash.period.start_date || \'—\' }}</bdi>'));
  assert.ok(home.includes('<bdi dir="ltr">{{ dash.period.end_date || \'—\' }}</bdi>'));

  assert.match(home, /Last 30 days/);
  assert.match(apiSource, /dashboard\(businessId: string\): Promise<Dashboard>/);
  assert.match(apiSource, /backend applies the default 30-day window using the business's timezone/);
  assert.match(backendSource, /business_today - timedelta\(days=29\)/);
  assert.match(backendSource, /"timezone": timezone_name/);
});

test('empty Home metric groups do not imply a currency-less monetary zero', () => {
  const fields = ['invoiced_sales', 'collected_payments', 'expenses', 'outstanding_balances'];
  const emptyGroups = fields.filter(field =>
    home.includes('@if (!dash.' + field + '.length) { <strong>—</strong>'),
  );
  assert.equal(emptyGroups.length, 4,
    'empty metric groups use a neutral placeholder because no currency amount exists to label');
  for (const field of fields) {
    assert.ok(!home.includes('@if (!dash.' + field + '.length) { <strong>0</strong>'),
      field + ' must not render an unqualified zero with no currency code');
  }
});

test('Home explains each metric source timestamp and keeps financial meanings distinct', () => {
  assert.match(home, /By invoice issue date/);
  assert.match(home, /By payment received time/);
  assert.match(home, /By expense incurred date/);
  assert.match(home, /Issued invoices after allocated payments/);
  assert.match(home, /not the same as collected payments/);
  assert.match(home, /not net profit/);
  assert.match(home, /currencies are never combined/);
});

test('Home omits unsupported attention, trend, aging and recent-activity panels', () => {
  assert.doesNotMatch(home, /attention_items|pending_work|dashboard\.trend|dashboard\.series|receivables_aging|recent_activity|<Chart/i);
  assert.doesNotMatch(home, /class="hero"|Better decisions start/);
});

test('Home preserves quick access, the role-filtered module directory and safe loading/empty states', () => {
  assert.match(home, /homeQuickAccessCards/);
  assert.match(home, /homeModuleCards/);
  assert.match(home, /metric-grid--skeleton/);
  assert.match(appSource, /@if \(loading\) \{ <aba-state-message kind="loading"/);
  assert.match(home, /kind="empty"/);
  assert.match(home, /!error/);
});

test('Home page identity and responsive metric hierarchy follow the UX handoff', () => {
  assert.match(moduleCatalogSource, /titleAr: 'الرئيسية'/);
  assert.match(moduleCatalogSource, /titleEn: 'Overview'/);
  assert.match(appSource, /\.metric-grid\{display:grid;grid-template-columns:repeat\(4,minmax\(0,1fr\)\)/);
  assert.match(appSource, /@media\(max-width:1050px\)\{\.metric-grid\{grid-template-columns:repeat\(2,minmax\(0,1fr\)\)/);
  assert.ok(appSource.includes('.metric-grid{grid-template-columns:repeat(2,minmax(0,1fr));gap:9px}'));
  assert.ok(overviewSource.includes('.module-directory-grid{grid-template-columns:repeat(2,minmax(0,1fr));gap:8px}'));
  assert.match(overviewSource, /dashboard-period__details/);
});

test('shared metric cards style projected amounts and source-basis notes legibly', () => {
  assert.match(metricCardSource, /aba-metric-card__values strong/);
  assert.match(metricCardSource, /font-variant-numeric:tabular-nums/);
  assert.match(metricCardSource, /aba-metric-card__values \.metric-basis/);
  // T18 Slice U01 follow-up (2026-11-21): the amount value must stay on one
  // line — `overflow-wrap:anywhere` on it split "548525.00 EGP" inside the
  // number at 220px and 390px (owner render). The strong is nowrap now and
  // the supporting small wraps on words (no anywhere), so a long count or
  // basis note can wrap between words but never inside a number.
  const strongRule = metricCardSource.match(/\.aba-metric-card__values strong\{([^}]*)\}/)?.[1] ?? '';
  const smallRule = metricCardSource.match(/\.aba-metric-card__values small\{([^}]*)\}/)?.[1] ?? '';
  assert.match(strongRule, /white-space:nowrap/);
  assert.doesNotMatch(strongRule, /overflow-wrap:anywhere/);
  assert.doesNotMatch(smallRule, /overflow-wrap:anywhere/);
});


test('Home keeps the full role-filtered module directory discoverable but collapsed by default', () => {
  assert.match(home, /<details class="module-directory-disclosure">/);
  assert.match(overviewSource, /\.module-directory-summary\{[^}]*min-height:44px/);
  assert.match(home, /<summary class="module-directory-summary">/);
  assert.match(home, /<span class="module-directory-summary__title" role="heading" aria-level="2" id="module-directory-title">/);
  assert.doesNotMatch(home, /<summary[^>]*>[\s\S]*?<h[1-6]\b/, 'native summary content must stay phrasing-only');
  assert.match(overviewSource, /\.module-directory-summary__title\{margin:0;/);
  assert.doesNotMatch(home, /<details[^>]*\bopen\b/);
  assert.match(appSource, /WORKSPACE_MODULE_CATALOG\.filter\(module => this\.canAccessTab\(module\.tab\)\)/);
  assert.match(appSource, /selectHomeQuickAccessModules\(this\.homeModuleCards\)/);
  assert.match(home, /homeModuleCards/);
});

test('Home quick access uses compact links instead of a second module-card grid', () => {
  const navStart = home.indexOf('<nav class="home-shortcut-list"');
  const navEnd = home.indexOf('</nav>', navStart);
  const shortcuts = home.slice(navStart, navEnd);
  assert.ok(navStart >= 0 && navEnd > navStart, 'Home must expose a named quick-shortcut navigation region');
  assert.match(shortcuts, /<button class="home-shortcut-link"/);
  assert.doesNotMatch(shortcuts, /aba-quick-access-card/,
    'quick shortcuts must remain compact links, not a duplicate module-card surface');
  assert.ok(overviewSource.includes('.home-shortcut-list{display:grid;grid-template-columns:repeat(2,minmax(0,1fr))'));
  assert.match(overviewSource, /\.home-shortcut-link\{[^}]*min-height:44px/);
  assert.match(overviewSource, /\.home-shortcut-link\{[^}]*font-size:var\(--aba-font-size-base,14px\)/, 'navigation controls use the shared readable base font size');
  assert.match(overviewSource, /\.home-shortcut-link:focus-visible/);
  assert.match(overviewSource, /\.home-shortcut-list\{display:grid;grid-template-columns:repeat\(2,minmax\(0,1fr\)\)/);
  assert.ok(overviewSource.includes('.home-shortcut-list{grid-template-columns:repeat(2,minmax(0,1fr));gap:8px;margin-block-start:10px}'));
  assert.ok(quickAccessCardSource.includes(':host-context(.module-directory-grid) .aba-quick-access{min-height:96px;display:grid;grid-template-columns:32px minmax(0,1fr)'));
  assert.ok(quickAccessCardSource.includes('-webkit-line-clamp:2'));
  assert.ok(quickAccessCardSource.includes('.aba-quick-access__arrow{display:none}'));
  assert.match(home, /dashboard-trust-note" role="note"/);
  assert.match(overviewSource, /\.dashboard-trust-note\{background:var\(--aba-color-surface-subtle/);
});


test('Home preserves the reporting-period hierarchy while KPI data is loading', () => {
  const loadingStart = home.indexOf('} @else if (loading()) {');
  const loadingEnd = home.indexOf('} @else if (!error())', loadingStart);
  const loading = home.slice(loadingStart, loadingEnd);
  assert.ok(loadingStart >= 0 && loadingEnd > loadingStart);
  // T18 Slice C (2026-11-21): the bespoke period skeleton block was
  // extracted into aba-skeleton (detail variant). The shell now passes the
  // real heading/subtitle as inputs; the component owns the section markup,
  // the aria-hidden root and the 66px reserved space.
  assert.match(loading, /<aba-skeleton variant="detail" \[title\]="t\('ملخص النشاط', 'Business summary'\)" \[subtitle\]="t\('آخر 30 يومًا', 'Last 30 days'\)" \/>/);
  assert.match(skeletonSource, /<section class="aba-skeleton aba-skeleton--detail" aria-hidden="true">/);
  assert.match(skeletonSource, /<h2 class="aba-skeleton__title">\{\{ title\(\) \}\}<\/h2>/);
  assert.match(skeletonSource, /<strong class="aba-skeleton__subtitle">\{\{ subtitle\(\) \}\}<\/strong>/);
  assert.match(skeletonSource, /<div class="aba-skeleton__details">/);
  assert.match(skeletonSource, /\.aba-skeleton--detail\{[^}]*min-height:66px/);
});


test('Home clears tenant-scoped metrics before loading another workspace', () => {
  const switchStart = appSource.indexOf('async switchBusiness(id: string)');
  const switchEnd = appSource.indexOf('private readonly workspaceLoadGuard', switchStart);
  const switchMethod = appSource.slice(switchStart, switchEnd);
  assert.ok(switchStart >= 0 && switchEnd > switchStart);
  assert.match(switchMethod, /this\.clearWorkspaceData\(\)/);

  const clearStart = appSource.indexOf('private clearWorkspaceData(): void');
  const clearEnd = appSource.indexOf('async createWorkspace(): Promise<void>', clearStart);
  const reset = appSource.slice(clearStart, clearEnd);
  assert.ok(clearStart >= 0 && clearEnd > clearStart);
  assert.match(reset, /this\.dashboard = null/);
  assert.match(reset, /this\.workspaceLoadGuard\.invalidate\(\)/);

  const loadStart = appSource.indexOf('async loadWorkspaceData(showGlobalLoading = true): Promise<void>');
  const loadEnd = appSource.indexOf('async refreshAfterPayrollPayment(): Promise<void>', loadStart);
  const load = appSource.slice(loadStart, loadEnd);
  assert.ok(loadStart >= 0 && loadEnd > loadStart);
  assert.match(load, /this\.workspaceLoadGuard\.isCurrent\(loadVersion, this\.business\?\.id, id\)/);
});


test('Home reporting metadata and KPI detail text remain comfortably readable', () => {
  assert.match(overviewSource, /\.dashboard-period__details\{[^}]*font-size:12px/);
  assert.match(overviewSource, /\.metric-grid aba-metric-card small\{font-size:12px;line-height:1\.55\}/);
  assert.match(overviewSource, /\.dashboard-trust-note\{[^}]*font-size:12px;line-height:1\.65/);
  assert.match(home, /dashboard-period__details/);
  assert.match(home, /class="notice dashboard-trust-note" role="note"/);
  assert.match(home, /t\('ملاحظات على المؤشرات', 'Metric notes'\)/);
  assert.doesNotMatch(home, /t\('سلامة البيانات', 'Data integrity'\)/);
});


test('Home exposes its business summary as a navigable section heading', () => {
  // T18 Slice C (2026-11-21): the loading-state h2 moved into aba-skeleton
  // (detail variant, rendered from its title input). The shell keeps one
  // dashboard-period__title h2 (the ready state); the skeleton component
  // renders the second one while loading.
  assert.equal(home.split('<h2 class="dashboard-period__title">').length - 1, 1,
    'the ready Home period section keeps its level-two heading in the shell');
  assert.ok(skeletonSource.includes('<h2 class="aba-skeleton__title">{{ title() }}</h2>'),
    'the loading Home period section keeps its level-two heading in the skeleton component');
  assert.match(home, /<h2 class="dashboard-period__title">\{\{ t\('ملخص النشاط', 'Business summary'\) \}\}<\/h2>/);
  assert.match(skeletonSource, /<section class="aba-skeleton aba-skeleton--detail" aria-hidden="true">[\s\S]*?<h2 class="aba-skeleton__title">/);
  assert.match(overviewSource, /\.dashboard-period__title\{[^}]*font-size:14px/);
});


test('Mobile app header uses a compact page-first row and a separate workspace row', () => {
  const pageRow = mobileHeaderSource.indexOf('<div class="page-context">');
  const workspaceRow = mobileHeaderSource.indexOf('<div class="workspace-context">');
  assert.ok(pageRow >= 0 && workspaceRow > pageRow,
    'page title/actions must appear before the workspace context');
  assert.ok(mobileHeaderSource.includes('{{ pageTitle }}'));
  assert.ok(mobileHeaderSource.includes('{{ workspaceName }}'));
  assert.doesNotMatch(mobileHeaderSource, /brand-copy|version-pill/,
    'the mobile header must not spend vertical space on duplicate brand/version chrome');
  assert.ok(mobileHeaderCssSource.includes('background: var(--aba-color-surface, #ffffff);'),
    'the header uses a clean, solid surface rather than decorative gradients');
  assert.ok(mobileHeaderCssSource.includes('flex: 0 0 44px;'));
  assert.ok(mobileHeaderCssSource.includes('width: 44px;'));
  assert.ok(mobileHeaderCssSource.includes('height: 44px;'));
  assert.ok(mobileHeaderCssSource.includes('min-height: 44px;'));
  assert.ok(mobileHeaderCssSource.includes('workspace-switch select'));
  assert.ok(mobileHeaderCssSource.includes('@media (max-width: 380px)'));
  assert.ok(mobileHeaderCssSource.includes('overflow-wrap: anywhere;'));
  assert.ok(mobileHeaderCssSource.includes('-webkit-line-clamp: 2;'));
});

test('Mobile app header preserves all navigation, account, workspace and keyboard behaviors', () => {
  for (const contract of [
    'homeRequested.emit()',
    'notificationsRequested.emit()',
    'assistantRequested.emit()',
    'businessChange.emit($event)',
    'aria-expanded',
    'aria-controls',
    'requestLanguageToggle()',
    'requestSignOut()',
    'closeProfileMenuOnEscape()',
    'closeProfileMenuOnOutsideFocus(',
    'closeProfileMenuOnOutsidePointer(',
  ]) {
    assert.ok(mobileHeaderSource.includes(contract), 'mobile header must preserve ' + contract);
  }
  assert.ok(mobileHeaderCssSource.includes('.account-action'));
  assert.ok(mobileHeaderCssSource.includes('min-height: 44px;'));
});
 
test('Mobile Home KPI and module surfaces stay in compact two-column grids at narrow widths', () => {
  assert.ok(appSource.includes('.metric-grid{grid-template-columns:repeat(2,minmax(0,1fr));gap:9px}'));
  assert.ok(overviewSource.includes('.home-shortcut-list{grid-template-columns:repeat(2,minmax(0,1fr));gap:8px;margin-block-start:10px}'));
  assert.ok(appSource.includes('@media(max-width:380px)'));
  assert.ok(metricCardSource.includes('.aba-metric-card{min-height:112px;padding:12px}'));
  assert.ok(metricCardSource.includes('.aba-metric-card{min-height:104px;padding:10px}'));
  assert.ok(quickAccessCardSource.includes('grid-template-columns:32px minmax(0,1fr)'));
  assert.ok(quickAccessCardSource.includes('-webkit-line-clamp:2'));
  assert.ok(home.includes('homeModuleCards'));
  // T18 Slice U01 (2026-11-21): the quick-access launcher is hidden on
  // mobile — it duplicates the bottom dock (Overview/Invoices/Customers +
  // More) and the module directory. The markup and desktop rendering stay.
  assert.ok(overviewSource.includes('.module-launcher{display:none}'),
    'the Home quick-access launcher must be hidden below the mobile breakpoint');
});


test('Home loading skeleton uses the current bilingual Business Summary heading', () => {
  const loadingStart = home.indexOf('} @else if (loading()) {');
  const loadingEnd = home.indexOf('} @else if (!error())', loadingStart);
  const loading = home.slice(loadingStart, loadingEnd);
  assert.ok(loadingStart >= 0 && loadingEnd > loadingStart);
  // T18 Slice C (2026-11-21): the heading text moved from inline shell
  // markup into the detail skeleton's title/subtitle inputs; the component
  // renders them as the h2/strong. The bilingual copy is unchanged.
  assert.match(loading, /<aba-skeleton variant="detail" \[title\]="t\('ملخص النشاط', 'Business summary'\)" \[subtitle\]="t\('آخر 30 يومًا', 'Last 30 days'\)" \/>/);
  assert.ok(skeletonSource.includes('<h2 class="aba-skeleton__title">{{ title() }}</h2>'));
  assert.ok(skeletonSource.includes('<strong class="aba-skeleton__subtitle">{{ subtitle() }}</strong>'));
  assert.doesNotMatch(loading, /BUSINESS SUMMARY/);
});


test('Home uses one workspace-level loading announcement and a visual KPI skeleton', () => {
  assert.match(appSource, /@if \(loading\) \{ <aba-state-message kind="loading" \[description\]="t\('جارٍ تحميل بيانات مساحة العمل…', 'Loading workspace data…'\)" \/> \}/);
  assert.doesNotMatch(home, /aba-state-message kind="loading"/,
    'the Home branch must not duplicate the shared workspace loading announcement');
  assert.match(home, /metric-grid--skeleton/,
    'the Home KPI hierarchy remains visible as a non-data skeleton');
});

test('failed payroll dashboard refresh clears stale Home metrics through the current OWNER-scoped error callback', () => {
  const start = appSource.indexOf('async refreshAfterPayrollPayment(): Promise<void>');
  // 3A-351: the CSV export moved out with the reports workspace; the next
  // method after the payroll refresh is the workspace-route applier.
  const end = appSource.indexOf('private applyInitialWorkspaceRoute(): void', start);
  const method = appSource.slice(start, end);
  const errorCallback = method.indexOf('onError: error =>');
  const staleClear = method.indexOf('this.dashboard = null;', errorCallback);
  const storedRetryError = method.indexOf('this.homeDashboardError = this.message(error);', errorCallback);
  const retryError = method.indexOf('this.error = this.homeDashboardError;', errorCallback);

  assert.ok(start >= 0 && end > start, 'post-payroll refresh method must exist');
  assert.match(method, /requestContext\.role !== 'owner'/);
  assert.match(method, /runTenantScopedRequest\(\s*this\.payrollRefreshGuard/);
  assert.ok(errorCallback >= 0 && staleClear > errorCallback && storedRetryError > staleClear && retryError > storedRetryError,
    'a failed current OWNER refresh must clear old dashboard metrics, store the Home error, then expose the retryable banner');

  const successfulDashboard = method.indexOf('this.dashboard = dashboard;');
  const clearResolvedBanner = method.indexOf("if (this.error === this.homeDashboardError) this.error = '';");
  const clearHomeError = method.indexOf("this.homeDashboardError = '';", clearResolvedBanner);
  assert.ok(successfulDashboard >= 0 && clearResolvedBanner > successfulDashboard && clearHomeError > clearResolvedBanner,
    'a successful refresh clears only the matching Home refresh banner before clearing its stored error');
  assert.match(method, /if \(this\.error === this\.homeDashboardError\) this\.error = '';/,
    'success clears the page-level banner only when it belongs to this Home refresh');
});


test('Home quick access follows the approved high-frequency destinations in stable order', () => {
  const configured = moduleCatalogSource.match(
    /export const HOME_QUICK_ACCESS_TABS:[^=]+=[\s\S]*?\[([\s\S]*?)\];/,
  );
  assert.ok(configured, 'the canonical Home quick-access list must exist');
  const tabs = [...configured[1].matchAll(/'([^']+)'/g)].map(match => match[1]);
  assert.deepEqual(tabs, ['invoices', 'customers', 'products', 'expenses', 'reports']);
  assert.match(appSource, /return WORKSPACE_MODULE_CATALOG\.filter\(module => this\.canAccessTab\(module\.tab\)\)/);
  assert.match(appSource, /return selectHomeQuickAccessModules\(this\.homeModuleCards\)/);
});


test('Home does not invent pending actions or operational alerts absent from the dashboard contract', () => {
  const dashboardStart = backendSource.indexOf('def dashboard(');
  const dashboardEnd = backendSource.indexOf('@router.get("/businesses/{business_id}/profit-loss")', dashboardStart);
  assert.ok(dashboardStart >= 0 && dashboardEnd > dashboardStart);
  const handler = backendSource.slice(dashboardStart, dashboardEnd);
  const responseStart = handler.indexOf('return {');
  assert.ok(responseStart >= 0);
  const response = handler.slice(responseStart);
  for (const field of ['"period":', '"invoiced_sales":', '"collected_payments":', '"expenses":', '"outstanding_balances":', '"limitations":']) {
    assert.ok(response.includes(field), 'dashboard response must retain ' + field);
  }
  assert.doesNotMatch(response, /pending_actions|action_queue|operational_alerts|attention_items|alert_count|pending_count/i);
  assert.doesNotMatch(home, /pending_actions|action_queue|operational_alerts|attention_items|alert_count|pending_count/i);
});


test('Home retains a failed dashboard-refresh error when navigating away and back', () => {
  const setTabStart = appSource.indexOf('setTab(tab: Tab): void {');
  const setTabEnd = appSource.indexOf('get statementBalanceEntries():', setTabStart);
  const setTab = appSource.slice(setTabStart, setTabEnd);
  const refreshStart = appSource.indexOf('async refreshAfterPayrollPayment(): Promise<void>');
  const refreshEnd = appSource.indexOf('exportReceivablesAgingCsv(): void', refreshStart);
  const refresh = appSource.slice(refreshStart, refreshEnd);
  const clearStart = appSource.indexOf('private clearWorkspaceData(): void');
  const clearEnd = appSource.indexOf('async createWorkspace(): Promise<void>', clearStart);
  const clear = appSource.slice(clearStart, clearEnd);

  assert.ok(setTabStart >= 0 && setTabEnd > setTabStart);
  assert.match(setTab, /this\.error = tab === 'overview' && this\.homeDashboardError \? this\.homeDashboardError : '';/);
  assert.match(refresh, /this\.homeDashboardError = this\.message\(error\);/);
  assert.match(refresh, /this\.homeDashboardError = '';/);
  assert.match(clear, /this\.homeDashboardError = '';/,
    'workspace changes must discard the previous workspace Home refresh error');
  // 3A-256 C6: the unread-summary count is assigned between the dashboard
  // and the error clear in the same successful load.
  assert.match(appSource, /this\.dashboard = dashboard;\s*this\.unreadSummaryCount = summaries\.filter\(item => !item\.read_at\)\.length;\s*this\.homeDashboardError = '';/,
    'a successful workspace dashboard load must clear the preserved error');
});
