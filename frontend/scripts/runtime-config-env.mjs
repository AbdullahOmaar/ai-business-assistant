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

/** Validate an operator-supplied persistent HTTPS API origin without guessing a fallback. */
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

  // This exact hostname is the repository's established persistent API alias,
  // not a per-branch Vercel preview. Other provider-generated hosts stay refused.
  const approvedPersistentVercelApi = parsed.hostname.toLowerCase() === 'ai-business-assistant-api.vercel.app';
  if (!approvedPersistentVercelApi && /\.(?:vercel\.app|pages\.dev)$/i.test(parsed.hostname)) {
    throw new Error(`${label} must use the approved persistent production domain, not a provider preview host.`);
  }
  return parsed.origin;
}

/**
 * Use the checked-in synthetic-development runtime configuration by default.
 * Complete deployment overrides are accepted only when all API/Firebase
 * settings are supplied together; partial overrides are refused.
 */
export function createRuntimeConfigFromEnv(env = {}, fallbackConfig = null) {
  const firebaseValues = Object.fromEntries(
    Object.entries(FIREBASE_ENV).map(([field, key]) => [field, String(env[key] ?? '').trim()]),
  );
  const configuredFirebase = Object.values(firebaseValues).filter(Boolean).length;
  const apiValue = String(env.AIBA_RUNTIME_API_BASE_URL ?? '').trim();
  const dsn = String(env.AIBA_RUNTIME_SENTRY_DSN ?? '').trim();
  if (dsn && !dsn.startsWith('https://')) {
    throw new Error('AIBA_RUNTIME_SENTRY_DSN must be an HTTPS DSN.');
  }

  // No API/Firebase override means preserve the checked-in approved defaults.
  // A Sentry-only override may update observability without erasing auth config.
  if (!apiValue && configuredFirebase === 0) {
    const base = fallbackConfig && typeof fallbackConfig === 'object'
      ? fallbackConfig
      : EMPTY_RUNTIME_CONFIG;
    return {
      apiBaseUrl: String(base.apiBaseUrl ?? '').trim(),
      firebase: Object.fromEntries(
        Object.keys(FIREBASE_ENV).map((field) => [field, String(base.firebase?.[field] ?? '').trim()]),
      ),
      sentry: {
        dsn: dsn || String(base.sentry?.dsn ?? '').trim(),
        environment: dsn
          ? String(env.AIBA_RUNTIME_SENTRY_ENVIRONMENT ?? 'production').trim()
          : String(base.sentry?.environment ?? '').trim(),
      },
    };
  }

  const apiBaseUrl = exactProductionOrigin(apiValue, 'AIBA_RUNTIME_API_BASE_URL');
  if (configuredFirebase !== Object.keys(FIREBASE_ENV).length) {
    throw new Error('API and Firebase runtime settings must be configured together; incomplete deployment is refused.');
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
