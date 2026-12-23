import assert from 'node:assert/strict';
import test from 'node:test';
import { fetchCloudflarePreviewDeploymentSha, getApiDeploymentMode, isIsolatedDemoAuthorized, isolatedDemoRouteDecision, validateExactAllowedOrigin } from './isolated-demo-acceptance.mjs';
const allowed = ['https://api.preview.example.test'];
const head = 'a'.repeat(40);
test('isolated demo gate requires explicit authorization, demo mode, and Preview provider environment', () => {
  assert.equal(isIsolatedDemoAuthorized('true', { deploymentMode: 'demo', environment: 'preview' }), true);
  for (const [signal, payload] of [
    ['', { deploymentMode: 'demo', environment: 'preview' }],
    ['false', { deploymentMode: 'demo', environment: 'preview' }],
    ['TRUE', { deploymentMode: 'demo', environment: 'preview' }],
    ['true', { deploymentMode: 'production', environment: 'preview' }],
    ['true', { deploymentMode: 'development', environment: 'preview' }],
    ['true', { deploymentMode: 'missing', environment: 'preview' }],
    ['true', { deploymentMode: 'demo', environment: 'production' }],
    ['true', { deploymentMode: 'demo', environment: 'unknown' }],
  ]) assert.equal(isIsolatedDemoAuthorized(signal, payload), false);
  assert.equal(getApiDeploymentMode({ deploymentMode: 'demo' }), 'demo');
});
test('exact origin accepts only the literal allowlisted HTTPS origin', () => {
  assert.equal(validateExactAllowedOrigin(allowed[0], allowed), allowed[0]);
  for (const value of ['https://*.example.test', 'https://other.example.test', 'http://api.preview.example.test', 'https://api.preview.example.test/path', 'https://api.preview.example.test?x=1', 'https://user:pass@api.preview.example.test']) assert.throws(() => validateExactAllowedOrigin(value, allowed));
});
test('demo browser permits safe reads and narrowly scoped synthetic auth writes only', () => {
  assert.equal(isolatedDemoRouteDecision('GET', 'https://api.preview.example.test/version', allowed[0]), 'allow-read');
  assert.equal(isolatedDemoRouteDecision('OPTIONS', 'https://api.preview.example.test/version', allowed[0]), 'allow-read');
  assert.equal(isolatedDemoRouteDecision('POST', 'https://api.preview.example.test/api/v1/demo/session', allowed[0]), 'allow-synthetic-session');
  assert.equal(isolatedDemoRouteDecision('POST', 'https://identitytoolkit.googleapis.com/v1/accounts:signInWithCustomToken?key=x', allowed[0]), 'allow-firebase-custom-token-exchange');
  assert.equal(isolatedDemoRouteDecision('POST', 'https://securetoken.googleapis.com/v1/token', allowed[0]), 'allow-firebase-token-refresh');
  for (const [method, url] of [['POST', 'https://api.preview.example.test/api/v1/businesses'], ['PATCH', 'https://api.preview.example.test/api/v1/businesses/a'], ['DELETE', 'https://api.preview.example.test/api/v1/businesses/a'], ['POST', 'https://attacker.example.test/collect']]) assert.equal(isolatedDemoRouteDecision(method, url, allowed[0]), 'block');
});
test('Cloudflare SHA is fetched read-only and must match the successful Preview deployment', async () => {
  let request;
  const fakeFetch = async (url, init) => { request = { url, init }; return { ok: true, status: 200, json: async () => ({ success: true, result: [{ id: 'deployment-1', environment: 'preview', url: 'https://preview.pages.dev', created_on: '2026-12-23T10:00:00Z', deployment_trigger: { metadata: { commit_hash: head } }, latest_stage: { status: 'success' } }] }) }; };
  const result = await fetchCloudflarePreviewDeploymentSha({ accountId: 'account', projectName: 'project', apiToken: 'test-token', expectedCommit: head, fetchImpl: fakeFetch });
  assert.equal(result.sha, head);
  assert.equal(request.init.method, 'GET');
  assert.equal(request.init.headers.Authorization, 'Bearer test-token');
  assert.match(request.url, /env=preview/);
});
test('Cloudflare SHA rejects absent, failed, or wrong-head deployments', async () => {
  const makeFetch = result => async () => ({ ok: true, status: 200, json: async () => ({ success: true, result }) });
  await assert.rejects(fetchCloudflarePreviewDeploymentSha({ accountId: 'a', projectName: 'p', apiToken: 't', expectedCommit: head, fetchImpl: makeFetch([]) }), /No Cloudflare Preview deployment/);
  await assert.rejects(fetchCloudflarePreviewDeploymentSha({ accountId: 'a', projectName: 'p', apiToken: 't', expectedCommit: head, fetchImpl: makeFetch([{ environment: 'preview', deployment_trigger: { metadata: { commit_hash: head } }, latest_stage: { status: 'building' } }]) }), /not completed successfully/);
  await assert.rejects(fetchCloudflarePreviewDeploymentSha({ accountId: 'a', projectName: 'p', apiToken: 't', expectedCommit: head, fetchImpl: makeFetch([{ environment: 'preview', deployment_trigger: { metadata: { commit_hash: 'b'.repeat(40) } }, latest_stage: { status: 'success' } }]) }), /No Cloudflare Preview deployment/);
});
