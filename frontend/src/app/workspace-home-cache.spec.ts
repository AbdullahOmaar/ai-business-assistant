import assert from 'node:assert/strict';
import test from 'node:test';
import { clearWorkspaceHomeCache, readWorkspaceHomeCache, WORKSPACE_HOME_CACHE_MAX_AGE_MS, writeWorkspaceHomeCache, type WorkspaceHomeSnapshot } from './workspace-home-cache.ts';
function storage() {
  const values = new Map<string, string>();
  return { getItem: (key: string) => values.get(key) ?? null, setItem: (key: string, value: string) => values.set(key, value), removeItem: (key: string) => { values.delete(key); }, values };
}
const snapshot: WorkspaceHomeSnapshot = {
  uid: 'firebase-uid-a',
  businesses: [{ id: 'demo-business', name: 'نشاط تجريبي', currency_code: 'EGP', locale: 'ar', timezone: 'Africa/Cairo', role: 'owner' }],
  business: { id: 'demo-business', name: 'نشاط تجريبي', currency_code: 'EGP', locale: 'ar', timezone: 'Africa/Cairo', role: 'owner' },
  dashboard: null, businessFeatures: null, tenantIdentity: null, unreadSummaryCount: 0, savedAt: 10_000,
};
test('restores a warm Home shell only for the same authenticated UID', () => {
  const store = storage(); writeWorkspaceHomeCache(store, snapshot);
  assert.equal(readWorkspaceHomeCache(store, snapshot.uid, 10_001)?.business.id, 'demo-business');
  assert.equal(readWorkspaceHomeCache(store, 'firebase-uid-b', 10_001), null);
});
test('expires stale snapshots and rejects malformed or future-dated entries', () => {
  const store = storage(); writeWorkspaceHomeCache(store, snapshot);
  assert.equal(readWorkspaceHomeCache(store, snapshot.uid, 10_000 + WORKSPACE_HOME_CACHE_MAX_AGE_MS + 1), null);
  store.setItem('aiba:workspace-home:v1:firebase-uid-a', JSON.stringify({ ...snapshot, savedAt: 20_000 }));
  assert.equal(readWorkspaceHomeCache(store, snapshot.uid, 10_001), null);
  store.setItem('aiba:workspace-home:v1:firebase-uid-a', '{broken');
  assert.equal(readWorkspaceHomeCache(store, snapshot.uid, 10_001), null);
});
test('clears only the requested UID snapshot', () => {
  const store = storage(); writeWorkspaceHomeCache(store, snapshot);
  writeWorkspaceHomeCache(store, { ...snapshot, uid: 'firebase-uid-b' });
  clearWorkspaceHomeCache(store, snapshot.uid);
  assert.equal(readWorkspaceHomeCache(store, snapshot.uid, 10_001), null);
  assert.equal(readWorkspaceHomeCache(store, 'firebase-uid-b', 10_001)?.business.id, 'demo-business');
});
test('never persists owner role, feature entitlements, tenant branding, or financial dashboard', () => {
  const store = storage();
  writeWorkspaceHomeCache(store, { ...snapshot, dashboard: { private: 'financial data' } as unknown as WorkspaceHomeSnapshot['dashboard'],
    businessFeatures: { features: { accounting: { enabled: true } } } as unknown as WorkspaceHomeSnapshot['businessFeatures'],
    tenantIdentity: { display_name_ar: 'private branding' } as unknown as WorkspaceHomeSnapshot['tenantIdentity'] });
  const raw = [...store.values.values()][0];
  assert.ok(raw); assert.doesNotMatch(raw, /financial data|private branding/);
  const restored = readWorkspaceHomeCache(store, snapshot.uid, 10_001);
  assert.equal(restored?.business.role, undefined); assert.equal(restored?.dashboard, null);
  assert.equal(restored?.businessFeatures, null); assert.equal(restored?.tenantIdentity, null);
});
