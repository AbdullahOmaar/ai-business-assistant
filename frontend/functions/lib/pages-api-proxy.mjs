export const AIBA_API_UPSTREAM_ORIGIN = 'https://ai-business-assistant-api.vercel.app';
const PROXY_PREFIX = '/__aiba';
const API_PATH_PREFIX = '/api/v1/';
const VERSION_PATH = '/version';
const ALLOWED_METHODS = new Set(['GET', 'HEAD', 'POST', 'PUT', 'PATCH', 'DELETE', 'OPTIONS']);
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
  if (!ALLOWED_METHODS.has(request.method)) {
    return Response.json({ detail: 'Method not allowed.' }, { status: 405 });
  }

  const path = incoming.pathname.slice(PROXY_PREFIX.length);
  if (path !== VERSION_PATH && !path.startsWith(API_PATH_PREFIX)) {
    return Response.json({ detail: 'Not found.' }, { status: 404 });
  }
  let decodedPath;
  try {
    decodedPath = decodeURIComponent(path);
  } catch {
    return Response.json({ detail: 'Invalid API path.' }, { status: 400 });
  }
  if (decodedPath.includes('\\') || decodedPath.split('/').some(segment => segment === '.' || segment === '..') ||
      /%(?:2f|5c|2e)/i.test(path)) {
    return Response.json({ detail: 'Invalid API path.' }, { status: 400 });
  }

  const target = new URL(path + incoming.search, AIBA_API_UPSTREAM_ORIGIN);
  if (target.origin !== AIBA_API_UPSTREAM_ORIGIN) {
    return Response.json({ detail: 'Invalid API destination.' }, { status: 400 });
  }

  const headers = new Headers(request.headers);
  for (const name of HOP_BY_HOP_HEADERS) headers.delete(name);
  for (const name of [
    'host', 'origin', 'referer', 'cookie', 'content-length', 'forwarded',
    'x-forwarded-for', 'x-forwarded-host', 'x-forwarded-proto', 'x-real-ip',
  ]) headers.delete(name);
  for (const name of [...headers.keys()]) {
    if (name.startsWith('cf-') || name.startsWith('sec-fetch-')) headers.delete(name);
  }
  const trustedClientIp = request.headers.get('cf-connecting-ip');
  if (trustedClientIp) headers.set('x-real-ip', trustedClientIp);

  const init = { method: request.method, headers, redirect: 'manual' };
  if (request.method !== 'GET' && request.method !== 'HEAD') {
    init.body = request.body;
    init.duplex = 'half';
  }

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
      'access-control-allow-headers', 'access-control-allow-methods', 'set-cookie',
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
