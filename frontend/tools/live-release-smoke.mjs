import { mkdir, writeFile } from 'node:fs/promises';
import { chromium } from 'playwright';
import { ORIGIN_POLICY } from '../scripts/runtime-config-env.mjs';

const origin = (process.env.AIBA_LIVE_WEB_URL || '').replace(/\/$/, '');
const apiBaseUrl = (process.env.AIBA_LIVE_API_URL || '').replace(/\/$/, '');
if (!origin || !apiBaseUrl) throw new Error('AIBA_LIVE_WEB_URL and AIBA_LIVE_API_URL must be configured; no fallback is permitted.');
const deploymentMode = (process.env.AIBA_DEPLOYMENT_MODE || '').trim();
if (!['demo', 'production', 'development'].includes(deploymentMode)) throw new Error('AIBA_DEPLOYMENT_MODE must be explicitly set.');
for (const [name, value] of [['web', origin], ['API', apiBaseUrl]]) {
  const parsed = new URL(value);
  if (parsed.protocol !== 'https:' || parsed.origin !== value || parsed.username || parsed.password || parsed.search || parsed.hash || parsed.pathname !== '/') throw new Error(`AIBA live ${name} URL must be an exact HTTPS origin.`);
  if (name === 'API' && deploymentMode === 'demo' && !ORIGIN_POLICY.demoPreview.apiOrigins.includes(value)) throw new Error('Demo API origin is not listed in the shared exact-origin policy.');
  if (name === 'API' && deploymentMode === 'production' && /\.(?:vercel\.app|pages\.dev)$/i.test(parsed.hostname)) throw new Error('Production API origin must be an exact custom domain.');
}
const expectedCommit = (process.env.AIBA_EXPECTED_COMMIT || process.env.GITHUB_SHA || '').slice(0, 12);
if (!/^[a-f0-9]{12}$/.test(expectedCommit)) throw new Error('AIBA_EXPECTED_COMMIT is missing or invalid');

// The workflow's preceding curl gate already verifies the exact deployed service-worker commit.

await mkdir('artifacts', { recursive: true });

const browser = await chromium.launch({ headless: true });
try {
  const page = await browser.newPage({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 1 });
  const consoleErrors = [];
  page.on('console', message => { if (message.type() === 'error') consoleErrors.push(message.text()); });
  const pageResponse = await page.goto(origin, { waitUntil: 'domcontentloaded', timeout: 60_000 });
  if (!pageResponse || pageResponse.status() !== 200) throw new Error(`Browser navigation failed: ${pageResponse?.status() ?? 'no response'}`);
  await page.locator('.version-pill').waitFor({ state: 'visible', timeout: 60_000 });
  const versionTitle = await page.locator('.version-pill').getAttribute('title');
  if (!versionTitle?.includes(`UI commit ${expectedCommit}`)) {
    throw new Error(`Live UI version badge does not report expected commit ${expectedCommit}: ${versionTitle ?? 'missing title'}`);
  }

  // Force a real browser preflight from the deployed frontend origin to both
  // API surfaces. GET is deliberately read-only; the custom header triggers
  // OPTIONS without minting a demo token or consuming the demo rate limit.
  const runtimeResponse = await page.request.get(new URL('/runtime-config.json', origin).toString());
  if (!runtimeResponse.ok()) throw new Error(`Runtime config returned HTTP ${runtimeResponse.status()}`);
  const runtimeConfig = await runtimeResponse.json();
  if (runtimeConfig.apiBaseUrl !== apiBaseUrl) throw new Error('Deployed runtime API origin does not exactly match AIBA_LIVE_API_URL.');
  const apiCorsChecks = await page.evaluate(async (base) => {
    const results = [];
    for (const path of ['/version', '/api/v1/demo/session']) {
      try {
        const response = await fetch(base + path, {
          method: 'GET',
          headers: { 'Accept': 'application/json', [ORIGIN_POLICY.probeHeader]: '1' },
          cache: 'no-store',
        });
        results.push({ path, status: response.status, cors: 'PASS' });
      } catch (error) {
        results.push({ path, cors: 'FAIL', error: String(error) });
      }
    }
    return results;
  }, apiBaseUrl);
  await writeFile('artifacts/live-cors-probe.json', JSON.stringify({
    frontendOrigin: origin,
    apiOrigin: apiBaseUrl,
    checks: apiCorsChecks,
  }, null, 2), 'utf8');

  // Public demo access is deliberately opt-in. Capture the real deployed
  // signed-out experience even when the API owner has left demo auth disabled.
  // If enabled, exercise the read-only demo sign-in and capture the workspace.
  // Angular may render the auth screen after the version badge becomes visible.
  // Wait for the real demo action instead of treating an early zero-count as success.
  try {
    const demoButton = page.locator('.demo-login-button:visible').first();
    await demoButton.waitFor({ state: 'visible', timeout: 20_000 });
    await demoButton.click();
    await page.locator('.sidebar-nav-scroll').waitFor({ state: 'visible', timeout: 20_000 });
  } catch {
    const failureText = (await page.locator('body').innerText().catch(() => '')).slice(0, 2_000);
    await page.screenshot({ path: 'artifacts/live-390-auth-failed.png', animations: 'disabled' });
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.screenshot({ path: 'artifacts/live-1440-auth-failed.png', animations: 'disabled' });
    await writeFile('artifacts/live-evidence.txt', [
      `URL: ${origin}`,
      `Expected deployed commit: ${expectedCommit}`,
      'Authenticated workspace: FAIL',
      'API CORS probe: ' + JSON.stringify(apiCorsChecks),
      'Visible page text: ' + failureText,
      'Browser errors: ' + (consoleErrors.join(' | ') || 'none captured'),
    ].join('\\n'), 'utf8');
    throw new Error(
      'Synthetic demo login did not reach an authenticated workspace. ' +
      'API CORS probe: ' + JSON.stringify(apiCorsChecks) + '. ' +
      'Browser errors: ' + (consoleErrors.join(' | ') || 'none captured')
    );
  }
  const corsFailures = apiCorsChecks.filter(check => check.cors !== 'PASS');
  if (corsFailures.length) {
    throw new Error('Browser API CORS preflight failed: ' + JSON.stringify(corsFailures));
  }
  const authenticated = true;
  const authNote = 'Synthetic demo login reached the authenticated workspace.';

  await page.waitForTimeout(2_000);
  const title = await page.title();
  const mobileText = (await page.locator('body').innerText()).slice(0, 2_000);
  await page.screenshot({ path: 'artifacts/live-390.png', animations: 'disabled' });

  await page.setViewportSize({ width: 1440, height: 900 });
  await page.waitForTimeout(1_000);
  const desktopText = (await page.locator('body').innerText()).slice(0, 2_000);
  await page.screenshot({ path: 'artifacts/live-1440.png', animations: 'disabled' });

  const evidence = [
    `URL: ${origin}`,
    `Expected deployed commit: ${expectedCommit}`,
    `HTTP: ${pageResponse.status()}`,
    `Title: ${title}`,
    'Authenticated workspace: ' + (authenticated ? 'PASS' : 'NOT AVAILABLE'),
    'Auth note: ' + authNote,
    '',
    '390x844 body text:',
    mobileText,
    '',
    '1440x900 body text:',
    desktopText,
    '',
    'Console errors (informational):',
    ...consoleErrors,
  ].join('\\n');
  await writeFile('artifacts/live-evidence.txt', evidence, 'utf8');
  console.log(evidence);
} finally {
  await browser.close();
}
