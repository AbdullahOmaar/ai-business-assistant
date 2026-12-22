// Small, side-effect-free response classifier shared with the app shell.
// Keep this outside the Experience Center component module so the shell can
// classify a demo API response without eagerly loading the deferred page.
export function isDemoAccessDisabledError(error: unknown): boolean {
  const value = error as { status?: unknown; message?: unknown } | null;
  if (!value || typeof value !== 'object') return false;
  if (value.status === 404) return true;
  return typeof value.message === 'string' && value.message.trim() === 'Demo access is not enabled.';
}
