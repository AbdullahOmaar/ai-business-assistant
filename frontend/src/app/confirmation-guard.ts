/** Shared typed-confirmation rule for destructive actions (Wave A, 3A-970 — GUARD-006).
 *
 * The rule mirrors the server helper (backend/app/confirmation_guard.py):
 * a destructive action carries an explicit, non-blank confirmation that
 * is validated BEFORE the request is sent — NULL / empty / whitespace-only
 * / wrong values are refused locally, never sent as "" and never trusted
 * to the server alone. The server remains the enforcement; this is the
 * client-side half that stops a doomed or accidental request at the click.
 *
 * The expected value is the record the action binds to: the business
 * name for a business delete, the literal "DELETE" for an account
 * delete, the item count for a bulk operation, the payroll period for
 * a payroll payment. A void-invoice reason has no expected value — it
 * only needs to be non-blank (see requireNonBlank).
 */

export function isBlank(value: string | null | undefined): boolean {
  return typeof value !== 'string' || value.trim().length === 0;
}

export function isNonBlank(value: string | null | undefined): value is string {
  return !isBlank(value);
}

/** True only when the provided confirmation is present, non-blank, and
 * exactly the expected value after stripping — the same comparison the
 * server makes. Whitespace around a correct value is forgiven (trim);
 * a wrong value, a blank value, or a missing value is not. */
export function isTypedConfirmationValid(
  provided: string | null | undefined,
  expected: string,
): boolean {
  if (isBlank(provided) || isBlank(expected)) return false;
  return (provided as string).trim() === expected;
}

/** Return the value stripped, or throw — the caller must not proceed. */
export function requireNonBlank(value: string | null | undefined, what: string): string {
  if (isBlank(value)) throw new Error(`${what} is required`);
  return (value as string).trim();
}

/** Return the typed confirmation, or throw — the caller must not proceed. */
export function requireTypedConfirmation(
  provided: string | null | undefined,
  expected: string,
  what: string,
): string {
  const text = requireNonBlank(provided, what);
  if (text !== expected) throw new Error(`${what} does not match`);
  return text;
}
