export const READ_ONLY_METHODS = Object.freeze(['GET', 'OPTIONS', 'HEAD']);

export function assertSkipWriteFlag(argv) {
  if (!argv.includes('--skip-write')) {
    throw new Error('Preview acceptance requires --skip-write; refusing to run without the read-only guard.');
  }
}

export function isReadOnlyMethod(method) {
  return READ_ONLY_METHODS.includes(String(method).toUpperCase());
}

export function resolvePreviewApiOrigin(runtimeConfig, policy) {
  const value = String(runtimeConfig?.apiBaseUrl ?? '').trim();
  let parsed;
  try { parsed = new URL(value); } catch { throw new Error('Preview runtime API origin is invalid.'); }
  if (parsed.protocol !== 'https:' || parsed.origin !== value || parsed.username || parsed.password ||
      parsed.search || parsed.hash || parsed.pathname !== '/' ||
      !Array.isArray(policy?.demoPreview?.apiOrigins) ||
      !policy.demoPreview.apiOrigins.includes(value)) {
    throw new Error('Preview runtime API origin is not an approved exact alias in the shared origin policy.');
  }
  return parsed.origin;
}

export function getApiDeploymentMode(versionPayload) {
  return versionPayload && typeof versionPayload.deploymentMode === 'string'
    ? versionPayload.deploymentMode
    : 'missing';
}

export function isIsolatedDemoAuthorized(signal, apiDeploymentMode) {
  return signal === 'true' && apiDeploymentMode === 'demo';
}

export function isolatedDemoGateReason(signal, apiDeploymentMode) {
  if (apiDeploymentMode !== 'demo') {
    return `NOT RUN — API deploymentMode is "${apiDeploymentMode || 'missing'}"; isolated-demo browser authorization requires deploymentMode=demo.`;
  }
  if (signal !== 'true') {
    return 'NOT RUN — AIBA_ISOLATED_DEMO_AUTHORIZED is not explicitly set to true.';
  }
  return 'OPEN — explicit isolated-demo authorization and API deploymentMode=demo.';
}

export function recordBrowserStepsNotRun(evidence, reason) {
  const detail = reason.startsWith('NOT RUN') ? reason : `NOT RUN — ${reason}`;
  evidence.browserInteraction = detail;
  evidence.browserCors = detail;
  evidence.screenshots390x844 = detail;
  evidence.screenshots1440x900 = detail;
}

export async function readOnlyGet(fetchImpl, url, init = {}) {
  const { method: _ignoredMethod, body: _ignoredBody, ...safeInit } = init;
  return fetchImpl(url, { ...safeInit, method: 'GET' });
}

export async function guardReadOnlyRoute(route, evidence, options = {}) {
  const request = route.request();
  const method = String(request.method()).toUpperCase();
  const requestUrl = new URL(request.url());
  const apiOrigin = options.apiOrigin || '';
  const blockBrowserNetwork = options.blockBrowserNetwork === true;
  const blockPreflight = options.blockPreflight === true;

  if ((blockBrowserNetwork && requestUrl.origin === apiOrigin) ||
      (blockPreflight && method === 'OPTIONS')) {
    evidence.browserApiRequestsBlocked ??= [];
    evidence.browserApiRequestsBlocked.push({ method, origin: requestUrl.origin, reason: 'isolated-demo gate closed' });
    await route.abort('blockedbyclient');
    return 'blocked';
  }

  if (isReadOnlyMethod(method)) {
    await route.continue();
    return 'continued';
  }
  evidence.writeMethodsObserved.push(method);
  await route.abort('blockedbyclient');
  return 'aborted';
}

export async function runIsolatedDemoBrowser(signal, apiDeploymentMode, callback) {
  if (!isIsolatedDemoAuthorized(signal, apiDeploymentMode)) {
    return { ran: false, reason: isolatedDemoGateReason(signal, apiDeploymentMode) };
  }
  await callback();
  return { ran: true, reason: isolatedDemoGateReason(signal, apiDeploymentMode) };
}


export function classifyPreviewRuntimeConfigResponse(response) {
  const status = Number(response?.status);
  const location = response?.headers?.get?.('location') || '';
  if ([301, 302, 303, 307, 308].includes(status) && location) {
    let target;
    try { target = new URL(location); } catch { target = null; }
    if (target && target.protocol === 'https:' && target.hostname.toLowerCase() === 'vercel.com' &&
        target.pathname.replace(/\/+$/, '') === '/sso-api') {
      return { status: 'BLOCKED', reason: 'Vercel Deployment Protection redirected the unauthenticated runtime-config request to Vercel SSO.' };
    }
  }
  if (response?.ok === true) return { status: 'READY', reason: 'Runtime config response is available without a protection redirect.' };
  return { status: 'FAIL', reason: `Preview runtime config request returned HTTP ${Number.isFinite(status) ? status : 'unknown'} without a recognized Vercel SSO redirect.` };
}
