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

test('missing deployment environment fails closed to an empty setup-required config', () => {
  assert.deepEqual(createRuntimeConfigFromEnv({}), {
    apiBaseUrl: '',
    firebase: { apiKey: '', authDomain: '', projectId: '', appId: '' },
    sentry: { dsn: '', environment: '' },
  });
});

test('complete runtime configuration is sourced from environment values', () => {
  assert.deepEqual(createRuntimeConfigFromEnv(configuredEnv), {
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
    () => createRuntimeConfigFromEnv({ AIBA_RUNTIME_FIREBASE_API_KEY: 'public-test-key' }),
    /configured together/,
  );
});

test('API without Firebase configuration is rejected', () => {
  assert.throws(
    () => createRuntimeConfigFromEnv({ AIBA_RUNTIME_API_BASE_URL: 'https://api.example.test' }),
    /configured together/,
  );
});

test('provider preview and legacy Vercel origins are rejected for API and web origins', () => {
  for (const value of [
    'https://branch.pages.dev',
    'https://project.vercel.app',
    'https://api.example.test/path',
    'http://api.example.test',
    'https://user:pass@api.example.test',
  ]) {
    assert.throws(() => exactProductionOrigin(value), /exact HTTPS origin|persistent production domain/);
  }
});

test('Sentry DSN is optional but must be HTTPS when configured', () => {
  assert.throws(
    () => createRuntimeConfigFromEnv({ ...configuredEnv, AIBA_RUNTIME_SENTRY_DSN: 'http://sentry.example.test/1' }),
    /HTTPS DSN/,
  );
  assert.equal(
    createRuntimeConfigFromEnv({ ...configuredEnv, AIBA_RUNTIME_SENTRY_DSN: 'https://public@example.test/1' }).sentry.environment,
    'production',
  );
});
