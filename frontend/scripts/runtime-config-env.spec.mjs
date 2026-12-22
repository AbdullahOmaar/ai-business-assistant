import assert from 'node:assert/strict';
import test from 'node:test';
import { createRuntimeConfigFromEnv, exactProductionOrigin } from './runtime-config-env.mjs';

const completeEnv = {
  AIBA_RUNTIME_API_BASE_URL: 'https://api.example.test',
  AIBA_RUNTIME_FIREBASE_API_KEY: 'test-only-firebase-config',
  AIBA_RUNTIME_FIREBASE_AUTH_DOMAIN: 'example.firebaseapp.com',
  AIBA_RUNTIME_FIREBASE_PROJECT_ID: 'example-project',
  AIBA_RUNTIME_FIREBASE_APP_ID: 'test-app-id',
};

test('missing environment produces empty placeholders without a fallback file', () => {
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
