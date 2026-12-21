import assert from 'node:assert/strict';
import test from 'node:test';
import { proxyAibaApiRequest, AIBA_API_UPSTREAM_ORIGIN } from './pages-api-proxy.mjs';

test('proxy forwards only the fixed AIBA upstream and preserves bearer auth', async () => {
  let forwarded;
  const request = new Request('https://preview.example/__aiba/api/v1/businesses?limit=5', {
    headers: {
      Authorization: 'Bearer synthetic-test-token',
      'Content-Type': 'application/json',
      Origin: 'https://attacker.example',
      Cookie: 'session=must-not-forward',
      'X-Forwarded-Host': 'attacker.example',
    },
  });
  const response = await proxyAibaApiRequest(request, async outgoing => {
    forwarded = outgoing;
    return Response.json({ ok: true });
  });
  assert.equal(new URL(forwarded.url).origin, AIBA_API_UPSTREAM_ORIGIN);
  assert.equal(new URL(forwarded.url).pathname, '/api/v1/businesses');
  assert.equal(new URL(forwarded.url).search, '?limit=5');
  assert.equal(forwarded.headers.get('authorization'), 'Bearer synthetic-test-token');
  assert.equal(forwarded.headers.get('origin'), null);
  assert.equal(forwarded.headers.get('cookie'), null);
  assert.equal(forwarded.headers.get('x-forwarded-host'), null);
  assert.equal(response.status, 200);
  assert.equal(response.headers.get('cache-control'), 'private, no-store');
});

test('proxy rejects paths outside the narrow API and version surface', async () => {
  let called = false;
  const response = await proxyAibaApiRequest(
    new Request('https://preview.example/__aiba/anything'),
    async () => { called = true; return new Response('unexpected'); },
  );
  assert.equal(response.status, 404);
  assert.equal(called, false);
});

test('proxy refuses upstream redirects rather than forwarding browser navigation', async () => {
  const response = await proxyAibaApiRequest(
    new Request('https://preview.example/__aiba/version'),
    async () => new Response(null, { status: 307, headers: { Location: 'https://attacker.example' } }),
  );
  assert.equal(response.status, 502);
  assert.equal(response.headers.get('cache-control'), 'private, no-store');
});
