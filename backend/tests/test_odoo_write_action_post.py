"""Odoo write tests (Phase 3 task 3C-3): invoice posting, purchase
orders, stock moves — each behind its own key, same B6 pattern.

Coverage against a fake in-memory Odoo: per-capability gates at
propose time, payload validation, second-approval rules (shared
with 3C-2), idempotent replay (the same proposal never posts or
creates twice), conflict detection for posting (the move left
draft / moved since the proposal), one audit event per executed
write with the approver as actor, and the row lock that serialises
two concurrent executions (PostgreSQL-only test — SQLite has no
row locks, so it is gated on the disposable CI service, mirroring
the membership race test).
"""
from __future__ import annotations

import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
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
from app.odoo_client import OdooError, ScanReport
from app.odoo_settings import (
    CAPABILITY_INVOICE_CREATE,
    CAPABILITY_INVOICE_POST,
    CAPABILITY_PURCHASE_CREATE,
    CAPABILITY_STOCK_MOVE_CREATE,
)
from app.odoo_write import (
    INVOICE_POST_CONTRACT,
    PURCHASE_CONTRACT,
    STOCK_MOVE_CONTRACT,
    WRITE_CONTRACT,
    OdooWriteConflictError,
    OdooWriteDisabledError,
    OdooWriteError,
    OdooWriteProposalError,
    approve_proposal,
    execute_proposal,
    propose_write,
)

OWNER = "owner-1"
STAFF = "staff-1"

_WRITE_KEYS = {
    "odoo.write.partner.create": "true",
    "odoo.write.partner.update": "true",
    "odoo.write.invoice.create": "true",
    "odoo.write.invoice.post": "true",
    "odoo.write.purchase.create": "true",
    "odoo.write.stock.move.create": "true",
}

_ALLOWED_CONTRACTS = {
    frozenset(WRITE_CONTRACT),
    frozenset(INVOICE_POST_CONTRACT),
    frozenset(PURCHASE_CONTRACT),
    frozenset(STOCK_MOVE_CONTRACT),
}

# A storable product and a service product, with the UoM the
# purchase/stock primitives resolve live.
PRODUCT_WIDGET = 501
PRODUCT_SERVICE = 502
LOCATION_STOCK = 8
LOCATION_CUSTOMER = 9


# ---------------------------------------------------------------------------
# Fake in-memory Odoo (write-capable, with write_date tracking)
# ---------------------------------------------------------------------------


class FakeActionPostOdoo:
    """In-memory Odoo serving handshake + read + create/write +
    action_post.

    Mirrors the real server's shapes: ``read`` returns many2one
    values as ``[id, name]``; a created move/order is a draft; a
    created stock move is ``assigned`` (Odoo confirms + assigns
    on create — proven live, see ``_create_stock_move``); an
    unset char field reads back as ``False``; posting a non-draft
    move is refused, like the real ``action_post``.
    Every row carries a ``write_date`` that moves on every write
    (and on ``touch``, which simulates an external actor changing
    the row outside Hasso). ``delay_seconds`` sleeps inside
    ``execute_action`` — the row-lock race test's hold window.
    """

    def __init__(self):
        self.partners: dict[int, dict] = {}
        self.moves: dict[int, dict] = {}
        self.orders: dict[int, dict] = {}
        self.order_lines: dict[int, dict] = {}
        self.stock_moves: dict[int, dict] = {}
        self.products: dict[int, dict] = {
            PRODUCT_WIDGET: {
                "id": PRODUCT_WIDGET,
                "name": "Widget",
                "uom_id": [1, "Units"],
                "is_storable": True,
            },
            PRODUCT_SERVICE: {
                "id": PRODUCT_SERVICE,
                "name": "Service",
                "uom_id": [1, "Units"],
                "is_storable": False,
            },
        }
        self.next_id = 100
        self._clock = 0
        self.log: list = []
        self.actions: list = []
        self.delay_seconds = 0.0
        self._lock = threading.Lock()

    def _stamp(self) -> str:
        self._clock += 1
        return f"2026-11-30 10:00:{self._clock:02d}"

    def touch(self, model: str, odoo_id: int, **fields: str) -> None:
        """External mutation: change the row and move write_date,
        exactly as another Odoo user would."""
        table = {
            "res.partner": self.partners,
            "account.move": self.moves,
        }[model]
        table[odoo_id].update(fields)
        table[odoo_id]["write_date"] = self._stamp()

    def handshake(self, contract=None):
        with self._lock:
            self.log.append(("handshake",))
        assert contract is not None and frozenset(contract) in _ALLOWED_CONTRACTS
        return ScanReport(
            instance_url="http://odoo.example:8069",
            database="actionpost1",
            server_version="19.0-20261129",
            contract_version="test",
            scanned_at=datetime.now(UTC).isoformat(),
            models={},
            deviations=(),
        )

    @property
    def _config(self):
        return SimpleNamespace(
            base_url="http://odoo.example:8069", database="actionpost1"
        )

    def execute_kw(self, model, method, args, kwargs):
        with self._lock:
            self.log.append((model, method))
            table = {
                "res.partner": self.partners,
                "account.move": self.moves,
                "purchase.order": self.orders,
                "purchase.order.line": self.order_lines,
                "stock.move": self.stock_moves,
                "product.product": self.products,
            }[model]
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
        with self._lock:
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
            if model == "account.move" and method == "create":
                vals = dict(args[0])
                new_id = self.next_id
                self.next_id += 1
                row = {
                    "id": new_id,
                    "state": "draft",
                    "write_date": self._stamp(),
                }
                row.update(vals)
                partner_id = row.get("partner_id")
                if isinstance(partner_id, int):
                    row["partner_id"] = [partner_id, "Partner"]
                self.moves[new_id] = row
                return new_id
            if model == "purchase.order" and method == "create":
                vals = dict(args[0])
                new_id = self.next_id
                self.next_id += 1
                line_ids: list[int] = []
                total = 0.0
                for _cmd, _zero, line_vals in vals.get("order_line", []):
                    line_id = self.next_id
                    self.next_id += 1
                    line_row = {
                        "id": line_id,
                        "order_id": [new_id, f"PO{new_id}"],
                        "product_id": [line_vals["product_id"], "Product"],
                        "product_qty": line_vals["product_qty"],
                        "price_unit": line_vals["price_unit"],
                        "product_uom_id": [line_vals["product_uom_id"], "Units"],
                    }
                    self.order_lines[line_id] = line_row
                    line_ids.append(line_id)
                    total += line_vals["product_qty"] * line_vals["price_unit"]
                row = {
                    "id": new_id,
                    "state": "draft",
                    "amount_total": total,
                    "order_line": line_ids,
                    "write_date": self._stamp(),
                }
                row.update(
                    {k: v for k, v in vals.items() if k != "order_line"}
                )
                partner_id = row.get("partner_id")
                if isinstance(partner_id, int):
                    row["partner_id"] = [partner_id, "Partner"]
                self.orders[new_id] = row
                return new_id
            if model == "stock.move" and method == "create":
                vals = dict(args[0])
                new_id = self.next_id
                self.next_id += 1
                row = {
                    "id": new_id,
                    # Odoo confirms + assigns on create (live
                    # probe: 5/5 moves land here, even with
                    # state='draft' passed explicitly).
                    "state": "assigned",
                    "write_date": self._stamp(),
                }
                row.update(vals)
                for field_name in (
                    "product_id",
                    "product_uom",
                    "location_id",
                    "location_dest_id",
                ):
                    value = row.get(field_name)
                    if isinstance(value, int):
                        row[field_name] = [value, "Linked"]
                self.stock_moves[new_id] = row
                return new_id
        raise AssertionError(f"unexpected write call: {model}.{method}")

    def execute_action(self, model, method, args=None, kwargs=None):
        if model != "account.move" or method != "action_post":
            raise OdooError(
                f"method '{method}' is not available on the Odoo "
                "action connector (only 'action_post')"
            )
        # The sleep is OUTSIDE the lock: the row-lock race test
        # needs the second thread's handshake to proceed while the
        # first thread is still dispatching.
        if self.delay_seconds:
            time.sleep(self.delay_seconds)
        with self._lock:
            self.actions.append((model, method, list(args[0])))
            odoo_id = args[0][0]
            row = self.moves.get(odoo_id)
            if row is None:
                raise OdooError(f"invoice {odoo_id} does not exist in Odoo")
            if row.get("state") != "draft":
                raise OdooError(
                    f"invoice {odoo_id} is already posted in Odoo"
                )
            row["state"] = "posted"
            row["write_date"] = self._stamp()
            # Odoo 19's action_post returns False on success (a
            # wizard dict only when a confirmation is needed).
            return False


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


def _make_session(tmp_path: Path):
    engine = create_engine(f"sqlite:///{tmp_path}/odoo-action-post.db")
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


def _approve(session, business_id, proposal_id):
    approve_proposal(
        session,
        business_id=business_id,
        proposal_id=proposal_id,
        approver_subject=OWNER,
    )


def _create_draft_invoice(session, business_id, fake):
    """A draft invoice through the 3C-2 flow — the post tests'
    starting point. Returns (invoice id, write_date)."""
    proposal_id = propose_write(
        session,
        business_id=business_id,
        capability=CAPABILITY_INVOICE_CREATE,
        payload={
            "partner_id": 7,
            "lines": [{"name": "Service", "quantity": "1", "price_unit": "300"}],
        },
        requester_subject=STAFF,
    )
    _approve(session, business_id, proposal_id)
    invoice_id = execute_proposal(
        session, business_id=business_id, proposal_id=proposal_id, client=fake
    )
    return invoice_id, fake.moves[invoice_id]["write_date"]


def _propose_post(session, business_id, *, odoo_id, write_date):
    return propose_write(
        session,
        business_id=business_id,
        capability=CAPABILITY_INVOICE_POST,
        payload={"odoo_id": odoo_id, "expected_write_date": write_date},
        requester_subject=STAFF,
    )


# ---------------------------------------------------------------------------
# Gates: each new capability has its own key, OFF by default
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "capability,key,payload",
    [
        (
            CAPABILITY_INVOICE_POST,
            "odoo.write.invoice.post",
            {"odoo_id": 1, "expected_write_date": "2026-11-30 10:00:01"},
        ),
        (
            CAPABILITY_PURCHASE_CREATE,
            "odoo.write.purchase.create",
            {
                "partner_id": 7,
                "lines": [
                    {
                        "product_id": PRODUCT_WIDGET,
                        "name": "Widgets",
                        "quantity": "1",
                        "price_unit": "10",
                    }
                ],
            },
        ),
        (
            CAPABILITY_STOCK_MOVE_CREATE,
            "odoo.write.stock.move.create",
            {
                "product_id": PRODUCT_WIDGET,
                "quantity": "1",
                "location_id": LOCATION_STOCK,
                "location_dest_id": LOCATION_CUSTOMER,
            },
        ),
    ],
)
def test_new_capability_key_off_refused_before_any_call(
    tmp_path, capability, key, payload
):
    session = _make_session(tmp_path)
    business = _business(session, **{key: "false"})
    fake = FakeActionPostOdoo()
    with pytest.raises(OdooWriteDisabledError):
        propose_write(
            session,
            business_id=business.id,
            capability=capability,
            payload=payload,
            requester_subject=STAFF,
        )
    assert fake.log == []


def test_enabling_one_capability_never_enables_another(tmp_path):
    session = _make_session(tmp_path)
    business = _business(
        session,
        **{
            "odoo.write.invoice.post": "true",
            "odoo.write.purchase.create": "false",
            "odoo.write.stock.move.create": "false",
        },
    )
    fake = FakeActionPostOdoo()
    with pytest.raises(OdooWriteDisabledError):
        propose_write(
            session,
            business_id=business.id,
            capability=CAPABILITY_PURCHASE_CREATE,
            payload={
                "partner_id": 7,
                "lines": [
                    {
                        "product_id": PRODUCT_WIDGET,
                        "name": "Widgets",
                        "quantity": "1",
                        "price_unit": "10",
                    }
                ],
            },
            requester_subject=STAFF,
        )
    assert fake.log == []


def test_unknown_capability_still_refused(tmp_path):
    session = _make_session(tmp_path)
    business = _business(session)
    with pytest.raises(OdooWriteProposalError, match="unknown write capability"):
        propose_write(
            session,
            business_id=business.id,
            capability="odoo.pos.order.create",
            payload={},
            requester_subject=STAFF,
        )


# ---------------------------------------------------------------------------
# Payload validation
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "payload",
    [
        {"odoo_id": 0, "expected_write_date": "2026-11-30 10:00:01"},
        {"odoo_id": "7", "expected_write_date": "2026-11-30 10:00:01"},
        {"odoo_id": True, "expected_write_date": "2026-11-30 10:00:01"},
        {"odoo_id": 7},
        {"odoo_id": 7, "expected_write_date": "  "},
        {
            "odoo_id": 7,
            "expected_write_date": "2026-11-30 10:00:01",
            "surprise": 1,
        },
    ],
)
def test_post_payload_validation(tmp_path, payload):
    session = _make_session(tmp_path)
    business = _business(session)
    with pytest.raises((OdooWriteError, OdooWriteProposalError)):
        propose_write(
            session,
            business_id=business.id,
            capability=CAPABILITY_INVOICE_POST,
            payload=payload,
            requester_subject=STAFF,
        )


@pytest.mark.parametrize(
    "payload",
    [
        {"lines": [{"product_id": 501, "name": "X", "quantity": "1", "price_unit": "1"}]},
        {"partner_id": 7, "lines": []},
        {"partner_id": 7, "lines": [{"name": "X", "quantity": "1", "price_unit": "1"}]},
        {
            "partner_id": 7,
            "lines": [{"product_id": 501, "name": "X", "quantity": "0", "price_unit": "1"}],
        },
        {
            "partner_id": 7,
            "lines": [{"product_id": 501, "name": "X", "quantity": "1", "price_unit": "-1"}],
        },
        {
            "partner_id": 7,
            "lines": [{"product_id": 501, "name": "  ", "quantity": "1", "price_unit": "1"}],
        },
    ],
)
def test_purchase_payload_validation(tmp_path, payload):
    session = _make_session(tmp_path)
    business = _business(session)
    with pytest.raises(OdooWriteError):
        propose_write(
            session,
            business_id=business.id,
            capability=CAPABILITY_PURCHASE_CREATE,
            payload=payload,
            requester_subject=STAFF,
        )


@pytest.mark.parametrize(
    "payload",
    [
        {"product_id": 501, "quantity": "0", "location_id": 8, "location_dest_id": 9},
        {"product_id": 501, "quantity": "1", "location_id": 8},
        {"product_id": 501, "quantity": "1", "location_id": 0, "location_dest_id": 9},
        {"product_id": 501, "quantity": "1", "location_id": 8, "location_dest_id": 9, "uom": 1},
    ],
)
def test_stock_move_payload_validation(tmp_path, payload):
    session = _make_session(tmp_path)
    business = _business(session)
    with pytest.raises(OdooWriteError):
        propose_write(
            session,
            business_id=business.id,
            capability=CAPABILITY_STOCK_MOVE_CREATE,
            payload=payload,
            requester_subject=STAFF,
        )


# ---------------------------------------------------------------------------
# Invoice posting
# ---------------------------------------------------------------------------


def test_post_flow_posts_draft_and_audits_with_approver(tmp_path):
    session = _make_session(tmp_path)
    business = _business(session)
    fake = FakeActionPostOdoo()
    invoice_id, write_date = _create_draft_invoice(session, business.id, fake)
    assert fake.moves[invoice_id]["state"] == "draft"

    proposal_id = _propose_post(
        session, business.id, odoo_id=invoice_id, write_date=write_date
    )
    _approve(session, business.id, proposal_id)
    returned = execute_proposal(
        session, business_id=business.id, proposal_id=proposal_id, client=fake
    )
    assert returned == invoice_id
    assert fake.moves[invoice_id]["state"] == "posted"
    assert fake.actions == [("account.move", "action_post", [invoice_id])]
    events = _audit_events(session, business.id)
    post_events = [e for e in events if e.action == "odoo.invoice.post"]
    assert len(post_events) == 1
    assert post_events[0].actor_subject == OWNER
    assert post_events[0].target_id == str(invoice_id)


def test_post_replay_returns_same_id_without_second_action(tmp_path):
    session = _make_session(tmp_path)
    business = _business(session)
    fake = FakeActionPostOdoo()
    invoice_id, write_date = _create_draft_invoice(session, business.id, fake)
    proposal_id = _propose_post(
        session, business.id, odoo_id=invoice_id, write_date=write_date
    )
    _approve(session, business.id, proposal_id)
    first = execute_proposal(
        session, business_id=business.id, proposal_id=proposal_id, client=fake
    )
    second = execute_proposal(
        session, business_id=business.id, proposal_id=proposal_id, client=fake
    )
    assert first == second == invoice_id
    assert len(fake.actions) == 1


def test_post_conflict_when_move_changed(tmp_path):
    session = _make_session(tmp_path)
    business = _business(session)
    fake = FakeActionPostOdoo()
    invoice_id, write_date = _create_draft_invoice(session, business.id, fake)
    proposal_id = _propose_post(
        session, business.id, odoo_id=invoice_id, write_date=write_date
    )
    _approve(session, business.id, proposal_id)
    # Another Odoo user changes the move outside Hasso.
    fake.touch("account.move", invoice_id, ref="EXTERNAL")
    with pytest.raises(OdooWriteConflictError, match="changed in Odoo"):
        execute_proposal(
            session, business_id=business.id, proposal_id=proposal_id, client=fake
        )
    assert fake.actions == []
    assert fake.moves[invoice_id]["state"] == "draft"
    # The approval is not burned: re-propose with the fresh state.
    fresh_write_date = fake.moves[invoice_id]["write_date"]
    assert fresh_write_date != write_date
    proposal2_id = _propose_post(
        session, business.id, odoo_id=invoice_id, write_date=fresh_write_date
    )
    _approve(session, business.id, proposal2_id)
    returned = execute_proposal(
        session, business_id=business.id, proposal_id=proposal2_id, client=fake
    )
    assert returned == invoice_id
    assert fake.moves[invoice_id]["state"] == "posted"


def test_post_refused_when_move_no_longer_draft(tmp_path):
    session = _make_session(tmp_path)
    business = _business(session)
    fake = FakeActionPostOdoo()
    invoice_id, write_date = _create_draft_invoice(session, business.id, fake)
    proposal_id = _propose_post(
        session, business.id, odoo_id=invoice_id, write_date=write_date
    )
    _approve(session, business.id, proposal_id)
    execute_proposal(
        session, business_id=business.id, proposal_id=proposal_id, client=fake
    )
    assert fake.moves[invoice_id]["state"] == "posted"
    # A second post proposal, bound to the move's CURRENT state.
    current_write_date = fake.moves[invoice_id]["write_date"]
    proposal2_id = _propose_post(
        session, business.id, odoo_id=invoice_id, write_date=current_write_date
    )
    _approve(session, business.id, proposal2_id)
    with pytest.raises(OdooWriteConflictError, match="no longer a draft"):
        execute_proposal(
            session, business_id=business.id, proposal_id=proposal2_id, client=fake
        )
    assert len(fake.actions) == 1


def test_post_key_switched_off_between_approval_and_execution(tmp_path):
    session = _make_session(tmp_path)
    business = _business(session)
    fake = FakeActionPostOdoo()
    invoice_id, write_date = _create_draft_invoice(session, business.id, fake)
    proposal_id = _propose_post(
        session, business.id, odoo_id=invoice_id, write_date=write_date
    )
    _approve(session, business.id, proposal_id)
    _set_key(session, business.id, "odoo.write.invoice.post", "false")
    with pytest.raises(OdooWriteDisabledError):
        execute_proposal(
            session, business_id=business.id, proposal_id=proposal_id, client=fake
        )
    assert fake.actions == []
    assert fake.moves[invoice_id]["state"] == "draft"


# ---------------------------------------------------------------------------
# Purchase orders
# ---------------------------------------------------------------------------


def test_purchase_order_flow_creates_draft_and_audits(tmp_path):
    session = _make_session(tmp_path)
    business = _business(session)
    fake = FakeActionPostOdoo()
    proposal_id = propose_write(
        session,
        business_id=business.id,
        capability=CAPABILITY_PURCHASE_CREATE,
        payload={
            "partner_id": 7,
            "lines": [
                {
                    "product_id": PRODUCT_WIDGET,
                    "name": "Widgets",
                    "quantity": "2",
                    "price_unit": "50",
                },
                {
                    "product_id": PRODUCT_WIDGET,
                    "name": "More widgets",
                    "quantity": "1",
                    "price_unit": "25",
                },
            ],
            "ref": "3C3-PO",
        },
        requester_subject=STAFF,
    )
    _approve(session, business.id, proposal_id)
    order_id = execute_proposal(
        session, business_id=business.id, proposal_id=proposal_id, client=fake
    )
    order = fake.orders[order_id]
    assert order["state"] == "draft"
    assert order["amount_total"] == 125.0
    assert order["partner_ref"] == "3C3-PO"
    assert len(order["order_line"]) == 2
    events = _audit_events(session, business.id)
    assert [e.action for e in events] == ["odoo.purchase.create"]
    assert events[0].actor_subject == OWNER
    assert events[0].target_id == str(order_id)


def test_purchase_order_replay_returns_same_id(tmp_path):
    session = _make_session(tmp_path)
    business = _business(session)
    fake = FakeActionPostOdoo()
    proposal_id = propose_write(
        session,
        business_id=business.id,
        capability=CAPABILITY_PURCHASE_CREATE,
        payload={
            "partner_id": 7,
            "lines": [
                {
                    "product_id": PRODUCT_WIDGET,
                    "name": "Widgets",
                    "quantity": "1",
                    "price_unit": "10",
                }
            ],
        },
        requester_subject=STAFF,
    )
    _approve(session, business.id, proposal_id)
    first = execute_proposal(
        session, business_id=business.id, proposal_id=proposal_id, client=fake
    )
    second = execute_proposal(
        session, business_id=business.id, proposal_id=proposal_id, client=fake
    )
    assert first == second
    assert len(fake.orders) == 1


def test_purchase_order_unknown_product_is_a_designed_error(tmp_path):
    session = _make_session(tmp_path)
    business = _business(session)
    fake = FakeActionPostOdoo()
    proposal_id = propose_write(
        session,
        business_id=business.id,
        capability=CAPABILITY_PURCHASE_CREATE,
        payload={
            "partner_id": 7,
            "lines": [
                {
                    "product_id": 999,
                    "name": "Ghost",
                    "quantity": "1",
                    "price_unit": "10",
                }
            ],
        },
        requester_subject=STAFF,
    )
    _approve(session, business.id, proposal_id)
    with pytest.raises(OdooWriteError, match="does not exist"):
        execute_proposal(
            session, business_id=business.id, proposal_id=proposal_id, client=fake
        )
    assert fake.orders == {}


# ---------------------------------------------------------------------------
# Stock moves
# ---------------------------------------------------------------------------


def test_stock_move_flow_creates_draft_and_audits(tmp_path):
    session = _make_session(tmp_path)
    business = _business(session)
    fake = FakeActionPostOdoo()
    proposal_id = propose_write(
        session,
        business_id=business.id,
        capability=CAPABILITY_STOCK_MOVE_CREATE,
        payload={
            "product_id": PRODUCT_WIDGET,
            "quantity": "3",
            "location_id": LOCATION_STOCK,
            "location_dest_id": LOCATION_CUSTOMER,
            "ref": "3C3-MOVE",
        },
        requester_subject=STAFF,
    )
    _approve(session, business.id, proposal_id)
    move_id = execute_proposal(
        session, business_id=business.id, proposal_id=proposal_id, client=fake
    )
    move = fake.stock_moves[move_id]
    assert move["state"] == "assigned"
    assert move["quantity"] == 3.0
    assert move["origin"] == "3C3-MOVE"
    events = _audit_events(session, business.id)
    assert [e.action for e in events] == ["odoo.stock.move.create"]
    assert events[0].actor_subject == OWNER
    assert events[0].target_id == str(move_id)


def test_stock_move_replay_returns_same_id(tmp_path):
    session = _make_session(tmp_path)
    business = _business(session)
    fake = FakeActionPostOdoo()
    proposal_id = propose_write(
        session,
        business_id=business.id,
        capability=CAPABILITY_STOCK_MOVE_CREATE,
        payload={
            "product_id": PRODUCT_WIDGET,
            "quantity": "1",
            "location_id": LOCATION_STOCK,
            "location_dest_id": LOCATION_CUSTOMER,
        },
        requester_subject=STAFF,
    )
    _approve(session, business.id, proposal_id)
    first = execute_proposal(
        session, business_id=business.id, proposal_id=proposal_id, client=fake
    )
    second = execute_proposal(
        session, business_id=business.id, proposal_id=proposal_id, client=fake
    )
    assert first == second
    assert len(fake.stock_moves) == 1


def test_stock_move_non_storable_product_refused(tmp_path):
    session = _make_session(tmp_path)
    business = _business(session)
    fake = FakeActionPostOdoo()
    proposal_id = propose_write(
        session,
        business_id=business.id,
        capability=CAPABILITY_STOCK_MOVE_CREATE,
        payload={
            "product_id": PRODUCT_SERVICE,
            "quantity": "1",
            "location_id": LOCATION_STOCK,
            "location_dest_id": LOCATION_CUSTOMER,
        },
        requester_subject=STAFF,
    )
    _approve(session, business.id, proposal_id)
    with pytest.raises(OdooWriteError, match="not storable"):
        execute_proposal(
            session, business_id=business.id, proposal_id=proposal_id, client=fake
        )
    assert fake.stock_moves == {}


def test_stock_move_unknown_product_is_a_designed_error(tmp_path):
    session = _make_session(tmp_path)
    business = _business(session)
    fake = FakeActionPostOdoo()
    proposal_id = propose_write(
        session,
        business_id=business.id,
        capability=CAPABILITY_STOCK_MOVE_CREATE,
        payload={
            "product_id": 999,
            "quantity": "1",
            "location_id": LOCATION_STOCK,
            "location_dest_id": LOCATION_CUSTOMER,
        },
        requester_subject=STAFF,
    )
    _approve(session, business.id, proposal_id)
    with pytest.raises(OdooWriteError, match="does not exist"):
        execute_proposal(
            session, business_id=business.id, proposal_id=proposal_id, client=fake
        )
    assert fake.stock_moves == {}


# ---------------------------------------------------------------------------
# Row lock: two concurrent executions from two sessions (PostgreSQL)
# ---------------------------------------------------------------------------


def _postgres_url() -> str | None:
    url = os.environ.get("TEST_DATABASE_URL", "")
    if os.environ.get("CI_ALLOW_DATABASE_SCHEMA_TESTS") != "true":
        return None
    if not url.startswith("postgresql"):
        return None
    return url


def test_concurrent_executions_post_only_once():
    """The executing claim is a real row lock (3C-2 QA follow-up).

    Two sessions execute the same approved post proposal at the
    same time; the second blocks on ``SELECT ... FOR UPDATE``
    until the first commits, then replays the recorded id. Without
    the lock the second would load "approved" (the first claim is
    uncommitted and invisible) and post a second time — this test
    fails then: the fake refuses the double post, or the action
    count is 2. SQLite ignores FOR UPDATE, so this runs only on
    the disposable PostgreSQL service."""
    database_url = _postgres_url()
    if database_url is None:
        pytest.skip("requires the disposable PostgreSQL test service")

    engine = create_engine(database_url, pool_size=5, max_overflow=2)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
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
    fake = FakeActionPostOdoo()
    fake.delay_seconds = 2.0
    business_id: UUID | None = None
    proposal_id: UUID | None = None
    try:
        with factory() as session:
            business = Business(name="3C-3 race", currency_code="USD")
            session.add(business)
            session.flush()
            business_id = business.id
            for key, value in {
                "odoo.link": "true",
                "odoo.write.invoice.post": "true",
            }.items():
                session.add(
                    BusinessSetting(
                        business_id=business.id,
                        setting_key=key,
                        setting_value=value,
                    )
                )
            for subject, role in (
                (OWNER, MembershipRole.OWNER),
                (STAFF, MembershipRole.STAFF),
            ):
                session.add(
                    BusinessMembership(
                        business_id=business.id,
                        user_subject=subject,
                        role=role,
                    )
                )
            session.flush()
            # A draft invoice already in the fake Odoo.
            fake.moves[700] = {
                "id": 700,
                "state": "draft",
                "move_type": "out_invoice",
                "partner_id": [7, "Partner"],
                "write_date": "2026-11-30 10:00:01",
            }
            proposal_id = propose_write(
                session,
                business_id=business.id,
                capability=CAPABILITY_INVOICE_POST,
                payload={
                    "odoo_id": 700,
                    "expected_write_date": "2026-11-30 10:00:01",
                },
                requester_subject=STAFF,
            )
            approve_proposal(
                session,
                business_id=business.id,
                proposal_id=proposal_id,
                approver_subject=OWNER,
            )
            session.commit()

        def run_execute(delay_before: float) -> int:
            if delay_before:
                time.sleep(delay_before)
            thread_session = factory()
            try:
                returned = execute_proposal(
                    thread_session,
                    business_id=business_id,
                    proposal_id=proposal_id,
                    client=fake,
                )
                thread_session.commit()
                return returned
            finally:
                thread_session.close()

        with ThreadPoolExecutor(max_workers=2) as pool:
            first_future = pool.submit(run_execute, 0.0)
            second_future = pool.submit(run_execute, 0.5)
            first_id = first_future.result(timeout=30)
            second_id = second_future.result(timeout=30)

        assert first_id == second_id == 700
        assert len(fake.actions) == 1
        assert fake.moves[700]["state"] == "posted"
    finally:
        if business_id is not None:
            with factory() as session:
                session.query(AuditEvent).filter(
                    AuditEvent.business_id == business_id
                ).delete(synchronize_session=False)
                session.query(OdooWriteProposal).filter(
                    OdooWriteProposal.business_id == business_id
                ).delete(synchronize_session=False)
                session.query(BusinessMembership).filter(
                    BusinessMembership.business_id == business_id
                ).delete(synchronize_session=False)
                session.query(Business).filter(Business.id == business_id).delete(
                    synchronize_session=False
                )
                session.commit()
        engine.dispose()
