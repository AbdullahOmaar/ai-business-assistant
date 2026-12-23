export const READ_ONLY_METHODS = Object.freeze(['GET', 'OPTIONS', 'HEAD']);

export function assertSkipWriteFlag(argv) {
  if (!argv.includes('--skip-write')) {
    throw new Error('Preview acceptance requires --skip-write; refusing to run without the read-only guard.');
  }
}

export function isReadOnlyMethod(method) {
  return READ_ONLY_METHODS.includes(String(method).toUpperCase());
}

export async function readOnlyGet(fetchImpl, url, init = {}) {
  const { method: _ignoredMethod, body: _ignoredBody, ...safeInit } = init;
  return fetchImpl(url, { ...safeInit, method: 'GET' });
}

export async function guardReadOnlyRoute(route, evidence) {
  const method = route.request().method();
  if (isReadOnlyMethod(method)) {
    await route.continue();
    return 'continued';
  }
  evidence.writeMethodsObserved.push(method);
  await route.abort('blockedbyclient');
  return 'aborted';
}
