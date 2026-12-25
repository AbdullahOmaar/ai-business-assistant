// 3A-965 EXC — the in-product Experience Center: pins the component
// seam (presentational, shell-owned state), the auth-screen entry, the
// single reused demo-login flow, the DESIGNED disabled state (a 404
// from the demo endpoint renders i18n copy — never the raw English
// server detail), and ar/en parity for the experience.* i18n block.
// The backend contract (opt-in demo session, 404 while disabled) is
// covered by backend/tests/test_demo_auth_api.py and
// docs/PUBLIC_DEMO_ACCESS.md.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import test from 'node:test';

const appDirectory = dirname(fileURLToPath(import.meta.url));
const component = readFileSync(resolve(appDirectory, 'experience-center.component.ts'), 'utf8');
const classifier = readFileSync(resolve(appDirectory, 'experience-center-utils.ts'), 'utf8');
const app = readFileSync(resolve(appDirectory, 'app.component.ts'), 'utf8');
const authScreen = readFileSync(resolve(appDirectory, 'auth-screen.component.ts'), 'utf8');
const publicDirectory = resolve(appDirectory, '../../public/i18n');
const arabic = JSON.parse(readFileSync(resolve(publicDirectory, 'ar.json'), 'utf8'));
const english = JSON.parse(readFileSync(resolve(publicDirectory, 'en.json'), 'utf8'));

test('experience center is a standalone presentational component', () => {
  assert.ok(component.includes("selector: 'aba-experience-center'"));
  assert.ok(component.includes('standalone: true'));
  for (const input of ['loading', 'error', 'demoDisabled', 'language', 'appVersion', 'releaseLineLabel']) {
    assert.ok(component.includes(`@Input() ${input}`), `missing input: ${input}`);
  }
  for (const output of ['demoLoginRequest', 'backRequest', 'toggleLanguageRequest']) {
    assert.ok(component.includes(`@Output() ${output}`), `missing output: ${output}`);
  }
  // The component holds no auth/session logic of its own.
  assert.doesNotMatch(component, /createDemoSession|signInWithCustomToken|ApiService|AuthService/);
});

test('intro and capabilities render from the i18n catalog only', () => {
  for (const key of [
    'experience.eyebrow',
    'experience.title',
    'experience.intro',
    'experience.capabilitiesTitle',
    'experience.capability.invoices.title',
    'experience.capability.invoices.text',
    'experience.capability.assistant.title',
    'experience.capability.assistant.text',
    'experience.capability.reports.title',
    'experience.capability.reports.text',
    'experience.capability.ledger.title',
    'experience.capability.ledger.text',
    'experience.demoButton',
    'experience.back',
  ]) {
    assert.ok(component.includes(`t('${key}')`), `template must render ${key} from the catalog`);
  }
  // No inline Arabic copy anywhere in the component source.
  assert.doesNotMatch(component, /[\u0621-\u063A\u0641-\u064A]{2,}/);
});

test('the center is reachable from the auth screen and renders only while signed out', () => {
  assert.ok(authScreen.includes('@Output() experienceCenterRequest'));
  assert.ok(authScreen.includes("(click)=\"experienceCenterRequest.emit()\""));
  assert.ok(authScreen.includes("t('experience.entry')"));
  // The entry sits in the same signed-out-only region as the demo button.
  const demoRegion = authScreen.slice(authScreen.indexOf('@if (!signingUp)'), authScreen.indexOf('signingUpChange.emit'));
  assert.ok(demoRegion.includes('experience-entry-button'));
  assert.ok(app.includes('(experienceCenterRequest)="openExperienceCenter()"'));
  // The shell renders the center inside the signed-out branch, before
  // the auth screen, and the signed-in workspace branch is untouched.
  const signedOutBranch = app.indexOf('@if (!initialized || (startupFailed && !staleWorkspaceCacheActive) || setupNeeded || !signedIn)');
  const centerRender = app.indexOf('<aba-experience-center');
  const authRender = app.indexOf('<aba-auth-screen');
  const workspaceBranch = app.indexOf('<aside class="sidebar"');
  assert.ok(signedOutBranch >= 0 && signedOutBranch < centerRender && centerRender < authRender && authRender < workspaceBranch);
  assert.ok(app.includes('@if (experienceCenterOpen)'));
  assert.ok(app.includes('[releaseLineLabel]="releaseLineLabel"'));
});

test('the demo button reuses the one existing demo-login flow', () => {
  assert.ok(component.includes('(click)="demoLoginRequest.emit()"'));
  assert.ok(app.includes('(demoLoginRequest)="submitExperienceDemoLogin()"'));
  // Both entry points run through the single shared flow — no second
  // auth path was created for the center.
  const slotSelection = app.slice(app.indexOf('private selectedDemoTenantSlot'), app.indexOf('private async runDemoLogin'));
  assert.ok(slotSelection.includes("getAll('demoTenant')"));
  assert.ok(slotSelection.includes("values.length !== 1"));
  assert.ok(slotSelection.includes("values[0] !== 'A' && values[0] !== 'B'"));
  const sharedFlow = app.slice(app.indexOf('private async runDemoLogin'));
  assert.ok(sharedFlow.includes('const slot = this.selectedDemoTenantSlot()'));
  assert.ok(sharedFlow.includes('this.api.createDemoSession(slot)'));
  assert.ok(sharedFlow.includes('this.auth.signInWithCustomToken('));
  assert.ok(sharedFlow.includes('await this.loadBusinesses()'));
  assert.doesNotMatch(app + authScreen, /config\.demo\?\.email|config\.demo\.password|auth\.signIn\(config\.demo/);
  const authEntry = app.slice(app.indexOf('async submitDemoLogin'), app.indexOf('private async runDemoLogin'));
  assert.ok(authEntry.includes('await this.runDemoLogin()'));
  const centerEntry = app.slice(app.indexOf('async submitExperienceDemoLogin'), app.indexOf('async logout'));
  assert.ok(centerEntry.includes('await this.runDemoLogin()'));
});

test('a disabled demo endpoint renders the designed state, never the raw detail', () => {
  // The disabled branch renders catalog copy through the state message.
  const disabledBranch = component.slice(component.indexOf('@if (demoDisabled)'), component.indexOf('} @else {'));
  assert.ok(disabledBranch.includes('<aba-state-message kind="info"'));
  assert.ok(disabledBranch.includes("[title]=\"t('experience.disabled.title')\""));
  assert.ok(disabledBranch.includes("[description]=\"t('experience.disabled.text')\""));
  // The raw server detail is never bound into the template; the
  // side-effect-free classifier lives outside this deferred component.
  assert.equal(component.split('Demo access is not enabled.').length - 1, 0);
  assert.ok(!component.slice(component.indexOf('template:')).includes('Demo access is not enabled.'));
  assert.equal(classifier.split('Demo access is not enabled.').length - 1, 1);
  // Detection: the documented 404 signal, with the exact detail as a
  // fallback (docs/PUBLIC_DEMO_ACCESS.md).
  assert.ok(classifier.includes('export function isDemoAccessDisabledError'));
  assert.ok(classifier.includes('value.status === 404'));
  // The shell checks the disabled signal BEFORE the generic handled
  // message, and routes it to the center's own state — not the auth
  // card's error.
  const centerEntry = app.slice(app.indexOf('async submitExperienceDemoLogin'), app.indexOf('async logout'));
  assert.ok(centerEntry.indexOf('isDemoAccessDisabledError(error)') < centerEntry.indexOf("this.message(error, 'auth')"));
  assert.ok(centerEntry.includes('this.experienceDemoDisabled = true'));
  assert.ok(centerEntry.includes("this.experienceError = this.message(error, 'auth')"));
  assert.ok(!centerEntry.includes("this.error = this.message"));
});

test('the page carries the version line built from the build metadata', () => {
  assert.ok(component.includes('{{ releaseLineLabel }}'));
  assert.ok(component.includes('UI v{{ appVersion }}'));
  const centerRender = app.slice(app.indexOf('<aba-experience-center'), app.indexOf('<aba-auth-screen'));
  assert.ok(centerRender.includes('[appVersion]="appVersion"'));
  assert.ok(centerRender.includes('[releaseLineLabel]="releaseLineLabel"'));
});

test('experience i18n keys are in exact ar/en parity and non-empty', () => {
  const flatten = (value: Record<string, unknown>, prefix = '', result: Record<string, string> = {}): Record<string, string> => {
    for (const [key, entry] of Object.entries(value)) {
      const full = prefix ? `${prefix}.${key}` : key;
      if (entry && typeof entry === 'object') flatten(entry as Record<string, unknown>, full, result);
      else result[full] = entry as string;
    }
    return result;
  };
  const arKeys = flatten(arabic.experience, 'experience');
  const enKeys = flatten(english.experience, 'experience');
  assert.deepEqual(Object.keys(arKeys).sort(), Object.keys(enKeys).sort());
  for (const [key, value] of Object.entries(arKeys)) {
    assert.ok(typeof value === 'string' && value.trim().length > 0, `empty ar key: ${key}`);
    assert.ok(typeof enKeys[key] === 'string' && enKeys[key].trim().length > 0, `empty en key: ${key}`);
  }
  // The designed disabled title is the owner's wording in Arabic.
  assert.equal(arabic.experience.disabled.title, 'التجربة غير مفعّلة حاليًا');
  assert.ok(arabic.experience.entry.length > 0 && english.experience.entry.length > 0);
});
