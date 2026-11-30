// C7 (3A-257) — shared HR settings keys, mirroring the backend
// contracts: the general feature resolver (app.feature_switches)
// reads the per-business override `hr.enabled` and the size tier
// `company.size_tier`; the leave numbers live in app.hr_settings
// (21 annual days + 7 carryover days by default; the sick cap is
// unset = uncapped-but-tracked until the owner sets one).
//
// The backend resolver stays authoritative — every HR endpoint
// enforces it. These helpers only decide what the UI renders,
// exactly like transport-settings.ts: OFF means the HR pieces are
// not rendered at all (the owner's simplicity principle).
import type { BusinessSettingItem } from './api.service';
import { settingsValue } from './assistant-persistence';

export const HR_ENABLED_SETTING_KEY = 'hr.enabled';
export const COMPANY_SIZE_TIER_SETTING_KEY = 'company.size_tier';
export const LEAVE_ANNUAL_DAYS_SETTING_KEY = 'hr.leave_annual_days';
export const LEAVE_CARRYOVER_DAYS_SETTING_KEY = 'hr.leave_carryover_days';
export const LEAVE_SICK_DAYS_SETTING_KEY = 'hr.leave_sick_days';

export const SIZE_TIERS = ['small', 'medium', 'large'] as const;
export const DEFAULT_ANNUAL_LEAVE_DAYS = 21;
export const DEFAULT_CARRYOVER_DAYS = 7;

/** Only an explicit "true" enables HR — absence means off. */
export function hrEnabledFromSettings(settings: readonly BusinessSettingItem[]): boolean {
  return settingsValue([...settings], HR_ENABLED_SETTING_KEY, 'false').trim().toLowerCase() === 'true';
}

/** The stored size tier, or "small" — the backend resolver's fallback. */
export function sizeTierFromSettings(settings: readonly BusinessSettingItem[]): string {
  const stored = settingsValue([...settings], COMPANY_SIZE_TIER_SETTING_KEY, '').trim().toLowerCase();
  return (SIZE_TIERS as readonly string[]).includes(stored) ? stored : 'small';
}

/** A leave-days setting as a number, or null when unset/invalid
 *  (the backend then applies its documented default). */
export function leaveDaysFromSettings(settings: readonly BusinessSettingItem[], key: string): number | null {
  const raw = settingsValue([...settings], key, '').trim();
  if (!raw) return null;
  const parsed = Number.parseInt(raw, 10);
  return Number.isInteger(parsed) && parsed >= 0 && parsed <= 366 ? parsed : null;
}
