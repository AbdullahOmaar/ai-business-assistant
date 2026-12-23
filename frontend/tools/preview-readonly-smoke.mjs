import { mkdir, writeFile } from 'node:fs/promises';
import { chromium } from 'playwright';
import { ORIGIN_POLICY } from '../scripts/runtime-config-env.mjs';

const webOrigin = (process.env.AIBA_PREVIEW_WEB_URL || '').trim();
const apiOrigin = (process.env.AIBA_PREVIEW_API_URL || '').trim();
const expectedCommit = (process.env.AIBA_EXPECTED_COMMIT || '').trim().slice(0, 12);
if (!process.argv.includes('--skip-write')) {
  throw new Error('Preview acceptance requires --skip-write; refusing to run without the read-only guard.');
}
if (!/^[a-f0-9]{12}$/.test(expectedCommit)) throw new Error('AIBA_EXPECTED_COMMIT must identify the exact PR head.');
for (const [label, value, allowed] of [
  ['web', webOrigin, ORIGIN_POLICY.demoPreview.webOrigins],
  ['API', apiOrigin, ORIGIN_POLICY.demoPreview.apiOrigins],
]) {
  const parsed = new URL(value);
  if (parsed.protocol !== 'https:' || parsed.origin !== value || parsed.pathname !== '/' ||
      parsed.username || parsed.password || parsed.search || parsed.hash || !allowed.includes(value)) {
    throw new Error(`Preview ${label} origin is not an exact HTTPS origin in the shared demo allowlist.`);
  }
}

async function get(url, label, attempts = 40) {
  let last = 'no response';
  for (let i = 0; i < attempts; i += 1) {
    try {
      const response = await fetch(url, { method: 'GET', cache: 'no-store', signal: AbortSignal.timeout(15000) });
      if (response.ok) return response;
      last = `HTTP ${response.status}`;
    } catch (error) {
      last = String(error);
    }
    if (i + 1 < attempts) await new Promise(resolve => setTimeout(resolve, 15000));
  }
  throw new Error(`${label} unavailable after read-only retries: ${last}`);
}

const rootResponse = await get(`${webOrigin}/`, 'Cloudflare PR preview');
const csp = rootResponse.headers.get('content-security-policy') || '';
const reportOnlyCsp = rootResponse.headers.get('content-security-policy-report-only') || '';
await mkdir('artifacts/preview-readonly', { recursive: true });
if (!csp) throw new Error('Preview root response has no enforced Content-Security-Policy header.');
// Headers.get() may coalesce multiple CSP policies; extract every connect-src directive.
// Headers.get() may coalesce multiple enforced CSP policies into a comma-separated value.
const connectSources = csp
  .split(/,(?=\s*(?:default-src|script-src|style-src|img-src|connect-src|font-src|frame-src|object-src|base-uri|form-action|worker-src|manifest-src|media-src|child-src|frame-ancestors|upgrade-insecure-requests|block-all-mixed-content|report-uri|report-to)\b)/i)
  .flatMap(policy => policy.split(';'))
  .filter(directive => /^\s*connect-src\s/i.test(directive))
  .flatMap(directive => directive.trim().split(/\s+/).slice(1));
const cspDiagnostic = {
  enforcedPolicyPresent: Boolean(csp),
  reportOnlyPolicyPresent: Boolean(reportOnlyCsp),
  expectedApiOrigin: apiOrigin,
  connectSources,
  wildcardSources: connectSources.filter(source => source.includes('*')),
};
if (!connectSources.includes(apiOrigin) || cspDiagnostic.wildcardSources.length) {
  const responseMetadata = {
    status: rootResponse.status,
    url: rootResponse.url,
    server: rootResponse.headers.get('server'),
    cfRay: rootResponse.headers.get('cf-ray'),
    cfCacheStatus: rootResponse.headers.get('cf-cache-status'),
    etag: rootResponse.headers.get('etag'),
    lastModified: rootResponse.headers.get('last-modified'),
    contentType: rootResponse.headers.get('content-type'),
  };
  const blocked = 'NOT RUN: stopped at the enforced CSP gate; the served policy does not authorize the exact API origin.';
  await writeFile('artifacts/preview-readonly/csp-diagnostic.json', JSON.stringify({
    ...cspDiagnostic,
    responseMetadata,
    deploymentSha: 'UNVERIFIED: Pages deployment metadata is not exposed to this runner.',
  }, null, 2));
  await writeFile('artifacts/preview-readonly/evidence.json', JSON.stringify({
    mode: 'read-only PR Preview acceptance',
    skipWrite: true,
    expectedCommit,
    webOrigin,
    apiOrigin,
    enforcedCsp: 'FAIL',
    cspDiagnostic: 'csp-diagnostic.json',
    cloudflareResponse: responseMetadata,
    cloudflareDeploymentSha: 'UNVERIFIED',
    runtimeConfig: blocked,
    apiHealth: blocked,
    apiReadyz: blocked,
    apiVersion: blocked,
    browserCors: blocked,
    skipWriteZeroWriteCapture: blocked,
    screenshots390x844: blocked,
    screenshots1440x900: blocked,
    authenticatedLogin: 'NOT RUN: would mint a synthetic demo session; separate explicit authorization and exact target proof required.',
    writesIssuedByThisRunner: 0,
  }, null, 2));
  throw new Error(`Served enforced CSP connect-src mismatch: ${JSON.stringify(cspDiagnostic)}`);
}
const runtimeResponse = await get(`${webOrigin}/runtime-config.json`, 'runtime-config.json');
const runtime = await runtimeResponse.json();
if (runtime.apiBaseUrl !== apiOrigin) throw new Error('Served runtime-config API origin differs from the exact approved API origin.');

const apiChecks = [];
for (const path of ['/health', '/readyz', '/version']) {
  const response = await get(`${apiOrigin}${path}`, `API ${path}`, 3);
  const body = await response.json();
  apiChecks.push({ path, status: response.status, body });
  if (path === '/health' && body.status !== 'ok') throw new Error('API health response is not ready.');
  if (path === '/readyz' && body.status !== 'ready') throw new Error('API readyz response is not ready.');
  if (path === '/version' && body.environment !== 'demo') throw new Error('API is not explicitly running in demo mode.');
}

await mkdir('artifacts/preview-readonly', { recursive: true });
const browser = await chromium.launch({ headless: true });
try {
  const page = await browser.newPage({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 1 });
  const writeMethods = [];
  page.on('request', request => {
    if (!['GET', 'OPTIONS', 'HEAD'].includes(request.method())) writeMethods.push(request.method());
  });
  await page.route('**/*', route => {
    const method = route.request().method();
    if (['GET', 'OPTIONS', 'HEAD'].includes(method)) return route.continue();
    return route.abort('blockedbyclient');
  });
  const pageResponse = await page.goto(webOrigin, { waitUntil: 'domcontentloaded', timeout: 60000 });
  if (!pageResponse || pageResponse.status() !== 200) throw new Error('Preview browser navigation did not return HTTP 200.');
  await page.locator('.version-pill').waitFor({ state: 'visible', timeout: 60000 });
  const versionTitle = await page.locator('.version-pill').getAttribute('title');
  if (!versionTitle?.includes(`UI commit ${expectedCommit}`)) {
    throw new Error(`Preview UI commit mismatch: expected ${expectedCommit}; received ${versionTitle || 'missing version title'}`);
  }
  const cors = await page.evaluate(async ({ apiOrigin, probeHeader }) => {
    const response = await fetch(`${apiOrigin}/version`, {
      method: 'GET',
      headers: { Accept: 'application/json', [probeHeader]: '1' },
      cache: 'no-store',
    });
    return { status: response.status, body: await response.json() };
  }, { apiOrigin, probeHeader: ORIGIN_POLICY.probeHeader });
  if (cors.status !== 200 || cors.body.environment !== 'demo') {
    throw new Error(`Browser CORS/API version probe failed: ${JSON.stringify(cors)}`);
  }
  await page.screenshot({ path: 'artifacts/preview-readonly/390x844.png', animations: 'disabled' });
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.screenshot({ path: 'artifacts/preview-readonly/1440x900.png', animations: 'disabled' });
  if (writeMethods.length) throw new Error(`Unexpected browser write methods: ${writeMethods.join(', ')}`);
  const evidence = {
    mode: 'read-only PR Preview acceptance',
    skipWrite: true,
    expectedCommit,
    webOrigin,
    apiOrigin,
    csp: 'PASS',
    runtimeConfig: 'PASS',
    apiChecks,
    browserCors: cors,
    screenshots: ['390x844.png', '1440x900.png'],
    authenticatedLogin: 'NOT RUN (would mint a demo session)',
    writeMethodsObserved: writeMethods,
    apiRequests: 'GET only; CORS preflight OPTIONS only',
  };
  await writeFile('artifacts/preview-readonly/evidence.json', JSON.stringify(evidence, null, 2));
  console.log(JSON.stringify(evidence, null, 2));
} finally {
  await browser.close();
}
