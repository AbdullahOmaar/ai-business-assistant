import assert from 'node:assert/strict';
import test from 'node:test';
import { AuthService } from './auth.service.ts';

const validPayload = {
  apiBaseUrl: 'https://api.example.test',
  firebase: {
    apiKey: 'public-web-key',
    authDomain: 'example.firebaseapp.com',
    projectId: 'example-project',
    appId: '1:123:web:abc',
  },
  sentry: { dsn: '', environment: '' },
};

function response(payload: unknown, ok = true): Response {
  return {
    ok,
    json: async () => payload,
  } as Response;
}

test('loads the public runtime-config endpoint once and caches the validated result', async t => {
  const originalFetch = globalThis.fetch;
  t.after(() => { globalThis.fetch = originalFetch; });
  const requests: Array<[RequestInfo | URL, RequestInit | undefined]> = [];
  globalThis.fetch = (async (input, init) => {
    requests.push([input, init]);
    return response(validPayload);
  }) as typeof fetch;

  const service = new AuthService();
  const first = service.getRuntimeConfig();
  const second = service.getRuntimeConfig();
  assert.strictEqual(first, second);
  assert.deepEqual(await first, validPayload);
  assert.equal(requests.length, 1);
  assert.equal(requests[0][0], '/runtime-config.json');
  assert.equal(requests[0][1]?.cache, 'no-store');
  assert.ok(requests[0][1]?.signal instanceof AbortSignal);
});

test('retries the runtime-config request after an HTTP failure', async t => {
  const originalFetch = globalThis.fetch;
  t.after(() => { globalThis.fetch = originalFetch; });
  let attempts = 0;
  globalThis.fetch = (async () => {
    attempts += 1;
    return attempts === 1
      ? response({}, false)
      : response(validPayload);
  }) as typeof fetch;

  const service = new AuthService();
  await assert.rejects(service.getRuntimeConfig(), /Runtime configuration could not be loaded\./);
  assert.deepEqual(await service.getRuntimeConfig(), validPayload);
  assert.equal(attempts, 2);
});

test('rejects malformed runtime JSON with a safe validation error and allows retry', async t => {
  const originalFetch = globalThis.fetch;
  t.after(() => { globalThis.fetch = originalFetch; });
  let attempts = 0;
  globalThis.fetch = (async () => {
    attempts += 1;
    return attempts === 1
      ? { ok: true, json: async () => { throw new Error('untrusted payload detail'); } } as Response
      : response(validPayload);
  }) as typeof fetch;

  const service = new AuthService();
  await assert.rejects(service.getRuntimeConfig(), error =>
    error instanceof Error &&
    error.message === 'Runtime configuration is invalid.' &&
    !error.message.includes('untrusted payload detail'),
  );
  assert.deepEqual(await service.getRuntimeConfig(), validPayload);
  assert.equal(attempts, 2);
});
