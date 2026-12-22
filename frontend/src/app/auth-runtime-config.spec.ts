import assert from 'node:assert/strict';
import test from 'node:test';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';

const source = readFileSync(resolve(import.meta.dirname, 'auth.service.ts'), 'utf8');

test('runtime configuration is fetched from the public no-store endpoint', () => {
  assert.match(source, /fetch\('\/runtime-config\.json', \{ cache: 'no-store', signal: controller\.signal \}\)/);
  assert.match(source, /const timeoutId = setTimeout\(\(\) => controller\.abort\(\), 10_000\)/);
});

test('runtime config is parsed and validated before Firebase SDK initialization', () => {
  const configStart = source.indexOf('getRuntimeConfig(): Promise<RuntimeConfig>');
  const initializeStart = source.indexOf('async initialize(): Promise<void>');
  const initializeEnd = source.indexOf('async currentUser()', initializeStart);
  assert.ok(configStart >= 0 && initializeStart > configStart && initializeEnd > initializeStart);
  const initialize = source.slice(initializeStart, initializeEnd);
  assert.ok(initialize.indexOf('await this.getRuntimeConfig()') < initialize.indexOf('await this.loadFirebaseModules()'));
  assert.match(source, /const config = validateRuntimeConfig\(payload\)/);
  assert.match(source, /if \(!response\.ok\) throw new Error\('Runtime configuration could not be loaded\.'\)/);
});

test('runtime config failures clear the cached promise so a later attempt can retry', () => {
  const configStart = source.indexOf('getRuntimeConfig(): Promise<RuntimeConfig>');
  const configEnd = source.indexOf('async isConfigured()', configStart);
  const loader = source.slice(configStart, configEnd);
  assert.match(loader, /\.catch\(error => \{\s*this\.configPromise = undefined;/);
  assert.match(loader, /throw new Error\('Runtime configuration is invalid\.'\)/);
  assert.match(loader, /throw new Error\('Runtime configuration request timed out\. Check your connection and retry\.'\)/);
});
