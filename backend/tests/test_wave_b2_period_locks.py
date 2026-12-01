"""Wave B batch 2 (manager decision #251): ledger gap LEDG-028 —
period locks.

A lock freezes one calendar month for one business: while the row
exists, the posting guard refuses any posting — and any reversal —
dated inside the period (a designed ``LedgerPeriodLockedError``,
mapped to 422 by the API), so a reviewed trial balance can never
be rewritten by a late entry. Unlocking is owner-only (decision
#251 (د)) and deletes the lock row; the lock / unlock audit events
carry the history.

Split of proof, stated honestly: the public API has no backdating
path (invoice issuance, receipts and allocations are all dated
today), so the guard itself is proven at the service layer with
explicit entry dates, and the HTTP tests prove the lock / unlock
endpoints (owner-only, designed statuses, no lock row on a denied
attempt).
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app import core_features_api
from app.ledger_period_locks import (
    LedgerPeriodLockedError,
    is_period_locked,
    lock_period,
    parse_period,
    unlock_period,
)
from app.ledger_posting import (
    PostingLine,
    create_draft_entry,
    post_draft_entry,
    post_entry,
    reverse_entry,
)
from app.ledger_settings import LEDGER_ENABLED_KEY
from app.main import app
from app.models import (
    AuditEvent,
    Base,
    Business,
    BusinessMembership,
    BusinessSetting,
    LedgerPeriodLock,
    MembershipRole,
)
from app.security import AuthenticatedPrincipal

OWNER = AuthenticatedPrincipal(subject="wave-b2-owner")
STAFF = AuthenticatedPrincipal(subject="wave-b2-staff")

NOV_15 = date(2026, 11, 15)
NOV_20 = date(2026, 11, 20)
DEC_05 = date(2026, 12, 5)


@pytest.fixture()
def engine():
    eng = create_engine(
        "sqlite+pysqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(eng)
    yield eng
    eng.dispose()


def _workspace(session: Session, name: str) -> Business:
    business = Business(name=name, currency_code="EGP")
    session.add(business)
    session.flush()
    session.add(BusinessMembership(
        business_id=business.id, user_subject=OWNER.subject,
        role=MembershipRole.OWNER,
    ))
    session.add(BusinessMembership(
        business_id=business.id, user_subject=STAFF.subject,
        role=MembershipRole.STAFF,
    ))
    session.add(BusinessSetting(
        business_id=business.id, setting_key=LEDGER_ENABLED_KEY,
        setting_value="true",
    ))
    session.flush()
    return business


def _lines() -> list[PostingLine]:
    return [
        PostingLine(account_code="1100", debit_amount=Decimal("100.00"),
                    credit_amount=Decimal("0.00")),
        PostingLine(account_code="4000", debit_amount=Decimal("0.00"),
                    credit_amount=Decimal("100.00")),
    ]


def _posted(session: Session, business: Business, entry_date: date, *, key: str) -> object:
    return post_entry(
        session, business_id=business.id, lines=_lines(),
        entry_date=entry_date, currency_code="EGP",
        source_event=key, idempotency_key=key,
        actor_subject=OWNER.subject,
    )


def _locks(session: Session, business_id) -> list[LedgerPeriodLock]:
    return list(session.scalars(select(LedgerPeriodLock).where(
        LedgerPeriodLock.business_id == business_id,
    )))


def _audit(session: Session, business_id, action: str) -> list[AuditEvent]:
    return list(session.scalars(select(AuditEvent).where(
        AuditEvent.business_id == business_id,
        AuditEvent.action == action,
    )))


# --- LEDG-028: the guard -----------------------------------------------------


def test_locked_period_refuses_posting_and_unlock_reopens_it(engine):
    with Session(engine) as session:
        business = _workspace(session, "B2 Lock Shop")
        # A draft dated in November may still be CREATED while locked
        # (drafts are not postings) — the refusal is at posting time.
        draft = create_draft_entry(
            session, business_id=business.id, lines=_lines(),
            entry_date=NOV_15, currency_code="EGP",
            source_event="b2-draft", idempotency_key="b2-draft",
        )
        lock_period(session, business_id=business.id, period=NOV_15,
                    actor_subject=OWNER.subject)
        session.flush()

        assert is_period_locked(session, business_id=business.id, entry_date=NOV_15)
        with pytest.raises(LedgerPeriodLockedError, match="2026-11 is locked"):
            post_draft_entry(session, business_id=business.id, entry_id=draft.id)
        # Nothing was written by the refused attempt: the draft is
        # still a draft, and no audit row exists (no rollback — the
        # lock itself is uncommitted state in this session).
        assert draft.status == "draft"
        assert _audit(session, business.id, "ledger_entry.posted") == []

        unlock_period(session, business_id=business.id, period=NOV_15,
                      actor_subject=OWNER.subject)
        session.flush()
        assert not is_period_locked(session, business_id=business.id, entry_date=NOV_15)
        posted = post_draft_entry(session, business_id=business.id, entry_id=draft.id)
        session.commit()
        assert posted.status == "posted"
        assert len(_audit(session, business.id, "ledger_period.locked")) == 1
        assert len(_audit(session, business.id, "ledger_period.unlocked")) == 1


def test_lock_is_per_business_and_per_period(engine):
    with Session(engine) as session:
        shop_a = _workspace(session, "B2 Shop A")
        shop_b = _workspace(session, "B2 Shop B")
        lock_period(session, business_id=shop_a.id, period=NOV_15,
                    actor_subject=OWNER.subject)
        session.flush()

        # Business B posts into November freely; business A posts
        # into December freely; only A's November is frozen.
        _posted(session, shop_b, NOV_15, key="b2-b-nov")
        _posted(session, shop_a, DEC_05, key="b2-a-dec")
        session.commit()
        with pytest.raises(LedgerPeriodLockedError):
            _posted(session, shop_a, NOV_20, key="b2-a-nov")
        session.rollback()


def test_lock_is_idempotent_and_unlock_requires_a_lock(engine):
    with Session(engine) as session:
        business = _workspace(session, "B2 Idempotent Shop")
        first = lock_period(session, business_id=business.id, period=NOV_15,
                            actor_subject=OWNER.subject)
        second = lock_period(session, business_id=business.id, period=date(2026, 11, 30),
                             actor_subject=OWNER.subject)
        session.commit()
        assert second.id == first.id
        assert len(_locks(session, business.id)) == 1

        with pytest.raises(ValueError, match="is not locked"):
            unlock_period(session, business_id=business.id, period=DEC_05,
                          actor_subject=OWNER.subject)
        unlock_period(session, business_id=business.id, period=NOV_15,
                      actor_subject=OWNER.subject)
        session.flush()
        with pytest.raises(ValueError, match="is not locked"):
            unlock_period(session, business_id=business.id, period=NOV_15,
                          actor_subject=OWNER.subject)
        # No rollback here: the refused unlocks wrote nothing, and a
        # rollback would resurrect the just-deleted lock row.
        assert _locks(session, business.id) == []


def test_reversal_into_a_locked_period_is_refused(engine):
    with Session(engine) as session:
        business = _workspace(session, "B2 Reversal Shop")
        entry = _posted(session, business, NOV_15, key="b2-rev-orig")
        session.commit()
        lock_period(session, business_id=business.id, period=NOV_15,
                    actor_subject=OWNER.subject)
        session.flush()

        with pytest.raises(LedgerPeriodLockedError, match="2026-11 is locked"):
            reverse_entry(session, business_id=business.id, entry_id=entry.id,
                          entry_date=NOV_20, actor_subject=OWNER.subject)
        # The refused reversal wrote nothing, so no rollback.
        # A reversal dated in an OPEN period still works.
        reversal = reverse_entry(session, business_id=business.id, entry_id=entry.id,
                                 entry_date=DEC_05, actor_subject=OWNER.subject)
        session.commit()
        assert reversal.status == "posted"
        assert reversal.entry_date == DEC_05


def test_idempotent_replay_bypasses_the_guard(engine):
    with Session(engine) as session:
        business = _workspace(session, "B2 Replay Shop")
        entry = _posted(session, business, NOV_15, key="b2-replay")
        lock_period(session, business_id=business.id, period=NOV_15,
                    actor_subject=OWNER.subject)
        session.flush()

        # Replaying the already-posted entry returns it unchanged —
        # the guard runs after the replay return, like the ledger
        # switch check, so a lock never breaks a replay.
        replayed = post_draft_entry(session, business_id=business.id, entry_id=entry.id)
        assert replayed.id == entry.id
        assert replayed.status == "posted"


def test_parse_period_rejects_non_month_labels():
    assert parse_period("2026-11") == date(2026, 11, 1)
    for bad in ("2026-13", "2026-1", "2026-11-01", "", "Nov 2026", "2026/11"):
        with pytest.raises(ValueError, match="YYYY-MM"):
            parse_period(bad)


# --- LEDG-028: the endpoints -------------------------------------------------


@pytest.fixture()
def http_env():
    engine = create_engine(
        "sqlite+pysqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    subject = {"value": OWNER.subject}
    previous_factory = getattr(app.state, "session_factory", None)
    previous_resolver = getattr(app.state, "principal_resolver", None)
    app.state.session_factory = factory
    app.state.principal_resolver = lambda request: AuthenticatedPrincipal(subject["value"])
    previous_delete = core_features_api._delete_identity_user
    core_features_api._delete_identity_user = lambda _uid: None
    try:
        client = TestClient(app, raise_server_exceptions=False)
        created = client.post("/api/v1/businesses", json={"name": "B2 HTTP Co", "currency_code": "EGP"})
        assert created.status_code == 201, created.text
        business_id = created.json()["id"]
        with factory() as session:
            session.add(BusinessMembership(
                business_id=UUID(business_id), user_subject=STAFF.subject,
                role=MembershipRole.STAFF,
            ))
            session.add(BusinessSetting(
                business_id=UUID(business_id), setting_key=LEDGER_ENABLED_KEY,
                setting_value="true",
            ))
            session.commit()
        yield {"client": client, "business_id": business_id, "subject": subject, "factory": factory}
    finally:
        if previous_factory is None:
            if hasattr(app.state, "session_factory"):
                del app.state.session_factory
        else:
            app.state.session_factory = previous_factory
        if previous_resolver is None:
            if hasattr(app.state, "principal_resolver"):
                del app.state.principal_resolver
        else:
            app.state.principal_resolver = previous_resolver
        core_features_api._delete_identity_user = previous_delete
        engine.dispose()


def test_lock_unlock_endpoints_are_owner_only(http_env):
    client, business_id, subject, factory = (
        http_env["client"], http_env["business_id"], http_env["subject"], http_env["factory"]
    )
    base = f"/api/v1/businesses/{business_id}/ledger/period-locks"

    subject["value"] = OWNER.subject
    locked = client.post(base, json={"period": "2026-11"})
    assert locked.status_code == 201, locked.text
    assert locked.json()["period"] == "2026-11"
    assert locked.json()["locked_by_subject"] == OWNER.subject
    with factory() as session:
        assert len(_locks(session, UUID(business_id))) == 1

    # Staff may neither lock nor unlock — and the denied attempts
    # leave no lock row behind (lock) and take none away (unlock).
    subject["value"] = STAFF.subject
    denied_lock = client.post(base, json={"period": "2026-12"})
    assert denied_lock.status_code == 403, denied_lock.text
    denied_unlock = client.delete(f"{base}/2026-11")
    assert denied_unlock.status_code == 403, denied_unlock.text
    with factory() as session:
        locks = _locks(session, UUID(business_id))
        assert [lock.period_start for lock in locks] == [date(2026, 11, 1)]

    # A non-owner subject is not a member at all: 403 as well.
    subject["value"] = "wave-b2-loner"
    assert client.post(base, json={"period": "2026-12"}).status_code == 403
    assert client.delete(f"{base}/2026-11").status_code == 403

    subject["value"] = OWNER.subject
    unlocked = client.delete(f"{base}/2026-11")
    assert unlocked.status_code == 200, unlocked.text
    assert unlocked.json() == {
        "business_id": business_id, "period": "2026-11", "unlocked": True,
    }
    with factory() as session:
        assert _locks(session, UUID(business_id)) == []
        assert len(_audit(session, UUID(business_id), "ledger_period.locked")) == 1
        assert len(_audit(session, UUID(business_id), "ledger_period.unlocked")) == 1

    # Unlocking again, and locking a malformed label, are designed 422s.
    assert client.delete(f"{base}/2026-11").status_code == 422
    bad = client.post(base, json={"period": "2026-13"})
    assert bad.status_code == 422, bad.text
