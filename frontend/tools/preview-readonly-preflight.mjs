import { appendFile } from 'node:fs/promises';
import { ORIGIN_POLICY } from '../scripts/runtime-config-env.mjs';
import { classifyPreviewRuntimeConfigResponse, resolvePreviewApiOrigin } from '../scripts/preview-readonly-policy.mjs';

const webOrigin = (process.env.AIBA_PREVIEW_WEB_URL || '').trim();
if (!webOrigin) throw new Error('AIBA_PREVIEW_WEB_URL is required.');
const parsedWeb = new URL(webOrigin);
if (parsedWeb.protocol !== 'https:' || parsedWeb.origin !== webOrigin ||
    parsedWeb.pathname !== '/' || parsedWeb.username || parsedWeb.password ||
    parsedWeb.search || parsedWeb.hash || !ORIGIN_POLICY.demoPreview.webOrigins.includes(webOrigin)) {
  throw new Error('Preview web URL is not an exact HTTPS origin in the shared origin policy.');
}

const response = await fetch(new URL('/runtime-config.json', webOrigin), {
  method: 'GET',
  cache: 'no-store',
  redirect: 'manual',
  signal: AbortSignal.timeout(20000),
});
const classification = classifyPreviewRuntimeConfigResponse(response);
if (classification.status === 'BLOCKED') {
  const message = `BLOCKED: ${classification.reason} No authentication bypass or protection change was attempted.`;
  console.error(`::error title=BLOCKED::${message}`);
  if (process.env.GITHUB_STEP_SUMMARY) {
    await appendFile(process.env.GITHUB_STEP_SUMMARY, `## BLOCKED — Preview read-only preflight\n\n${message}\n`);
  }
  process.exitCode = 1;
} else if (classification.status !== 'READY') {
  throw new Error(classification.reason);
} else {
  const runtimeConfig = await response.json();
  const apiOrigin = resolvePreviewApiOrigin(runtimeConfig, ORIGIN_POLICY);
  if (process.env.GITHUB_ENV) await appendFile(process.env.GITHUB_ENV, `AIBA_PREVIEW_API_URL=${apiOrigin}\n`);
  console.log('Preview runtime-config resolved to an exact approved API origin.');
}
