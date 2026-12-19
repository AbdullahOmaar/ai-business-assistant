"""C1 phase 2 (3A-964): ledger posting service tests.

Phase 2 is the service layer only — no API routes, no event hooks
— so these tests drive ``app.ledger_posting`` directly against the
invariants of ``docs/ACCOUNTING_LEDGER_DESIGN.md`` sections 5–6:

- the ``ledger.enabled`` switch (default OFF) refuses new postings
  with a designed error, while drafts/voids and idempotent replays
  of already-posted entries still work;
- balance is enforced per entry in exact Decimal (unbalanced,
  zero-total, float, over-precision and one-sided violations are
  rejected, and a failed posting leaves no partial rows);
- idempotency by key AND by source event: identical replay returns
  the existing entry, conflicting reuse is rejected;
- posted entries are immutable through the service: no void, no
  re-post transition, correction only by reversal; reversal swaps
  the lines, links ``reversal_of_entry_id``, marks the original
  reversed, and cannot be duplicated;
- posting-disabled template accounts 2000/5000 are rejected;
- accounts resolve strictly inside the entry's business
  (cross-business isolation) and entry numbers are sequential
  per business;
- posting / reversal / void write AuditEvent rows.

The DB is a local SQLite file with foreign keys enforced; CI's
disposable PostgreSQL exercises the same service against the real
constraints through the migrations.
"""
from __future__ import annotations

import os
import tempfile
from datetime import date
from decimal import Decimal
from uuid import UUID

import pytest
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import Session, sessionmaker

from app.ledger_posting import (
    LedgerConflictError,
    LedgerError,
    LedgerNotEnabledError,
    PostingLine,
    create_draft_entry,
    post_draft_entry,
    post_entry,
    reverse_entry,
    void_entry,
)
from app.ledger_settings import LEDGER_ENABLED_KEY, ledger_enabled
from app.ledger_template import seed_chart_of_accounts
from app.models import (
    AuditEvent,
    Base,
    Business,
    BusinessSetting,
    JournalEntry,
    JournalLine,
    LedgerAccount,
    LedgerPeriodLock,
    PlatformPlan,
    PlatformPlanAssignment,
    PlatformPlanFeature,
    PlatformTenantFeatureOverride,
)

_TMP = tempfile.mkdtemp(prefix="aiba-ledger-posting-test-")
_ENGINE = create_engine(f"sqlite:///{os.path.join(_TMP, 'ledger_posting.db')}")


@event.listens_for(_ENGINE, "connect")
def _foreign_keys_on(dbapi_connection, _record) -> None:
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.close()


Base.metadata.create_all(
    _ENGINE,
    tables=[
        Business.__table__,
        BusinessSetting.__table__,
        AuditEvent.__table__,
        LedgerAccount.__table__,
        JournalEntry.__table__,
        JournalLine.__table__,
        # Wave B batch 2 (LEDG-028): the posting guard queries the
        # lock table on every posting, so it is part of this
        # fixture's table set.
        LedgerPeriodLock.__table__,
        # The feature resolver now reads the tenant override and current
        # plan assignment tables even when no plan is assigned. Keep the
        # focused SQLite fixture aligned with those read dependencies.
        PlatformPlan.__table__,
        PlatformPlanFeature.__table__,
        PlatformPlanAssignment.__table__,
        PlatformTenantFeatureOverride.__table__,
    ],
)
_Session = sessionmaker(bind=_ENGINE)

DAY = date(2026, 1, 15)
ACTOR = "firebase:test-project:owner-1"


@pytest.fixture()
def session():
    db = _Session()
    try:
        yield db
    finally:
        db.rollback()
        db.query(JournalLine).delete()
        # Reversal entries reference their originals with a RESTRICT
        # self-FK, so they must be deleted before the originals.
        db.query(JournalEntry).filter(
            JournalEntry.reversal_of_entry_id.isnot(None)
        ).delete()
        db.query(JournalEntry).delete()
        for model in (AuditEvent, LedgerAccount, LedgerPeriodLock, BusinessSetting, Business):
            db.query(model).delete()
        db.commit()
        db.close()


def _business(session: Session, name: str, *, enabled: bool = True) -> Business:
    business = Business(name=name, currency_code="EGP")
    session.add(business)
    session.flush()
    if enabled:
        session.add(BusinessSetting(
            business_id=business.id,
            setting_key=LEDGER_ENABLED_KEY,
            setting_value="true",
        ))
        session.flush()
    # Commit the fixture rows: several tests roll back mid-test to
    # discard a refused posting, and the business must survive that.
    session.commit()
    return business


def _sale_lines(amount: str = "100.00") -> list[PostingLine]:
    return [
        PostingLine(account_code="1100", debit_amount=Decimal(amount)),
        PostingLine(account_code="4000", credit_amount=Decimal(amount)),
    ]


def _post_sale(session: Session, business_id: UUID, **overrides) -> JournalEntry:
    values = {
        "business_id": business_id,
        "lines": _sale_lines(),
        "entry_date": DAY,
        "currency_code": "EGP",
        "actor_subject": ACTOR,
    }
    values.update(overrides)
    entry = post_entry(session, **values)
    session.commit()
    return entry


def _lines_of(session: Session, entry: JournalEntry) -> list[JournalLine]:
    return list(session.scalars(
        select(JournalLine)
        .where(JournalLine.journal_entry_id == entry.id)
        .order_by(JournalLine.line_number)
    ))


def _audits(session: Session, business_id: UUID) -> list[AuditEvent]:
    return list(session.scalars(
        select(AuditEvent)
        .where(AuditEvent.business_id == business_id)
        .order_by(AuditEvent.created_at, AuditEvent.action)
    ))


# --- the activation switch -------------------------------------------------


def test_switch_defaults_off_and_refuses_posting(session) -> None:
    business = _business(session, "Ledger A", enabled=False)
    assert ledger_enabled(session, business_id=business.id) is False
    with pytest.raises(LedgerNotEnabledError):
        post_entry(
            session, business_id=business.id, lines=_sale_lines(),
            entry_date=DAY, currency_code="EGP",
        )
    session.rollback()
    assert session.query(JournalEntry).count() == 0


def test_draft_and_void_stay_available_while_switch_off(session) -> None:
    business = _business(session, "Ledger A", enabled=False)
    draft = create_draft_entry(
        session, business_id=business.id, lines=_sale_lines(),
        entry_date=DAY, currency_code="EGP",
    )
    session.commit()
    assert draft.status == "draft"
    with pytest.raises(LedgerNotEnabledError):
        post_draft_entry(session, business_id=business.id, entry_id=draft.id)
    session.rollback()
    voided = void_entry(session, business_id=business.id, entry_id=draft.id)
    session.commit()
    assert voided.status == "void"


# --- posting + balance --------------------------------------------------------


def test_post_entry_posts_balanced_entry_and_audits(session) -> None:
    business = _business(session, "Ledger A")
    entry = _post_sale(
        session, business.id, source_type="invoice", source_event="invoice:42",
        idempotency_key="post-invoice-42",
    )
    assert entry.status == "posted"
    assert entry.posted_at is not None
    assert entry.entry_number == 1
    lines = _lines_of(session, entry)
    assert [(line.debit_amount, line.credit_amount) for line in lines] == [
        (Decimal("100.00"), Decimal(0)),
        (Decimal(0), Decimal("100.00")),
    ]
    assert all(line.currency_code == "EGP" for line in lines)
    audits = _audits(session, business.id)
    assert [audit.action for audit in audits] == ["ledger_entry.posted"]
    assert audits[0].target_type == "journal_entry"
    assert audits[0].target_id == str(entry.id)
    assert audits[0].actor_subject == ACTOR


def test_unbalanced_entry_is_rejected_without_partial_rows(session) -> None:
    business = _business(session, "Ledger A")
    lines = [
        PostingLine(account_code="1100", debit_amount=Decimal("100.00")),
        PostingLine(account_code="4000", credit_amount=Decimal("90.00")),
    ]
    with pytest.raises(LedgerError):
        post_entry(
            session, business_id=business.id, lines=lines,
            entry_date=DAY, currency_code="EGP",
        )
    session.rollback()
    assert session.query(JournalEntry).count() == 0
    assert session.query(JournalLine).count() == 0


def test_draft_may_be_unbalanced_but_cannot_post_until_balanced(session) -> None:
    business = _business(session, "Ledger A")
    lines = [
        PostingLine(account_code="1100", debit_amount=Decimal("100.00")),
        PostingLine(account_code="4000", credit_amount=Decimal("90.00")),
    ]
    draft = create_draft_entry(
        session, business_id=business.id, lines=lines,
        entry_date=DAY, currency_code="EGP",
    )
    session.commit()
    assert draft.status == "draft"
    with pytest.raises(LedgerError):
        post_draft_entry(session, business_id=business.id, entry_id=draft.id)
    session.rollback()
    assert draft.status == "draft"


def test_bad_amounts_and_line_shapes_are_rejected(session) -> None:
    business = _business(session, "Ledger A")
    bad_line_sets = [
        # both sides positive
        [PostingLine(account_code="1100", debit_amount=Decimal(5),
                     credit_amount=Decimal(5)),
         PostingLine(account_code="4000", credit_amount=Decimal(5))],
        # zero line
        [PostingLine(account_code="1100"),
         PostingLine(account_code="4000", credit_amount=Decimal(5))],
        # negative amount
        [PostingLine(account_code="1100", debit_amount=Decimal(-5)),
         PostingLine(account_code="4000", credit_amount=Decimal(5))],
        # binary float is never accepted
        [PostingLine(account_code="1100", debit_amount=1.5),
         PostingLine(account_code="4000", credit_amount=Decimal("1.50"))],
        # more than two decimal places
        [PostingLine(account_code="1100", debit_amount=Decimal("1.005")),
         PostingLine(account_code="4000", credit_amount=Decimal("1.005"))],
        # a single line can never be an entry
        [PostingLine(account_code="1100", debit_amount=Decimal(5))],
    ]
    for lines in bad_line_sets:
        with pytest.raises(LedgerError):
            post_entry(
                session, business_id=business.id, lines=lines,
                entry_date=DAY, currency_code="EGP",
            )
        session.rollback()
    assert session.query(JournalEntry).count() == 0


def test_unknown_and_inactive_accounts_are_rejected(session) -> None:
    business = _business(session, "Ledger A")
    with pytest.raises(LedgerError):
        post_entry(
            session, business_id=business.id,
            lines=[PostingLine(account_code="9999", debit_amount=Decimal(5)),
                   PostingLine(account_code="4000", credit_amount=Decimal(5))],
            entry_date=DAY, currency_code="EGP",
        )
    session.rollback()
    seed_chart_of_accounts(session, business_id=business.id)
    cash = session.scalars(
        select(LedgerAccount).where(
            LedgerAccount.business_id == business.id,
            LedgerAccount.code == "1100",
        )
    ).one()
    cash.is_active = False
    session.commit()
    with pytest.raises(LedgerError):
        _post_sale(session, business.id)
    session.rollback()


# --- posting-disabled accounts -----------------------------------------------


@pytest.mark.parametrize("code", ["2000", "5000"])
def test_posting_disabled_accounts_are_rejected(session, code: str) -> None:
    business = _business(session, "Ledger A")
    lines = [
        PostingLine(account_code=code, debit_amount=Decimal("50.00")),
        PostingLine(account_code="1000", credit_amount=Decimal("50.00")),
    ]
    with pytest.raises(LedgerError):
        post_entry(
            session, business_id=business.id, lines=lines,
            entry_date=DAY, currency_code="EGP",
        )
    session.rollback()
    # Drafts into a disabled account are rejected too: such a draft
    # could never post, so it must not be creatable either.
    with pytest.raises(LedgerError):
        create_draft_entry(
            session, business_id=business.id, lines=lines,
            entry_date=DAY, currency_code="EGP",
        )
    session.rollback()
    assert session.query(JournalEntry).count() == 0


# --- idempotency ---------------------------------------------------------------


def test_idempotent_replay_by_key_and_by_source_event(session) -> None:
    business = _business(session, "Ledger A")
    first = _post_sale(
        session, business.id, source_event="invoice:42",
        idempotency_key="post-invoice-42",
    )
    by_key = _post_sale(
        session, business.id, source_event="invoice:42",
        idempotency_key="post-invoice-42",
    )
    by_event_only = post_entry(
        session, business_id=business.id, lines=_sale_lines(),
        entry_date=DAY, currency_code="EGP", source_event="invoice:42",
        actor_subject=ACTOR,
    )
    session.commit()
    assert by_key.id == first.id
    assert by_event_only.id == first.id
    assert session.query(JournalEntry).count() == 1
    # The replays created nothing: exactly one posting audit row.
    assert [a.action for a in _audits(session, business.id)] == [
        "ledger_entry.posted"
    ]


def test_conflicting_reuse_of_a_key_is_rejected(session) -> None:
    business = _business(session, "Ledger A")
    _post_sale(session, business.id, idempotency_key="post-invoice-42")
    with pytest.raises(LedgerConflictError):
        post_entry(
            session, business_id=business.id, lines=_sale_lines("250.00"),
            entry_date=DAY, currency_code="EGP",
            idempotency_key="post-invoice-42",
        )
    session.rollback()
    assert session.query(JournalEntry).count() == 1


def test_idempotent_replay_still_returns_entry_after_switch_off(session) -> None:
    business = _business(session, "Ledger A")
    first = _post_sale(session, business.id, idempotency_key="post-invoice-42")
    setting = session.scalars(
        select(BusinessSetting).where(
            BusinessSetting.business_id == business.id,
            BusinessSetting.setting_key == LEDGER_ENABLED_KEY,
        )
    ).one()
    setting.setting_value = "false"
    session.commit()
    replay = post_entry(
        session, business_id=business.id, lines=_sale_lines(),
        entry_date=DAY, currency_code="EGP", idempotency_key="post-invoice-42",
    )
    assert replay.id == first.id
    assert session.query(JournalEntry).count() == 1


# --- state transitions, immutability, reversal ---------------------------------


def test_posted_entry_cannot_be_voided_or_reposted(session) -> None:
    business = _business(session, "Ledger A")
    entry = _post_sale(session, business.id)
    again = post_draft_entry(session, business_id=business.id, entry_id=entry.id)
    assert again.status == "posted"  # idempotent no-op, not an error
    with pytest.raises(LedgerError):
        void_entry(session, business_id=business.id, entry_id=entry.id)
    session.rollback()
    assert entry.status == "posted"


def test_void_only_applies_to_drafts_and_audits(session) -> None:
    business = _business(session, "Ledger A")
    draft = create_draft_entry(
        session, business_id=business.id, lines=_sale_lines(),
        entry_date=DAY, currency_code="EGP", actor_subject=ACTOR,
    )
    session.commit()
    voided = void_entry(
        session, business_id=business.id, entry_id=draft.id,
        actor_subject=ACTOR,
    )
    session.commit()
    assert voided.status == "void"
    with pytest.raises(LedgerError):
        void_entry(session, business_id=business.id, entry_id=draft.id)
    session.rollback()
    with pytest.raises(LedgerError):
        post_draft_entry(session, business_id=business.id, entry_id=draft.id)
    session.rollback()
    assert [a.action for a in _audits(session, business.id)] == [
        "ledger_entry.voided"
    ]


def test_reversal_swaps_lines_links_and_marks_original(session) -> None:
    business = _business(session, "Ledger A")
    original = _post_sale(session, business.id, source_event="invoice:42")
    reversal = reverse_entry(
        session, business_id=business.id, entry_id=original.id,
        entry_date=DAY, actor_subject=ACTOR,
    )
    session.commit()
    assert reversal.status == "posted"
    assert reversal.reversal_of_entry_id == original.id
    assert reversal.entry_number == original.entry_number + 1
    assert original.status == "reversed"
    original_lines = _lines_of(session, original)
    reversal_lines = _lines_of(session, reversal)
    assert len(reversal_lines) == len(original_lines)
    for source, mirror in zip(original_lines, reversal_lines, strict=True):
        assert mirror.account_id == source.account_id
        assert mirror.debit_amount == source.credit_amount
        assert mirror.credit_amount == source.debit_amount
    actions = [a.action for a in _audits(session, business.id)]
    assert actions.count("ledger_entry.posted") == 2  # original + reversal
    assert actions.count("ledger_entry.reversed") == 1


def test_reversal_is_idempotent_and_drafts_cannot_reverse(session) -> None:
    business = _business(session, "Ledger A")
    original = _post_sale(session, business.id)
    first = reverse_entry(
        session, business_id=business.id, entry_id=original.id, entry_date=DAY,
    )
    session.commit()
    second = reverse_entry(
        session, business_id=business.id, entry_id=original.id, entry_date=DAY,
    )
    assert second.id == first.id
    assert session.query(JournalEntry).count() == 2
    draft = create_draft_entry(
        session, business_id=business.id, lines=_sale_lines(),
        entry_date=DAY, currency_code="EGP",
    )
    session.commit()
    with pytest.raises(LedgerError):
        reverse_entry(session, business_id=business.id, entry_id=draft.id)
    session.rollback()


# --- tenant isolation + numbering -----------------------------------------------


def test_cross_business_isolation(session) -> None:
    a = _business(session, "Ledger A")
    b = _business(session, "Ledger B")
    entry_a = _post_sale(session, a.id, idempotency_key="shared-key")
    # The same idempotency key in another business is a different entry.
    entry_b = _post_sale(session, b.id, idempotency_key="shared-key")
    assert entry_b.id != entry_a.id
    # Lines always resolve to the posting business's own accounts.
    account_ids_a = {
        account.id for account in session.scalars(
            select(LedgerAccount).where(LedgerAccount.business_id == a.id)
        )
    }
    assert all(
        line.account_id in account_ids_a for line in _lines_of(session, entry_a)
    )
    # Entry operations are business-scoped: B cannot touch A's entry.
    for operation in (post_draft_entry, void_entry, reverse_entry):
        with pytest.raises(LedgerError):
            operation(session, business_id=b.id, entry_id=entry_a.id)
        session.rollback()


def test_entry_numbers_are_sequential_per_business(session) -> None:
    a = _business(session, "Ledger A")
    b = _business(session, "Ledger B")
    numbers_a = [
        _post_sale(session, a.id, source_event=f"invoice:{n}").entry_number
        for n in (1, 2, 3)
    ]
    assert numbers_a == [1, 2, 3]
    assert _post_sale(session, b.id).entry_number == 1
    # Drafts consume numbers from the same per-business sequence.
    draft = create_draft_entry(
        session, business_id=a.id, lines=_sale_lines(),
        entry_date=DAY, currency_code="EGP",
    )
    session.commit()
    assert draft.entry_number == 4


def test_posting_ensures_the_chart_exists(session) -> None:
    business = _business(session, "Ledger A")
    assert session.query(LedgerAccount).count() == 0
    _post_sale(session, business.id)
    assert session.query(LedgerAccount).filter_by(
        business_id=business.id
    ).count() == 9
