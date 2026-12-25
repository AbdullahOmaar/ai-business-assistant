import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

const component = readFileSync(new URL('./platform-plans-admin.component.ts', import.meta.url), 'utf8');
const admin = readFileSync(new URL('./platform-admin.component.ts', import.meta.url), 'utf8');
const api = readFileSync(new URL('./api.service.ts', import.meta.url), 'utf8');

test('Platform Admin exposes the plan catalogue in the existing bilingual admin shell', () => {
  assert.ok(admin.includes("section === 'plans'"));
  assert.ok(admin.includes('PlatformPlansAdminComponent'));
  assert.ok(component.includes("t('app.platformPlans.copy.title')"));
  const ar = JSON.parse(readFileSync(new URL('../../public/i18n/ar.json', import.meta.url), 'utf8'));
  const en = JSON.parse(readFileSync(new URL('../../public/i18n/en.json', import.meta.url), 'utf8'));
  assert.equal(ar.app.platformPlans.copy.title, 'الباقات والخصائص');
  assert.equal(en.app.platformPlans.copy.title, 'Plans & entitlements');
  assert.ok(component.includes("language === 'ar' ? 'rtl' : 'ltr'"));
});

test('plan management is restricted to the bootstrap super-admin and drafts are immutable after publication', () => {
  assert.ok(admin.includes('[canManage]="canManagePlatformRoles"'));
  assert.ok(component.includes("canManage && plan.status === 'draft'"));
  assert.ok(component.includes("t('app.platformPlans.copy.createPlanHint')"));
  const en = JSON.parse(readFileSync(new URL('../../public/i18n/en.json', import.meta.url), 'utf8'));
  assert.match(en.app.platformPlans.copy.createPlanHint, /Published versions are immutable/);
  assert.ok(api.includes('platformPublishPlan('));
});

test('Platform Admin can explicitly select only a published default trial plan', () => {
  assert.ok(api.includes('is_default_trial: boolean'));
  assert.ok(api.includes('platformSetDefaultTrialPlan('));
  assert.ok(api.includes('/default-trial'));
  assert.ok(component.includes('setDefaultTrialPlan(plan)'));
  assert.ok(component.includes("t('app.platformPlans.copy.setDefaultTrial')"));
  assert.ok(component.includes("t('app.platformPlans.copy.defaultTrialSelected')"));
  const ar = JSON.parse(readFileSync(new URL('../../public/i18n/ar.json', import.meta.url), 'utf8'));
  const en = JSON.parse(readFileSync(new URL('../../public/i18n/en.json', import.meta.url), 'utf8'));
  assert.ok(ar.app.platformPlans.copy.setDefaultTrial);
  assert.ok(en.app.platformPlans.copy.setDefaultTrial);
});

test('tenant plan assignment and explicit feature and limit overrides use API service methods', () => {
  assert.ok(component.includes('platformAssignPlan('));
  assert.ok(component.includes('platformSetFeatureOverride('));
  assert.ok(component.includes('platformSetLimitOverride('));
  assert.ok(component.includes('platformBusinessEntitlements('));
  assert.ok(api.includes('/api/v1/platform-admin/businesses/'));
});

test('commercial pricing remains unset and no payment or checkout action is exposed', () => {
  assert.ok(api.includes('price_amount: string | null'));
  assert.ok(component.includes("t('app.platformPlans.copy.priceUnset')"));
  assert.ok(component.includes("t('app.platformPlans.copy.noPayments')"));
  assert.ok(component.includes("price_amount: plan.price_amount ?? ''"));
  assert.ok(component.includes("currency_code: plan.currency_code ?? ''"));
  assert.ok(component.includes("return (!draft.price_amount.trim() && !draft.currency_code) || (!!draft.price_amount.trim() && !!draft.currency_code);"),
    'draft price and currency must be both unset or both set');
  assert.ok(api.includes('platformUpdatePlan(planId: string, body: {'));
  assert.ok(api.includes('price_amount?: string | null;'));
  assert.ok(api.includes('currency_code?: string | null;'));
  const en = JSON.parse(readFileSync(new URL('../../public/i18n/en.json', import.meta.url), 'utf8'));
  assert.match(en.app.platformPlans.copy.priceUnset, /Price unset/);
  assert.match(en.app.platformPlans.copy.noPayments, /No payment, billing or public price publication/);
  assert.doesNotMatch(component, /checkout|paymentIntent|chargeCard/i);
});

test('invoice, inventory and accounting entitlements are editable in plan and tenant override controls', () => {
  for (const key of ['invoices', 'inventory', 'accounting', 'catalog']) {
    assert.ok(component.includes(key), `missing ${key} plan feature control`);
    assert.ok(component.includes(`app.platformPlans.feature.${key}`), `missing ${key} localized label`);
  }
  const ar = JSON.parse(readFileSync(new URL('../../public/i18n/ar.json', import.meta.url), 'utf8'));
  const en = JSON.parse(readFileSync(new URL('../../public/i18n/en.json', import.meta.url), 'utf8'));
  for (const key of ['invoices', 'inventory', 'accounting', 'catalog']) {
    assert.ok(ar.app.platformPlans.feature[key]);
    assert.ok(en.app.platformPlans.feature[key]);
  }
});
