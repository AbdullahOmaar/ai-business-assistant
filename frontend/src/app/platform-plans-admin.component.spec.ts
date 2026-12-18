import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

const component = readFileSync(new URL('./platform-plans-admin.component.ts', import.meta.url), 'utf8');
const admin = readFileSync(new URL('./platform-admin.component.ts', import.meta.url), 'utf8');
const api = readFileSync(new URL('./api.service.ts', import.meta.url), 'utf8');

test('Platform Admin exposes the plan catalogue in the existing bilingual admin shell', () => {
  assert.match(admin, /section === 'plans'/);
  assert.match(admin, /PlatformPlansAdminComponent/);
  assert.match(component, /Plans & entitlements/);
  assert.match(component, /الباقات والخصائص/);
  assert.match(component, /language === 'ar' \? 'rtl' : 'ltr'/);
});

test('plan management is restricted to the bootstrap super-admin and drafts are immutable after publication', () => {
  assert.match(admin, /\[canManage\]="canManagePlatformRoles"/);
  assert.match(component, /canManage && plan.status === 'draft'/);
  assert.match(component, /Published versions are immutable/);
  assert.match(api, /platformPublishPlan\(/);
});

test('tenant plan assignment and explicit feature and limit overrides use API service methods', () => {
  assert.match(component, /platformAssignPlan\(/);
  assert.match(component, /platformSetFeatureOverride\(/);
  assert.match(component, /platformSetLimitOverride\(/);
  assert.match(component, /platformBusinessEntitlements\(/);
  assert.match(api, /\/api\/v1\/platform-admin\/businesses/);
});

test('commercial pricing remains unset and no payment or checkout action is exposed', () => {
  assert.match(component, /price_amount: string \| null/);
  assert.match(component, /Price unset/);
  assert.match(component, /No payment, billing or public price publication/);
  assert.doesNotMatch(component, /checkout|paymentIntent|chargeCard/i);
});
