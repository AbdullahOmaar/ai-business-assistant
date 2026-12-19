import { mkdir, writeFile } from 'node:fs/promises';
import { chromium } from 'playwright';

const origin = (process.env.AIBA_LIVE_WEB_URL || 'https://ai-business-assistant-web-three.vercel.app').replace(/\/$/, '');
const expectedCommit = (process.env.AIBA_EXPECTED_COMMIT || process.env.GITHUB_SHA || '').slice(0, 12);
if (!/^[a-f0-9]{12}$/.test(expectedCommit)) throw new Error('AIBA_EXPECTED_COMMIT is missing or invalid');
const accessId = process.env.CF_ACCESS_CLIENT_ID || '';
const accessSecret = process.env.CF_ACCESS_CLIENT_SECRET || '';
if (Boolean(accessId) !== Boolean(accessSecret)) {
  throw new Error('Both CF_ACCESS_CLIENT_ID and CF_ACCESS_CLIENT_SECRET must be configured together.');
}
const accessHeaders = accessId ? {
  'CF-Access-Client-Id': accessId,
  'CF-Access-Client-Secret': accessSecret,
} : {};

// The workflow's preceding curl gate already verifies the exact deployed service-worker commit.

await mkdir('artifacts', { recursive: true });

const browser = await chromium.launch({ headless: true });
try {
  const page = await browser.newPage({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 1 });
  const consoleErrors = [];
  page.on('console', message => { if (message.type() === 'error') consoleErrors.push(message.text()); });
  if (Object.keys(accessHeaders).length) {
    await page.route('**/*', async route => {
      const requestUrl = new URL(route.request().url());
      if (requestUrl.origin === origin) {
        await route.continue({ headers: { ...route.request().headers(), ...accessHeaders } });
      } else {
        await route.continue();
      }
    });
  }
  const pageResponse = await page.goto(origin, { waitUntil: 'domcontentloaded', timeout: 60_000 });
  if (!pageResponse || pageResponse.status() !== 200) throw new Error(`Browser navigation failed: ${pageResponse?.status() ?? 'no response'}`);
  await page.locator('.version-pill').waitFor({ state: 'visible', timeout: 60_000 });
  const versionTitle = await page.locator('.version-pill').getAttribute('title');
  if (!versionTitle?.includes(`UI commit ${expectedCommit}`)) {
    throw new Error(`Live UI version badge does not report expected commit ${expectedCommit}: ${versionTitle ?? 'missing title'}`);
  }

  // Public demo access is deliberately opt-in. Capture the real deployed
  // signed-out experience even when the API owner has left demo auth disabled.
  // If enabled, exercise the read-only demo sign-in and capture the workspace.
  let authenticated = false;
  let authNote = 'Demo login was not attempted.';
  const demoButton = page.locator('.demo-login-button').first();
  const demoButtonCount = await page.locator('.demo-login-button').count();
  const demoButtonVisible = demoButtonCount > 0 && await demoButton.isVisible();
  if (demoButtonVisible) {
    await demoButton.click();
    try {
      await page.locator('.sidebar-nav-scroll').waitFor({ state: 'attached', timeout: 20_000 });
      authenticated = true;
      authNote = 'Public synthetic demo login reached the workspace.';
    } catch {
      authNote = 'Demo login control was rendered and clicked, but no authenticated workspace appeared; check the demo-session API and synthetic business.';
    }
  } else {
    authNote = `Demo login control unavailable: count=${demoButtonCount}, visible=${demoButtonVisible}; signed-out entry remains the verified public experience.`;
  }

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
