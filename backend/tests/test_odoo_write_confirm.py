"""Odoo write confirmation tests (Phase 3 task 3C-2, B6 pattern).

Coverage for the governed write path against a fake in-memory
Odoo with ``write_date`` tracking: per-capability gates at
propose time, payload validation, second-approval rules (owner,
second person), expiry, execution claims, idempotent replay
(same proposal never writes twice), conflict detection (the row
moved in Odoo since the proposal), key-off between approval and
execution, cross-business isolation, and one audit event per
executed write with the approver as actor.
"""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.models import (
    AuditEvent,
    Base,
    Business,
    BusinessMembership,
    BusinessSetting,
    OdooWriteProposal,
)
from app.models.base import MembershipRole
from app.odoo_client import ScanReport
from app.odoo_service import OdooLinkDisabledError
from app.odoo_settings import (
    CAPABILITY_INVOICE_CREATE,
    CAPABILITY_PARTNER_CREATE,
    CAPABILITY_PARTNER_UPDATE,
)
from app.odoo_write import (
    OdooWriteConflictError,
    OdooWriteDisabledError,
    OdooWriteError,
    OdooWriteProposalError,
    approve_proposal,
    derived_status,
    execute_proposal,
    get_proposal,
    propose_write,
    reject_proposal,
)

OWNER = "owner-1"
STAFF = "staff-1"
OUTSIDER = "outsider-1"

_WRITE_KEYS = {
    "odoo.write.partner.create": "true",
    "odoo.write.partner.update": "true",
    "odoo.write.invoice.create": "true",
}


# ---------------------------------------------------------------------------
# Fake in-memory Odoo (write-capable, with write_date tracking)
# ---------------------------------------------------------------------------


class FakeConfirmOdoo:
    """In-memory Odoo serving handshake + read + create/write.

    Every row carries a ``write_date`` that moves on every write
    (and on ``touch``, which simulates an external actor changing
    the row outside Hasso). Mirrors the real server's shapes:
    ``read`` returns many2one values as ``[id, name]``; a created
    move is a draft; an unset char field reads back as ``False``.
    """

    def __init__(self):
        self.partners: dict[int, dict] = {}
        self.moves: dict[int, dict] = {}
        self.next_id = 100
        self._clock = 0
        self.log: list = []

    def _stamp(self) -> str:
        self._clock += 1
        return f"2026-11-30 10:00:{self._clock:02d}"

    def touch(self, odoo_id: int, **fields: str) -> None:
        """External mutation: change the row and move write_date,
        exactly as another Odoo user would."""
        self.partners[odoo_id].update(fields)
        self.partners[odoo_id]["write_date"] = self._stamp()

    def handshake(self, contract=None):
        self.log.append(("handshake",))
        assert contract is not None and set(contract) == {
            "res.partner",
            "account.move",
            "account.move.line",
        }
        return ScanReport(
            instance_url="http://odoo.example:8069",
            database="confirm1",
            server_version="19.0-20261129",
            contract_version="test",
            scanned_at=datetime.now(UTC).isoformat(),
            models={},
            deviations=(),
        )

    @property
    def _config(self):
        return SimpleNamespace(
            base_url="http://odoo.example:8069", database="confirm1"
        )

    def execute_kw(self, model, method, args, kwargs):
        self.log.append((model, method))
        table = {"res.partner": self.partners, "account.move": self.moves}[model]
        if method == "read":
            ids = args[0]
            fields = kwargs.get("fields") or []
            return [
                {k: v for k, v in table[row_id].items() if k in fields or k == "id"}
                for row_id in ids
                if row_id in table
            ]
        if method == "search_count":
            return len(table)
        raise AssertionError(f"unexpected read call: {model}.{method}")

    def execute_write(self, model, method, args=None, kwargs=None):
        self.log.append(("write", model, method))
        if model == "res.partner" and method == "create":
            vals = dict(args[0])
            new_id = self.next_id
            self.next_id += 1
            row = {
                "id": new_id,
                "company_id": [1, "YourCompany"],
                "active": True,
                "write_date": self._stamp(),
            }
            row.update(vals)
            self.partners[new_id] = row
            return new_id
        if model == "res.partner" and method == "write":
            ids, vals = args
            for row_id in ids:
                self.partners[row_id].update(vals)
                self.partners[row_id]["write_date"] = self._stamp()
            return True
        if model == "account.move" and method == "create":
            vals = dict(args[0])
            new_id = self.next_id
            self.next_id += 1
            row = {"id": new_id, "state": "draft"}
            row.update(vals)
            partner_id = row.get("partner_id")
            if isinstance(partner_id, int):
                row["partner_id"] = [partner_id, "Partner"]
            self.moves[new_id] = row
            return new_id
        raise AssertionError(f"unexpected write call: {model}.{method}")


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


def _make_session(tmp_path: Path):
    engine = create_engine(f"sqlite:///{tmp_path}/odoo-confirm.db")
    Base.metadata.create_all(
        engine,
        tables=[
            Business.__table__,
            BusinessSetting.__table__,
            BusinessMembership.__table__,
            AuditEvent.__table__,
            OdooWriteProposal.__table__,
        ],
    )
    return sessionmaker(bind=engine)()


def _business(session, name="B", **settings: str):
    business = Business(name=name, currency_code="USD")
    session.add(business)
    session.flush()
    base = {"odoo.link": "true", **_WRITE_KEYS}
    base.update(settings)
    for key, value in base.items():
        session.add(
            BusinessSetting(
                business_id=business.id, setting_key=key, setting_value=value
            )
        )
    for subject, role in ((OWNER, MembershipRole.OWNER), (STAFF, MembershipRole.STAFF)):
        session.add(
            BusinessMembership(
                business_id=business.id, user_subject=subject, role=role
            )
        )
    session.flush()
    return business


def _set_key(session, business_id: UUID, key: str, value: str) -> None:
    row = session.scalar(
        select(BusinessSetting).where(
            BusinessSetting.business_id == business_id,
            BusinessSetting.setting_key == key,
        )
    )
    if row is None:
        session.add(
            BusinessSetting(
                business_id=business_id, setting_key=key, setting_value=value
            )
        )
    else:
        row.setting_value = value
    session.flush()


def _audit_events(session, business_id):
    return list(
        session.scalars(
            select(AuditEvent)
            .where(AuditEvent.business_id == business_id)
            .order_by(AuditEvent.created_at)
        )
    )


def _write_calls(fake: FakeConfirmOdoo) -> list:
    return [entry for entry in fake.log if entry[0] == "write"]


def _propose_create(session, business_id, *, name="Acme"):
    return propose_write(
        session,
        business_id=business_id,
        capability=CAPABILITY_PARTNER_CREATE,
        payload={"name": name, "email": "acme@example.test"},
        requester_subject=STAFF,
    )


def _approve(session, business_id, proposal_id):
    approve_proposal(
        session,
        business_id=business_id,
        proposal_id=proposal_id,
        approver_subject=OWNER,
    )


# ---------------------------------------------------------------------------
# Propose: gates + validation
# ---------------------------------------------------------------------------


def test_propose_requires_link_and_capability_key(tmp_path):
    session = _make_session(tmp_path)
    business = _business(session, **{"odoo.link": "false"})
    fake = FakeConfirmOdoo()
    with pytest.raises(OdooLinkDisabledError, match="odoo.link"):
        _propose_create(session, business.id)
    business2 = _business(
        session, name="B2", **{"odoo.write.partner.create": "false"}
    )
    with pytest.raises(OdooWriteDisabledError, match="odoo.partner.create"):
        _propose_create(session, business2.id)
    assert fake.log == []


def test_retired_spike_key_enables_nothing(tmp_path):
    session = _make_session(tmp_path)
    business = _business(
        session,
        **{
            "odoo.write": "true",
            "odoo.write.partner.create": "false",
            "odoo.write.partner.update": "false",
            "odoo.write.invoice.create": "false",
        },
    )
    with pytest.raises(OdooWriteDisabledError):
        _propose_create(session, business.id)


def test_propose_unknown_capability_refused(tmp_path):
    session = _make_session(tmp_path)
    business = _business(session)
    with pytest.raises(OdooWriteProposalError, match="unknown write capability"):
        propose_write(
            session,
            business_id=business.id,
            capability="odoo.partner.unlink",
            payload={},
            requester_subject=STAFF,
        )


def test_propose_validates_payload_before_storing(tmp_path):
    session = _make_session(tmp_path)
    business = _business(session)
    with pytest.raises(OdooWriteError, match="non-empty name"):
        propose_write(
            session,
            business_id=business.id,
            capability=CAPABILITY_PARTNER_CREATE,
            payload={"name": "  "},
            requester_subject=STAFF,
        )
    with pytest.raises(OdooWriteError, match="not writable"):
        propose_write(
            session,
            business_id=business.id,
            capability=CAPABILITY_PARTNER_UPDATE,
            payload={
                "odoo_id": 100,
                "fields": {"customer_rank": 5},
                "expected_write_date": "2026-11-30 10:00:00",
            },
            requester_subject=STAFF,
        )
    with pytest.raises(OdooWriteError, match="expected_write_date"):
        propose_write(
            session,
            business_id=business.id,
            capability=CAPABILITY_PARTNER_UPDATE,
            payload={"odoo_id": 100, "fields": {"city": "Giza"}},
            requester_subject=STAFF,
        )
    with pytest.raises(OdooWriteError, match="at least one line"):
        propose_write(
            session,
            business_id=business.id,
            capability=CAPABILITY_INVOICE_CREATE,
            payload={"partner_id": 100, "lines": []},
            requester_subject=STAFF,
        )
    assert session.scalars(select(OdooWriteProposal)).first() is None


def test_propose_stores_canonical_payload_and_hash(tmp_path):
    session = _make_session(tmp_path)
    business = _business(session)
    proposal_id = _propose_create(session, business.id, name="  Acme  ")
    proposal = get_proposal(session, business_id=business.id, proposal_id=proposal_id)
    assert proposal is not None
    assert proposal.payload == {"name": "Acme", "email": "acme@example.test"}
    assert proposal.status == "proposed"
    assert proposal.requester_subject == STAFF
    assert proposal.approver_subject is None
    assert proposal.expires_at > proposal.created_at
    from app.odoo_write import _payload_hash

    assert proposal.payload_hash == _payload_hash(proposal.payload)


def test_proposal_is_invisible_to_another_business(tmp_path):
    session = _make_session(tmp_path)
    business_a = _business(session, name="A")
    business_b = _business(session, name="B")
    proposal_id = _propose_create(session, business_a.id)
    assert get_proposal(session, business_id=business_b.id, proposal_id=proposal_id) is None
    with pytest.raises(OdooWriteProposalError, match="no such write proposal"):
        approve_proposal(
            session,
            business_id=business_b.id,
            proposal_id=proposal_id,
            approver_subject=OWNER,
        )


# ---------------------------------------------------------------------------
# Approve: second person, owner only, once, before expiry
# ---------------------------------------------------------------------------


def test_execute_without_approval_refused_with_no_odoo_call(tmp_path):
    session = _make_session(tmp_path)
    business = _business(session)
    fake = FakeConfirmOdoo()
    proposal_id = _propose_create(session, business.id)
    with pytest.raises(OdooWriteProposalError, match="cannot execute from status 'proposed'"):
        execute_proposal(session, business_id=business.id, proposal_id=proposal_id, client=fake)
    assert fake.log == []
    assert derived_status(
        get_proposal(session, business_id=business.id, proposal_id=proposal_id)
    ) == "proposed"


def test_approve_by_requester_refused_second_person(tmp_path):
    session = _make_session(tmp_path)
    business = _business(session)
    proposal_id = _propose_create(session, business.id)
    with pytest.raises(OdooWriteProposalError, match="different person"):
        approve_proposal(
            session,
            business_id=business.id,
            proposal_id=proposal_id,
            approver_subject=STAFF,
        )


def test_approve_by_staff_or_outsider_refused_owner_only(tmp_path):
    session = _make_session(tmp_path)
    business = _business(session)
    proposal_id = _propose_create(session, business.id)
    # STAFF is the requester here too; use a second staff member.
    session.add(
        BusinessMembership(
            business_id=business.id,
            user_subject="staff-2",
            role=MembershipRole.STAFF,
        )
    )
    session.flush()
    with pytest.raises(OdooWriteProposalError, match="only be approved by a business owner"):
        approve_proposal(
            session,
            business_id=business.id,
            proposal_id=proposal_id,
            approver_subject="staff-2",
        )
    with pytest.raises(OdooWriteProposalError, match="only be approved by a business owner"):
        approve_proposal(
            session,
            business_id=business.id,
            proposal_id=proposal_id,
            approver_subject=OUTSIDER,
        )


def test_approve_twice_refused(tmp_path):
    session = _make_session(tmp_path)
    business = _business(session)
    proposal_id = _propose_create(session, business.id)
    _approve(session, business.id, proposal_id)
    with pytest.raises(OdooWriteProposalError, match="cannot be approved from status 'approved'"):
        _approve(session, business.id, proposal_id)


def test_approve_after_expiry_refused(tmp_path):
    session = _make_session(tmp_path)
    business = _business(session)
    proposal_id = _propose_create(session, business.id)
    proposal = get_proposal(session, business_id=business.id, proposal_id=proposal_id)
    proposal.expires_at = datetime.now(UTC) - timedelta(minutes=1)
    session.flush()
    assert derived_status(proposal) == "expired"
    with pytest.raises(OdooWriteProposalError, match="cannot be approved from status 'expired'"):
        _approve(session, business.id, proposal_id)


def test_reject_by_requester_then_execute_refused(tmp_path):
    session = _make_session(tmp_path)
    business = _business(session)
    fake = FakeConfirmOdoo()
    proposal_id = _propose_create(session, business.id)
    reject_proposal(
        session,
        business_id=business.id,
        proposal_id=proposal_id,
        subject=STAFF,
    )
    assert derived_status(
        get_proposal(session, business_id=business.id, proposal_id=proposal_id)
    ) == "rejected"
    with pytest.raises(OdooWriteProposalError, match="cannot execute from status 'rejected'"):
        execute_proposal(session, business_id=business.id, proposal_id=proposal_id, client=fake)
    assert fake.log == []


def test_reject_by_outsider_refused(tmp_path):
    session = _make_session(tmp_path)
    business = _business(session)
    proposal_id = _propose_create(session, business.id)
    with pytest.raises(OdooWriteProposalError, match="only the requester or a business owner"):
        reject_proposal(
            session,
            business_id=business.id,
            proposal_id=proposal_id,
            subject=OUTSIDER,
        )


# ---------------------------------------------------------------------------
# Execute: write + audit + idempotent replay
# ---------------------------------------------------------------------------


def test_approved_execute_writes_and_audits_with_approver(tmp_path):
    session = _make_session(tmp_path)
    business = _business(session)
    fake = FakeConfirmOdoo()
    proposal_id = _propose_create(session, business.id)
    _approve(session, business.id, proposal_id)
    odoo_id = execute_proposal(
        session, business_id=business.id, proposal_id=proposal_id, client=fake
    )
    assert odoo_id == 100
    assert fake.partners[odoo_id]["name"] == "Acme"
    proposal = get_proposal(session, business_id=business.id, proposal_id=proposal_id)
    assert proposal.status == "executed"
    assert proposal.result_target_id == "100"
    assert proposal.result_target_type == "odoo.res.partner"
    events = _audit_events(session, business.id)
    assert len(events) == 1
    assert events[0].action == "odoo.partner.create"
    assert events[0].actor_subject == OWNER


def test_repeat_execute_returns_same_id_without_a_second_write(tmp_path):
    session = _make_session(tmp_path)
    business = _business(session)
    fake = FakeConfirmOdoo()
    proposal_id = _propose_create(session, business.id)
    _approve(session, business.id, proposal_id)
    first = execute_proposal(
        session, business_id=business.id, proposal_id=proposal_id, client=fake
    )
    writes_after_first = _write_calls(fake)
    second = execute_proposal(
        session, business_id=business.id, proposal_id=proposal_id, client=fake
    )
    assert second == first == 100
    assert _write_calls(fake) == writes_after_first
    assert len(fake.partners) == 1
    assert len(_audit_events(session, business.id)) == 1


def test_invoice_create_through_proposal_flow(tmp_path):
    session = _make_session(tmp_path)
    business = _business(session)
    fake = FakeConfirmOdoo()
    partner_id = _propose_create(session, business.id)
    _approve(session, business.id, partner_id)
    partner_odoo_id = execute_proposal(
        session, business_id=business.id, proposal_id=partner_id, client=fake
    )
    proposal_id = propose_write(
        session,
        business_id=business.id,
        capability=CAPABILITY_INVOICE_CREATE,
        payload={
            "partner_id": partner_odoo_id,
            "lines": [
                {"name": "Service", "quantity": "2", "price_unit": "150"},
            ],
            "ref": "3C2-SPIKE",
        },
        requester_subject=STAFF,
    )
    _approve(session, business.id, proposal_id)
    invoice_id = execute_proposal(
        session, business_id=business.id, proposal_id=proposal_id, client=fake
    )
    row = fake.moves[invoice_id]
    assert row["move_type"] == "out_invoice"
    assert row["state"] == "draft"
    assert row["ref"] == "3C2-SPIKE"
    events = _audit_events(session, business.id)
    assert [event.action for event in events] == [
        "odoo.partner.create",
        "odoo.invoice.create_draft",
    ]


# ---------------------------------------------------------------------------
# Conflict detection
# ---------------------------------------------------------------------------


def test_conflict_refused_and_approval_not_burned(tmp_path):
    session = _make_session(tmp_path)
    business = _business(session)
    fake = FakeConfirmOdoo()
    create_id = _propose_create(session, business.id)
    _approve(session, business.id, create_id)
    partner_id = execute_proposal(
        session, business_id=business.id, proposal_id=create_id, client=fake
    )
    write_date = fake.partners[partner_id]["write_date"]
    proposal_id = propose_write(
        session,
        business_id=business.id,
        capability=CAPABILITY_PARTNER_UPDATE,
        payload={
            "odoo_id": partner_id,
            "fields": {"city": "Alexandria"},
            "expected_write_date": write_date,
        },
        requester_subject=STAFF,
    )
    _approve(session, business.id, proposal_id)
    # An external actor changes the row outside Hasso.
    fake.touch(partner_id, city="Cairo")
    assert fake.partners[partner_id]["write_date"] != write_date
    writes_before = _write_calls(fake)
    with pytest.raises(OdooWriteConflictError, match="changed in Odoo since the proposal"):
        execute_proposal(
            session, business_id=business.id, proposal_id=proposal_id, client=fake
        )
    assert _write_calls(fake) == writes_before
    assert fake.partners[partner_id]["city"] == "Cairo"
    # The approval is NOT burned: the proposal is still approved.
    proposal = get_proposal(session, business_id=business.id, proposal_id=proposal_id)
    assert derived_status(proposal) == "approved"
    # Re-propose with the fresh state and it executes.
    fresh_id = propose_write(
        session,
        business_id=business.id,
        capability=CAPABILITY_PARTNER_UPDATE,
        payload={
            "odoo_id": partner_id,
            "fields": {"city": "Alexandria"},
            "expected_write_date": fake.partners[partner_id]["write_date"],
        },
        requester_subject=STAFF,
    )
    _approve(session, business.id, fresh_id)
    execute_proposal(
        session, business_id=business.id, proposal_id=fresh_id, client=fake
    )
    assert fake.partners[partner_id]["city"] == "Alexandria"


def test_execute_after_expiry_refused(tmp_path):
    session = _make_session(tmp_path)
    business = _business(session)
    fake = FakeConfirmOdoo()
    proposal_id = _propose_create(session, business.id)
    _approve(session, business.id, proposal_id)
    proposal = get_proposal(session, business_id=business.id, proposal_id=proposal_id)
    proposal.expires_at = datetime.now(UTC) - timedelta(minutes=1)
    session.flush()
    with pytest.raises(OdooWriteProposalError, match="cannot execute from status 'expired'"):
        execute_proposal(session, business_id=business.id, proposal_id=proposal_id, client=fake)
    assert fake.log == []


def test_key_switched_off_between_approval_and_execution(tmp_path):
    session = _make_session(tmp_path)
    business = _business(session)
    fake = FakeConfirmOdoo()
    proposal_id = _propose_create(session, business.id)
    _approve(session, business.id, proposal_id)
    _set_key(session, business.id, "odoo.write.partner.create", "false")
    with pytest.raises(OdooWriteDisabledError, match="odoo.partner.create"):
        execute_proposal(session, business_id=business.id, proposal_id=proposal_id, client=fake)
    assert fake.log == []
    # The approval is not burned by the refusal.
    proposal = get_proposal(session, business_id=business.id, proposal_id=proposal_id)
    assert derived_status(proposal) == "approved"
