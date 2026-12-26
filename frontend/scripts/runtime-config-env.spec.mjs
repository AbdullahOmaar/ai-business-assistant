import assert from 'node:assert/strict';
import test from 'node:test';
import { readFileSync } from 'node:fs';
import { execFileSync } from 'node:child_process';
import { resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { buildConnectSrc, createRuntimeConfigFromEnv, exactProductionOrigin, resolveDemoApiOrigin, RUNTIME_CONFIG_ENV_NAMES, serializeRuntimeConfig, ORIGIN_POLICY } from './runtime-config-env.mjs';

function readConnectSrc(value, label) {
  assert.equal(typeof value, 'string', `${label} CSP must be present`);
  const directive = value.split(';').map(part => part.trim()).find(part => part.startsWith('connect-src '));
  assert.ok(directive, `${label} CSP connect-src directive must exist`);
  return directive.slice('connect-src '.length).trim().split(/\s+/);
}

function assertExactDemoConnectSrc(sources, label) {
  const expected = ["'self'", ...ORIGIN_POLICY.demoPreview.apiOrigins, ...ORIGIN_POLICY.connectSrcStatic];
  assert.deepEqual([...sources].sort(), [...expected].sort(), `${label} CSP must contain only exact approved API and static origins`);
  assert.equal(sources.some(source => source.includes('*')), false, `${label} CSP must not contain wildcard sources`);
  for (const source of sources) {
    if (source === "'self'") continue;
    assert.equal(source.startsWith('https://'), true, `${label} CSP source must be HTTPS: ${source}`);
    const parsed = new URL(source);
    assert.equal(parsed.origin, source, `${label} CSP source must not include path/query/fragment`);
    assert.equal(parsed.username, '', `${label} CSP source must not include credentials`);
    assert.equal(parsed.password, '', `${label} CSP source must not include credentials`);
  }
}

test('Vercel and Cloudflare static CSP share the exact demo/preview allowlist', () => {
  const frontendRoot = fileURLToPath(new URL('..', import.meta.url));
  const vercelSource = execFileSync('git', ['show', 'HEAD:frontend/vercel.json'], { cwd: frontendRoot, encoding: 'utf8' });
  const vercel = JSON.parse(vercelSource);
  const vercelCsp = vercel.headers?.[0]?.headers?.find(item => item.key === 'Content-Security-Policy')?.value;
  assertExactDemoConnectSrc(readConnectSrc(vercelCsp, 'Vercel'), 'Vercel');
  const cloudflareHeaders = execFileSync('git', ['show', 'HEAD:frontend/public/_headers'], { cwd: frontendRoot, encoding: 'utf8' });
  const cloudflareCsp = cloudflareHeaders.split(/\r?\n/)
    .find(line => line.trimStart().startsWith('Content-Security-Policy:'))
    ?.trim().slice('Content-Security-Policy:'.length).trim();
  assertExactDemoConnectSrc(readConnectSrc(cloudflareCsp, 'Cloudflare Pages'), 'Cloudflare Pages');
});

const NEW_API_PREVIEW_ORIGIN = 'https://ai-business-assistant-api-git-aiba-pl-ca9777-abdullahomarrefaat.vercel.app';

test('Vercel static CSP contains every exact API origin from shared policy and no wildcard', () => {
  const frontendRoot = fileURLToPath(new URL('..', import.meta.url));
  const vercelSource = execFileSync('git', ['show', 'HEAD:frontend/vercel.json'], { cwd: frontendRoot, encoding: 'utf8' });
  const vercel = JSON.parse(vercelSource);
  const csp = vercel.headers?.[0]?.headers?.find(item => item.key === 'Content-Security-Policy')?.value;
  assert.equal(typeof csp, 'string');
  const connectSrcDirective = csp.split(';').map(part => part.trim()).find(part => part.startsWith('connect-src '));
  assert.ok(connectSrcDirective, 'Vercel CSP connect-src directive must exist');
  const sources = connectSrcDirective.slice('connect-src '.length).trim().split(/\s+/);
  for (const approved of ORIGIN_POLICY.demoPreview.apiOrigins) {
    assert.ok(sources.includes(approved), `Missing exact API origin in Vercel CSP: ${approved}`);
  }
  assert.equal(sources.some(source => source.includes('*')), false, 'CSP connect-src must not contain wildcard sources');
});


const completeEnv = {
  AIBA_DEPLOYMENT_MODE: 'development',
  AIBA_RUNTIME_API_BASE_URL: 'https://api.example.test',
  AIBA_RUNTIME_FIREBASE_API_KEY: 'test-only-firebase-config',
  AIBA_RUNTIME_FIREBASE_AUTH_DOMAIN: 'example.firebaseapp.com',
  AIBA_RUNTIME_FIREBASE_PROJECT_ID: 'example-project',
  AIBA_RUNTIME_FIREBASE_APP_ID: 'test-app-id',
};

test('production and preview without explicit mode fail closed', () => {
  for (const VERCEL_ENV of ['production', 'preview']) {
    assert.throws(() => createRuntimeConfigFromEnv({ VERCEL_ENV }), /AIBA_DEPLOYMENT_MODE is required/);
  }
});

test('demo mode accepts only exact aliases from shared policy', () => {
  assert.ok(ORIGIN_POLICY.demoPreview.apiOrigins.includes(NEW_API_PREVIEW_ORIGIN));
  const env = { ...completeEnv, AIBA_DEPLOYMENT_MODE: 'demo',
    AIBA_RUNTIME_API_BASE_URL: ORIGIN_POLICY.demoPreview.apiOrigins[0] };
  assert.equal(createRuntimeConfigFromEnv(env).apiBaseUrl, env.AIBA_RUNTIME_API_BASE_URL);
  for (const value of [
    'https://other.vercel.app', 'https://other.pages.dev',
    'https://ai-business-assistant-api.vercel.app.attacker.test',
    'https://sub.ai-business-assistant-api.vercel.app',
    'https://ai-business-assistant-api.vercel.app/path',
    'https://ai-business-assistant-api.vercel.app?x=1',
    'http://ai-business-assistant-api.vercel.app',
  ]) assert.throws(() => createRuntimeConfigFromEnv({ ...env, AIBA_RUNTIME_API_BASE_URL: value }));
});

test('both exact API origins from shared policy feed runtime config and CSP', () => {
  assert.deepEqual(ORIGIN_POLICY.demoPreview.apiOrigins, [
    'https://ai-business-assistant-api.vercel.app', NEW_API_PREVIEW_ORIGIN,
  ]);
  for (const approved of ORIGIN_POLICY.demoPreview.apiOrigins) {
    assert.equal(resolveDemoApiOrigin(approved), approved);
    const env = { ...completeEnv, AIBA_DEPLOYMENT_MODE: 'demo', AIBA_RUNTIME_API_BASE_URL: approved };
    const runtime = createRuntimeConfigFromEnv(env);
    const connectSrc = buildConnectSrc(runtime);
    assert.equal(runtime.apiBaseUrl, approved);
    assert.ok(connectSrc.split(' ').includes(approved));
    assert.equal(connectSrc.includes('*'), false);
  }
  for (const value of [
    'https://*.example.test', 'https://unlisted.example.test',
    ...ORIGIN_POLICY.demoPreview.apiOrigins.flatMap(approved => [
      approved + '.attacker.example',
      approved.replace('://', '://sub.'),
      approved.replace(/^(https:\/\/[^/]+).*$/, '$1/path'),
      approved + '?x=1',
      approved.replace('https:', 'http:'),
      approved.replace('://', '://user:pass@'),
    ]),
    'https://ai-business-assistant-api-git-aiba-pl-other-abdullahomarrefaat.vercel.app',
  ]) assert.throws(() => resolveDemoApiOrigin(value));
  assert.throws(() => buildConnectSrc({ apiBaseUrl: 'https://*.example.test' }));
});

test('shared demo policy adds only the two requested exact Preview aliases', () => {
  assert.deepEqual(ORIGIN_POLICY.demoPreview.webOrigins, [
    'https://ai-business-assistant-web.pages.dev',
    'https://aiba-platform-tenant-identit.ai-business-assistant-web.pages.dev',
    'https://ai-business-assistant-web-git-aiba-pl-c6b9d8-abdullahomarrefaat.vercel.app',
  ]);
});

test('missing local development environment produces placeholders only', () => {
  assert.deepEqual(createRuntimeConfigFromEnv({}), {
    apiBaseUrl: '', firebase: { apiKey: '', authDomain: '', projectId: '', appId: '' },
    sentry: { dsn: '', environment: '' },
  });
});


test('hosted demo and production modes fail closed when API and Firebase settings are absent', () => {
  for (const AIBA_DEPLOYMENT_MODE of ['demo', 'production']) {
    assert.throws(() => createRuntimeConfigFromEnv({ AIBA_DEPLOYMENT_MODE }),
      /API and all Firebase runtime settings must be configured together/);
  }
});

test('hosted demo and production modes reject placeholder-only API and Firebase settings', () => {
  for (const AIBA_DEPLOYMENT_MODE of ['demo', 'production']) {
    assert.throws(() => createRuntimeConfigFromEnv({
      AIBA_DEPLOYMENT_MODE,
      AIBA_RUNTIME_API_BASE_URL: 'https://your-api.example.test',
      AIBA_RUNTIME_FIREBASE_API_KEY: 'YOUR_FIREBASE_API_KEY',
      AIBA_RUNTIME_FIREBASE_AUTH_DOMAIN: 'your-project.firebaseapp.com',
      AIBA_RUNTIME_FIREBASE_PROJECT_ID: 'your-project-id',
      AIBA_RUNTIME_FIREBASE_APP_ID: 'replace-me',
    }), /placeholder/i);
  }
});

test('complete deployment settings are injected from environment', () => {
  const result = createRuntimeConfigFromEnv(completeEnv);
  assert.equal(result.apiBaseUrl, 'https://api.example.test');
  assert.equal(result.firebase.projectId, 'example-project');
});

test('partial Firebase configuration is rejected', () => {
  assert.throws(() => createRuntimeConfigFromEnv({ AIBA_RUNTIME_FIREBASE_API_KEY: 'test-only' }), /configured together/);
});

test('public demo credentials are emitted only as a complete pair in demo mode', () => {
  const demoEnv = { ...completeEnv, AIBA_DEPLOYMENT_MODE: 'demo',
    AIBA_RUNTIME_API_BASE_URL: ORIGIN_POLICY.demoPreview.apiOrigins[0],
    AIBA_RUNTIME_DEMO_EMAIL: 'demo@example.test', AIBA_RUNTIME_DEMO_PASSWORD: 'synthetic-only-password' };
  assert.deepEqual(createRuntimeConfigFromEnv(demoEnv).demo,
    { email: 'demo@example.test', password: 'synthetic-only-password' });
  assert.throws(() => createRuntimeConfigFromEnv({ ...demoEnv, AIBA_RUNTIME_DEMO_PASSWORD: '' }), /configured together/);
  assert.throws(() => createRuntimeConfigFromEnv({ ...completeEnv,
    AIBA_RUNTIME_DEMO_EMAIL: 'demo@example.test', AIBA_RUNTIME_DEMO_PASSWORD: 'synthetic-only-password' }), /only in demo/);
});

test('production API origin must be an exact HTTPS custom origin', () => {
  assert.equal(exactProductionOrigin('https://api.example.test'), 'https://api.example.test');
  for (const value of [
    'https://branch.pages.dev', 'https://branch-preview.vercel.app',
    'https://api.example.test/path', 'https://api.example.test?x=1',
    'http://api.example.test', 'https://user:pass@api.example.test',
  ]) assert.throws(() => exactProductionOrigin(value));
});

test('Sentry DSN is optional and HTTPS-only', () => {
  assert.throws(() => createRuntimeConfigFromEnv({ ...completeEnv,
    AIBA_RUNTIME_SENTRY_DSN: 'http://invalid.example.test/1' }), /HTTPS DSN/);
  assert.equal(createRuntimeConfigFromEnv({ ...completeEnv,
    AIBA_RUNTIME_SENTRY_DSN: 'https://example.invalid/1' }).sentry.environment, 'development');
});

test('documents only approved environment variable names', () => {
  assert.deepEqual(RUNTIME_CONFIG_ENV_NAMES, [
    'AIBA_DEPLOYMENT_MODE', 'AIBA_PRODUCTION_WEB_ORIGIN', 'AIBA_RUNTIME_API_BASE_URL',
    'AIBA_RUNTIME_FIREBASE_API_KEY', 'AIBA_RUNTIME_FIREBASE_AUTH_DOMAIN',
    'AIBA_RUNTIME_FIREBASE_PROJECT_ID', 'AIBA_RUNTIME_FIREBASE_APP_ID',
    'AIBA_RUNTIME_DEMO_EMAIL', 'AIBA_RUNTIME_DEMO_PASSWORD',
    'AIBA_RUNTIME_SENTRY_DSN', 'AIBA_RUNTIME_SENTRY_ENVIRONMENT',
  ]);
});

test('serializes placeholders as JSON with a trailing newline and no env names', () => {
  const serialized = serializeRuntimeConfig(createRuntimeConfigFromEnv({}));
  assert.deepEqual(JSON.parse(serialized), createRuntimeConfigFromEnv({}));
  assert.equal(serialized.endsWith('\n'), true);
  for (const name of RUNTIME_CONFIG_ENV_NAMES) assert.equal(serialized.includes(name), false);
});
