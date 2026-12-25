import assert from 'node:assert/strict';
import test from 'node:test';
import { readFileSync } from 'node:fs';

const source = readFileSync(new URL('./app.component.ts', import.meta.url), 'utf8');

test('a verified workspace membership response clears a transient startup failure banner', () => {
  const loadStart = source.indexOf('async loadBusinesses(): Promise<void>');
  const loadEnd = source.indexOf('private restoreCachedWorkspace()', loadStart);
  const load = source.slice(loadStart, loadEnd);
  const response = load.indexOf('const businesses = await this.listBusinessesWithTimeoutRetry(requestVersion, requestUid)');
  const clear = load.indexOf('if (this.startupFailed)', response);
  const apply = load.indexOf('this.businesses = businesses', response);
  assert.ok(response >= 0 && clear > response && apply > clear);
  assert.match(load.slice(clear, apply), /this\.startupFailed = false;\s*this\.error = '';/);
});

test('successful protected workspace data clears startup timeout state and banner', () => {
  const start = source.indexOf('async loadWorkspaceData(showGlobalLoading = true): Promise<void>');
  const end = source.indexOf('private setCustomerPage', start);
  const load = source.slice(start, end);
  const guard = load.indexOf('if (!this.workspaceLoadGuard.isCurrent(loadVersion, this.business?.id, id)) return;');
  const clear = load.indexOf('this.startupFailed = false;', guard);
  const errorClear = load.indexOf("this.error = '';", clear);
  const catchIndex = load.indexOf('} catch (error)', clear);
  assert.ok(guard >= 0 && clear > guard && errorClear > clear && catchIndex > errorClear);
});

test('startup exceptions are marked recoverable until authenticated workspace data arrives', () => {
  const start = source.indexOf('async initializeApp(): Promise<void>');
  const end = source.indexOf('currencyName(code: string)', start);
  const init = source.slice(start, end);
  assert.match(init, /} catch \(error\) \{\s*this\.startupFailed = true;\s*this\.error = this\.message\(error\);/);
});

test('UID-matched cached workspace keeps the signed-in shell visible through startup timeout state', () => {
  assert.match(source, /initialized && signedIn && \(!startupFailed \|\| staleWorkspaceCacheActive\) && !setupNeeded/);
  assert.match(source, /!initialized \|\| \(startupFailed && !staleWorkspaceCacheActive\) \|\| setupNeeded \|\| !signedIn/);
});
