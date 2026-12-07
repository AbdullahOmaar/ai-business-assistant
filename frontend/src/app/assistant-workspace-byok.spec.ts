// 3A-961 D5 — customer BYOK keys inside the assistant settings panel
// (the app's only settings surface; no new tab, no new screen): pins on
// the component seam (block, keys, load wiring, two-step actions), the
// ApiService methods, and ar/en parity for the new i18n block. The
// backend contract (owner-only, encrypted storage, fingerprint + last4
// only, audit events) is covered by backend/tests/test_byok_keys.py.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import test from 'node:test';

const appDirectory = dirname(fileURLToPath(import.meta.url));
const component = readFileSync(resolve(appDirectory, 'assistant-workspace.component.ts'), 'utf8');
const persistence = readFileSync(resolve(appDirectory, 'assistant-persistence.ts'), 'utf8');
const apiService = readFileSync(resolve(appDirectory, 'api.service.ts'), 'utf8');
const backend = readFileSync(resolve(appDirectory, '../../../backend/app/byok_settings.py'), 'utf8');
const publicDirectory = resolve(appDirectory, '../../public/i18n');
const arabic = JSON.parse(readFileSync(resolve(publicDirectory, 'ar.json'), 'utf8'));
const english = JSON.parse(readFileSync(resolve(publicDirectory, 'en.json'), 'utf8'));

test('settings panel renders the BYOK section (owner-only)', () => {
  for (const key of [
    'ui.assistantSettings.byok.title',
    'ui.assistantSettings.byok.enable',
    'ui.assistantSettings.byok.enableHint',
    'ui.assistantSettings.byok.newKey',
    'ui.assistantSettings.byok.newKeyPlaceholder',
    'ui.assistantSettings.byok.add',
    'ui.assistantSettings.byok.confirmAdd',
    'ui.assistantSettings.byok.cancel',
    'ui.assistantSettings.byok.rotate',
    'ui.assistantSettings.byok.revoke',
    'ui.assistantSettings.byok.confirmRotate',
    'ui.assistantSettings.byok.confirmRevoke',
    'ui.assistantSettings.byok.verify',
    'ui.assistantSettings.byok.none',
    'ui.assistantSettings.byok.confirmAddHint',
    'ui.assistantSettings.byok.confirmRotateHint',
    'ui.assistantSettings.byok.confirmRevokeHint',
  ]) {
    assert.ok(component.includes(`t('${key}')`), `missing template key: ${key}`);
  }
  // The whole section is owner-gated (staff never see key material
  // or the toggle); the toggle itself is a plain checkbox like the
  // transport switch.
  assert.ok(component.includes("@if (isOwner) {\n            <div class=\"assistant-transport\">\n              <strong>{{ t('ui.assistantSettings.byok.title') }}</strong>"));
  assert.ok(component.includes('(change)="toggleByok($any($event.target).checked)" [disabled]="byokBusy"'));
  // The key input is a password field — the key is never shown after
  // saving, and never interpolated into the template.
  assert.ok(component.includes('type="password" [(ngModel)]="byokNewKey"'));
  assert.ok(!component.includes('{{ byokNewKey }}'), 'the key must never render');
  // Two-step confirmation: request* opens the confirm step (with the
  // key field for add/rotate), confirm* posts.
  assert.ok(component.includes('(click)="requestByokAdd()"'));
  assert.ok(component.includes('(click)="confirmByokAdd()"'));
  assert.ok(component.includes('(click)="requestByokRotate(key.id)"'));
  assert.ok(component.includes('(click)="confirmByokRotate()"'));
  assert.ok(component.includes('(click)="requestByokRevoke(key.id)"'));
  assert.ok(component.includes('(click)="confirmByokRevoke()"'));
  assert.ok(component.includes('(click)="verifyByokKey(key.id)"'));
  // Only fingerprint + last 4 chars render — never the key itself.
  assert.ok(component.includes('key.key_fingerprint.slice(0, 12)'));
  assert.ok(component.includes('key.key_last4'));
  // No user-visible copy in source: all BYOK copy lives in the i18n
  // catalog.
  assert.ok(!component.includes('مفتاحك الخاص'));
  assert.ok(!persistence.includes('مفتاحك الخاص'));
});

test('BYOK load defaults OFF and loads the owner-only list', () => {
  // The switch loads with the rest of the settings panel (one load);
  // only an explicit "true" enables it — absence means off.
  assert.ok(component.includes("settingsValue(settings, BYOK_ENABLED_SETTING_KEY, 'false')"));
  assert.ok(component.includes("this.byokEnabled = settingsValue(settings, BYOK_ENABLED_SETTING_KEY, 'false').trim().toLowerCase() === 'true'"));
  // The key list is owner-only (403 for staff), so it loads only for
  // the owner; everyone else gets an empty list.
  assert.ok(component.includes('this.isOwner ? await this.api.listByokKeys(requestContext.workspaceId) : []'));
  assert.ok(component.includes('this.byokKeys = byokKeys;'));
});

test('BYOK actions call the new ApiService methods', () => {
  assert.ok(apiService.includes('listByokKeys(businessId: string): Promise<ByokKeyView[]>'));
  assert.ok(apiService.includes('listByokModelTiers(businessId: string): Promise<ByokModelTier[]>'));
  assert.ok(apiService.includes('toggleByok(businessId: string, enabled: boolean): Promise<ByokToggleResult>'));
  assert.ok(apiService.includes('addByokKey(businessId: string, provider: string, apiKey: string): Promise<ByokKeyView>'));
  assert.ok(apiService.includes('rotateByokKey(businessId: string, keyId: string, apiKey: string): Promise<ByokKeyView>'));
  assert.ok(apiService.includes('revokeByokKey(businessId: string, keyId: string): Promise<ByokKeyView>'));
  assert.ok(apiService.includes('verifyByokKey(businessId: string, keyId: string): Promise<ByokKeyVerifyResult>'));
  assert.ok(component.includes('this.api.toggleByok(requestContext.workspaceId, checked)'));
  // The provider is inferred from the key's shape (sk- = openai,
  // AIza/AQ. = gemini) instead of being hardcoded, so a Gemini key can
  // be added from the same screen; an unrecognised shape never posts.
  assert.ok(component.includes('this.api.addByokKey(requestContext.workspaceId, provider, apiKey)'));
  assert.ok(component.includes("if (candidate.startsWith('sk-')) return 'openai';"));
  assert.ok(component.includes("if (candidate.startsWith('AIza') || candidate.startsWith('AQ.')) return 'gemini';"));
  assert.ok(component.includes("this.settingsError = this.t('ui.assistantSettings.byok.addError');"));
  assert.ok(component.includes('this.api.rotateByokKey(requestContext.workspaceId, keyId, apiKey)'));
  assert.ok(component.includes('this.api.revokeByokKey(requestContext.workspaceId, keyId)'));
  assert.ok(component.includes('this.api.verifyByokKey(requestContext.workspaceId, keyId)'));
  // The key field is cleared after every attempt — the key is never
  // kept in component state.
  assert.ok(component.includes('this.byokNewKey = \'\';'));
});

test('frontend and backend agree on the BYOK key and default', () => {
  assert.ok(persistence.includes("BYOK_ENABLED_SETTING_KEY = 'byok.enabled'"));
  assert.ok(backend.includes('BYOK_ENABLED_KEY = "byok.enabled"'));
  assert.ok(backend.includes('DEFAULT OFF'));
});

test('assistantSettings.byok i18n keys are in exact ar/en parity', () => {
  const arKeys = Object.keys(arabic.ui.assistantSettings.byok).sort();
  const enKeys = Object.keys(english.ui.assistantSettings.byok).sort();
  assert.deepEqual(arKeys, enKeys);
  for (const key of arKeys) {
    assert.ok(typeof arabic.ui.assistantSettings.byok[key] === 'string' && arabic.ui.assistantSettings.byok[key].length > 0, `empty ar key: ${key}`);
    assert.ok(typeof english.ui.assistantSettings.byok[key] === 'string' && english.ui.assistantSettings.byok[key].length > 0, `empty en key: ${key}`);
  }
  // The verified message carries the model count through the
  // {{count}} placeholder in both catalogs.
  assert.ok(arabic.ui.assistantSettings.byok.verified.includes('{{count}}'));
  assert.ok(english.ui.assistantSettings.byok.verified.includes('{{count}}'));
});
