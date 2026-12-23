export const READ_ONLY_METHODS = Object.freeze(['GET', 'OPTIONS', 'HEAD']);

export function assertSkipWriteFlag(argv) {
  if (!argv.includes('--skip-write')) {
    throw new Error('Preview acceptance requires --skip-write; refusing to run without the read-only guard.');
  }
}

export function isReadOnlyMethod(method) {
  return READ_ONLY_METHODS.includes(String(method).toUpperCase());
}

export function isIsolatedDemoAuthorized(signal, apiEnvironment) {
  return signal === 'true' && apiEnvironment === 'demo';
}

export function isolatedDemoGateReason(signal, apiEnvironment) {
  if (apiEnvironment !== 'demo') {
    return `NOT RUN — API environment is "${apiEnvironment || 'missing'}"; isolated-demo browser authorization requires environment=demo.`;
  }
  if (signal !== 'true') {
    return 'NOT RUN — AIBA_ISOLATED_DEMO_AUTHORIZED is not explicitly set to true.';
  }
  return 'OPEN — explicit isolated-demo authorization and API environment=demo.';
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

export async function runIsolatedDemoBrowser(signal, apiEnvironment, callback) {
  if (!isIsolatedDemoAuthorized(signal, apiEnvironment)) {
    return { ran: false, reason: isolatedDemoGateReason(signal, apiEnvironment) };
  }
  await callback();
  return { ran: true, reason: isolatedDemoGateReason(signal, apiEnvironment) };
}
