import assert from 'node:assert/strict';
import test from 'node:test';
import { isRuntimeConfigConfigured, validateRuntimeConfig } from './runtime-config.ts';

const completeConfig = {
  apiBaseUrl: 'https://api.example.test',
  firebase: {
    apiKey: 'public-web-key',
    authDomain: 'example.firebaseapp.com',
    projectId: 'example-project',
    appId: '1:123:web:abc',
  },
  sentry: {
    dsn: 'https://key@o0.ingest.example.test/1',
    environment: 'production',
  },
};

test('accepts a complete valid runtime config without changing public settings', () => {
  assert.deepEqual(validateRuntimeConfig(completeConfig), completeConfig);
});

test('normalizes missing or null optional settings to the explicit setup-required shape', () => {
  assert.deepEqual(validateRuntimeConfig({}), {
    apiBaseUrl: '',
    firebase: { apiKey: '', authDomain: '', projectId: '', appId: '' },
    sentry: { dsn: '', environment: '' },
  });
  assert.deepEqual(validateRuntimeConfig({ apiBaseUrl: null, firebase: null }), {
    apiBaseUrl: '',
    firebase: { apiKey: '', authDomain: '', projectId: '', appId: '' },
    sentry: { dsn: '', environment: '' },
  });
  assert.deepEqual(validateRuntimeConfig({ firebase: { apiKey: 'key' } }), {
    apiBaseUrl: '',
    firebase: { apiKey: 'key', authDomain: '', projectId: '', appId: '' },
    sentry: { dsn: '', environment: '' },
  });
});

test('accepts a complete public synthetic demo credential pair and rejects partial pairs', () => {
  const config = validateRuntimeConfig({ ...completeConfig,
    demo: { email: 'demo@example.test', password: ' synthetic-only-password ' } });
  assert.deepEqual(config.demo, { email: 'demo@example.test', password: ' synthetic-only-password ' });
  assert.throws(() => validateRuntimeConfig({ ...completeConfig, demo: { email: 'demo@example.test' } }),
    { message: 'Runtime configuration is invalid.' });
  assert.throws(() => validateRuntimeConfig({ ...completeConfig, demo: 'invalid' }),
    { message: 'Runtime configuration is invalid.' });
});

test('rejects non-object Sentry settings and non-string Sentry fields', () => {
  for (const value of ['sentry', 42, true, []]) {
    assert.throws(() => validateRuntimeConfig({ sentry: value }), {
      message: 'Runtime configuration is invalid.',
    });
  }
  for (const field of ['dsn', 'environment']) {
    for (const invalidValue of [42, true, [], {}]) {
      assert.throws(() => validateRuntimeConfig({
        sentry: { [field]: invalidValue },
      }), { message: 'Runtime configuration is invalid.' }, `${field} must be a string`);
    }
  }
});

test('rejects null, arrays and primitive top-level payloads', () => {
  for (const value of [null, [], 'config', 42, true]) {
    assert.throws(() => validateRuntimeConfig(value), {
      message: 'Runtime configuration is invalid.',
    });
  }
});

test('rejects a non-string API base URL', () => {
  for (const value of [42, true, [], {}]) {
    assert.throws(() => validateRuntimeConfig({ apiBaseUrl: value }), {
      message: 'Runtime configuration is invalid.',
    });
  }
});

test('rejects non-object Firebase settings while allowing omitted/null setup settings', () => {
  for (const value of ['firebase', 42, true, []]) {
    assert.throws(() => validateRuntimeConfig({ firebase: value }), {
      message: 'Runtime configuration is invalid.',
    });
  }
});

test('rejects non-string values for every Firebase web-app field', () => {
  for (const field of ['apiKey', 'authDomain', 'projectId', 'appId']) {
    for (const invalidValue of [42, true, [], {}]) {
      assert.throws(() => validateRuntimeConfig({
        firebase: { [field]: invalidValue },
      }), { message: 'Runtime configuration is invalid.' }, `${field} must be a string`);
    }
  }
});

test('does not echo untrusted configuration values in validation errors', () => {
  const secretLikeValue = 'do-not-echo-this-value';
  assert.throws(
    () => validateRuntimeConfig({ apiBaseUrl: secretLikeValue, firebase: { apiKey: { value: secretLikeValue } } }),
    error => error instanceof Error &&
      error.message === 'Runtime configuration is invalid.' &&
      !error.message.includes(secretLikeValue),
  );
});
test('normalizes whitespace-only required values to the setup-required shape', () => {
  assert.deepEqual(validateRuntimeConfig({
    apiBaseUrl: '   ',
    firebase: { apiKey: ' ', authDomain: '\t', projectId: '\n', appId: '  \t ' },
  }), {
    apiBaseUrl: '',
    firebase: { apiKey: '', authDomain: '', projectId: '', appId: '' },
    sentry: { dsn: '', environment: '' },
  });
});

test('trims surrounding whitespace from valid public configuration values', () => {
  assert.deepEqual(validateRuntimeConfig({
    apiBaseUrl: ' https://api.example.test ',
    firebase: {
      apiKey: ' public-web-key ',
      authDomain: ' example.firebaseapp.com ',
      projectId: ' example-project ',
      appId: ' 1:123:web:abc ',
    },
  }), {
    apiBaseUrl: 'https://api.example.test',
    firebase: { apiKey: 'public-web-key', authDomain: 'example.firebaseapp.com', projectId: 'example-project', appId: '1:123:web:abc' },
    sentry: { dsn: '', environment: '' },
  });
});


test('rejects malformed and non-HTTP API base URLs', () => {
  for (const apiBaseUrl of [
    'not-a-url',
    '//api.example.test',
    'javascript:alert(1)',
    'ftp://api.example.test',
    'https://user:password@api.example.test',
  ]) {
    assert.throws(() => validateRuntimeConfig({ apiBaseUrl }), {
      message: 'Runtime configuration is invalid.',
    });
  }
});

test('keeps missing and whitespace-only API URLs in setup-required state', () => {
  assert.equal(validateRuntimeConfig({}).apiBaseUrl, '');
  assert.equal(validateRuntimeConfig({ apiBaseUrl: '   ' }).apiBaseUrl, '');
});

test('accepts HTTPS API origins and local HTTP development origins', () => {
  assert.equal(validateRuntimeConfig({ apiBaseUrl: 'https://api.example.test' }).apiBaseUrl,
    'https://api.example.test');
  assert.equal(validateRuntimeConfig({ apiBaseUrl: 'http://localhost:8000' }).apiBaseUrl,
    'http://localhost:8000');
});


test('runtime readiness requires API URL and all Firebase web-app fields', () => {
  assert.equal(isRuntimeConfigConfigured(validateRuntimeConfig(completeConfig)), true);
  assert.equal(isRuntimeConfigConfigured(validateRuntimeConfig({})), false);
  assert.equal(isRuntimeConfigConfigured(validateRuntimeConfig({
    ...completeConfig,
    apiBaseUrl: '',
  })), false);

  for (const field of ['apiKey', 'authDomain', 'projectId', 'appId']) {
    const config = structuredClone(completeConfig);
    config.firebase[field as keyof typeof config.firebase] = '';
    assert.equal(isRuntimeConfigConfigured(validateRuntimeConfig(config)), false, field);
  }
});
