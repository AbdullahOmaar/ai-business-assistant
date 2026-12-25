import { DEMO_API_ORIGINS, DEPLOYMENT_MODE } from './origin-policy.mjs';

export interface RuntimeConfig {
  apiBaseUrl: string;
  firebase: { apiKey: string; authDomain: string; projectId: string; appId: string; };
  sentry: { dsn: string; environment: string; };
  /** Public credentials for a dedicated synthetic demo account only. */
  demo?: { email: string; password: string };
}
function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}
function optionalString(value: unknown): string {
  if (value === undefined || value === null) return '';
  if (typeof value !== 'string') throw new Error('Runtime configuration is invalid.');
  return value.trim();
}
function exactProductionOrigin(value: string): string {
  let parsed: URL;
  try { parsed = new URL(value); } catch { throw new Error('Runtime configuration is invalid.'); }
  if (parsed.protocol !== 'https:' || parsed.origin !== value || parsed.username || parsed.password ||
      parsed.search || parsed.hash || parsed.pathname !== '/' ||
      /\.(?:vercel\.app|pages\.dev)$/i.test(parsed.hostname)) throw new Error('Runtime configuration is invalid.');
  return parsed.origin;
}
function validatedApiOrigin(value: unknown): string {
  const base = optionalString(value);
  if (!base) {
    if (DEPLOYMENT_MODE !== 'development') throw new Error('Runtime configuration is missing. Contact the administrator.');
    return '';
  }
  if (DEPLOYMENT_MODE === 'demo') {
    if (!(DEMO_API_ORIGINS as readonly string[]).includes(base)) throw new Error('Runtime configuration is invalid.');
    return base;
  }
  if (DEPLOYMENT_MODE === 'production') return exactProductionOrigin(base);
  let parsed: URL;
  try { parsed = new URL(base); } catch { throw new Error('Runtime configuration is invalid.'); }
  if ((parsed.protocol !== 'https:' && parsed.hostname !== 'localhost') || parsed.origin !== base ||
      parsed.username || parsed.password || parsed.search || parsed.hash || parsed.pathname !== '/') {
    throw new Error('Runtime configuration is invalid.');
  }
  return base;
}
export function isRuntimeConfigConfigured(config: RuntimeConfig): boolean {
  return Boolean(config.apiBaseUrl && config.firebase.apiKey && config.firebase.authDomain &&
    config.firebase.projectId && config.firebase.appId);
}
export function validateRuntimeConfig(value: unknown): RuntimeConfig {
  if (!isRecord(value)) throw new Error('Runtime configuration is invalid.');
  const rawFirebase = value['firebase'];
  if (rawFirebase !== undefined && rawFirebase !== null && !isRecord(rawFirebase)) throw new Error('Runtime configuration is invalid.');
  const firebase = isRecord(rawFirebase) ? rawFirebase : {};
  const rawDemo = value['demo'];
  if (rawDemo !== undefined && rawDemo !== null && !isRecord(rawDemo)) throw new Error('Runtime configuration is invalid.');
  const demo = isRecord(rawDemo) ? rawDemo : {};
  const demoEmail = optionalString(demo['email']);
  const rawDemoPassword = demo['password'];
  if (rawDemoPassword !== undefined && rawDemoPassword !== null && typeof rawDemoPassword !== 'string') {
    throw new Error('Runtime configuration is invalid.');
  }
  const demoPassword = typeof rawDemoPassword === 'string' ? rawDemoPassword : '';
  if (Boolean(demoEmail) !== Boolean(demoPassword.trim())) throw new Error('Runtime configuration is invalid.');
  const rawSentry = value['sentry'];
  if (rawSentry !== undefined && rawSentry !== null && !isRecord(rawSentry)) throw new Error('Runtime configuration is invalid.');
  const sentry = isRecord(rawSentry) ? rawSentry : {};
  const config: RuntimeConfig = {
    apiBaseUrl: validatedApiOrigin(value['apiBaseUrl']),
    firebase: { apiKey: optionalString(firebase['apiKey']), authDomain: optionalString(firebase['authDomain']),
      projectId: optionalString(firebase['projectId']), appId: optionalString(firebase['appId']) },
    ...(demoEmail ? { demo: { email: demoEmail, password: demoPassword } } : {}),
    sentry: { dsn: optionalString(sentry['dsn']), environment: optionalString(sentry['environment']) },
  };
  if (DEPLOYMENT_MODE !== 'development' &&
      (!config.apiBaseUrl || !config.firebase.apiKey || !config.firebase.authDomain ||
       !config.firebase.projectId || !config.firebase.appId)) {
    throw new Error('Runtime configuration is missing. Contact the administrator.');
  }
  return config;
}
