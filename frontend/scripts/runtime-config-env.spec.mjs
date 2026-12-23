import assert from 'node:assert/strict';
import test from 'node:test';
import { buildConnectSrc, createRuntimeConfigFromEnv, exactProductionOrigin, resolveDemoApiOrigin, RUNTIME_CONFIG_ENV_NAMES, serializeRuntimeConfig, ORIGIN_POLICY } from './runtime-config-env.mjs';

const completeEnv = {
  AIBA_DEPLOYMENT_MODE: 'development',
  AIBA_RUNTIME_API_BASE_URL: 'https://api.example.test',
  AIBA_RUNTIME_FIREBASE_API_KEY: 'test-only-firebase-config',
  AIBA_RUNTIME_FIREBASE_AUTH_DOMAIN: 'example.firebaseapp.com',
  AIBA_RUNTIME_FIREBASE_PROJECT_ID: 'example-project',
  AIBA_RUNTIME_FIREBASE_APP_ID: 'test-app-id',
};

test('production and preview without explicit mode fail closed', () => {
  for (const VERCEL_ENV of ['production', 'preview']) {
    assert.throws(() => createRuntimeConfigFromEnv({ VERCEL_ENV }), /AIBA_DEPLOYMENT_MODE is required/);
  }
});

test('demo mode accepts only exact aliases from shared policy', () => {
  const env = { ...completeEnv, AIBA_DEPLOYMENT_MODE: 'demo',
    AIBA_RUNTIME_API_BASE_URL: ORIGIN_POLICY.demoPreview.apiOrigins[0] };
  assert.equal(createRuntimeConfigFromEnv(env).apiBaseUrl, env.AIBA_RUNTIME_API_BASE_URL);
  for (const value of [
    'https://other.vercel.app', 'https://other.pages.dev',
    'https://ai-business-assistant-api.vercel.app.attacker.test',
    'https://sub.ai-business-assistant-api.vercel.app',
    'https://ai-business-assistant-api.vercel.app/path',
    'https://ai-business-assistant-api.vercel.app?x=1',
    'http://ai-business-assistant-api.vercel.app',
  ]) assert.throws(() => createRuntimeConfigFromEnv({ ...env, AIBA_RUNTIME_API_BASE_URL: value }));
});

test('one exact API origin from the shared policy feeds runtime config and rejects wildcard/mismatch', () => {
  assert.equal(ORIGIN_POLICY.demoPreview.apiOrigins.length, 1);
  const approved = ORIGIN_POLICY.demoPreview.apiOrigins[0];
  assert.equal(resolveDemoApiOrigin(approved), approved);
  const env = { ...completeEnv, AIBA_DEPLOYMENT_MODE: 'demo', AIBA_RUNTIME_API_BASE_URL: approved };
  assert.equal(createRuntimeConfigFromEnv(env).apiBaseUrl, approved);
  for (const value of [
    'https://*.example.test', 'https://other.example.test', approved + '/path',
    approved + '?x=1', approved.replace('https:', 'http:'),
    approved.replace('://', '://user:pass@'),
  ]) assert.throws(() => resolveDemoApiOrigin(value));
});

test('generated CSP and runtime config use the same one exact API origin', () => {
  const apiOrigin = ORIGIN_POLICY.demoPreview.apiOrigins[0];
  const env = { ...completeEnv, AIBA_DEPLOYMENT_MODE: 'demo', AIBA_RUNTIME_API_BASE_URL: apiOrigin };
  const runtime = createRuntimeConfigFromEnv(env);
  const connectSrc = buildConnectSrc(runtime);
  assert.equal(runtime.apiBaseUrl, apiOrigin);
  assert.ok(connectSrc.split(' ').includes(apiOrigin));
  assert.equal(connectSrc.includes('*'), false);
  assert.throws(() => buildConnectSrc({ apiBaseUrl: 'https://*.example.test' }));
});

test('missing local development environment produces placeholders only', () => {
  assert.deepEqual(createRuntimeConfigFromEnv({}), {
    apiBaseUrl: '', firebase: { apiKey: '', authDomain: '', projectId: '', appId: '' },
    sentry: { dsn: '', environment: '' },
  });
});

test('complete deployment settings are injected from environment', () => {
  const result = createRuntimeConfigFromEnv(completeEnv);
  assert.equal(result.apiBaseUrl, 'https://api.example.test');
  assert.equal(result.firebase.projectId, 'example-project');
});

test('partial Firebase configuration is rejected', () => {
  assert.throws(() => createRuntimeConfigFromEnv({ AIBA_RUNTIME_FIREBASE_API_KEY: 'test-only' }), /configured together/);
});

test('production API origin must be an exact HTTPS custom origin', () => {
  assert.equal(exactProductionOrigin('https://api.example.test'), 'https://api.example.test');
  for (const value of [
    'https://branch.pages.dev', 'https://branch-preview.vercel.app',
    'https://api.example.test/path', 'https://api.example.test?x=1',
    'http://api.example.test', 'https://user:pass@api.example.test',
  ]) assert.throws(() => exactProductionOrigin(value));
});

test('Sentry DSN is optional and HTTPS-only', () => {
  assert.throws(() => createRuntimeConfigFromEnv({ ...completeEnv,
    AIBA_RUNTIME_SENTRY_DSN: 'http://invalid.example.test/1' }), /HTTPS DSN/);
  assert.equal(createRuntimeConfigFromEnv({ ...completeEnv,
    AIBA_RUNTIME_SENTRY_DSN: 'https://example.invalid/1' }).sentry.environment, 'development');
});

test('documents only approved environment variable names', () => {
  assert.deepEqual(RUNTIME_CONFIG_ENV_NAMES, [
    'AIBA_DEPLOYMENT_MODE', 'AIBA_PRODUCTION_WEB_ORIGIN', 'AIBA_RUNTIME_API_BASE_URL',
    'AIBA_RUNTIME_FIREBASE_API_KEY', 'AIBA_RUNTIME_FIREBASE_AUTH_DOMAIN',
    'AIBA_RUNTIME_FIREBASE_PROJECT_ID', 'AIBA_RUNTIME_FIREBASE_APP_ID',
    'AIBA_RUNTIME_SENTRY_DSN', 'AIBA_RUNTIME_SENTRY_ENVIRONMENT',
  ]);
});

test('serializes placeholders as JSON with a trailing newline and no env names', () => {
  const serialized = serializeRuntimeConfig(createRuntimeConfigFromEnv({}));
  assert.deepEqual(JSON.parse(serialized), createRuntimeConfigFromEnv({}));
  assert.equal(serialized.endsWith('\n'), true);
  for (const name of RUNTIME_CONFIG_ENV_NAMES) assert.equal(serialized.includes(name), false);
});
