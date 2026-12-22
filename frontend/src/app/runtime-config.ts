export interface RuntimeConfig {
  apiBaseUrl: string;
  firebase: {
    apiKey: string;
    authDomain: string;
    projectId: string;
    appId: string;
  };
  sentry: {
    dsn: string;
    environment: string;
  };
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

function optionalString(value: unknown): string {
  if (value === undefined || value === null) return '';
  if (typeof value !== 'string') {
    throw new Error('Runtime configuration is invalid.');
  }
  return value.trim();
}

function validatedApiBaseUrl(value: unknown): string {
  const baseUrl = optionalString(value);
  if (!baseUrl) return '';

  let parsed: URL;
  try {
    parsed = new URL(baseUrl);
  } catch {
    throw new Error('Runtime configuration is invalid.');
  }
  if ((parsed.protocol !== 'https:' && parsed.protocol !== 'http:') ||
      !parsed.hostname || parsed.username || parsed.password) {
    throw new Error('Runtime configuration is invalid.');
  }
  return baseUrl;
}

/**
 * Validate untrusted JSON before it reaches Firebase initialization or API clients.
 * Missing/null public settings normalize to empty strings so the UI can show its
 * explicit setup-required screen. Invalid shapes fail closed with a safe message.
 */
/** Runtime is ready only when the API and every Firebase setting are explicit. */
export function isRuntimeConfigConfigured(config: RuntimeConfig): boolean {
  return Boolean(
    config.apiBaseUrl &&
    config.firebase.apiKey &&
    config.firebase.authDomain &&
    config.firebase.projectId &&
    config.firebase.appId
  );
}

export function validateRuntimeConfig(value: unknown): RuntimeConfig {
  if (!isRecord(value)) {
    throw new Error('Runtime configuration is invalid.');
  }

  const rawFirebase = value['firebase'];
  if (rawFirebase !== undefined && rawFirebase !== null && !isRecord(rawFirebase)) {
    throw new Error('Runtime configuration is invalid.');
  }

  const firebase = isRecord(rawFirebase) ? rawFirebase : {};

  const rawSentry = value['sentry'];
  if (rawSentry !== undefined && rawSentry !== null && !isRecord(rawSentry)) {
    throw new Error('Runtime configuration is invalid.');
  }
  const sentry = isRecord(rawSentry) ? rawSentry : {};

  return {
    apiBaseUrl: validatedApiBaseUrl(value['apiBaseUrl']),
    firebase: {
      apiKey: optionalString(firebase['apiKey']),
      authDomain: optionalString(firebase['authDomain']),
      projectId: optionalString(firebase['projectId']),
      appId: optionalString(firebase['appId']),
    },
    sentry: {
      dsn: optionalString(sentry['dsn']),
      environment: optionalString(sentry['environment']),
    },
  };
}
