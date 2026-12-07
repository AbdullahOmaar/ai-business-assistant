"""Odoo cashier-sale capability tests (``odoo.pos.sale``).

Coverage for the POS sale capability on the governed write path:
its own default-off key, payload validation (prices are required so
the approval binds the amount), the full propose -> approve ->
execute flow against a fake POS instance (order, line, payment,
confirm, read-back), idempotent replay, and the designed refusals
(a closed till, a payment method that belongs to another point of
sale, and a read-back that disagrees with the approved total).
"""
from __future__ import annotations

from datetime import datetime, timezone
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
from app.odoo_settings import (
    CAPABILITY_INVOICE_CREATE,
    CAPABILITY_POS_SALE,
    odoo_write_capability_enabled,
)
from app.odoo_write import (
    OdooWriteDisabledError,
    OdooWriteError,
    approve_proposal,
    execute_proposal,
    propose_write,
)

OWNER = "owner-1"
STAFF = "staff-1"

_SESSION_ID = 1
_CONFIG_ID = 3
_CASH_METHOD = 7
_PRODUCT = 11
_PRICE = "450.00"

_POS_KEY = "odoo.write.pos.sale"


class FakePosOdoo:
    """In-memory Odoo serving the POS sale path only.

    Mirrors the real server's shapes: ``read`` returns many2one
    values as ``[id, name]``; a created order starts in ``draft``
    and the POS confirm action moves it to ``paid``.
    """

    def __init__(
        self,
        *,
        session_state: str = "opened",
        methods: tuple[int, ...] = (_CASH_METHOD,),
        total_override: float | None = None,
    ) -> None:
        self.log: list = []
        self.session_state = session_state
        self.methods = list(methods)
        self.total_override = total_override
        self.orders: dict[int, dict] = {}
        self.lines: dict[int, dict] = {}
        self.payments: list[dict] = []
        self.next_id = 500

    def handshake(self, contract=None):
        self.log.append(("handshake",))
        assert contract is not None and set(contract) == {
            "pos.order",
            "pos.order.line",
            "product.product",
        }, set(contract or {})
        return ScanReport(
            instance_url="http://odoo.example:8069",
            database="pos1",
            server_version="19.0-20261207",
            contract_version="test",
            scanned_at=datetime.now(timezone.utc).isoformat(),
            models={},
            deviations=(),
        )

    @property
    def _config(self):
        return SimpleNamespace(
            base_url="http://odoo.example:8069", database="pos1"
        )

    def execute_kw(self, model, method, args, kwargs):
        self.log.append((model, method))
        if model == "pos.session":
            assert method == "read"
            return [
                {
                    "id": _SESSION_ID,
                    "state": self.session_state,
                    "config_id": [_CONFIG_ID, "Shop"],
                }
            ]
        if model == "pos.config":
            assert method == "read"
            return [{"id": _CONFIG_ID, "payment_method_ids": list(self.methods)}]
        if model == "product.product":
            assert method == "read"
            return [
                {"id": product_id, "display_name": f"Product {product_id}"}
                for product_id in args[0]
                if product_id == _PRODUCT
            ]
        if model == "pos.order":
            assert method == "read"
            odoo_id = args[0][0]
            return [dict(self.orders[odoo_id])]
        if model == "pos.order.line":
            assert method == "read"
            return [dict(self.lines[line_id]) for line_id in args[0]]
        raise AssertionError(f"unexpected read {model}.{method}")

    def execute_write(self, model, method, args):
        self.log.append(("write", model, method))
        assert method == "create"
        values = args[0]
        if model == "pos.order":
            self.next_id += 1
            odoo_id = self.next_id
            self.orders[odoo_id] = {
                "id": odoo_id,
                "state": "draft",
                "amount_total": values["amount_total"],
                "amount_tax": values["amount_tax"],
                "amount_paid": values["amount_paid"],
                "session_id": [values["session_id"], "/"],
                "lines": [],
            }
            return odoo_id
        if model == "pos.order.line":
            self.next_id += 1
            line_id = self.next_id
            self.lines[line_id] = {
                "id": line_id,
                "product_id": [values["product_id"], "Product"],
                "qty": values["qty"],
                "price_unit": values["price_unit"],
            }
            self.orders[values["order_id"]]["lines"].append(line_id)
            return line_id
        if model == "pos.payment":
            self.payments.append(values)
            return self.next_id + 1
        raise AssertionError(f"unexpected write {model}")

    def execute_pos_confirm(self, model, method, args):
        self.log.append(("confirm", model, method))
        assert model == "pos.order" and method == "action_pos_order_paid"
        odoo_id = args[0][0]
        self.orders[odoo_id]["state"] = "paid"
        if self.total_override is not None:
            self.orders[odoo_id]["amount_total"] = self.total_override
            self.orders[odoo_id]["amount_paid"] = self.total_override
        return True

    def writes(self) -> list:
        return [entry for entry in self.log if entry[0] == "write"]


def _make_session(tmp_path: Path):
    engine = create_engine(f"sqlite:///{tmp_path}/odoo-pos.db")
    Base.metadata.create_all(
        engine,
        tables=[
            Business.__table__,
            BusinessSetting.__table__,
            BusinessMembership.__table__,
            OdooWriteProposal.__table__,
            AuditEvent.__table__,
        ],
    )
    return sessionmaker(bind=engine)()


def _business(session, name="B", **settings: str):
    business = Business(name=name, currency_code="USD")
    session.add(business)
    session.flush()
    base = {"odoo.link": "true", _POS_KEY: "true"}
    base.update(settings)
    for key, value in base.items():
        session.add(
            BusinessSetting(
                business_id=business.id, setting_key=key, setting_value=value
            )
        )
    for subject, role in (
        (OWNER, MembershipRole.OWNER),
        (STAFF, MembershipRole.STAFF),
    ):
        session.add(
            BusinessMembership(
                business_id=business.id, user_subject=subject, role=role
            )
        )
    session.flush()
    return business


def _payload(**overrides):
    payload = {
        "session_id": _SESSION_ID,
        "payment_method_id": _CASH_METHOD,
        "lines": [
            {"product_id": _PRODUCT, "quantity": "1", "price_unit": _PRICE}
        ],
    }
    payload.update(overrides)
    return payload


def _propose(session, business_id, payload=None):
    return propose_write(
        session,
        business_id=business_id,
        capability=CAPABILITY_POS_SALE,
        payload=payload if payload is not None else _payload(),
        requester_subject=STAFF,
    )


def _approve(session, business_id, proposal_id):
    approve_proposal(
        session,
        business_id=business_id,
        proposal_id=proposal_id,
        approver_subject=OWNER,
    )


def _audit_events(session, business_id):
    return list(
        session.scalars(
            select(AuditEvent)
            .where(AuditEvent.business_id == business_id)
            .order_by(AuditEvent.created_at)
        )
    )


# ---------------------------------------------------------------------------
# Gates and payload validation
# ---------------------------------------------------------------------------


def test_capability_key_is_its_own_and_default_off(tmp_path):
    session = _make_session(tmp_path)
    business = _business(session, **{_POS_KEY: "false"})
    assert not odoo_write_capability_enabled(
        session, business_id=business.id, capability=CAPABILITY_POS_SALE
    )
    with pytest.raises(OdooWriteDisabledError):
        _propose(session, business.id)


def test_invoice_key_does_not_enable_a_pos_sale(tmp_path):
    session = _make_session(tmp_path)
    business = _business(session, **{_POS_KEY: "false"})
    session.add(
        BusinessSetting(
            business_id=business.id,
            setting_key="odoo.write.invoice.create",
            setting_value="true",
        )
    )
    session.flush()
    assert odoo_write_capability_enabled(
        session, business_id=business.id, capability=CAPABILITY_INVOICE_CREATE
    )
    with pytest.raises(OdooWriteDisabledError):
        _propose(session, business.id)


@pytest.mark.parametrize(
    "payload",
    [
        _payload(lines=[]),
        _payload(session_id=0),
        _payload(payment_method_id=-1),
        _payload(lines=[{"product_id": _PRODUCT, "quantity": "0", "price_unit": "1"}]),
        _payload(lines=[{"product_id": _PRODUCT, "quantity": "1", "price_unit": "-1"}]),
        _payload(lines=[{"product_id": _PRODUCT, "quantity": "1"}]),
        _payload(
            lines=[
                {
                    "product_id": _PRODUCT,
                    "quantity": "1",
                    "price_unit": "1",
                    "discount": "10",
                }
            ]
        ),
        _payload(notes="hello"),
    ],
)
def test_payload_validation_refuses_before_storing(tmp_path, payload):
    session = _make_session(tmp_path)
    business = _business(session)
    with pytest.raises(OdooWriteError):
        _propose(session, business.id, payload)
    assert session.scalars(select(OdooWriteProposal)).all() == []


def test_price_is_required_so_the_approval_binds_the_amount(tmp_path):
    session = _make_session(tmp_path)
    business = _business(session)
    with pytest.raises(OdooWriteError):
        _propose(
            session,
            business.id,
            _payload(lines=[{"product_id": _PRODUCT, "quantity": "1"}]),
        )


# ---------------------------------------------------------------------------
# The sale itself
# ---------------------------------------------------------------------------


def test_cashier_sale_writes_confirms_and_audits(tmp_path):
    session = _make_session(tmp_path)
    business = _business(session)
    fake = FakePosOdoo()
    proposal_id = _propose(session, business.id)
    _approve(session, business.id, proposal_id)
    odoo_id = execute_proposal(
        session, business_id=business.id, proposal_id=proposal_id, client=fake
    )
    assert odoo_id in fake.orders
    assert fake.orders[odoo_id]["state"] == "paid"
    assert fake.orders[odoo_id]["amount_total"] == 450.0
    assert [entry[1] for entry in fake.writes()] == [
        "pos.order",
        "pos.order.line",
        "pos.payment",
    ]
    assert fake.payments[0]["amount"] == 450.0
    assert fake.payments[0]["payment_method_id"] == _CASH_METHOD
    assert ("confirm", "pos.order", "action_pos_order_paid") in fake.log
    events = _audit_events(session, business.id)
    assert [event.action for event in events] == ["odoo.pos.sale"]
    assert events[0].actor_subject == OWNER
    assert events[0].target_type == "odoo.pos.order"
    assert events[0].target_id == str(odoo_id)
    proposal = session.scalars(select(OdooWriteProposal)).one()
    assert proposal.status == "executed"


def test_replay_returns_the_same_order_without_a_second_write(tmp_path):
    session = _make_session(tmp_path)
    business = _business(session)
    fake = FakePosOdoo()
    proposal_id = _propose(session, business.id)
    _approve(session, business.id, proposal_id)
    first = execute_proposal(
        session, business_id=business.id, proposal_id=proposal_id, client=fake
    )
    second = execute_proposal(
        session, business_id=business.id, proposal_id=proposal_id, client=fake
    )
    assert first == second
    assert len(fake.writes()) == 3


def test_closed_till_refused_before_any_write(tmp_path):
    session = _make_session(tmp_path)
    business = _business(session)
    fake = FakePosOdoo(session_state="closed")
    proposal_id = _propose(session, business.id)
    _approve(session, business.id, proposal_id)
    with pytest.raises(OdooWriteError, match="not open"):
        execute_proposal(
            session, business_id=business.id, proposal_id=proposal_id, client=fake
        )
    assert fake.writes() == []


def test_payment_method_from_another_point_of_sale_refused(tmp_path):
    session = _make_session(tmp_path)
    business = _business(session)
    fake = FakePosOdoo(methods=(99,))
    proposal_id = _propose(session, business.id)
    _approve(session, business.id, proposal_id)
    with pytest.raises(OdooWriteError, match="does not belong"):
        execute_proposal(
            session, business_id=business.id, proposal_id=proposal_id, client=fake
        )
    assert fake.writes() == []


def test_read_back_total_mismatch_refused_and_approval_not_burned(tmp_path):
    session = _make_session(tmp_path)
    business = _business(session)
    fake = FakePosOdoo(total_override=1.0)
    proposal_id = _propose(session, business.id)
    _approve(session, business.id, proposal_id)
    with pytest.raises(OdooWriteError, match="read-back mismatch"):
        execute_proposal(
            session, business_id=business.id, proposal_id=proposal_id, client=fake
        )
    proposal = session.scalars(select(OdooWriteProposal)).one()
    assert proposal.status == "approved"
    assert _audit_events(session, business.id) == []


def test_two_lines_totals_are_summed_and_read_back(tmp_path):
    session = _make_session(tmp_path)
    business = _business(session)
    fake = FakePosOdoo()
    proposal_id = _propose(
        session,
        business.id,
        _payload(
            lines=[
                {"product_id": _PRODUCT, "quantity": "2", "price_unit": "100"},
                {"product_id": _PRODUCT, "quantity": "1", "price_unit": "50"},
            ]
        ),
    )
    _approve(session, business.id, proposal_id)
    odoo_id = execute_proposal(
        session, business_id=business.id, proposal_id=proposal_id, client=fake
    )
    assert fake.orders[odoo_id]["amount_total"] == 250.0
    assert len(fake.orders[odoo_id]["lines"]) == 2


def test_missing_product_refused_before_the_order_exists(tmp_path):
    session = _make_session(tmp_path)
    business = _business(session)
    fake = FakePosOdoo()
    proposal_id = _propose(
        session,
        business.id,
        _payload(
            lines=[{"product_id": 12, "quantity": "1", "price_unit": "10"}]
        ),
    )
    _approve(session, business.id, proposal_id)
    with pytest.raises(OdooWriteError, match="missing from Odoo"):
        execute_proposal(
            session, business_id=business.id, proposal_id=proposal_id, client=fake
        )
    assert fake.writes() == []
