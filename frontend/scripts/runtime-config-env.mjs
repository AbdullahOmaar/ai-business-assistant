const FIREBASE_ENV = {
  apiKey: 'AIBA_RUNTIME_FIREBASE_API_KEY',
  authDomain: 'AIBA_RUNTIME_FIREBASE_AUTH_DOMAIN',
  projectId: 'AIBA_RUNTIME_FIREBASE_PROJECT_ID',
  appId: 'AIBA_RUNTIME_FIREBASE_APP_ID',
};

/** Validate an operator-supplied persistent HTTPS origin without guessing a fallback. */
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
    throw new Error(`${label} must use the approved persistent production domain, not a provider preview host.`);
  }
  return parsed.origin;
}

/**
 * Build public browser configuration from deployment environment only.
 * No repository defaults are permitted. Missing settings produce an empty,
 * setup-required configuration; partial identity settings fail the build.
 */
export function createRuntimeConfigFromEnv(env = {}) {
  const apiBaseUrl = exactProductionOrigin(env.AIBA_RUNTIME_API_BASE_URL, 'AIBA_RUNTIME_API_BASE_URL');
  const firebaseValues = Object.fromEntries(
    Object.entries(FIREBASE_ENV).map(([field, key]) => [field, String(env[key] ?? '').trim()]),
  );
  const configuredFirebase = Object.values(firebaseValues).filter(Boolean).length;
  if (configuredFirebase !== 0 && configuredFirebase !== Object.keys(FIREBASE_ENV).length) {
    throw new Error('Firebase runtime settings must be configured together; partial configuration is refused.');
  }
  if (Boolean(apiBaseUrl) !== (configuredFirebase === Object.keys(FIREBASE_ENV).length)) {
    throw new Error('API and Firebase runtime settings must be configured together; incomplete deployment is refused.');
  }

  const dsn = String(env.AIBA_RUNTIME_SENTRY_DSN ?? '').trim();
  if (dsn && !dsn.startsWith('https://')) {
    throw new Error('AIBA_RUNTIME_SENTRY_DSN must be an HTTPS DSN.');
  }

  return {
    apiBaseUrl,
    firebase: firebaseValues,
    sentry: {
      dsn,
      environment: dsn ? String(env.AIBA_RUNTIME_SENTRY_ENVIRONMENT ?? 'production').trim() : '',
    },
  };
}
