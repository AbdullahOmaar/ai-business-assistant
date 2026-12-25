import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { runInNewContext } from 'node:vm';
import test from 'node:test';

type FakeRequest = { method: string; url: string; mode: string };
type WorkerEvent = {
  request?: FakeRequest;
  waitUntil?: (promise: Promise<unknown>) => void;
  respondWith?: (response: Promise<Response> | Response) => void;
};

const workerSource = readFileSync(new URL('../../public/sw.js', import.meta.url), 'utf8');
const origin = 'https://aiba.test';

const cacheNameMatch = workerSource.match(/const CACHE_NAME = '([^']+)'/);
assert.ok(cacheNameMatch, 'the worker must declare a versioned AIBA cache name');
const candidateCacheName = cacheNameMatch[1];

function createWorkerHarness(options: {
  failingAsset?: string;
  failingRoot?: boolean;
  failingTranslation?: boolean;
  existingCacheNames?: string[];
} = {}) {
  const listeners = new Map<string, (event: WorkerEvent) => void>();
  const cacheStores = new Map<string, Map<string, Response>>();
  const calls = {
    shellUrls: [] as string[],
    assetUrls: [] as string[],
    deletedCacheNames: [] as string[],
    skipWaitingCount: 0,
    claimCount: 0,
    backgroundTasks: [] as Promise<unknown>[],
  };
  let runtimeConfig = '{"apiBaseUrl":"https://api.aiba.test","firebase":{"apiKey":"public-test-config"}}';
  let offline = false;

  const keyFor = (input: string | FakeRequest): string =>
    new URL(typeof input === 'string' ? input : input.url, origin).href;

  for (const name of options.existingCacheNames ?? []) {
    cacheStores.set(name, new Map([
      [keyFor('/'), new Response('previous app shell', { status: 200 })],
      [keyFor('/runtime-config.json'), new Response('previous runtime config', { status: 200 })],
    ]));
  }

  const cacheFor = (name: string) => {
    let entries = cacheStores.get(name);
    if (!entries) {
      entries = new Map<string, Response>();
      cacheStores.set(name, entries);
    }
    return {
      async addAll(urls: string[]): Promise<void> {
        calls.shellUrls.push(...urls);
        for (const url of urls) {
          const body = url === '/runtime-config.json' ? runtimeConfig : 'cached shell: ' + url;
          entries!.set(keyFor(url), new Response(body, { status: 200 }));
        }
      },
      async put(request: string | FakeRequest, response: Response): Promise<void> {
        entries!.set(keyFor(request), response.clone());
      },
      async match(request: string | FakeRequest): Promise<Response | null> {
        const response = entries!.get(keyFor(request));
        return response ? response.clone() : null;
      },
      async add(url: string): Promise<void> {
        calls.assetUrls.push(url);
        if (options.failingAsset === url) throw new Error('asset cache failure');
        entries!.set(keyFor(url), new Response('cached asset: ' + url, { status: 200 }));
      },
    };
  };

  const cacheStorage = {
    async open(name: string) { return cacheFor(name); },
    async match(request: string | FakeRequest): Promise<Response | null> {
      const key = keyFor(request);
      for (const entries of cacheStores.values()) {
        const response = entries.get(key);
        if (response) return response.clone();
      }
      return null;
    },
    async keys(): Promise<string[]> { return [...cacheStores.keys()]; },
    async delete(name: string): Promise<boolean> {
      calls.deletedCacheNames.push(name);
      return cacheStores.delete(name);
    },
  };

  const fetcher = async (input: string | FakeRequest): Promise<Response> => {
    if (offline) throw new Error('network unavailable');
    const url = typeof input === 'string' ? new URL(input, origin).href : input.url;
    if (url === origin + '/') {
      return new Response(
        options.failingRoot ? 'service unavailable' : '<script src="/main.js"></script><link rel="stylesheet" href="/styles.css">',
        { status: options.failingRoot ? 503 : 200 },
      );
    }
    if (url === origin + '/runtime-config.json') {
      return new Response(runtimeConfig, { status: 200, headers: { 'content-type': 'application/json' } });
    }
    if (options.failingTranslation && url === origin + '/i18n/ar.json') {
      return new Response('translation unavailable', { status: 503 });
    }
    return new Response('asset', { status: 200 });
  };

  const workerSelf = {
    location: { origin },
    clients: { claim: async () => { calls.claimCount += 1; } },
    addEventListener(type: string, handler: (event: WorkerEvent) => void) { listeners.set(type, handler); },
    async skipWaiting() { calls.skipWaitingCount += 1; },
  };

  runInNewContext(workerSource, { self: workerSelf, caches: cacheStorage, fetch: fetcher, URL, Response, Promise });
  return {
    listeners,
    calls,
    async flushBackgroundTasks(): Promise<void> { await Promise.all(calls.backgroundTasks); },
    hasCached(cacheName: string, url: string): boolean {
      return cacheStores.get(cacheName)?.has(keyFor(url)) ?? false;
    },
    cacheNames(): string[] { return [...cacheStores.keys()]; },
    setOffline(value: boolean) { offline = value; },
    setRuntimeConfig(value: string) { runtimeConfig = value; },
  };
}

async function runInstall(harness: ReturnType<typeof createWorkerHarness>): Promise<void> {
  const handler = harness.listeners.get('install');
  assert.ok(handler, 'the service worker must register an install handler');
  let installPromise: Promise<unknown> | undefined;
  handler({ waitUntil: (promise) => { installPromise = Promise.resolve(promise); } });
  assert.ok(installPromise, 'the install handler must extend its lifetime');
  await installPromise;
}

async function responseFromWorker(handler: (event: WorkerEvent) => void, request: FakeRequest, backgroundTasks: Promise<unknown>[] = []): Promise<Response> {
  let responsePromise: Promise<Response> | undefined;
  handler({ request, respondWith: (response) => { responsePromise = Promise.resolve(response); }, waitUntil: (promise) => { backgroundTasks.push(Promise.resolve(promise)); } });
  assert.ok(responsePromise, 'the expected request route must be intercepted');
  return responsePromise;
}

test('pre-caches public runtime config and all app-shell assets before activating', async () => {
  const harness = createWorkerHarness();
  await runInstall(harness);
  assert.ok(harness.calls.shellUrls.includes('/runtime-config.json'));
  assert.ok(harness.calls.shellUrls.includes('/manifest.webmanifest'));
  assert.ok(harness.calls.shellUrls.includes('/i18n/ar.json'));
  assert.ok(harness.calls.shellUrls.includes('/i18n/en.json'));
  assert.ok(harness.hasCached(candidateCacheName, '/runtime-config.json'));
  assert.ok(harness.hasCached(candidateCacheName, '/'));
  assert.ok(harness.calls.assetUrls.includes(origin + '/main.js'));
  assert.ok(harness.calls.assetUrls.includes(origin + '/styles.css'));
  assert.equal(harness.calls.skipWaitingCount, 1);
});

test('does not activate an incomplete app-shell cache when a required bundle fails', async () => {
  const harness = createWorkerHarness({ failingAsset: origin + '/main.js' });
  await assert.rejects(runInstall(harness), /asset cache failure/);
  assert.equal(harness.calls.skipWaitingCount, 0);
  assert.deepEqual(harness.calls.deletedCacheNames, [candidateCacheName]);
  assert.equal(harness.hasCached(candidateCacheName, '/'), false);
});


test('a failed update install preserves the previously active app-shell cache', async () => {
  const previousCacheName = 'aba-shell-v1.3.9-unknown';
  const harness = createWorkerHarness({
    failingAsset: origin + '/main.js',
    existingCacheNames: [previousCacheName],
  });

  await assert.rejects(runInstall(harness), /asset cache failure/);

  assert.deepEqual(harness.calls.deletedCacheNames, [candidateCacheName]);
  assert.equal(harness.hasCached(previousCacheName, '/'), true);
  assert.equal(harness.hasCached(previousCacheName, '/runtime-config.json'), true);
  assert.equal(harness.hasCached(candidateCacheName, '/'), false);
});

async function runActivate(harness: ReturnType<typeof createWorkerHarness>): Promise<void> {
  const handler = harness.listeners.get('activate');
  assert.ok(handler, 'the service worker must register an activate handler');
  let activationPromise: Promise<unknown> | undefined;
  handler({ waitUntil: (promise) => { activationPromise = Promise.resolve(promise); } });
  assert.ok(activationPromise, 'the activate handler must extend its lifetime');
  await activationPromise;
}

test('activation removes only obsolete AIBA caches and preserves unrelated origin caches', async () => {
  const previousCacheName = 'aba-shell-v1.3.9-unknown';
  const unrelatedCacheName = 'another-app-cache-v1';
  const harness = createWorkerHarness({
    existingCacheNames: [previousCacheName, unrelatedCacheName],
  });

  await runInstall(harness);
  await runActivate(harness);

  assert.deepEqual(harness.calls.deletedCacheNames, [previousCacheName]);
  assert.deepEqual(harness.cacheNames().sort(), [candidateCacheName, unrelatedCacheName].sort());
  assert.equal(harness.hasCached(unrelatedCacheName, '/'), true);
});

test('does not activate when the root app shell cannot be cached', async () => {
  const harness = createWorkerHarness({ failingRoot: true });
  await assert.rejects(runInstall(harness), /App shell cache request failed/);
  assert.equal(harness.calls.skipWaitingCount, 0);
  assert.equal(harness.calls.deletedCacheNames.length, 1);
});

test('uses the last successful translation dictionary when the server returns an error', async () => {
  const harness = createWorkerHarness({ failingTranslation: true });
  await runInstall(harness);
  const fetchHandler = harness.listeners.get('fetch');
  assert.ok(fetchHandler);
  const response = await responseFromWorker(fetchHandler, {
    method: 'GET',
    url: origin + '/i18n/ar.json',
    mode: 'cors',
  });
  assert.equal(response.status, 200);
  assert.equal(await response.text(), 'cached shell: /i18n/ar.json');
});

test('serves cached translation JSON when the network is offline', async () => {
  const harness = createWorkerHarness();
  await runInstall(harness);
  const fetchHandler = harness.listeners.get('fetch');
  assert.ok(fetchHandler);
  harness.setOffline(true);
  const response = await responseFromWorker(fetchHandler, {
    method: 'GET',
    url: origin + '/i18n/ar.json',
    mode: 'cors',
  });
  assert.equal(response.status, 200);
  assert.equal(await response.text(), 'cached shell: /i18n/ar.json');
});

test('serves cached runtime config immediately while refreshing it in the background, and bypasses API requests', async () => {
  const harness = createWorkerHarness();
  await runInstall(harness);
  const fetchHandler = harness.listeners.get('fetch');
  assert.ok(fetchHandler);
  const request: FakeRequest = { method: 'GET', url: origin + '/runtime-config.json', mode: 'cors' };
  const updatedConfig = '{"apiBaseUrl":"https://api.aiba.test/v2"}';
  harness.setRuntimeConfig(updatedConfig);
  const cachedResponse = await responseFromWorker(fetchHandler, request, harness.calls.backgroundTasks);
  const cachedBody = await cachedResponse.text();
  assert.equal(cachedBody, '{"apiBaseUrl":"https://api.aiba.test","firebase":{"apiKey":"public-test-config"}}',
    'cached public config must unblock Firebase startup without waiting for the network');
  await harness.flushBackgroundTasks();
  harness.setOffline(true);
  const offlineResponse = await responseFromWorker(fetchHandler, request, harness.calls.backgroundTasks);
  assert.equal(await offlineResponse.text(), updatedConfig,
    'the background refresh must replace the cached config for the next startup');
  let apiWasIntercepted = false;
  fetchHandler({ request: { method: 'GET', url: origin + '/api/dashboard', mode: 'cors' }, respondWith: () => { apiWasIntercepted = true; } });
  assert.equal(apiWasIntercepted, false, 'business API requests must bypass the app-shell cache');
});


test('offline fallbacks never read another app cache on the same origin', async () => {
  const unrelatedCacheName = 'another-app-cache-v1';
  const harness = createWorkerHarness({ existingCacheNames: [unrelatedCacheName] });
  const fetchHandler = harness.listeners.get('fetch');
  assert.ok(fetchHandler);
  harness.setOffline(true);

  const configResponse = await responseFromWorker(fetchHandler, {
    method: 'GET', url: origin + '/runtime-config.json', mode: 'cors',
  });
  assert.equal(configResponse.status, 0, 'an unrelated cached runtime config must not be served');

  const navigationResponse = await responseFromWorker(fetchHandler, {
    method: 'GET', url: origin + '/', mode: 'navigate',
  });
  assert.equal(navigationResponse.status, 0, 'an unrelated cached app shell must not be served');
});


test('activates the new worker immediately and claims already-open clients', async () => {
  const previousCacheName = 'aba-shell-v1.17.0-3e4397f8b167';
  const harness = createWorkerHarness({ existingCacheNames: [previousCacheName] });
  await runInstall(harness);
  await runActivate(harness);
  assert.equal(harness.calls.skipWaitingCount, 1);
  assert.equal(harness.calls.claimCount, 1);
  assert.ok(harness.calls.deletedCacheNames.includes(previousCacheName));
});

test('never intercepts the worker script with an app-shell cache entry', async () => {
  const harness = createWorkerHarness();
  await runInstall(harness);
  const fetchHandler = harness.listeners.get('fetch');
  assert.ok(fetchHandler);
  let intercepted = false;
  fetchHandler({
    request: { method: 'GET', url: origin + '/sw.js', mode: 'same-origin' },
    respondWith: () => { intercepted = true; },
  });
  assert.equal(intercepted, false);
});

test('prefers the newly deployed JavaScript bundle online instead of a cached old bundle', async () => {
  const harness = createWorkerHarness();
  await runInstall(harness);
  const fetchHandler = harness.listeners.get('fetch');
  assert.ok(fetchHandler);
  const response = await responseFromWorker(fetchHandler, {
    method: 'GET', url: origin + '/main.js', mode: 'same-origin',
  });
  assert.equal(await response.text(), 'asset');
});

test('falls back to the current release bundle cache only when the network is unavailable', async () => {
  const harness = createWorkerHarness();
  await runInstall(harness);
  const fetchHandler = harness.listeners.get('fetch');
  assert.ok(fetchHandler);
  harness.setOffline(true);
  const response = await responseFromWorker(fetchHandler, {
    method: 'GET', url: origin + '/main.js', mode: 'same-origin',
  });
  assert.equal(await response.text(), 'cached asset: ' + origin + '/main.js');
});
