export const AIBA_API_UPSTREAM_ORIGIN = 'https://ai-business-assistant-api.vercel.app';
const PROXY_PREFIX = '/__aiba';
const API_PATH_PREFIX = '/api/';
const VERSION_PATH = '/version';
const HOP_BY_HOP_HEADERS = [
  'connection', 'keep-alive', 'proxy-authenticate', 'proxy-authorization',
  'te', 'trailer', 'transfer-encoding', 'upgrade',
];

/** Same-origin Pages proxy. Its upstream is a literal, never request-controlled. */
export async function proxyAibaApiRequest(request, fetchImpl = fetch) {
  const incoming = new URL(request.url);
  if (!incoming.pathname.startsWith(PROXY_PREFIX + '/')) {
    return Response.json({ detail: 'Not found.' }, { status: 404 });
  }
  const path = incoming.pathname.slice(PROXY_PREFIX.length);
  if (path !== VERSION_PATH && !path.startsWith(API_PATH_PREFIX)) {
    return Response.json({ detail: 'Not found.' }, { status: 404 });
  }

  const target = new URL(path + incoming.search, AIBA_API_UPSTREAM_ORIGIN);
  const headers = new Headers(request.headers);
  for (const name of HOP_BY_HOP_HEADERS) headers.delete(name);
  for (const name of [
    'host', 'origin', 'referer', 'cookie', 'content-length',
    'x-forwarded-for', 'x-forwarded-host', 'x-forwarded-proto', 'x-real-ip',
  ]) headers.delete(name);
  const trustedClientIp = request.headers.get('cf-connecting-ip');
  if (trustedClientIp) headers.set('x-real-ip', trustedClientIp);

  const init = { method: request.method, headers, redirect: 'manual' };
  if (request.method !== 'GET' && request.method !== 'HEAD') init.body = request.body;

  try {
    const upstream = await fetchImpl(new Request(target, init));
    if (upstream.status >= 300 && upstream.status < 400) {
      return Response.json(
        { detail: 'The API service returned an unexpected redirect.' },
        { status: 502, headers: { 'Cache-Control': 'private, no-store' } },
      );
    }
    const responseHeaders = new Headers(upstream.headers);
    for (const name of [
      'access-control-allow-origin', 'access-control-allow-credentials',
      'access-control-allow-headers', 'access-control-allow-methods',
    ]) responseHeaders.delete(name);
    responseHeaders.set('Cache-Control', 'private, no-store');
    responseHeaders.set('Vary', 'Authorization');
    return new Response(upstream.body, {
      status: upstream.status, statusText: upstream.statusText, headers: responseHeaders,
    });
  } catch {
    return Response.json(
      { detail: 'The API service is temporarily unavailable.' },
      { status: 502, headers: { 'Cache-Control': 'private, no-store' } },
    );
  }
}
