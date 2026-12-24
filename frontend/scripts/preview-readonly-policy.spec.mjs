import test from 'node:test';
import assert from 'node:assert/strict';
import { assertSkipWriteFlag, resolvePreviewApiOrigin, getApiDeploymentMode, guardReadOnlyRoute, isIsolatedDemoAuthorized, isReadOnlyMethod, isolatedDemoGateReason, readOnlyGet, recordBrowserStepsNotRun, runIsolatedDemoBrowser } from './preview-readonly-policy.mjs';


const previewPolicy = { demoPreview: { apiOrigins: [
  'https://ai-business-assistant-api.vercel.app',
  'https://ai-business-assistant-api-git-aiba-pl-ca9777-abdullahomarrefaat.vercel.app',
] } };

test('preview API origin is selected from runtime config and accepts either exact approved origin', () => {
  for (const apiBaseUrl of previewPolicy.demoPreview.apiOrigins) {
    assert.equal(resolvePreviewApiOrigin({ apiBaseUrl }, previewPolicy), apiBaseUrl);
  }
});

test('preview API origin rejects missing, malformed, unlisted, path, scheme and wildcard values', () => {
  for (const apiBaseUrl of [
    '', 'not-a-url', 'https://unlisted.example.test',
    'https://ai-business-assistant-api.vercel.app/path',
    'http://ai-business-assistant-api.vercel.app',
    'https://*.vercel.app',
    'https://user:pass@ai-business-assistant-api.vercel.app',
    'https://ai-business-assistant-api.vercel.app?x=1',
  ]) assert.throws(() => resolvePreviewApiOrigin({ apiBaseUrl }, previewPolicy));
  assert.throws(() => resolvePreviewApiOrigin({ apiBaseUrl: previewPolicy.demoPreview.apiOrigins[0] },
    { demoPreview: { apiOrigins: [] } }));
});

test('preview runner refuses to start unless --skip-write is explicit', () => {
  assert.doesNotThrow(() => assertSkipWriteFlag(['node', 'preview-readonly-smoke.mjs', '--skip-write']));
  assert.throws(() => assertSkipWriteFlag(['node', 'preview-readonly-smoke.mjs']), /requires --skip-write/);
});

test('method guard permits only GET, OPTIONS and HEAD', async () => {
  for (const method of ['GET', 'OPTIONS', 'HEAD']) assert.equal(isReadOnlyMethod(method), true, method);
  for (const method of ['POST', 'PUT', 'PATCH', 'DELETE', 'TRACE', 'CONNECT']) assert.equal(isReadOnlyMethod(method), false, method);
  const evidence = { writeMethodsObserved: [], writesIssuedByRunner: 0 };
  const continued = [], aborted = [];
  for (const method of ['GET', 'OPTIONS', 'HEAD', 'POST', 'PUT', 'PATCH', 'DELETE']) {
    const route = { request: () => ({ method: () => method, url: () => 'https://web.example/path' }), continue: async () => continued.push(method), abort: async reason => aborted.push({ method, reason }) };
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

test('provider environment=production does not override deploymentMode=demo', () => {
  const mode = getApiDeploymentMode({ environment: 'production', deploymentMode: 'demo' });
  assert.equal(mode, 'demo');
  assert.equal(isIsolatedDemoAuthorized('true', mode), true);
  assert.match(isolatedDemoGateReason('true', mode), /deploymentMode=demo/);
});

test('production deploymentMode can never open the isolated-demo browser gate', () => {
  assert.equal(isIsolatedDemoAuthorized('true', getApiDeploymentMode({ environment: 'production', deploymentMode: 'production' })), false);
  assert.match(isolatedDemoGateReason('true', 'production'), /deploymentMode is "production"/);
});

test('missing, unknown and non-string deploymentMode values fail closed', () => {
  for (const payload of [{ environment: 'production' }, { deploymentMode: 'unknown' }, { deploymentMode: null }, { deploymentMode: 7 }]) assert.equal(isIsolatedDemoAuthorized('true', getApiDeploymentMode(payload)), false);
  assert.equal(getApiDeploymentMode(null), 'missing');
});

test('demo deploymentMode without explicit isolated-demo authorization stays closed', () => {
  assert.equal(isIsolatedDemoAuthorized('', 'demo'), false);
  assert.equal(isIsolatedDemoAuthorized(undefined, 'demo'), false);
  assert.match(isolatedDemoGateReason('', 'demo'), /not explicitly set to true/);
});

test('closed gate records browser CORS and screenshots as NOT RUN and blocks API requests', async () => {
  const evidence = { browserCors: 'NOT RUN', browserInteraction: 'NOT RUN', screenshots390x844: 'NOT RUN', screenshots1440x900: 'NOT RUN', writeMethodsObserved: [], browserApiRequestsBlocked: [], writesIssuedByRunner: 0 };
  const reason = isolatedDemoGateReason('true', 'production');
  recordBrowserStepsNotRun(evidence, reason);
  for (const field of ['browserCors', 'browserInteraction', 'screenshots390x844', 'screenshots1440x900']) assert.equal(evidence[field], reason);
  const seen = [];
  for (const [method, url] of [['GET', 'https://api.example/version'], ['OPTIONS', 'https://api.example/version'], ['POST', 'https://api.example/session']]) {
    const route = { request: () => ({ method: () => method, url: () => url }), continue: async () => seen.push('continued:' + method), abort: async why => seen.push('aborted:' + method + ':' + why) };
    assert.equal(await guardReadOnlyRoute(route, evidence, { blockBrowserNetwork: true, blockPreflight: true, apiOrigin: 'https://api.example' }), 'blocked');
  }
  assert.deepEqual(seen, ['aborted:GET:blockedbyclient', 'aborted:OPTIONS:blockedbyclient', 'aborted:POST:blockedbyclient']);
  assert.equal(evidence.browserApiRequestsBlocked.length, 3);
  assert.deepEqual(evidence.writeMethodsObserved, []);
  assert.equal(evidence.writesIssuedByRunner, 0);
});

test('closed production gate never invokes browser callback', async () => {
  let invoked = false;
  const result = await runIsolatedDemoBrowser('true', 'production', async () => { invoked = true; });
  assert.equal(invoked, false);
  assert.equal(result.ran, false);
});

test('authorized demo invokes browser callback exactly when deploymentMode=demo', async () => {
  let invoked = false;
  const result = await runIsolatedDemoBrowser('true', 'demo', async () => { invoked = true; });
  assert.equal(invoked, true);
  assert.equal(result.ran, true);
  assert.match(result.reason, /^OPEN/);
});


test('exact preview API resolver rejects deceptive sibling and suffix subdomains', () => {
  for (const apiBaseUrl of [
    'https://ai-business-assistant-api.vercel.app.evil.test',
    'https://ai-business-assistant-api-git-aiba-pl-ca9777-abdullahomarrefaat.vercel.app.evil.test',
    'https://evil-ai-business-assistant-api.vercel.app',
    'https://ai-business-assistant-api-git-aiba-pl-ca9777-abdullahomarrefaat.vercel.app.attacker.invalid',
  ]) assert.throws(() => resolvePreviewApiOrigin({ apiBaseUrl }, previewPolicy));
});

test('runtime-config response distinguishes exact Vercel SSO protection from other redirects and failures', async () => {
  const { classifyPreviewRuntimeConfigResponse } = await import('./preview-readonly-policy.mjs');
  const response = (status, location, ok = false) => ({
    status, ok, headers: { get: name => name === 'location' ? location : null },
  });
  assert.equal(classifyPreviewRuntimeConfigResponse(response(302, 'https://vercel.com/sso-api?url=https%3A%2F%2Fpreview.example')).status, 'BLOCKED');
  assert.equal(classifyPreviewRuntimeConfigResponse(response(307, 'https://vercel.com/sso-api/')).status, 'BLOCKED');
  assert.equal(classifyPreviewRuntimeConfigResponse(response(302, 'https://attacker.example/sso-api')).status, 'FAIL');
  assert.equal(classifyPreviewRuntimeConfigResponse(response(302, 'https://vercel.com.evil.test/sso-api')).status, 'FAIL');
  assert.equal(classifyPreviewRuntimeConfigResponse(response(302, 'https://evil-vercel.com/sso-api')).status, 'FAIL');
  assert.equal(classifyPreviewRuntimeConfigResponse(response(302, 'http://vercel.com/sso-api')).status, 'FAIL');
  assert.equal(classifyPreviewRuntimeConfigResponse(response(302, 'https://vercel.com/login')).status, 'FAIL');
  assert.equal(classifyPreviewRuntimeConfigResponse(response(503, '')).status, 'FAIL');
  assert.equal(classifyPreviewRuntimeConfigResponse(response(200, '', true)).status, 'READY');
});
