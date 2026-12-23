import test from 'node:test';
import assert from 'node:assert/strict';
import {
  assertSkipWriteFlag,
  guardReadOnlyRoute,
  isReadOnlyMethod,
  readOnlyGet,
} from './preview-readonly-policy.mjs';

test('preview runner refuses to start unless --skip-write is explicit', () => {
  assert.doesNotThrow(() => assertSkipWriteFlag(['node', 'preview-readonly-smoke.mjs', '--skip-write']));
  assert.throws(() => assertSkipWriteFlag(['node', 'preview-readonly-smoke.mjs']), /requires --skip-write/);
});

test('method guard permits only GET, OPTIONS and HEAD', async () => {
  for (const method of ['GET', 'OPTIONS', 'HEAD']) assert.equal(isReadOnlyMethod(method), true, method);
  for (const method of ['POST', 'PUT', 'PATCH', 'DELETE', 'TRACE', 'CONNECT']) assert.equal(isReadOnlyMethod(method), false, method);

  const evidence = { writeMethodsObserved: [], writesIssuedByRunner: 0 };
  const continued = [];
  const aborted = [];
  for (const method of ['GET', 'OPTIONS', 'HEAD', 'POST', 'PUT', 'PATCH', 'DELETE']) {
    const route = {
      request: () => ({ method: () => method }),
      continue: async () => continued.push(method),
      abort: async reason => aborted.push({ method, reason }),
    };
    const result = await guardReadOnlyRoute(route, evidence);
    assert.equal(result, ['GET', 'OPTIONS', 'HEAD'].includes(method) ? 'continued' : 'aborted');
  }
  assert.deepEqual(continued, ['GET', 'OPTIONS', 'HEAD']);
  assert.deepEqual(aborted, ['POST', 'PUT', 'PATCH', 'DELETE'].map(method => ({ method, reason: 'blockedbyclient' })));
  assert.deepEqual(evidence.writeMethodsObserved, ['POST', 'PUT', 'PATCH', 'DELETE']);
  assert.equal(evidence.writesIssuedByRunner, 0);
});

test('explicit HTTP helper always sends GET and strips a supplied write method/body', async () => {
  const calls = [];
  const fakeFetch = async (url, init) => { calls.push({ url, init }); return { ok: true }; };
  await readOnlyGet(fakeFetch, 'https://preview.example/health', { method: 'POST', body: 'must-not-forward', cache: 'no-store' });
  await readOnlyGet(fakeFetch, 'https://preview.example/version', { cache: 'no-store' });
  assert.deepEqual(calls.map(call => call.init.method), ['GET', 'GET']);
  assert.equal('body' in calls[0].init, false);
  assert.deepEqual(calls.map(call => call.url), ['https://preview.example/health', 'https://preview.example/version']);
});
