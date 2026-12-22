import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import {
  isBlank,
  isNonBlank,
  isTypedConfirmationValid,
  requireNonBlank,
  requireTypedConfirmation,
} from './confirmation-guard.ts';

const app = readFileSync(new URL('./app.component.ts', import.meta.url), 'utf8');
const api = readFileSync(new URL('./api.service.ts', import.meta.url), 'utf8');
const payroll = readFileSync(new URL('./employee-payroll.component.ts', import.meta.url), 'utf8');

// Wave A GUARD-006: the NULL / empty / wrong / true matrix, per
// destructive action. One helper, one rule — the server enforces the
// same matrix (backend/app/confirmation_guard.py); this spec pins
// both the helper's behaviour and the wiring into the two destructive
// UI flows that exist today (invoice void + payroll pay). Workspace
// and account deletion have NO UI surface (no deleteBusiness /
// deleteMyAccount in api.service.ts) — the backend guards (GUARD-001)
// are the enforcement there, and the matrix below still pins their
// expected values so the rule stays one rule.

test('confirmation guard rejects blank values for every destructive action', () => {
  for (const value of [null, undefined, '', '   ']) {
    assert.equal(isBlank(value), true, `blank: ${JSON.stringify(value)}`);
    assert.equal(isNonBlank(value), false, `blank: ${JSON.stringify(value)}`);
    assert.equal(isTypedConfirmationValid(value, 'DELETE'), false);
    assert.equal(isTypedConfirmationValid(value, 'Acme'), false);
    assert.throws(() => requireNonBlank(value, 'A reason'), /is required/);
    assert.throws(() => requireTypedConfirmation(value, 'DELETE', 'Confirmation'), /is required/);
  }
});

test('confirmation guard matrix: void-invoice reason', () => {
  // A void reason has no expected value — it only needs to be
  // non-blank (the server also requires >= 3 characters).
  assert.equal(requireNonBlank('Voided by an authorized workspace user', 'A void reason'),
    'Voided by an authorized workspace user');
  assert.equal(requireNonBlank('  a reason  ', 'A void reason'), 'a reason');
});

test('confirmation guard matrix: business-delete name', () => {
  assert.equal(isTypedConfirmationValid('Acme', 'Acme'), true);
  assert.equal(isTypedConfirmationValid('  Acme  ', 'Acme'), true);
  assert.equal(isTypedConfirmationValid('acme', 'Acme'), false);
  assert.equal(isTypedConfirmationValid('Other Co', 'Acme'), false);
  assert.equal(requireTypedConfirmation('Acme', 'Acme', 'Confirmation'), 'Acme');
  assert.throws(() => requireTypedConfirmation('Other Co', 'Acme', 'Confirmation'), /does not match/);
});

test('confirmation guard matrix: account-delete confirmation', () => {
  assert.equal(isTypedConfirmationValid('DELETE', 'DELETE'), true);
  assert.equal(isTypedConfirmationValid('  DELETE  ', 'DELETE'), true);
  assert.equal(isTypedConfirmationValid('delete', 'DELETE'), false);
  assert.equal(isTypedConfirmationValid('DEL', 'DELETE'), false);
  assert.equal(requireTypedConfirmation('DELETE', 'DELETE', 'Account deletion confirmation'), 'DELETE');
  assert.throws(
    () => requireTypedConfirmation('delete', 'DELETE', 'Account deletion confirmation'),
    /does not match/,
  );
});

test('confirmation guard matrix: bulk-operation confirmation is the item count', () => {
  assert.equal(isTypedConfirmationValid('2', '2'), true);
  assert.equal(isTypedConfirmationValid('3', '2'), false);
  assert.equal(isTypedConfirmationValid('0', '0'), true);
  assert.equal(requireTypedConfirmation('2', '2', 'Bulk confirmation'), '2');
  assert.throws(() => requireTypedConfirmation('3', '2', 'Bulk confirmation'), /does not match/);
});

test('confirmation guard matrix: payroll-pay confirmation is the record period', () => {
  assert.equal(isTypedConfirmationValid('2026-11', '2026-11'), true);
  assert.equal(isTypedConfirmationValid('2026-10', '2026-11'), false);
  assert.equal(requireTypedConfirmation('2026-11', '2026-11', 'Payroll payment confirmation'), '2026-11');
  assert.throws(
    () => requireTypedConfirmation('2026-10', '2026-11', 'Payroll payment confirmation'),
    /does not match/,
  );
});

test('invoice void validates the reason through the guard before the API call', () => {
  assert.match(app, /import \{ requireNonBlank \} from '\.\/confirmation-guard';/);
  assert.match(app, /requireNonBlank\(this\.t\('app\.audit\.voidInvoiceReason'\), 'Void reason'\)/);
});

test('payroll pay sends the record period as the typed confirmation', () => {
  assert.match(api, /payPayroll\(businessId: string, payrollId: string, confirmPeriod: string\)/);
  assert.match(api, /\{ confirm_period: confirmPeriod \}/);
  assert.match(payroll, /import \{ requireNonBlank \} from '\.\/confirmation-guard';/);
  assert.match(payroll, /requireNonBlank\(record\.period, 'Payroll period'\)/);
  assert.match(payroll, /this\.api\.payPayroll\(businessId, record\.id, record\.period\)/);
});
