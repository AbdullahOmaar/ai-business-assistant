import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import { expandTranslationCalls } from './localization-test-helpers.ts';

const source = expandTranslationCalls(readFileSync(new URL('./shared/ui/aba-mobile-app-header.component.ts', import.meta.url), 'utf8'));
const styles = readFileSync(new URL('./shared/ui/aba-mobile-app-header.component.css', import.meta.url), 'utf8');
const appSource = expandTranslationCalls(
  readFileSync(new URL('./app.component.ts', import.meta.url), 'utf8')
  + '\n'
  + readFileSync(new URL('./app.component.css', import.meta.url), 'utf8')
);
// 3A-921 F1d: the install-help rules live in the auth screen component now.
const authScreenSource = readFileSync(new URL('./auth-screen.component.ts', import.meta.url), 'utf8');
const apiSource = readFileSync(new URL('./api.service.ts', import.meta.url), 'utf8');

test('mobile app header is an isolated standalone presentation component with explicit workspace and navigation contracts', () => {
  assert.match(source, /selector: 'aba-mobile-app-header'/);
  assert.match(source, /standalone: true/);
  assert.match(source, /@Input\(\) appVersion = ''/);
  assert.match(source, /@Input\(\) workspaceName = ''/);
  assert.match(source, /@Input\(\) businesses: Business\[\] = \[\]/);
  assert.match(source, /@Input\(\) selectedBusinessId = ''/);
  assert.match(source, /@Input\(\) pageTitle = ''/);
  assert.match(source, /@Input\(\) showGreeting = false/);
  assert.match(source, /@if \(showGreeting\) \{/);
  assert.match(source, /t\('أهلاً بعودتك', 'Welcome back'\)/);
  assert.match(appSource, /\[showGreeting\]="tab === 'overview'"/);
  for (const output of ['homeRequested', 'businessChange', 'notificationsRequested', 'assistantRequested', 'languageToggleRequested', 'signOutRequested']) {
    assert.ok(source.includes('@Output() ' + output + ' = new EventEmitter'), 'expected output contract for ' + output);
  }
  assert.match(source, /styleUrl: '\.\/aba-mobile-app-header\.component\.css'/);
});

test('mobile header removes duplicate version chrome and uses existing workspace records only', () => {
  assert.doesNotMatch(source, /v\{\{ appVersion \}\}/, 'the compact mobile header must not repeat the app version');
  assert.match(source, /@if \(businesses\.length > 1\) \{/);
  assert.match(source, /<label class="workspace-switch">[\s\S]*?<select/);
  assert.match(source, /\[ngModel\]="selectedBusinessId"/);
  assert.match(source, /businessChange\.emit\(\$event\)/);
  assert.match(source, /business\.name/);
  assert.match(appSource, /\[appVersion\]="appVersion"/);
  assert.match(appSource, /\[workspaceName\]="tenantWorkspaceName"/);
  assert.match(appSource, /\[businesses\]="businesses"/);
  assert.match(appSource, /\(businessChange\)="switchBusiness\(\$event\)"/);
  assert.match(appSource, /readonly appVersion = APP_BUILD_INFO\.version/);
});

// 3A-256 C6: the bell badge shows only unread scheduled summaries
// (a delivered summary whose read_at is still null). Manual
// notifications carry no unread signal, so nothing invents a count
// for them — the earlier "no unread counts" rule is superseded by
// this design, which the backend supports with a real read marker.
test('mobile header badge shows unread scheduled summaries only', () => {
  assert.match(source, /notificationsRequested\.emit\(\)/);
  assert.match(source, /assistantRequested\.emit\(\)/);
  assert.match(appSource, /\(notificationsRequested\)="setTab\('notifications'\)"/);
  assert.match(appSource, /\(assistantRequested\)="setTab\('assistant'\)"/);
  assert.match(source, /@Input\(\) unreadSummaryCount = 0/);
  assert.match(source, /@if \(unreadSummaryCount > 0\) \{/);
  assert.match(source, /unreadSummaryCount > 9 \? '9\+' : unreadSummaryCount/);
  // Note: source is the translation-expanded header, so the key appears
  // as its ar/en strings, not as the raw catalog key.
  assert.match(source, /t\('ملخصات غير مقروءة: \{count\}', 'Unread summaries: \{count\}', \{count: unreadSummaryCount\}\)/);
  assert.match(styles, /\.notification-badge/);
  assert.match(appSource, /\[unreadSummaryCount\]="unreadSummaryCount"/);
  assert.match(appSource, /this\.unreadSummaryCount = summaries\.filter\(item => !item\.read_at\)\.length/);
  assert.match(appSource, /this\.unreadSummaryCount = items\.filter\(item => !item\.read_at\)\.length/);
  const notificationType = apiSource.match(/export interface NotificationRecord \{[^}]+\}/)?.[0] ?? '';
  assert.ok(notificationType, 'the current notification contract must remain discoverable');
  assert.doesNotMatch(notificationType, /unread|is_read/i);
  const summaryType = apiSource.match(/export interface ScheduledSummary \{[^}]+\}/)?.[0] ?? '';
  assert.ok(summaryType, 'the scheduled summary contract must remain discoverable');
  assert.match(summaryType, /read_at: string \| null/);
});

test('mobile account entry is keyboard-dismissible and reuses existing language and sign-out actions', () => {
  assert.match(source, /aria-expanded/);
  assert.match(source, /aria-controls/);
  assert.match(source, /@HostListener\('document:keydown\.escape'\)/);
  assert.match(source, /@HostListener\('document:pointerdown'/);
  assert.match(source, /this\.languageToggleRequested\.emit\(\)/);
  assert.match(source, /this\.signOutRequested\.emit\(\)/);
  assert.match(source, /requestLanguageToggle\(\): void \{[\s\S]*?this\.languageToggleRequested\.emit\(\);[\s\S]*?queueMicrotask\(\(\) => this\.profileTrigger\?\.nativeElement\.focus\(\)\);/,
    'closing the language menu must restore focus to the profile trigger after the language update');
  assert.match(appSource, /\(languageToggleRequested\)="toggleLanguage\(\)"/);
  assert.match(appSource, /\(signOutRequested\)="logout\(\)"/);
});

test('mobile header has compact responsive RTL-safe layout and accessible tap targets', () => {
  assert.match(styles, /@media \(max-width: 760px\)/);
  assert.match(styles, /@media \(max-width: 380px\)/);
  assert.match(styles, /min-width: 0/);
  assert.match(styles, /overflow-wrap: anywhere/);
  assert.ok(appSource.includes('env(safe-area-inset-top'));
  assert.match(appSource, /class="mobile-install-card"/);
  assert.match(appSource, /class="install-help install-help-inline"/);
  assert.ok(authScreenSource.includes('.install-help-inline{position:static;'), 'install help is in normal document flow');
  assert.doesNotMatch(appSource, /install-cta-visible|install-help-open|install-floating|install-help-floating/);
  assert.match(source, /aria-live="polite" aria-atomic="true"/);
  assert.doesNotMatch(styles, /:host-context\(\.shell\.install-(?:cta-visible|help-open)\)/);
  assert.match(styles, /inset-inline-end/);
  assert.match(styles, /min-height: 44px/);
  assert.match(appSource, /\.workspace-bar\{display:none!important\}/);
  assert.doesNotMatch(appSource, /class="mobile-page-heading"/);
});


test('mobile header consumes shared semantic tokens rather than a one-off palette', () => {
  for (const token of [
    '--aba-color-surface',
    '--aba-color-surface-subtle',
    '--aba-color-info-soft',
    '--aba-color-info-border',
    '--aba-color-info-text',
    '--aba-color-primary-soft',
    '--aba-color-primary-strong',
    '--aba-shadow-popover',
    '--aba-z-index-dropdown',
  ]) {
    assert.ok(styles.includes('var(' + token), 'expected shared semantic token ' + token);
  }
  assert.doesNotMatch(styles, /(?:background|color|border(?:-color)?):\s*#(?:bfdbfe|eff6ff|1e40af|1d4ed8|2563eb|dbeafe)/i,
    'the header must not carry a second hard-coded blue palette');
  assert.match(styles, /\.account-menu \{[^}]*background: var\(--aba-color-surface, #ffffff\)/,
    'the account popover must use the shared surface token');
});


test('mobile header interactive controls meet the 44px touch-target baseline', () => {
  assert.match(styles, /\.brand-button \{[^}]*width: 44px;[^}]*height: 44px;/);
  assert.match(styles, /\.workspace-switch select \{[^}]*min-height: 44px;/);
  assert.match(styles, /\.assistant-shortcut \{[^}]*min-height: 44px;/);
  assert.match(styles, /\.icon-button,\s*\.profile-trigger \{[^}]*width: 44px;[^}]*height: 44px/);
  assert.match(styles, /\.account-action \{[^}]*min-height: 44px/);
});


test('mobile app header and install guidance stay in normal document flow', () => {
  assert.match(styles, /:host\s*\{[^}]*position:\s*relative/s);
  assert.doesNotMatch(styles, /:host\s*\{[^}]*position:\s*sticky/s);
  assert.match(appSource, /class="mobile-install-card"/);
  assert.match(appSource, /class="install-help install-help-inline"/);
  assert.match(appSource, /mobile-install-button/);
  assert.doesNotMatch(appSource, /install-cta-visible|install-help-open|install-floating|install-help-floating/);
  // Narrow-input fix (2026-11-22): at ≤220px the install banner's copy
  // column is narrower than the longest title word ("assistant"), so the
  // title's last line slid under the Install button. The card stacks: the
  // title gets the full width and the button goes full-width below. NEW
  // assertions (no old assertions — the card was a row at every width).
  assert.match(appSource, /@media\(max-width:220px\)\{[\s\S]*?\.mobile-install-card\{flex-direction:column;align-items:stretch\}/);
  assert.match(appSource, /@media\(max-width:220px\)\{[\s\S]*?\.mobile-install-button\{width:100%\}/);
});

test('mobile page title changes are announced politely without moving focus', () => {
  // T18 Slice H: the h1 keeps its polite live region. The amber octagram
  // marker is a ::before pseudo-element (design-system.css), not a DOM span
  // inside the h1: a real span adds a second box to Range.getClientRects(),
  // which the mobile E2E title check reads as a second rendered line
  // (2026-11-21 regression at b558cbd). The h1 holds only the title text.
  assert.match(source, /<h1 aria-live="polite" aria-atomic="true">\{\{ pageTitle \}\}<\/h1>/);
  assert.doesNotMatch(source, /aiba-page-title-marker/);
});


test('mobile account menu dismisses when another header control is activated', () => {
  assert.match(source, /const accountMenu = this\.host\.nativeElement\.querySelector\('\.account-menu'\)/);
  assert.match(source, /this\.profileTrigger\?\.nativeElement\.contains\(target\) \|\| accountMenu\?\.contains\(target\)/);
  assert.doesNotMatch(source, /this\.host\.nativeElement\.contains\(target\)/);
});


test('mobile account menu closes when keyboard focus leaves without stealing focus', () => {
  assert.ok(source.includes("@HostListener('document:focusin', ['$event'])"));
  const handlerStart = source.indexOf('closeProfileMenuOnOutsideFocus(event: FocusEvent): void {');
  const handlerEnd = source.indexOf('\n  }', handlerStart);
  assert.ok(handlerStart >= 0 && handlerEnd > handlerStart, 'expected an outside-focus dismissal handler');
  const handler = source.slice(handlerStart, handlerEnd);
  assert.match(handler, /if \(!this\.profileMenuOpen\) return/);
  assert.match(handler, /const target = event\.target/);
  assert.match(handler, /this\.profileTrigger\?\.nativeElement\.contains\(target\) \|\| accountMenu\?\.contains\(target\)/);
  assert.match(handler, /this\.profileMenuOpen = false/);
  assert.doesNotMatch(handler, /\.focus\(\)/, 'Tab navigation must remain on the newly focused control');
});


test('mobile page title stays compact beside fixed actions on narrow phone widths', () => {
  assert.match(styles, /@media \(max-width: 420px\) \{\s*\.page-copy h1 \{ font-size: 16px; \}/);
});


test('Arabic mobile page titles preserve natural connected-script letter spacing', () => {
  assert.match(styles, /\.mobile-app-header\[dir="rtl"\] \.page-copy h1 \{ letter-spacing: normal; \}/);
});


// 3A-256 C6: the bell's accessible name is conditional — it announces
// the unread-summary count when there is one, and falls back to the
// plain "Notifications" label otherwise.
test('icon-only assistant, notification and profile controls expose names and visible affordance', () => {
  assert.match(source, /class="assistant-shortcut"[\s\S]*?\[attr.aria-label\]="t\('افتح المساعد الذكي', 'Open AI assistant'\)"[\s\S]*?\[attr.title\]="t\('افتح المساعد الذكي', 'Open AI assistant'\)"/);
  assert.match(source, /class="icon-button notification-button"[\s\S]*?\[attr.aria-label\]="unreadSummaryCount > 0 \? t\('ملخصات غير مقروءة: \{count\}', 'Unread summaries: \{count\}', \{count: unreadSummaryCount\}\) : t\('الإشعارات', 'Notifications'\)"[\s\S]*?\[attr.title\]="unreadSummaryCount > 0 \? t\('ملخصات غير مقروءة: \{count\}', 'Unread summaries: \{count\}', \{count: unreadSummaryCount\}\) : t\('الإشعارات', 'Notifications'\)"/);
  assert.match(source, /class="profile-trigger"[\s\S]*?\[attr.aria-label\]="t\('خيارات الحساب', 'Account options'\)"[\s\S]*?\[attr.title\]="t\('خيارات الحساب', 'Account options'\)"/);
  assert.match(styles, /\.header-actions :is\(\.icon-button,\.profile-trigger\):hover/);
});

test('mobile page titles wrap instead of being ellipsized beside fixed header actions', () => {
  assert.match(styles, /\.page-copy h1 \{[\s\S]*?overflow: visible;[\s\S]*?white-space: normal;[\s\S]*?-webkit-line-clamp: unset;/);
  assert.match(styles, /@media\(max-width:480px\)\{[\s\S]*?\.assistant-shortcut\{width:44px;max-width:44px;padding:0\}/);
  assert.match(styles, /\.assistant-shortcut span:last-child\{display:none\}/);
});
