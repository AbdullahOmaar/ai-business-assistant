import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const frontendRoot = resolve(fileURLToPath(new URL('..', import.meta.url)));
export const ORIGIN_POLICY = JSON.parse(readFileSync(
  resolve(frontendRoot, '../backend/app/origin-policy.json'), 'utf8'
));

export const RUNTIME_CONFIG_ENV_NAMES = Object.freeze([
  'AIBA_DEPLOYMENT_MODE',
  'AIBA_PRODUCTION_WEB_ORIGIN',
  'AIBA_RUNTIME_API_BASE_URL',
  'AIBA_RUNTIME_FIREBASE_API_KEY',
  'AIBA_RUNTIME_FIREBASE_AUTH_DOMAIN',
  'AIBA_RUNTIME_FIREBASE_PROJECT_ID',
  'AIBA_RUNTIME_FIREBASE_APP_ID',
  'AIBA_RUNTIME_DEMO_EMAIL',
  'AIBA_RUNTIME_DEMO_PASSWORD',
  'AIBA_RUNTIME_SENTRY_DSN',
  'AIBA_RUNTIME_SENTRY_ENVIRONMENT',
]);

export function serializeRuntimeConfig(config) {
  return `${JSON.stringify(config, null, 2)}\n`;
}

const FIREBASE_ENV = {
  apiKey: 'AIBA_RUNTIME_FIREBASE_API_KEY',
  authDomain: 'AIBA_RUNTIME_FIREBASE_AUTH_DOMAIN',
  projectId: 'AIBA_RUNTIME_FIREBASE_PROJECT_ID',
  appId: 'AIBA_RUNTIME_FIREBASE_APP_ID',
};
function isPlaceholderRuntimeValue(raw) {
  const value = String(raw ?? '').trim();
  if (!value) return false;
  return /(^|[._/:\\-])(?:your|placeholder|replace[-_ ]?me|change[-_ ]?me|changeme|todo|undefined|null)(?=$|[._/:\\-])/i.test(value);
}

const EMPTY_RUNTIME_CONFIG = {
  apiBaseUrl: '',
  firebase: { apiKey: '', authDomain: '', projectId: '', appId: '' },
  sentry: { dsn: '', environment: '' },
};

export function resolveDeploymentMode(env = {}) {
  const mode = String(env.AIBA_DEPLOYMENT_MODE ?? '').trim().toLowerCase();
  if (['demo', 'production', 'development'].includes(mode)) return mode;
  // Cloudflare Pages exposes CF_PAGES_BRANCH for both production and
  // branch previews. Require an explicit mode for every hosted Pages build;
  // otherwise a preview could silently publish empty runtime config/CSP.
  if (!mode && (['preview', 'production'].includes(String(env.VERCEL_ENV ?? '').toLowerCase()) ||
      String(env.CF_PAGES_BRANCH ?? '').trim())) {
    throw new Error('AIBA_DEPLOYMENT_MODE is required for hosted deployments; refusing placeholder runtime configuration.');
  }
  if (!mode) return 'development';
  throw new Error('AIBA_DEPLOYMENT_MODE must be demo, production, or development.');
}

export function exactProductionOrigin(raw, label = 'origin') {
  const value = String(raw ?? '').trim();
  let parsed;
  try { parsed = new URL(value); } catch { throw new Error(`${label} must be an exact HTTPS origin.`); }
  if (parsed.protocol !== 'https:' || parsed.origin !== value || parsed.username || parsed.password || parsed.hostname.includes('*') ||
      parsed.search || parsed.hash || parsed.pathname !== '/' ||
      /\.(?:vercel\.app|pages\.dev)$/i.test(parsed.hostname)) {
    throw new Error(`${label} must be an exact HTTPS custom-domain origin without credentials, path, query, or fragment.`);
  }
  return parsed.origin;
}

export function resolveDemoApiOrigin(raw, policy = ORIGIN_POLICY) {
  const value = String(raw ?? '').trim();
  let parsed;
  try { parsed = new URL(value); } catch { throw new Error('Demo API origin is invalid.'); }
  if (parsed.protocol !== 'https:' || parsed.origin !== value || parsed.username || parsed.password ||
      parsed.search || parsed.hash || parsed.pathname !== '/' ||
      !Array.isArray(policy?.demoPreview?.apiOrigins) ||
      !policy.demoPreview.apiOrigins.includes(value)) {
    throw new Error('Demo API origin is not an approved exact alias in the shared origin policy.');
  }
  return parsed.origin;
}

export function buildConnectSrc(runtimeConfig, policy = ORIGIN_POLICY) {
  const apiOrigin = String(runtimeConfig?.apiBaseUrl ?? '').trim();
  if (apiOrigin && policy?.demoPreview?.apiOrigins?.includes(apiOrigin)) {
    resolveDemoApiOrigin(apiOrigin, policy);
  } else if (apiOrigin) {
    exactProductionOrigin(apiOrigin, 'CSP API origin');
  }
  const staticOrigins = Array.isArray(policy?.connectSrcStatic) ? policy.connectSrcStatic : [];
  if (staticOrigins.some(origin => typeof origin !== 'string' || origin.includes('*'))) {
    throw new Error('CSP connect-src policy must contain exact origins only.');
  }
  return ["'self'", apiOrigin, ...staticOrigins].filter(Boolean).join(' ');
}

export function createRuntimeConfigFromEnv(env = {}) {
  const mode = resolveDeploymentMode(env);
  const demoEmail = String(env.AIBA_RUNTIME_DEMO_EMAIL ?? '').trim();
  const demoPassword = String(env.AIBA_RUNTIME_DEMO_PASSWORD ?? '');
  if (Boolean(demoEmail) !== Boolean(demoPassword.trim())) {
    throw new Error('Demo email and password must be configured together.');
  }
  if (demoEmail && mode !== 'demo') {
    throw new Error('Public demo credentials are allowed only in demo deployment mode.');
  }
  if (mode === 'development' && !String(env.AIBA_RUNTIME_API_BASE_URL ?? '').trim() &&
      Object.values(FIREBASE_ENV).every(key => !String(env[key] ?? '').trim())) return EMPTY_RUNTIME_CONFIG;
  if (mode !== 'development') {
    const hostedValues = [
      ['AIBA_RUNTIME_API_BASE_URL', env.AIBA_RUNTIME_API_BASE_URL],
      ...Object.entries(FIREBASE_ENV).map(([field, key]) => [key, env[key]]),
    ];
    const placeholder = hostedValues.find(([, value]) => isPlaceholderRuntimeValue(value));
    if (placeholder) {
      throw new Error(`${placeholder[0]} contains a placeholder value; refusing hosted runtime configuration.`);
    }
  }
  const firebase = Object.fromEntries(Object.entries(FIREBASE_ENV)
    .map(([field, key]) => [field, String(env[key] ?? '').trim()]));
  const apiValue = String(env.AIBA_RUNTIME_API_BASE_URL ?? '').trim();
  const configuredFirebase = Object.values(firebase).filter(Boolean).length;
  const dsn = String(env.AIBA_RUNTIME_SENTRY_DSN ?? '').trim();
  const environment = String(env.AIBA_RUNTIME_SENTRY_ENVIRONMENT ?? mode).trim();
  if (!apiValue || configuredFirebase !== Object.keys(FIREBASE_ENV).length) {
    throw new Error('API and all Firebase runtime settings must be configured together.');
  }
  if (dsn && !dsn.startsWith('https://')) throw new Error('AIBA_RUNTIME_SENTRY_DSN must be an HTTPS DSN.');

  let apiBaseUrl;
  if (mode === 'demo') {
    apiBaseUrl = resolveDemoApiOrigin(apiValue);
  } else if (mode === 'production') {
    apiBaseUrl = exactProductionOrigin(apiValue, 'AIBA_RUNTIME_API_BASE_URL');
  } else {
    let parsed;
    try { parsed = new URL(apiValue); } catch { throw new Error('Development API URL must be an exact origin.'); }
    if ((parsed.protocol !== 'https:' && parsed.hostname !== 'localhost') ||
        parsed.origin !== apiValue || parsed.username || parsed.password ||
        parsed.search || parsed.hash || parsed.pathname !== '/') {
      throw new Error('Development API URL must be an exact origin.');
    }
    apiBaseUrl = apiValue;
  }
  // These are intentionally public credentials for a dedicated synthetic demo
  // identity; never use a real user's password or enable them in production mode.
  return { ...EMPTY_RUNTIME_CONFIG, apiBaseUrl, firebase,
    ...(demoEmail ? { demo: { email: demoEmail, password: demoPassword } } : {}),
    sentry: { dsn, environment: dsn ? environment : '' } };
}
