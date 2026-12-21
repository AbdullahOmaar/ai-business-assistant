import assert from 'node:assert/strict';
import test from 'node:test';
import { proxyAibaApiRequest, AIBA_API_UPSTREAM_ORIGIN } from './pages-api-proxy.mjs';

test('proxy uses only the fixed upstream and preserves bearer auth without browser credentials', async () => {
  let forwarded;
  const request = new Request('https://preview.example/__aiba/api/v1/businesses?limit=5', {
    headers: {
      Authorization: 'Bearer synthetic-test-token',
      'Content-Type': 'application/json',
      Origin: 'https://attacker.example',
      Cookie: 'session=must-not-forward',
      'X-Forwarded-Host': 'attacker.example',
      'CF-Connecting-IP': '192.0.2.8',
      'Sec-Fetch-Site': 'cross-site',
    },
  });
  const response = await proxyAibaApiRequest(request, async outgoing => {
    forwarded = outgoing;
    return new Response(JSON.stringify({ ok: true }), {
      headers: { 'Set-Cookie': 'session=bad', 'Access-Control-Allow-Origin': '*' },
    });
  });
  assert.equal(new URL(forwarded.url).origin, AIBA_API_UPSTREAM_ORIGIN);
  assert.equal(new URL(forwarded.url).pathname, '/api/v1/businesses');
  assert.equal(new URL(forwarded.url).search, '?limit=5');
  assert.equal(forwarded.headers.get('authorization'), 'Bearer synthetic-test-token');
  assert.equal(forwarded.headers.get('origin'), null);
  assert.equal(forwarded.headers.get('cookie'), null);
  assert.equal(forwarded.headers.get('x-forwarded-host'), null);
  assert.equal(forwarded.headers.get('cf-connecting-ip'), null);
  assert.equal(forwarded.headers.get('sec-fetch-site'), null);
  assert.equal(forwarded.headers.get('x-real-ip'), '192.0.2.8');
  assert.equal(response.status, 200);
  assert.equal(response.headers.get('cache-control'), 'private, no-store');
  assert.equal(response.headers.get('set-cookie'), null);
  assert.equal(response.headers.get('access-control-allow-origin'), null);
});

test('proxy rejects unrelated paths and unsupported methods before upstream access', async () => {
  let called = false;
  const fetchStub = async () => { called = true; return new Response('unexpected'); };
  const unrelated = await proxyAibaApiRequest(
    new Request('https://preview.example/__aiba/anything'), fetchStub,
  );
  const trace = await proxyAibaApiRequest(
    { url: 'https://preview.example/__aiba/api/v1/businesses', method: 'TRACE', headers: new Headers() }, fetchStub,
  );
  assert.equal(unrelated.status, 404);
  assert.equal(trace.status, 405);
  assert.equal(called, false);
});

test('proxy rejects encoded traversal and encoded separators', async () => {
  let called = false;
  for (const path of [
    '/__aiba/api/v1/%2e%2e/admin',
    '/__aiba/api/v1/%2f%2fattacker.example',
    '/__aiba/api/v1/%5cadmin',
  ]) {
    const response = await proxyAibaApiRequest(
      new Request('https://preview.example' + path),
      async () => { called = true; return new Response('unexpected'); },
    );
    assert.ok([400, 404].includes(response.status), `encoded path must be rejected, got ${response.status}`);
  }
  assert.equal(called, false);
});

test('proxy forwards a POST body and refuses upstream redirects', async () => {
  let forwarded;
  const posted = await proxyAibaApiRequest(
    new Request('https://preview.example/__aiba/api/v1/demo/session', {
      method: 'POST', body: JSON.stringify({ sample: true }),
      headers: { 'Content-Type': 'application/json' },
    }),
    async outgoing => {
      forwarded = outgoing;
      return Response.json({ accepted: true });
    },
  );
  assert.equal(forwarded.method, 'POST');
  assert.deepEqual(await forwarded.json(), { sample: true });
  assert.equal(posted.status, 200);

  const redirect = await proxyAibaApiRequest(
    new Request('https://preview.example/__aiba/version'),
    async () => new Response(null, { status: 307, headers: { Location: 'https://attacker.example' } }),
  );
  assert.equal(redirect.status, 502);
  assert.equal(redirect.headers.get('cache-control'), 'private, no-store');
});
