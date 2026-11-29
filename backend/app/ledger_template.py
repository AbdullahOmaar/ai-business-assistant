"""Fixed chart-of-accounts template v1.0 + per-business seed (C1, 3A-964).

The template is the adopted one from
``~/workspace/aiba-phase2-plan/c1-drafts/c1-chart-of-accounts.md``
(manager decisions on 3A-253, 2026-11-27): ONE fixed template for
every business — same codes and names; per-business customization
is deferred to a separate later decision. The account names below
are domain data taken verbatim from that adopted Arabic draft, not
UI copy.

Deferred by decision — deliberately NOT in the template:

- Inventory and COGS accounts: only after an inventory valuation
  policy exists (manager decision 3).
- FX gain/loss: no FX rates and no reporting currency (decision 5).

Accounts 2000 (suppliers) and 5000 (operating expenses) ARE in the
template, but posting into them stays disabled as a behaviour:
2000 activates only when an approved obligation event exists (none
does in the current system), and 5000 stays disabled until the
expense source path is expanded (separate decision).

Phase-2 mechanism decision (posting service, 3A-964): the disabled
set is a service-side rule — ``POSTING_DISABLED_CODES`` below —
NOT a schema flag. The phase-1 schema implements design section 2
field-for-field and stays untouched; the disabled state is a
property of the fixed template's account meanings, not per-business
data; and activating a code is an approved, reviewed change (the
PR that adds the account's first approved source event removes the
code from the set in the same change), never a runtime toggle a
business could flip on itself.
"""
from __future__ import annotations

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import LedgerAccount

TEMPLATE_VERSION = "v1.0"

#: Template codes whose posting is disabled until an approved
#: source event exists for the account's meaning (see the module
#: docstring). Enforced by the posting service on every draft and
#: every posting; the rows themselves are seeded normally.
POSTING_DISABLED_CODES: frozenset[str] = frozenset({"2000", "5000"})

#: (code, name, account_type, normal_balance) — verbatim from the
#: adopted chart draft; every row is seeded with the single
#: build-fixed currency policy "transaction" (decision 5).
CHART_OF_ACCOUNTS_TEMPLATE: tuple[tuple[str, str, str, str], ...] = (
    ("1000", "النقدية / البنك", "asset", "debit"),
    ("1100", "العملاء (ذمم مدينة)", "asset", "debit"),
    ("1150", "مقبوضات غير موزعة / حساب وسيط", "asset", "debit"),
    ("2000", "الموردون (ذمم دائنة)", "liability", "credit"),
    ("2100", "ضريبة مستحقة", "liability", "credit"),
    ("3000", "رأس المال / حقوق المالك", "equity", "credit"),
    ("4000", "إيراد المبيعات", "revenue", "credit"),
    ("4100", "مرتجعات ومخصومات المبيعات", "contra_revenue", "debit"),
    ("5000", "مصروفات تشغيلية", "expense", "debit"),
)


def seed_chart_of_accounts(
    session: Session, *, business_id: UUID
) -> list[LedgerAccount]:
    """Create the business's template accounts that do not exist yet.

    Idempotent: existing rows (matched by code within the business)
    are left untouched — a re-run never duplicates a code and never
    rewrites a name or type the business may already rely on. The
    caller owns the transaction; this only flushes.
    """
    existing = {
        account.code: account
        for account in session.scalars(
            select(LedgerAccount).where(LedgerAccount.business_id == business_id)
        )
    }
    seeded: list[LedgerAccount] = []
    for code, name, account_type, normal_balance in CHART_OF_ACCOUNTS_TEMPLATE:
        account = existing.get(code)
        if account is None:
            account = LedgerAccount(
                business_id=business_id,
                code=code,
                name=name,
                account_type=account_type,
                normal_balance=normal_balance,
                currency_policy="transaction",
            )
            session.add(account)
        seeded.append(account)
    session.flush()
    return seeded
