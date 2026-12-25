import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

const app = readFileSync(new URL('./app.component.ts', import.meta.url), 'utf8');
// 3A-921 F1d: the sign-in card lives in the auth screen component now.
const authScreen = readFileSync(new URL('./auth-screen.component.ts', import.meta.url), 'utf8');
const auth = readFileSync(new URL('./auth.service.ts', import.meta.url), 'utf8');
const api = readFileSync(new URL('./api.service.ts', import.meta.url), 'utf8');

test('login offers a localized public demo action only outside sign-up mode', () => {
  assert.match(authScreen, /@if \(!signingUp\)/);
  assert.match(authScreen, /class="demo-login-button"/);
  assert.match(app, /submitDemoLogin\(\)/);
  assert.match(authScreen, /demo\.login\.button/);
  assert.match(authScreen, /demo\.login\.note/);
});

test('demo login requires explicit A/B slot and never falls back to shared credentials', () => {
  assert.match(app, /selectedDemoTenantSlot\(\): 'A' \| 'B'/);
  assert.match(app, /getAll\('demoTenant'\)/);
  assert.match(app, /values\.length !== 1/);
  assert.match(app, /this\.api\.createDemoSession\(slot\)/);
  assert.doesNotMatch(app, /config\.demo\?\.email|config\.demo\.password/);
  assert.match(auth, /signInWithIdToken\(/);
  assert.match(auth, /getDemoIdToken\(/);
  assert.match(auth, /securetoken\.googleapis\.com/);
  assert.match(api, /createDemoSession\(tenantSlot: 'A' \| 'B'\)/);
  assert.match(api, /id_token/);
  assert.match(api, /refresh_token/);
  assert.match(app, /this\.auth\.signInWithIdToken\(/);
  assert.match(api, /JSON\.stringify\(\{ tenant_slot: tenantSlot \}\)/);
  assert.match(api, /cache: 'no-store'/);
  assert.doesNotMatch(app + auth + api, /admin@demo-aiba\.test|N8v!q4L|custom_token/);
});

test('legacy demo session request remains public, POST-only, and not cached', () => {
  const start = api.indexOf('async createDemoSession');
  const end = api.indexOf('private async request', start);
  const method = api.slice(start, end < 0 ? undefined : end);
  assert.match(method, /method: 'POST'/);
  assert.match(method, /cache: 'no-store'/);
  assert.doesNotMatch(method, /Authorization|idToken\(\)|custom_token/);
});
