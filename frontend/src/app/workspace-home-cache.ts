import type { Business, BusinessFeatures, Dashboard, TenantIdentityProfile } from './api.service';
export interface WorkspaceHomeSnapshot {
  uid: string; businesses: Business[]; business: Business; dashboard: Dashboard | null;
  businessFeatures: BusinessFeatures | null; tenantIdentity: TenantIdentityProfile | null;
  unreadSummaryCount: number; savedAt: number;
}
interface StorageLike { getItem(key: string): string | null; setItem(key: string, value: string): void; removeItem(key: string): void; }
const CACHE_PREFIX = 'aiba:workspace-home:v1:';
export const WORKSPACE_HOME_CACHE_MAX_AGE_MS = 5 * 60 * 1000;
function cacheKey(uid: string): string { return CACHE_PREFIX + encodeURIComponent(uid); }
export function readWorkspaceHomeCache(storage: StorageLike, uid: string, now = Date.now()): WorkspaceHomeSnapshot | null {
  if (!uid) return null;
  try {
    const raw = storage.getItem(cacheKey(uid));
    if (!raw) return null;
    const value = JSON.parse(raw) as Partial<WorkspaceHomeSnapshot>;
    if (value.uid !== uid || !Array.isArray(value.businesses) || !value.business ||
      typeof value.business.id !== 'string' || !value.businesses.some(item => item?.id === value.business?.id) ||
      typeof value.savedAt !== 'number' || value.savedAt > now ||
      now - value.savedAt > WORKSPACE_HOME_CACHE_MAX_AGE_MS || !Number.isFinite(value.unreadSummaryCount)) {
      storage.removeItem(cacheKey(uid)); return null;
    }
    return value as WorkspaceHomeSnapshot;
  } catch {
    try { storage.removeItem(cacheKey(uid)); } catch { /* Storage can be disabled. */ }
    return null;
  }
}
export function writeWorkspaceHomeCache(storage: StorageLike, snapshot: WorkspaceHomeSnapshot): void {
  if (!snapshot.uid || !snapshot.business?.id || !snapshot.businesses.some(item => item.id === snapshot.business.id)) return;
  const safeBusiness = (business: Business): Business => ({
    id: business.id,
    name: business.name,
    currency_code: business.currency_code,
    locale: business.locale,
    timezone: business.timezone,
  });
  const safeSnapshot: WorkspaceHomeSnapshot = {
    uid: snapshot.uid,
    businesses: snapshot.businesses.map(safeBusiness),
    business: safeBusiness(snapshot.business),
    dashboard: null,
    businessFeatures: null,
    tenantIdentity: null,
    unreadSummaryCount: 0,
    savedAt: snapshot.savedAt,
  };
  try { storage.setItem(cacheKey(snapshot.uid), JSON.stringify(safeSnapshot)); }
  catch { /* Quota/private-mode failures must never block the authenticated app. */ }
}
export function clearWorkspaceHomeCache(storage: StorageLike, uid: string): void {
  if (!uid) return;
  try { storage.removeItem(cacheKey(uid)); } catch { /* Storage can be disabled. */ }
}
