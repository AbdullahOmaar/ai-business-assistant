import assert from 'node:assert/strict';
import test from 'node:test';
import { isIsolatedDemoAuthorized } from './isolated-demo-acceptance.mjs';

test('isolated demo requires the complete preview contract', () => {
  assert.equal(
    isIsolatedDemoAuthorized('true', {
      deploymentMode: 'demo',
      environment: 'preview',
    }),
    true,
  );

  const rejectedCases = [
    [undefined, { deploymentMode: 'demo', environment: 'preview' }],
    ['', { deploymentMode: 'demo', environment: 'preview' }],
    ['false', { deploymentMode: 'demo', environment: 'preview' }],
    ['TRUE', { deploymentMode: 'demo', environment: 'preview' }],
    ['demo', { deploymentMode: 'demo', environment: 'preview' }],
    ['true', { environment: 'preview' }],
    ['true', { deploymentMode: 'production', environment: 'preview' }],
    ['true', { deploymentMode: 'wrong', environment: 'preview' }],
    ['true', { deploymentMode: 'demo' }],
    ['true', { deploymentMode: 'demo', environment: 'production' }],
    ['true', { deploymentMode: 'demo', environment: 'staging' }],
    ['true', { deploymentMode: 'demo', environment: 'wrong' }],
  ];

  for (const [signal, payload] of rejectedCases) {
    assert.equal(isIsolatedDemoAuthorized(signal, payload), false);
  }
});
