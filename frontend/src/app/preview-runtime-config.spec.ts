import assert from 'node:assert/strict';
import test from 'node:test';
import {
  createCloudflarePagesPreviewRuntimeConfig,
  createPreviewRuntimeConfig,
} from '../../scripts/preview-runtime-config.mjs';

test('non-Preview builds keep the existing runtime config untouched', () => {
  assert.equal(createPreviewRuntimeConfig({ VERCEL_ENV: 'production' }), null);
  assert.equal(createPreviewRuntimeConfig({}), null);
});

test('Preview builds keep the checked-in current development runtime config by default', () => {
  assert.equal(createPreviewRuntimeConfig({ VERCEL_ENV: 'preview' }), null);
});

test('Preview builds reject partial runtime overrides instead of mixing settings', () => {
  assert.throws(
    () => createPreviewRuntimeConfig({ VERCEL_ENV: 'preview', ABA_PREVIEW_API_BASE_URL: 'https://synthetic-api.example.test' }),
    /must provide all API and Firebase settings/,
  );
});

test('Preview builds allow the current API and Firebase project because current data is synthetic', () => {
  assert.deepEqual(createPreviewRuntimeConfig({
    VERCEL_ENV: 'preview',
    ABA_PREVIEW_API_BASE_URL: 'https://ai-business-assistant-api.vercel.app',
    ABA_PREVIEW_FIREBASE_API_KEY: 'public-current-dev-web-key',
    ABA_PREVIEW_FIREBASE_AUTH_DOMAIN: 'ai-business-assistant-97f37.firebaseapp.com',
    ABA_PREVIEW_FIREBASE_PROJECT_ID: 'ai-business-assistant-97f37',
    ABA_PREVIEW_FIREBASE_APP_ID: '1:803541434464:web:current-dev-app',
  }), {
    apiBaseUrl: 'https://ai-business-assistant-api.vercel.app',
    firebase: {
      apiKey: 'public-current-dev-web-key',
      authDomain: 'ai-business-assistant-97f37.firebaseapp.com',
      projectId: 'ai-business-assistant-97f37',
      appId: '1:803541434464:web:current-dev-app',
    },
  });
});

test('Preview builds accept complete explicit HTTPS overrides', () => {
  assert.deepEqual(createPreviewRuntimeConfig({
    VERCEL_ENV: 'preview',
    ABA_PREVIEW_API_BASE_URL: 'https://alternate-api.example.test/',
    ABA_PREVIEW_FIREBASE_API_KEY: 'public-preview-web-key',
    ABA_PREVIEW_FIREBASE_AUTH_DOMAIN: 'alternate-project.firebaseapp.com',
    ABA_PREVIEW_FIREBASE_PROJECT_ID: 'alternate-project',
    ABA_PREVIEW_FIREBASE_APP_ID: '1:123:web:alternate',
  }), {
    apiBaseUrl: 'https://alternate-api.example.test',
    firebase: {
      apiKey: 'public-preview-web-key',
      authDomain: 'alternate-project.firebaseapp.com',
      projectId: 'alternate-project',
      appId: '1:123:web:alternate',
    },
  });
});

test('Preview builds reject invalid or non-HTTPS API URLs', () => {
  const base = {
    VERCEL_ENV: 'preview',
    ABA_PREVIEW_API_BASE_URL: 'http://api.example.test',
    ABA_PREVIEW_FIREBASE_API_KEY: 'public-preview-web-key',
    ABA_PREVIEW_FIREBASE_AUTH_DOMAIN: 'alternate-project.firebaseapp.com',
    ABA_PREVIEW_FIREBASE_PROJECT_ID: 'alternate-project',
    ABA_PREVIEW_FIREBASE_APP_ID: '1:123:web:alternate',
  };
  assert.throws(() => createPreviewRuntimeConfig(base), /valid HTTPS URL/);
  assert.throws(() => createPreviewRuntimeConfig({...base, ABA_PREVIEW_API_BASE_URL: 'https://user:secret@api.example.test'}), /without embedded credentials/);
});

const existingConfig = {
  apiBaseUrl: 'https://ai-business-assistant-api.vercel.app',
  firebase: {
    apiKey: 'public-firebase-key',
    authDomain: 'aiba.firebaseapp.com',
    projectId: 'aiba',
    appId: '1:123:web:abc',
  },
  sentry: { dsn: 'https://public@example.test/1', environment: 'production' },
};

test('only the exact approved Cloudflare Pages branch receives its fixed API preview origin', () => {
  const result = createCloudflarePagesPreviewRuntimeConfig({
    CF_PAGES_BRANCH: 'aiba/platform-tenant-identity-theme',
  }, existingConfig);
  assert.equal(result.apiBaseUrl, 'https://ai-business-assistant-api-git-aiba-pl-ca9777-abdullahomarrefaat.vercel.app');
  assert.deepEqual(result.firebase, existingConfig.firebase);
  assert.deepEqual(result.sentry, existingConfig.sentry);
});

test('Cloudflare main, other branches and lookalike branch names retain existing config', () => {
  for (const branch of ['main', 'feature/aiba-platform-tenant-identity-theme', 'aiba/platform-tenant-identity-theme-extra', '']) {
    assert.equal(createCloudflarePagesPreviewRuntimeConfig({ CF_PAGES_BRANCH: branch }, existingConfig), null);
  }
});

test('Cloudflare preview refuses malformed existing config instead of replacing Firebase settings', () => {
  assert.throws(
    () => createCloudflarePagesPreviewRuntimeConfig({ CF_PAGES_BRANCH: 'aiba/platform-tenant-identity-theme' }, {}),
    /existing public Firebase runtime config/,
  );
});
