import { mkdir, writeFile } from 'node:fs/promises';
import { chromium } from 'playwright';
import { assertSkipWriteFlag, getApiDeploymentMode, guardReadOnlyRoute, isIsolatedDemoAuthorized, isolatedDemoGateReason, recordBrowserStepsNotRun, readOnlyGet, runIsolatedDemoBrowser } from '../scripts/preview-readonly-policy.mjs';
import { ORIGIN_POLICY } from '../scripts/runtime-config-env.mjs';
import { fetchCloudflarePreviewDeploymentSha } from '../scripts/isolated-demo-acceptance.mjs';

const webOrigin = (process.env.AIBA_PREVIEW_WEB_URL || '').trim();
const apiOrigin = (process.env.AIBA_PREVIEW_API_URL || '').trim();
const expectedCommitFull = (process.env.AIBA_EXPECTED_COMMIT || '').trim();
const expectedCommit = expectedCommitFull.slice(0, 12);
assertSkipWriteFlag(process.argv);
if (!/^[a-f0-9]{40}$/.test(expectedCommitFull)) throw new Error('AIBA_EXPECTED_COMMIT must be the full exact 40-character PR head SHA.');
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

const out = 'artifacts/preview-readonly';
await mkdir(out, { recursive: true });
const failures = [];
const getRequests = [];
let cloudflareDeployment = null;
try {
  cloudflareDeployment = await fetchCloudflarePreviewDeploymentSha({
    accountId: process.env.CF_ACCOUNT_ID,
    projectName: process.env.CF_PAGES_PROJECT_NAME,
    apiToken: process.env.CLOUDFLARE_API_TOKEN,
    expectedCommit: expectedCommitFull,
  });
  if (cloudflareDeployment.sha !== expectedCommitFull) throw new Error('Cloudflare Pages deployment full SHA does not match the expected PR head.');
} catch (error) {
  failures.push(`Cloudflare deployment metadata: ${String(error)}`);
}
const apiChecks = [];
const evidence = {
  mode: 'read-only PR Preview acceptance',
  skipWrite: true,
  expectedCommit,
  expectedCommitFull,
  cloudflareDeploymentSha: cloudflareDeployment?.sha || 'UNVERIFIED',
  cloudflareDeploymentId: cloudflareDeployment?.deploymentId || 'UNVERIFIED',
  cloudflareDeploymentUrl: cloudflareDeployment?.deploymentUrl || 'UNVERIFIED',
  webOrigin,
  apiOrigin,
  enforcedCsp: 'NOT RUN',
  runtimeConfig: 'NOT RUN',
  apiChecks,
  browserCors: 'NOT RUN',
  browserInteraction: 'NOT RUN',
  browserApiRequestsBlocked: [],
  screenshots390x844: 'NOT RUN',
  screenshots1440x900: 'NOT RUN',
  authenticatedLogin: 'NOT RUN — synthetic session creation is deliberately excluded from read-only acceptance.',
  writeMethodsObserved: [],
  writesIssuedByRunner: 0,
};

async function get(url, label, attempts = 3) {
  let last = 'no response';
  for (let i = 0; i < attempts; i += 1) {
    try {
      getRequests.push({ method: 'GET', url, label });
      const response = await readOnlyGet(fetch, url, { cache: 'no-store', signal: AbortSignal.timeout(15000) });
      if (response.ok) return response;
      last = `HTTP ${response.status}`;
    } catch (error) {
      last = String(error);
    }
    if (i + 1 < attempts) await new Promise(resolve => setTimeout(resolve, 1500));
  }
  throw new Error(`${label} unavailable after read-only GET retries: ${last}`);
}

let rootResponse;
let responseMetadata = {};
let cspDiagnostic = { enforcedPolicyPresent: false, reportOnlyPolicyPresent: false, connectSources: [], wildcardSources: [] };
try {
  rootResponse = await get(`${webOrigin}/`, 'Cloudflare PR preview', 3);
  const csp = rootResponse.headers.get('content-security-policy') || '';
  const reportOnlyCsp = rootResponse.headers.get('content-security-policy-report-only') || '';
  responseMetadata = {
    status: rootResponse.status,
    url: rootResponse.url,
    server: rootResponse.headers.get('server'),
    cfRay: rootResponse.headers.get('cf-ray'),
    cfCacheStatus: rootResponse.headers.get('cf-cache-status'),
    etag: rootResponse.headers.get('etag'),
    lastModified: rootResponse.headers.get('last-modified'),
    contentType: rootResponse.headers.get('content-type'),
  };
  const connectSources = csp
    .split(/,(?=\s*(?:default-src|script-src|style-src|img-src|connect-src|font-src|frame-src|object-src|base-uri|form-action|worker-src|manifest-src|media-src|child-src|frame-ancestors|upgrade-insecure-requests|block-all-mixed-content|report-uri|report-to)\b)/i)
    .flatMap(policy => policy.split(';'))
    .filter(directive => /^\s*connect-src\s/i.test(directive))
    .flatMap(directive => directive.trim().split(/\s+/).slice(1));
  cspDiagnostic = {
    enforcedPolicyPresent: Boolean(csp),
    reportOnlyPolicyPresent: Boolean(reportOnlyCsp),
    exactApiOriginAllowed: connectSources.includes(apiOrigin),
    wildcardSourcesPresent: connectSources.some(source => source.includes('*')),
  };
  evidence.enforcedCsp = cspDiagnostic.exactApiOriginAllowed && !cspDiagnostic.wildcardSourcesPresent ? 'PASS' : 'FAIL';
  if (evidence.enforcedCsp === 'FAIL') failures.push('Served enforced CSP does not authorize the exact approved API origin or contains a wildcard.');
} catch (error) {
  failures.push(`Root/CSP check: ${String(error)}`);
  evidence.enforcedCsp = `FAIL: ${String(error)}`;
}
await writeFile(`${out}/csp-diagnostic.json`, JSON.stringify({
  ...cspDiagnostic,
  responseMetadata,
  deploymentSha: cloudflareDeployment?.sha || 'UNVERIFIED',
  deploymentId: cloudflareDeployment?.deploymentId || 'UNVERIFIED',
}, null, 2));

try {
  const response = await get(`${webOrigin}/runtime-config.json`, 'runtime-config.json', 3);
  const runtime = await response.json();
  evidence.runtimeConfig = runtime.apiBaseUrl === apiOrigin ? 'PASS — exact API origin' : 'FAIL — served API origin differs from the approved origin';
  if (evidence.runtimeConfig.startsWith('FAIL')) failures.push('runtime-config API origin mismatch.');
} catch (error) {
  evidence.runtimeConfig = `FAIL: ${String(error)}`;
  failures.push(evidence.runtimeConfig);
}

let apiDeploymentMode = 'missing';
for (const path of ['/health', '/readyz', '/version']) {
  try {
    const response = await get(`${apiOrigin}${path}`, `API ${path}`, 3);
    const body = await response.json();
    const check = { path, status: response.status, body };
    apiChecks.push(check);
    if (path === '/version') apiDeploymentMode = getApiDeploymentMode(body);
    if (path === '/health' && body.status !== 'ok') throw new Error('health status is not ok');
    if (path === '/readyz' && body.status !== 'ready') throw new Error('readyz status is not ready');
    if (path === '/version') {
      if (apiDeploymentMode !== 'demo') throw new Error('API deploymentMode is not explicitly demo');
      if (body.commit !== expectedCommit) throw new Error(`API /version commit ${String(body.commit || 'missing')} does not match expected ${expectedCommit}.`);
    }
  } catch (error) {
    apiChecks.push({ path, status: 'NOT VERIFIED', error: String(error) });
    failures.push(`API ${path}: ${String(error)}`);
  }
}

const isolatedDemoSignal = process.env.AIBA_ISOLATED_DEMO_AUTHORIZED || '';
const browserGateOpen = isIsolatedDemoAuthorized(isolatedDemoSignal, apiDeploymentMode);
const browserGateReason = isolatedDemoGateReason(isolatedDemoSignal, apiDeploymentMode);
evidence.isolatedDemoBrowserGate = browserGateOpen ? 'OPEN — explicit authorization and API deploymentMode=demo' : browserGateReason;
const browserRun = await runIsolatedDemoBrowser(isolatedDemoSignal, apiDeploymentMode, async () => {
  const browser = await chromium.launch({ headless: true });
  try {
    const page = await browser.newPage({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 1 });
    await page.route('**/*', route => guardReadOnlyRoute(route, evidence, { apiOrigin }));
    try {
      const pageResponse = await page.goto(webOrigin, { waitUntil: 'domcontentloaded', timeout: 60000 });
      if (!pageResponse || pageResponse.status() !== 200) throw new Error('Preview browser navigation did not return HTTP 200.');
      await page.locator('.version-pill').waitFor({ state: 'visible', timeout: 30000 });
      const versionTitle = await page.locator('.version-pill').getAttribute('title');
      evidence.uiCommit = versionTitle || 'missing';
      if (!versionTitle?.includes(`UI commit ${expectedCommit}`)) throw new Error('Preview UI commit does not match the expected PR head.');
      evidence.screenshots390x844 = 'CAPTURED — signed-out read-only view';
      await page.screenshot({ path: `${out}/390x844.png`, animations: 'disabled' });
      await page.setViewportSize({ width: 1440, height: 900 });
      evidence.screenshots1440x900 = 'CAPTURED — signed-out read-only view';
      await page.screenshot({ path: `${out}/1440x900.png`, animations: 'disabled' });
      try {
        const cors = await page.evaluate(async ({ apiOrigin, probeHeader }) => {
          const response = await fetch(`${apiOrigin}/version`, {
            method: 'GET',
            headers: { Accept: 'application/json', [probeHeader]: '1' },
            cache: 'no-store',
          });
          return { status: response.status, body: await response.json() };
        }, { apiOrigin, probeHeader: ORIGIN_POLICY.probeHeader });
        evidence.browserCors = cors.status === 200 && cors.body.deploymentMode === 'demo' ? 'PASS' : 'FAIL — API deploymentMode probe did not return demo';
        if (evidence.browserCors !== 'PASS') failures.push('Browser CORS/API version probe failed.');
      } catch (error) {
        evidence.browserCors = `FAIL: ${String(error)}`;
        failures.push(evidence.browserCors);
      }
      try {
        const deniedPage = await browser.newPage({ viewport: { width: 390, height: 844 } });
        await deniedPage.route('https://cors-reject.invalid/**', route => route.fulfill({
          status: 200, contentType: 'text/html', body: '<!doctype html><title>Disallowed CORS origin probe</title>',
        }));
        await deniedPage.route('**/*', route => guardReadOnlyRoute(route, evidence, { apiOrigin }));
        await deniedPage.goto('https://cors-reject.invalid/', { waitUntil: 'domcontentloaded' });
        const rejected = await deniedPage.evaluate(async ({ apiOrigin, probeHeader }) => {
          try {
            const response = await fetch(`${apiOrigin}/version`, {
              method: 'GET', headers: { Accept: 'application/json', [probeHeader]: '1' }, cache: 'no-store',
            });
            return { rejected: false, status: response.status };
          } catch (error) {
            return { rejected: true, error: String(error) };
          }
        }, { apiOrigin, probeHeader: ORIGIN_POLICY.probeHeader });
        evidence.browserCorsReject = rejected.rejected ? 'PASS — disallowed origin was blocked by browser CORS.' : `FAIL — disallowed origin received readable HTTP ${rejected.status}.`;
        if (!rejected.rejected) failures.push('Disallowed-origin CORS rejection probe unexpectedly succeeded.');
        await deniedPage.close();
      } catch (error) {
        evidence.browserCorsReject = `FAIL: ${String(error)}`;
        failures.push(evidence.browserCorsReject);
      }
    } catch (error) {
      failures.push(`Browser preview: ${String(error)}`);
      evidence.browser = `FAIL: ${String(error)}`;
    }
  } finally {
    await browser.close();
  }
});
if (!browserRun.ran) recordBrowserStepsNotRun(evidence, browserRun.reason);

evidence.skipWriteZeroWriteCapture = {
  explicitNodeRequests: getRequests,
  browserWriteMethodsObserved: evidence.writeMethodsObserved,
  writesIssuedByRunner: 0,
  policy: 'All Node probes use GET; browser routes abort non-GET/OPTIONS/HEAD methods.',
};
if (evidence.writeMethodsObserved.length) failures.push('Browser attempted one or more non-read-only methods.');
evidence.failures = failures;
evidence.cloudflareResponse = responseMetadata;
evidence.cloudflareDeploymentSha = cloudflareDeployment?.sha || 'UNVERIFIED';
evidence.cloudflareDeploymentId = cloudflareDeployment?.deploymentId || 'UNVERIFIED';
await writeFile(`${out}/evidence.json`, JSON.stringify(evidence, null, 2));
console.log(JSON.stringify({ ...evidence, cspDiagnostic: 'csp-diagnostic.json' }, null, 2));
if (failures.length) throw new Error(`Read-only Preview acceptance has ${failures.length} failure(s); see evidence.json.`);
