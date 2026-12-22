import assert from 'node:assert/strict';
import test from 'node:test';
import { createRuntimeConfigFromEnv, exactProductionOrigin } from './runtime-config-env.mjs';

const configuredEnv = {
  AIBA_RUNTIME_API_BASE_URL: 'https://api.example.test',
  AIBA_RUNTIME_FIREBASE_API_KEY: 'public-test-key',
  AIBA_RUNTIME_FIREBASE_AUTH_DOMAIN: 'example.firebaseapp.com',
  AIBA_RUNTIME_FIREBASE_PROJECT_ID: 'example-project',
  AIBA_RUNTIME_FIREBASE_APP_ID: '1:123:web:abc',
};
const checkedInConfig = {
  apiBaseUrl: 'https://ai-business-assistant-api.vercel.app',
  firebase: {
    apiKey: 'checked-in-public-key',
    authDomain: 'example.firebaseapp.com',
    projectId: 'example-project',
    appId: '1:123:web:abc',
  },
  sentry: { dsn: 'https://public@example.test/1', environment: 'production' },
};

test('missing deployment environment preserves the approved checked-in runtime config', () => {
  assert.deepEqual(createRuntimeConfigFromEnv({}, checkedInConfig), checkedInConfig);
});

test('missing deployment environment without a fallback remains setup-required', () => {
  assert.deepEqual(createRuntimeConfigFromEnv({}), {
    apiBaseUrl: '',
    firebase: { apiKey: '', authDomain: '', projectId: '', appId: '' },
    sentry: { dsn: '', environment: '' },
  });
});

test('complete runtime configuration is sourced from environment values', () => {
  assert.deepEqual(createRuntimeConfigFromEnv(configuredEnv, checkedInConfig), {
    apiBaseUrl: 'https://api.example.test',
    firebase: {
      apiKey: 'public-test-key',
      authDomain: 'example.firebaseapp.com',
      projectId: 'example-project',
      appId: '1:123:web:abc',
    },
    sentry: { dsn: '', environment: '' },
  });
});

test('partial Firebase configuration is rejected', () => {
  assert.throws(
    () => createRuntimeConfigFromEnv({ AIBA_RUNTIME_FIREBASE_API_KEY: 'public-test-key' }, checkedInConfig),
    /configured together/,
  );
});

test('API without Firebase configuration is rejected', () => {
  assert.throws(
    () => createRuntimeConfigFromEnv({ AIBA_RUNTIME_API_BASE_URL: 'https://api.example.test' }, checkedInConfig),
    /configured together/,
  );
});

test('the established persistent Vercel API alias is accepted exactly', () => {
  assert.equal(
    exactProductionOrigin('https://ai-business-assistant-api.vercel.app'),
    'https://ai-business-assistant-api.vercel.app',
  );
});

test('provider preview hosts and malformed origins remain rejected', () => {
  for (const value of [
    'https://branch.pages.dev',
    'https://branch-preview.vercel.app',
    'https://api.example.test/path',
    'http://api.example.test',
    'https://user:pass@api.example.test',
  ]) {
    assert.throws(() => exactProductionOrigin(value), /exact HTTPS origin|persistent production domain/);
  }
});

test('Sentry DSN is optional but must be HTTPS when configured', () => {
  assert.throws(
    () => createRuntimeConfigFromEnv({ ...configuredEnv, AIBA_RUNTIME_SENTRY_DSN: 'http://sentry.example.test/1' }, checkedInConfig),
    /HTTPS DSN/,
  );
  assert.equal(
    createRuntimeConfigFromEnv({ ...configuredEnv, AIBA_RUNTIME_SENTRY_DSN: 'https://public@example.test/1' }, checkedInConfig).sentry.environment,
    'production',
  );
});
