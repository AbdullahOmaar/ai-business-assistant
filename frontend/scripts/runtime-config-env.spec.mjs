import assert from 'node:assert/strict';
import test from 'node:test';
import { createRuntimeConfigFromEnv, exactProductionOrigin, RUNTIME_CONFIG_ENV_NAMES, serializeRuntimeConfig, ORIGIN_POLICY } from './runtime-config-env.mjs';

const completeEnv = {
  AIBA_RUNTIME_API_BASE_URL: 'https://api.example.test',
  AIBA_RUNTIME_FIREBASE_API_KEY: 'test-only-firebase-config',
  AIBA_RUNTIME_FIREBASE_AUTH_DOMAIN: 'example.firebaseapp.com',
  AIBA_RUNTIME_FIREBASE_PROJECT_ID: 'example-project',
  AIBA_RUNTIME_FIREBASE_APP_ID: 'test-app-id',
};

test('production without explicit mode fails closed', () => {\n  assert.throws(() => createRuntimeConfigFromEnv({ VERCEL_ENV: 'production' }), /AIBA_DEPLOYMENT_MODE is required/);\n});\n\ntest('demo mode accepts only exact aliases in shared policy', () => {\n  const env = { AIBA_DEPLOYMENT_MODE: 'demo', AIBA_RUNTIME_API_BASE_URL: ORIGIN_POLICY.demoPreview.apiOrigins[0], AIBA_RUNTIME_FIREBASE_API_KEY: 'key', AIBA_RUNTIME_FIREBASE_AUTH_DOMAIN: 'example.firebaseapp.com', AIBA_RUNTIME_FIREBASE_PROJECT_ID: 'example', AIBA_RUNTIME_FIREBASE_APP_ID: 'app' };\n  assert.equal(createRuntimeConfigFromEnv(env).apiBaseUrl, env.AIBA_RUNTIME_API_BASE_URL);\n  for (const value of ['https://other.vercel.app', 'https://other.pages.dev', 'https://ai-business-assistant-api.vercel.app.attacker.test']) assert.throws(() => createRuntimeConfigFromEnv({ ...env, AIBA_RUNTIME_API_BASE_URL: value }));\n});\n\ntest('missing environment produces empty placeholders without a fallback file', () => {
  assert.deepEqual(createRuntimeConfigFromEnv({}), {
    apiBaseUrl: '',
    firebase: { apiKey: '', authDomain: '', projectId: '', appId: '' },
    sentry: { dsn: '', environment: '' },
  });
});

test('complete deployment settings are injected from environment', () => {
  const result = createRuntimeConfigFromEnv(completeEnv);
  assert.equal(result.apiBaseUrl, 'https://api.example.test');
  assert.equal(result.firebase.projectId, 'example-project');
  assert.equal(result.sentry.dsn, '');
});

test('partial Firebase configuration is rejected', () => {
  assert.throws(() => createRuntimeConfigFromEnv({
    AIBA_RUNTIME_FIREBASE_API_KEY: 'test-only',
  }), /configured together/);
});

test('API origin must be a persistent custom HTTPS origin', () => {
  assert.equal(exactProductionOrigin('https://api.example.test'), 'https://api.example.test');
  for (const value of [
    'https://branch.pages.dev',
    'https://branch-preview.vercel.app',
    'https://api.example.test/path',
    'http://api.example.test',
    'https://user:pass@api.example.test',
  ]) {
    assert.throws(() => exactProductionOrigin(value));
  }
});

test('Sentry DSN is optional and HTTPS-only', () => {
  assert.throws(() => createRuntimeConfigFromEnv({
    ...completeEnv,
    AIBA_RUNTIME_SENTRY_DSN: 'http://invalid.example.test/1',
  }), /HTTPS DSN/);
  assert.equal(createRuntimeConfigFromEnv({
    ...completeEnv,
    AIBA_RUNTIME_SENTRY_DSN: 'https://example.invalid/1',
  }).sentry.environment, 'production');
});

test('documents only the approved deployment environment variable names', () => {
  assert.deepEqual(RUNTIME_CONFIG_ENV_NAMES, [
    'AIBA_DEPLOYMENT_MODE',\n    'AIBA_PRODUCTION_WEB_ORIGIN',\n    'AIBA_RUNTIME_API_BASE_URL',
    'AIBA_RUNTIME_FIREBASE_API_KEY',
    'AIBA_RUNTIME_FIREBASE_AUTH_DOMAIN',
    'AIBA_RUNTIME_FIREBASE_PROJECT_ID',
    'AIBA_RUNTIME_FIREBASE_APP_ID',
    'AIBA_RUNTIME_SENTRY_DSN',
    'AIBA_RUNTIME_SENTRY_ENVIRONMENT',
  ]);
});

test('serializes the empty runtime configuration as placeholder-only JSON', () => {
  const serialized = serializeRuntimeConfig(createRuntimeConfigFromEnv({}));
  assert.deepEqual(JSON.parse(serialized), {
    apiBaseUrl: '',
    firebase: { apiKey: '', authDomain: '', projectId: '', appId: '' },
    sentry: { dsn: '', environment: '' },
  });
  assert.equal(serialized.endsWith('\n'), true);
  for (const envName of RUNTIME_CONFIG_ENV_NAMES) assert.equal(serialized.includes(envName), false);
});
