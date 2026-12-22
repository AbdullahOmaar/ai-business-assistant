export const RUNTIME_CONFIG_ENV_NAMES = Object.freeze([
  'AIBA_RUNTIME_API_BASE_URL',
  'AIBA_RUNTIME_FIREBASE_API_KEY',
  'AIBA_RUNTIME_FIREBASE_AUTH_DOMAIN',
  'AIBA_RUNTIME_FIREBASE_PROJECT_ID',
  'AIBA_RUNTIME_FIREBASE_APP_ID',
  'AIBA_RUNTIME_SENTRY_DSN',
  'AIBA_RUNTIME_SENTRY_ENVIRONMENT',
]);

export function serializeRuntimeConfig(config) {
  return `${JSON.stringify(config, null, 2)}\\n`;
}

const FIREBASE_ENV = {
  apiKey: 'AIBA_RUNTIME_FIREBASE_API_KEY',
  authDomain: 'AIBA_RUNTIME_FIREBASE_AUTH_DOMAIN',
  projectId: 'AIBA_RUNTIME_FIREBASE_PROJECT_ID',
  appId: 'AIBA_RUNTIME_FIREBASE_APP_ID',
};

const EMPTY_RUNTIME_CONFIG = {
  apiBaseUrl: '',
  firebase: { apiKey: '', authDomain: '', projectId: '', appId: '' },
  sentry: { dsn: '', environment: '' },
};

/** Accept only an exact HTTPS origin on a persistent custom domain. */
export function exactProductionOrigin(raw, label = 'origin') {
  const value = String(raw ?? '').trim();
  if (!value) return '';
  let parsed;
  try {
    parsed = new URL(value);
  } catch {
    throw new Error(`${label} must be an exact HTTPS origin.`);
  }
  if (parsed.protocol !== 'https:' || parsed.origin !== value ||
      parsed.username || parsed.password || parsed.search || parsed.hash ||
      parsed.pathname !== '/') {
    throw new Error(`${label} must be an exact HTTPS origin without credentials, path, query, or fragment.`);
  }
  if (/\.(?:vercel\.app|pages\.dev)$/i.test(parsed.hostname)) {
    throw new Error(`${label} must use a persistent custom domain, not a provider-generated host.`);
  }
  return parsed.origin;
}

/**
 * Build-time environment injection. The generated TypeScript module is a build
 * artifact; this helper never writes configuration values into runtime-config.json.
 */
export function createRuntimeConfigFromEnv(env = {}) {
  const firebase = Object.fromEntries(
    Object.entries(FIREBASE_ENV).map(([field, key]) => [field, String(env[key] ?? '').trim()]),
  );
  const configuredFirebase = Object.values(firebase).filter(Boolean).length;
  const apiValue = String(env.AIBA_RUNTIME_API_BASE_URL ?? '').trim();
  const dsn = String(env.AIBA_RUNTIME_SENTRY_DSN ?? '').trim();
  const environment = String(env.AIBA_RUNTIME_SENTRY_ENVIRONMENT ?? 'production').trim();

  if (!apiValue && configuredFirebase === 0 && !dsn) return EMPTY_RUNTIME_CONFIG;
  if (!apiValue || configuredFirebase !== Object.keys(FIREBASE_ENV).length) {
    throw new Error('API and all Firebase runtime settings must be configured together.');
  }
  if (dsn && !dsn.startsWith('https://')) {
    throw new Error('AIBA_RUNTIME_SENTRY_DSN must be an HTTPS DSN.');
  }

  return {
    apiBaseUrl: exactProductionOrigin(apiValue, 'AIBA_RUNTIME_API_BASE_URL'),
    firebase,
    sentry: { dsn, environment: dsn ? environment : '' },
  };
}
