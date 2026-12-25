import { mkdir, writeFile } from 'node:fs/promises';
import { chromium } from 'playwright';
import { ORIGIN_POLICY } from '../scripts/runtime-config-env.mjs';
import { resolvePreviewApiOrigin } from '../scripts/preview-readonly-policy.mjs';
import { fetchCloudflarePreviewDeploymentSha, getApiDeploymentMode, isIsolatedDemoAuthorized, isolatedDemoRouteDecision, validateExactAllowedOrigin } from '../scripts/isolated-demo-acceptance.mjs';

const webOrigin = (process.env.AIBA_PREVIEW_WEB_URL || '').trim();
const expectedCommit = (process.env.AIBA_EXPECTED_COMMIT || '').trim();
let apiOrigin = '';
if (!/^[a-f0-9]{40}$/.test(expectedCommit)) throw new Error('AIBA_EXPECTED_COMMIT must be the full PR head SHA.');
validateExactAllowedOrigin(webOrigin, ORIGIN_POLICY.demoPreview.webOrigins, 'Preview web origin');

const out = 'artifacts/preview-isolated-demo';
await mkdir(out, { recursive: true });
const evidence = {
  mode: 'explicitly authorized isolated-demo PR Preview acceptance', expectedCommit, webOrigin, apiOrigin,
  isolatedDemoAuthorized: process.env.AIBA_ISOLATED_DEMO_AUTHORIZED === 'true',
  deploymentMode: 'NOT VERIFIED', cloudflareDeploymentSha: 'NOT VERIFIED',
  authenticatedLogin: 'NOT RUN', screenshots390x844: 'NOT RUN', screenshots1440x900: 'NOT RUN',
  tenantIsolation: 'NOT RUN IN BROWSER — synthetic tenant A/B contract runs in isolated backend CI.',
  writeMethodsObserved: [], allowedSyntheticAuthRequests: [], blockedWriteRequests: [],
  applicationDataWritesIssued: 0, failures: [],
};
async function getJson(url, label) {
  const response = await fetch(url, { method: 'GET', cache: 'no-store', signal: AbortSignal.timeout(20000) });
  if (!response.ok) throw new Error(`${label} returned HTTP ${response.status}.`);
  return response.json();
}
const runtimeConfig = await getJson(`${webOrigin}/runtime-config.json`, 'Preview runtime-config.json');
apiOrigin = resolvePreviewApiOrigin(runtimeConfig, ORIGIN_POLICY);
evidence.apiOrigin = apiOrigin;
try {
  const version = await getJson(`${apiOrigin}/version`, 'API /version');
  const mode = getApiDeploymentMode(version);
  evidence.deploymentMode = mode;
  if (!isIsolatedDemoAuthorized(process.env.AIBA_ISOLATED_DEMO_AUTHORIZED || '', version)) throw new Error('Closed fail-safe: requires AIBA_ISOLATED_DEMO_AUTHORIZED=true and API deploymentMode=demo.');
  const cloudflare = await fetchCloudflarePreviewDeploymentSha({ accountId: process.env.CF_ACCOUNT_ID, projectName: process.env.CF_PAGES_PROJECT_NAME, apiToken: process.env.CLOUDFLARE_API_TOKEN, expectedCommit });
  evidence.cloudflareDeploymentSha = cloudflare.sha;
  evidence.cloudflareDeploymentId = cloudflare.deploymentId;
  if (cloudflare.sha !== expectedCommit) throw new Error('Cloudflare deployment SHA does not equal the exact PR head.');
  const browser = await chromium.launch({ headless: true });
  try {
    const page = await browser.newPage({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 1 });
    page.on('request', request => { const method = request.method().toUpperCase(); if (!['GET', 'HEAD', 'OPTIONS'].includes(method)) evidence.writeMethodsObserved.push({ method, url: request.url() }); });
    await page.route('**/*', async route => {
      const request = route.request();
      const decision = isolatedDemoRouteDecision(request.method(), request.url(), apiOrigin);
      if (decision === 'allow-read') return route.continue();
      if (decision === 'allow-synthetic-session' || decision.startsWith('allow-firebase-')) {
        evidence.allowedSyntheticAuthRequests.push({ method: request.method(), host: new URL(request.url()).host, purpose: decision });
        return route.continue();
      }
      evidence.blockedWriteRequests.push({ method: request.method(), host: new URL(request.url()).host, path: new URL(request.url()).pathname });
      await route.abort('blockedbyclient');
    });
    const pageResponse = await page.goto(webOrigin, { waitUntil: 'domcontentloaded', timeout: 60000 });
    if (!pageResponse || pageResponse.status() !== 200) throw new Error('Preview browser navigation did not return HTTP 200.');
    await page.locator('.version-pill').waitFor({ state: 'visible', timeout: 30000 });
    const versionTitle = await page.locator('.version-pill').getAttribute('title');
    if (!versionTitle?.includes(`UI commit ${expectedCommit.slice(0, 12)}`)) throw new Error('Preview UI commit does not match the exact PR head.');
    const demoButton = page.locator('.demo-login-button:visible').first();
    await demoButton.waitFor({ state: 'visible', timeout: 30000 });
    await demoButton.click();
    await page.locator('.sidebar-nav-scroll').waitFor({ state: 'visible', timeout: 30000 });
    evidence.authenticatedLogin = 'PASS — synthetic demo identity reached authenticated workspace.';
    await page.waitForTimeout(1500);
    await page.screenshot({ path: `${out}/390x844.png`, animations: 'disabled' });
    evidence.screenshots390x844 = 'CAPTURED — authenticated synthetic demo workspace';
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.waitForTimeout(750);
    await page.screenshot({ path: `${out}/1440x900.png`, animations: 'disabled' });
    evidence.screenshots1440x900 = 'CAPTURED — authenticated synthetic demo workspace';
    const cors = await page.evaluate(async ({ apiOrigin, probeHeader }) => {
      const response = await fetch(`${apiOrigin}/version`, { method: 'GET', headers: { Accept: 'application/json', [probeHeader]: '1' }, cache: 'no-store' });
      const body = await response.json();
      return { status: response.status, deploymentMode: body.deploymentMode };
    }, { apiOrigin, probeHeader: ORIGIN_POLICY.probeHeader });
    evidence.browserCors = cors.status === 200 && cors.deploymentMode === 'demo' ? 'PASS' : 'FAIL';
    if (evidence.browserCors !== 'PASS') throw new Error('Authenticated browser CORS/version probe failed.');
    if (evidence.blockedWriteRequests.length) throw new Error('Browser attempted a non-allowlisted write request.');
    evidence.applicationDataWritesIssued = 0;
  } finally { await browser.close(); }
} catch (error) {
  evidence.failures.push(String(error));
  evidence.applicationDataWritesIssued = 0;
  await writeFile(`${out}/evidence.json`, JSON.stringify(evidence, null, 2));
  console.log(JSON.stringify(evidence, null, 2));
  throw error;
}
await writeFile(`${out}/evidence.json`, JSON.stringify(evidence, null, 2));
console.log(JSON.stringify(evidence, null, 2));
if (evidence.authenticatedLogin !== 'PASS' || !evidence.screenshots390x844.startsWith('CAPTURED') ||
    !evidence.screenshots1440x900.startsWith('CAPTURED') || evidence.browserCors !== 'PASS') throw new Error('Isolated-demo acceptance did not satisfy all authenticated browser gates.');
