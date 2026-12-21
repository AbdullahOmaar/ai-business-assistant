const PREVIEW_ENV_KEYS = [
  'ABA_PREVIEW_API_BASE_URL',
  'ABA_PREVIEW_FIREBASE_API_KEY',
  'ABA_PREVIEW_FIREBASE_AUTH_DOMAIN',
  'ABA_PREVIEW_FIREBASE_PROJECT_ID',
  'ABA_PREVIEW_FIREBASE_APP_ID',
];

const CLOUDFLARE_PREVIEW_BRANCH = 'aiba/platform-tenant-identity-theme';
const CLOUDFLARE_PREVIEW_API_BASE_URL =
  'https://ai-business-assistant-api-git-aiba-pl-ca9777-abdullahomarrefaat.vercel.app';

/**
 * The Owner has explicitly classified the current provider-Production runtime as
 * synthetic development data. Preview therefore keeps the checked-in shared
 * development runtime config by default, including its current API and Firebase
 * client settings. Complete explicit Vercel Preview overrides remain supported.
 *
 * This affects only public frontend endpoints/client identifiers. Server secrets
 * remain on the API host; authentication, tenant isolation and audit controls are
 * still enforced by the backend.
 */
export function createPreviewRuntimeConfig(env) {
  if (env.VERCEL_ENV !== 'preview') return null;

  const values = Object.fromEntries(PREVIEW_ENV_KEYS.map(key => [key, String(env[key] ?? '').trim()]));
  const providedCount = Object.values(values).filter(Boolean).length;
  if (providedCount === 0) return null;
  if (providedCount !== PREVIEW_ENV_KEYS.length) {
    throw new Error('Preview runtime overrides must provide all API and Firebase settings.');
  }

  let apiUrl;
  try {
    apiUrl = new URL(values.ABA_PREVIEW_API_BASE_URL);
  } catch {
    throw new Error('Preview API base URL must be a valid HTTPS URL.');
  }
  if (apiUrl.protocol !== 'https:' || apiUrl.username || apiUrl.password) {
    throw new Error('Preview API base URL must be a valid HTTPS URL without embedded credentials.');
  }

  return {
    apiBaseUrl: values.ABA_PREVIEW_API_BASE_URL.replace(/\\/+$/, ''),
    firebase: {
      apiKey: values.ABA_PREVIEW_FIREBASE_API_KEY,
      authDomain: values.ABA_PREVIEW_FIREBASE_AUTH_DOMAIN,
      projectId: values.ABA_PREVIEW_FIREBASE_PROJECT_ID,
      appId: values.ABA_PREVIEW_FIREBASE_APP_ID,
    },
  };
}

/**
 * Cloudflare Pages supplies CF_PAGES_BRANCH during its build. Only the one
 * explicitly approved PR branch gets its matching fixed API preview origin.
 * Every other branch, including main and other previews, keeps the checked-in
 * runtime config unchanged. Firebase and monitoring settings are preserved.
 */
export function createCloudflarePagesPreviewRuntimeConfig(env, currentConfig) {
  if (env.CF_PAGES_BRANCH !== CLOUDFLARE_PREVIEW_BRANCH) return null;
  if (!currentConfig || typeof currentConfig !== 'object' || Array.isArray(currentConfig) ||
      !currentConfig.firebase || typeof currentConfig.firebase !== 'object' ||
      Array.isArray(currentConfig.firebase)) {
    throw new Error('Cloudflare Pages preview requires the existing public Firebase runtime config.');
  }

  return {
    ...currentConfig,
    apiBaseUrl: CLOUDFLARE_PREVIEW_API_BASE_URL,
  };
}
