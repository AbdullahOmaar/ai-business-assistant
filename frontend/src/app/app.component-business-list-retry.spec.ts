import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

const source = readFileSync(new URL('./app.component.ts', import.meta.url), 'utf8');

function method(startMarker: string, endMarker: string): string {
  const start = source.indexOf(startMarker);
  const end = source.indexOf(endMarker, start);
  assert.ok(start >= 0 && end > start, `Unable to locate method: ${startMarker}`);
  return source.slice(start, end);
}

test('workspace list restores UID cache before the request and keeps it during retry', () => {
  const load = method('  async loadBusinesses(): Promise<void> {', '  private async listBusinessesWithTimeoutRetry(');
  assert.ok(load.indexOf('this.restoreCachedWorkspace()') < load.indexOf('this.listBusinessesWithTimeoutRetry('));
  assert.match(load, /this\.loading = !this\.staleWorkspaceCacheActive;/);
  assert.match(load, /if \(this\.staleWorkspaceCacheActive && !this\.isDefinitiveAuthFailure\(error\)\)/);
});

test('workspace list performs three increasing timeout retries and guards every attempt by auth generation', () => {
  const retry = method('  private async listBusinessesWithTimeoutRetry(', '  private restoreCachedWorkspace(): boolean {');
  assert.equal((retry.match(/this\.api\.listBusinesses\(\)/g) ?? []).length, 1,
    'one request site is executed by the bounded four-attempt loop');
  assert.match(retry, /retryDelaysMs = \[500, 1_000, 2_000\]/);
  assert.match(retry, /attempt <= retryDelaysMs\.length/);
  assert.match(retry, /if \(!this\.isTimeoutError\(error\) \|\| attempt === retryDelaysMs\.length\) throw error;/);
  assert.ok(retry.indexOf('await new Promise(resolve => setTimeout(resolve, retryDelaysMs[attempt]))') >
    retry.indexOf('if (!this.isTimeoutError(error)'));
  assert.match(retry, /requestVersion !== this\.businessListRequestVersion/);
  assert.match(retry, /!this\.signedIn \|\| requestUid !== this\.currentAuthUid/);
});

test('second timeout is surfaced through the existing failure path without clearing a valid cached Home', () => {
  const retry = method('  private async listBusinessesWithTimeoutRetry(', '  private restoreCachedWorkspace(): boolean {');
  const load = method('  async loadBusinesses(): Promise<void> {', '  private async listBusinessesWithTimeoutRetry(');
  assert.match(retry, /return await this\.api\.listBusinesses\(\);/);
  assert.match(load, /if \(this\.staleWorkspaceCacheActive && !this\.isDefinitiveAuthFailure\(error\)\) \{\s*this\.error = '';\s*this\.loading = false;\s*return;/);
});

test('membership listing remains one joined server query rather than a per-business fetch loop', () => {
  const backend = readFileSync(new URL('../../../backend/app/core_features_api.py', import.meta.url), 'utf8');
  const start = backend.indexOf('@router.get("/businesses")');
  const end = backend.indexOf('@router.get("/businesses/{business_id}/memberships")', start);
  assert.ok(start >= 0 && end > start);
  const endpoint = backend.slice(start, end);
  assert.match(endpoint, /select\(Business, BusinessMembership\.role\)/);
  assert.match(endpoint, /\.join\(BusinessMembership, BusinessMembership\.business_id == Business\.id\)/);
  assert.doesNotMatch(endpoint, /for .* in .*businesses[\s\S]*?session\.(?:execute|scalars)\(/);
});

test('cached Home stays visible and first-workspace creation is suppressed on empty or failed membership refresh', () => {
  const load = method('  async loadBusinesses(): Promise<void> {', '  private async listBusinessesWithTimeoutRetry(');
  assert.match(load, /if \(this\.staleWorkspaceCacheActive && this\.business\) \{\s*this\.error = '';\s*this\.loading = false;\s*return;/);
  assert.ok(load.indexOf('this.restoreCachedWorkspace()') < load.indexOf('if (!this.businesses.length)'));
  assert.match(load, /if \(this\.staleWorkspaceCacheActive && !this\.isDefinitiveAuthFailure\(error\)\)/);
  assert.match(source, /\(!startupFailed \|\| staleWorkspaceCacheActive\)/);
  assert.match(source, /\(startupFailed && !staleWorkspaceCacheActive\)/);
});
