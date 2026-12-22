"""Odoo write-path tests (Phase 3 tasks 3C-1 + 3C-2).

Engine coverage for the write capability against a fake
in-memory Odoo: the per-capability gates (``odoo.link`` then the
capability's own key, both default OFF — the retired 3C-1 spike
key ``odoo.write`` enables nothing), the create/write-only
method allowlist, the closed field allowlists, read-back
verification, one audit event per write, cross-business
isolation, and the structural proof that no code path can produce
a refund/credit-note move (owner decision (ب): credit notes are
read-only display). The execution primitives are internal in
3C-2 — the governed write path (propose -> second approval ->
execute, idempotent replay, conflict detection) is covered in
``test_odoo_write_confirm.py``. Live acceptance against the
fresh instances runs through ``scripts/odoo_write_confirm_spike.py``
(recorded in TASKS.md).
"""
from __future__ import annotations

import inspect
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.models import AuditEvent, Base, Business, BusinessSetting
from app.odoo_client import OdooClient, OdooConfig, OdooError, ScanReport
from app.odoo_service import OdooLinkDisabledError
from app.odoo_settings import (
    CAPABILITY_INVOICE_CREATE,
    CAPABILITY_PARTNER_CREATE,
    CAPABILITY_PARTNER_UPDATE,
    OdooNotConfiguredError,
    odoo_write_capability_enabled,
)
from app.odoo_write import (
    DraftInvoiceLine,
    OdooWriteDisabledError,
    OdooWriteError,
    _create_draft_invoice,
    _create_partner,
    _update_partner,
)

FAKE_KEY = "fake-key-not-a-secret"


# ---------------------------------------------------------------------------
# Fake in-memory Odoo (write-capable)
# ---------------------------------------------------------------------------


class FakeWriteOdoo:
    """In-memory Odoo serving handshake + read + create/write.

    Mirrors the real server's shapes the service relies on:
    ``read`` returns many2one values as ``[id, name]``; a created
    move is a draft; an unset char field reads back as ``False``.
    """

    def __init__(self, *, database="write1"):
        self.partners: dict[int, dict] = {}
        self.moves: dict[int, dict] = {}
        self.next_id = 100
        self.database = database
        self.log: list = []

    # -- handshake -------------------------------------------------

    def handshake(self, contract=None):
        self.log.append(("handshake",))
        # The write path handshakes its own minimal contract, never
        # the full read contract.
        assert contract is not None and set(contract) == {
            "res.partner",
            "account.move",
            "account.move.line",
        }
        return ScanReport(
            instance_url="http://odoo.example:8069",
            database=self.database,
            server_version="19.0-20261129",
            contract_version="test",
            scanned_at=datetime.now(UTC).isoformat(),
            models={},
            deviations=(),
        )

    # -- transport -------------------------------------------------

    @property
    def _config(self):
        return SimpleNamespace(
            base_url="http://odoo.example:8069", database=self.database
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
        if method == "search_read":
            rows = list(table.values())
            fields = kwargs.get("fields") or []
            return [
                {k: v for k, v in row.items() if k in fields or k == "id"}
                for row in rows
            ]
        raise AssertionError(f"unexpected read call: {model}.{method}")

    def execute_write(self, model, method, args=None, kwargs=None):
        self.log.append(("write", model, method))
        if model == "res.partner" and method == "create":
            vals = dict(args[0])
            new_id = self.next_id
            self.next_id += 1
            row = {"id": new_id, "company_id": [1, "YourCompany"], "active": True}
            row.update(vals)
            self.partners[new_id] = row
            return new_id
        if model == "res.partner" and method == "write":
            ids, vals = args
            for row_id in ids:
                self.partners[row_id].update(vals)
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
    engine = create_engine(f"sqlite:///{tmp_path}/odoo-write.db")
    Base.metadata.create_all(
        engine,
        tables=[
            Business.__table__,
            BusinessSetting.__table__,
            AuditEvent.__table__,
        ],
    )
    return sessionmaker(bind=engine)()


def _business(session, **settings: str):
    business = Business(name="B", currency_code="USD")
    session.add(business)
    session.flush()
    base = {
        "odoo.link": "true",
        "odoo.write.partner.create": "true",
        "odoo.write.partner.update": "true",
        "odoo.write.invoice.create": "true",
    }
    base.update(settings)
    for key, value in base.items():
        session.add(
            BusinessSetting(
                business_id=business.id, setting_key=key, setting_value=value
            )
        )
    session.flush()
    return business


def _audit_events(session, business_id):
    return list(
        session.scalars(
            select(AuditEvent)
            .where(AuditEvent.business_id == business_id)
            .order_by(AuditEvent.created_at)
        )
    )


# ---------------------------------------------------------------------------
# The write switch
# ---------------------------------------------------------------------------


def test_write_switches_default_off_per_capability(tmp_path):
    # 3C-2: one key per capability, each DEFAULT OFF. The retired
    # 3C-1 spike key ``odoo.write`` enables nothing on its own.
    session = _make_session(tmp_path)
    business = Business(name="B", currency_code="USD")
    session.add(business)
    session.flush()
    for capability in (
        CAPABILITY_PARTNER_CREATE,
        CAPABILITY_PARTNER_UPDATE,
        CAPABILITY_INVOICE_CREATE,
    ):
        assert (
            odoo_write_capability_enabled(
                session, business_id=business.id, capability=capability
            )
            is False
        )
    session.add(
        BusinessSetting(
            business_id=business.id,
            setting_key="odoo.write",
            setting_value="true",
        )
    )
    session.flush()
    for capability in (
        CAPABILITY_PARTNER_CREATE,
        CAPABILITY_PARTNER_UPDATE,
        CAPABILITY_INVOICE_CREATE,
    ):
        assert (
            odoo_write_capability_enabled(
                session, business_id=business.id, capability=capability
            )
            is False
        )
    session.add(
        BusinessSetting(
            business_id=business.id,
            setting_key="odoo.write.partner.create",
            setting_value="true",
        )
    )
    session.flush()
    assert (
        odoo_write_capability_enabled(
            session,
            business_id=business.id,
            capability=CAPABILITY_PARTNER_CREATE,
        )
        is True
    )
    assert (
        odoo_write_capability_enabled(
            session,
            business_id=business.id,
            capability=CAPABILITY_PARTNER_UPDATE,
        )
        is False
    )


# ---------------------------------------------------------------------------
# The gates: refusal happens BEFORE any Odoo call
# ---------------------------------------------------------------------------


def test_write_key_off_refuses_before_any_call(tmp_path):
    session = _make_session(tmp_path)
    business = _business(session, **{"odoo.write.partner.create": "false"})
    fake = FakeWriteOdoo()
    with pytest.raises(OdooWriteDisabledError, match="odoo.partner.create"):
        _create_partner(session, business_id=business.id, client=fake, name="Acme")
    assert fake.log == []


def test_link_off_refuses_even_when_write_key_is_on(tmp_path):
    session = _make_session(tmp_path)
    business = _business(session, **{"odoo.link": "false"})
    fake = FakeWriteOdoo()
    with pytest.raises(OdooLinkDisabledError, match="odoo.link"):
        _create_partner(session, business_id=business.id, client=fake, name="Acme")
    assert fake.log == []


def test_business_without_connection_settings_cannot_write(tmp_path):
    # No injected client: the service must resolve the business's
    # OWN connection settings — a business with the keys on but no
    # instance configured cannot write anywhere.
    session = _make_session(tmp_path)
    business = _business(session)
    with pytest.raises(OdooNotConfiguredError):
        _create_partner(session, business_id=business.id, name="Acme")


# ---------------------------------------------------------------------------
# Create / update partner
# ---------------------------------------------------------------------------


def test_create_partner_writes_reads_back_and_audits(tmp_path):
    session = _make_session(tmp_path)
    business = _business(session)
    fake = FakeWriteOdoo()
    odoo_id = _create_partner(
        session,
        business_id=business.id,
        client=fake,
        name="Spike Customer",
        email="spike@example.test",
        phone="01000000001",
    )
    assert odoo_id == 100
    row = fake.partners[odoo_id]
    assert row["name"] == "Spike Customer"
    assert row["email"] == "spike@example.test"
    assert row["company_id"] == [1, "YourCompany"]
    assert ("handshake",) in fake.log
    assert ("write", "res.partner", "create") in fake.log
    assert ("res.partner", "read") in fake.log
    events = _audit_events(session, business.id)
    assert len(events) == 1
    assert events[0].action == "odoo.partner.create"
    assert events[0].target_type == "odoo.res.partner"
    assert events[0].target_id == str(odoo_id)
    assert "Spike Customer" in (events[0].change_summary or "")


def test_create_partner_blank_name_refused_locally(tmp_path):
    session = _make_session(tmp_path)
    business = _business(session)
    fake = FakeWriteOdoo()
    with pytest.raises(OdooWriteError, match="non-empty name"):
        _create_partner(session, business_id=business.id, client=fake, name="  ")
    assert fake.log == []


def test_update_partner_writes_pinned_fields_and_reads_back(tmp_path):
    session = _make_session(tmp_path)
    business = _business(session)
    fake = FakeWriteOdoo()
    odoo_id = _create_partner(
        session, business_id=business.id, client=fake, name="Spike Customer"
    )
    assert _update_partner(
        session,
        business_id=business.id,
        client=fake,
        odoo_id=odoo_id,
        phone="01000000002",
        city="Giza",
    )
    assert fake.partners[odoo_id]["phone"] == "01000000002"
    assert fake.partners[odoo_id]["city"] == "Giza"
    events = _audit_events(session, business.id)
    assert [event.action for event in events] == [
        "odoo.partner.create",
        "odoo.partner.update",
    ]
    assert events[1].target_id == str(odoo_id)


def test_update_partner_unpinned_field_refused_locally(tmp_path):
    session = _make_session(tmp_path)
    business = _business(session)
    fake = FakeWriteOdoo()
    odoo_id = _create_partner(
        session, business_id=business.id, client=fake, name="Spike Customer"
    )
    with pytest.raises(OdooWriteError, match="not writable"):
        _update_partner(
            session,
            business_id=business.id,
            client=fake,
            odoo_id=odoo_id,
            customer_rank=5,
        )
    assert fake.partners[odoo_id].get("customer_rank") is None
    assert ("write", "res.partner", "write") not in fake.log


def test_update_partner_company_id_is_never_writable(tmp_path):
    session = _make_session(tmp_path)
    business = _business(session)
    fake = FakeWriteOdoo()
    odoo_id = _create_partner(
        session, business_id=business.id, client=fake, name="Spike Customer"
    )
    with pytest.raises(OdooWriteError, match="not writable"):
        _update_partner(
            session,
            business_id=business.id,
            client=fake,
            odoo_id=odoo_id,
            company_id=2,
        )
    assert fake.partners[odoo_id]["company_id"] == [1, "YourCompany"]


def test_update_partner_no_fields_or_blank_name_refused(tmp_path):
    session = _make_session(tmp_path)
    business = _business(session)
    fake = FakeWriteOdoo()
    odoo_id = _create_partner(
        session, business_id=business.id, client=fake, name="Spike Customer"
    )
    with pytest.raises(OdooWriteError, match="at least one field"):
        _update_partner(session, business_id=business.id, client=fake, odoo_id=odoo_id)
    with pytest.raises(OdooWriteError, match="cannot be blanked"):
        _update_partner(
            session,
            business_id=business.id,
            client=fake,
            odoo_id=odoo_id,
            name=" ",
        )


# ---------------------------------------------------------------------------
# Draft invoice
# ---------------------------------------------------------------------------


def test_create_draft_invoice_forces_out_invoice_and_draft(tmp_path):
    session = _make_session(tmp_path)
    business = _business(session)
    fake = FakeWriteOdoo()
    partner_id = _create_partner(
        session, business_id=business.id, client=fake, name="Spike Customer"
    )
    odoo_id = _create_draft_invoice(
        session,
        business_id=business.id,
        client=fake,
        partner_id=partner_id,
        lines=[
            DraftInvoiceLine(
                name="Spike service", quantity=Decimal(2), price_unit=Decimal(100)
            )
        ],
        ref="3C1-SPIKE",
    )
    row = fake.moves[odoo_id]
    assert row["move_type"] == "out_invoice"
    assert row["state"] == "draft"
    assert row["partner_id"] == [partner_id, "Partner"]
    assert row["ref"] == "3C1-SPIKE"
    events = _audit_events(session, business.id)
    assert events[-1].action == "odoo.invoice.create_draft"
    assert events[-1].target_type == "odoo.account.move"
    assert events[-1].target_id == str(odoo_id)


def test_create_draft_invoice_has_no_refund_code_path(tmp_path):
    # Structural proof of the owner credit-notes decision (ب):
    # the function takes no move_type at all, and the only move
    # type it can ever send is out_invoice.
    assert "move_type" not in inspect.signature(_create_draft_invoice).parameters
    session = _make_session(tmp_path)
    business = _business(session)
    fake = FakeWriteOdoo()
    partner_id = _create_partner(
        session, business_id=business.id, client=fake, name="Spike Customer"
    )
    _create_draft_invoice(
        session,
        business_id=business.id,
        client=fake,
        partner_id=partner_id,
        lines=[
            DraftInvoiceLine(
                name="Spike service", quantity=Decimal(1), price_unit=Decimal(50)
            )
        ],
    )
    sent = [
        entry for entry in fake.log if entry[0] == "write" and entry[1] == "account.move"
    ]
    assert sent == [("write", "account.move", "create")]
    assert all(row["move_type"] == "out_invoice" for row in fake.moves.values())


def test_create_draft_invoice_validation_refused_locally(tmp_path):
    session = _make_session(tmp_path)
    business = _business(session)
    fake = FakeWriteOdoo()
    partner_id = _create_partner(
        session, business_id=business.id, client=fake, name="Spike Customer"
    )
    with pytest.raises(OdooWriteError, match="at least one line"):
        _create_draft_invoice(
            session, business_id=business.id, client=fake, partner_id=partner_id, lines=[]
        )
    with pytest.raises(OdooWriteError, match="quantity must be positive"):
        _create_draft_invoice(
            session,
            business_id=business.id,
            client=fake,
            partner_id=partner_id,
            lines=[
                DraftInvoiceLine(
                    name="Bad line", quantity=Decimal(0), price_unit=Decimal(10)
                )
            ],
        )
    with pytest.raises(OdooWriteError, match="price cannot be negative"):
        _create_draft_invoice(
            session,
            business_id=business.id,
            client=fake,
            partner_id=partner_id,
            lines=[
                DraftInvoiceLine(
                    name="Bad line", quantity=Decimal(1), price_unit=Decimal(-1)
                )
            ],
        )
    assert fake.moves == {}


# ---------------------------------------------------------------------------
# Idempotency is NOT claimed by the engine: a repeat call is a
# second row. The proposal layer dedups by proposal (same proposal
# executed twice returns the recorded id — see the confirm tests).
# ---------------------------------------------------------------------------


def test_repeat_create_makes_a_second_row(tmp_path):
    session = _make_session(tmp_path)
    business = _business(session)
    fake = FakeWriteOdoo()
    first = _create_partner(
        session, business_id=business.id, client=fake, name="Spike Customer"
    )
    second = _create_partner(
        session, business_id=business.id, client=fake, name="Spike Customer"
    )
    assert first != second
    assert len(fake.partners) == 2
    assert len(_audit_events(session, business.id)) == 2


# ---------------------------------------------------------------------------
# Cross-business isolation
# ---------------------------------------------------------------------------


def test_write_goes_only_to_the_calling_business_instance(tmp_path):
    session = _make_session(tmp_path)
    business_a = _business(session)
    business_b = _business(session)
    fake_a = FakeWriteOdoo(database="write-a")
    fake_b = FakeWriteOdoo(database="write-b")
    odoo_id = _create_partner(
        session, business_id=business_a.id, client=fake_a, name="A Customer"
    )
    assert odoo_id in fake_a.partners
    assert fake_b.partners == {}
    assert fake_b.log == []
    assert _audit_events(session, business_b.id) == []


# ---------------------------------------------------------------------------
# Client-level allowlist
# ---------------------------------------------------------------------------


def test_execute_write_allowlist_is_create_and_write_only(monkeypatch):
    import app.odoo_client as odoo_client_module

    log: list = []

    class FakeCommon:
        def version(self):
            return {"server_version": "19.0-20261129"}

        def authenticate(self, db, login, password, _context):
            return 7

    class FakeModels:
        def execute_kw(self, db, uid, password, model, method, args, kwargs):
            log.append((model, method))
            return 42

    def fake_proxy(url, transport=None):
        return FakeCommon() if url.endswith("/common") else FakeModels()

    monkeypatch.setattr(odoo_client_module.xmlrpc.client, "ServerProxy", fake_proxy)
    client = OdooClient(
        OdooConfig(
            base_url="http://odoo.example:8069",
            database="db1",
            username="api@example",
            api_key=FAKE_KEY,
        )
    )
    assert client.execute_write("res.partner", "create", [{"name": "X"}]) == 42
    assert client.execute_write("res.partner", "write", [[1], {"name": "Y"}]) == 42
    for method in ("unlink", "action_post", "search", "read"):
        with pytest.raises(OdooError, match="not available on the Odoo write"):
            client.execute_write("res.partner", method, [])
    assert log == [("res.partner", "create"), ("res.partner", "write")]
    # And the read path still refuses every write method.
    for method in ("create", "write", "unlink", "action_post"):
        with pytest.raises(OdooError, match="read-only"):
            client.execute_kw("res.partner", method, [])
