import test from 'node:test';
import assert from 'node:assert/strict';
import {
  assertSkipWriteFlag,
  guardReadOnlyRoute,
  isIsolatedDemoAuthorized,
  isReadOnlyMethod,
  isolatedDemoGateReason,
  readOnlyGet,
  recordBrowserStepsNotRun,
  runIsolatedDemoBrowser,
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
      request: () => ({ method: () => method, url: () => 'https://web.example/path' }),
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

test('isolated-demo browser gate is closed by default and production can never open it', () => {
  assert.equal(isIsolatedDemoAuthorized('', 'demo'), false);
  assert.equal(isIsolatedDemoAuthorized(undefined, 'demo'), false);
  assert.equal(isIsolatedDemoAuthorized('true', 'production'), false);
  assert.equal(isIsolatedDemoAuthorized('true', 'missing'), false);
  assert.equal(isIsolatedDemoAuthorized('true', 'demo'), true);
  assert.match(isolatedDemoGateReason('', 'production'), /environment is "production"/);
  assert.match(isolatedDemoGateReason('true', 'production'), /environment is "production"/);
});

test('closed gate records browser CORS and screenshots as NOT RUN with a literal reason', () => {
  const evidence = { browserCors: 'NOT RUN', browserInteraction: 'NOT RUN', screenshots390x844: 'NOT RUN', screenshots1440x900: 'NOT RUN' };
  const reason = isolatedDemoGateReason('true', 'production');
  recordBrowserStepsNotRun(evidence, reason);
  assert.equal(evidence.browserCors, reason);
  assert.equal(evidence.browserInteraction, reason);
  assert.equal(evidence.screenshots390x844, reason);
  assert.equal(evidence.screenshots1440x900, reason);
  assert.match(evidence.browserCors, /^NOT RUN —/);
});

test('closed gate blocks API GET and OPTIONS preflight without issuing browser requests', async () => {
  const evidence = { writeMethodsObserved: [], browserApiRequestsBlocked: [], writesIssuedByRunner: 0 };
  const seen = [];
  for (const [method, url] of [
    ['GET', 'https://api.example/version'],
    ['OPTIONS', 'https://api.example/version'],
    ['POST', 'https://api.example/session'],
  ]) {
    const route = {
      request: () => ({ method: () => method, url: () => url }),
      continue: async () => seen.push(`continued:${method}`),
      abort: async reason => seen.push(`aborted:${method}:${reason}`),
    };
    const result = await guardReadOnlyRoute(route, evidence, {
      blockBrowserNetwork: true,
      blockPreflight: true,
      apiOrigin: 'https://api.example',
    });
    assert.equal(result, 'blocked');
  }
  assert.deepEqual(seen, [
    'aborted:GET:blockedbyclient',
    'aborted:OPTIONS:blockedbyclient',
    'aborted:POST:blockedbyclient',
  ]);
  assert.equal(evidence.browserApiRequestsBlocked.length, 3);
  assert.deepEqual(evidence.writeMethodsObserved, []);
  assert.equal(evidence.writesIssuedByRunner, 0);
});

test('production with explicit authorization never invokes the browser callback', async () => {
  let invoked = false;
  const result = await runIsolatedDemoBrowser('true', 'production', async () => { invoked = true; });
  assert.equal(invoked, false);
  assert.equal(result.ran, false);
  assert.match(result.reason, /environment is "production"/);
});

test('production without authorization never invokes the browser callback', async () => {
  let invoked = false;
  const result = await runIsolatedDemoBrowser('', 'production', async () => { invoked = true; });
  assert.equal(invoked, false);
  assert.equal(result.ran, false);
});

test('demo without explicit authorization never invokes the browser callback', async () => {
  let invoked = false;
  const result = await runIsolatedDemoBrowser('', 'demo', async () => { invoked = true; });
  assert.equal(invoked, false);
  assert.equal(result.ran, false);
  assert.match(result.reason, /not explicitly set to true/);
});

test('demo with explicit authorization invokes the browser callback', async () => {
  let invoked = false;
  const result = await runIsolatedDemoBrowser('true', 'demo', async () => { invoked = true; });
  assert.equal(invoked, true);
  assert.equal(result.ran, true);
  assert.match(result.reason, /^OPEN/);
});
