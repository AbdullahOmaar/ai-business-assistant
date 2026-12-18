import { mkdir, writeFile } from 'node:fs/promises';
import { chromium } from 'playwright';

const origin = (process.env.AIBA_LIVE_WEB_URL || 'https://ai-business-assistant-web-three.vercel.app').replace(/\/$/, '');
const expectedCommit = (process.env.GITHUB_SHA || '').slice(0, 12);
if (!/^[a-f0-9]{12}$/.test(expectedCommit)) throw new Error('GITHUB_SHA is missing or invalid');

async function waitForLiveCommit() {
  let last = 'not fetched';
  for (let attempt = 1; attempt <= 40; attempt += 1) {
    try {
      const response = await fetch(`${origin}/sw.js?release-check=${Date.now()}`, { cache: 'no-store' });
      const body = await response.text();
      const match = body.match(/const CACHE_NAME = 'aba-shell-v[^']+-([a-f0-9]{12})';/);
      last = `HTTP ${response.status}; cache commit ${match?.[1] ?? 'not found'}`;
      if (response.ok && match?.[1] === expectedCommit) return;
    } catch (error) {
      last = String(error);
    }
    await new Promise(resolve => setTimeout(resolve, 15_000));
  }
  throw new Error(`Live alias did not serve expected commit ${expectedCommit} after 10 minutes: ${last}`);
}

await waitForLiveCommit();
const response = await fetch(origin, { cache: 'no-store' });
if (!response.ok) throw new Error(`Live homepage returned HTTP ${response.status}`);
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

  // Public demo access is deliberately opt-in. Capture the real deployed
  // signed-out experience even when the API owner has left demo auth disabled.
  // If enabled, exercise the read-only demo sign-in and capture the workspace.
  let authenticated = false;
  let authNote = 'Demo login was not attempted.';
  const demoButton = page.locator('.demo-login-button');
  if (await demoButton.isVisible().catch(() => false)) {
    await demoButton.click();
    try {
      await page.locator('.sidebar-nav-scroll').waitFor({ state: 'attached', timeout: 20_000 });
      authenticated = true;
      authNote = 'Public synthetic demo login reached the workspace.';
    } catch {
      authNote = 'Public demo login is unavailable or disabled; signed-out screen remains the verified public entry.';
    }
  } else {
    authNote = 'No public demo login control is rendered; signed-out entry remains the verified public experience.';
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
    'Authenticated workspace: ' + (authenticated ? 'PASS' : 'NOT AVAILABLE'),\n    'Auth note: ' + authNote,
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
