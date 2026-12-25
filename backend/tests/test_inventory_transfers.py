"""3A-255 C5 — stock transfers (T46).

A transfer posts exactly TWO ``transfer`` movements (out -q, then in
+q) with reference_type 'stock_transfer' and the same reference id,
in one transaction, plus a StockTransfer header with free-text
from/to names. The business-wide total is preserved and the pair is
verifiable in the ledger; the source-must-have-the-quantity rule is
enforced by the out leg's negative-stock check. Transfers are
owner-only. The manual stock-movements endpoint deliberately cannot
create a 'transfer' movement on its own (its input pattern excludes
the type), so a transfer can only ever exist as a pair.
"""
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.main import app
from app.models import (
    AuditEvent,
    Base,
    BusinessMembership,
    MembershipRole,
    StockMovement,
    StockTransfer,
)
from app.security import AuthenticatedPrincipal

OWNER = "inventory-transfer-test-owner"
STAFF = "inventory-transfer-test-staff"


@pytest.fixture
def transfer_environment(monkeypatch):
    engine = create_engine(
        "sqlite+pysqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    current_subject = {"value": OWNER}
    previous_factory = getattr(app.state, "session_factory", None)
    previous_resolver = getattr(app.state, "principal_resolver", None)
    app.state.session_factory = sessionmaker(bind=engine, expire_on_commit=False)
    app.state.principal_resolver = lambda request: AuthenticatedPrincipal(current_subject["value"])
    monkeypatch.delenv("PLATFORM_SUPER_ADMIN_UIDS", raising=False)
    try:
        client = TestClient(app)
        created = client.post("/api/v1/businesses", json={"name": "Transfer test", "currency_code": "EGP"})
        assert created.status_code == 201
        business_id = created.json()["id"]
        enabled = client.put(
            f"/api/v1/businesses/{business_id}/settings/inventory.enabled",
            json={"setting_value": "true"},
        )
        assert enabled.status_code == 200, enabled.text
        with app.state.session_factory() as session:
            session.add(BusinessMembership(
                business_id=UUID(business_id),
                user_subject=STAFF, role=MembershipRole.STAFF,
            ))
            session.commit()
        yield {"client": client, "business_id": business_id, "subject": current_subject}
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
        engine.dispose()


def _as(env, subject: str):
    env["subject"]["value"] = subject


def _base(env):
    return f"/api/v1/businesses/{env['business_id']}"


def _make_product(env, *, name="Sand", unit_price="10.00", opening="100", tracked=True):
    created = env["client"].post(
        f"{_base(env)}/products",
        json={"name": name, "unit_price": unit_price, "is_stock_tracked": tracked,
              "opening_quantity": opening},
    )
    assert created.status_code == 201, created.text
    return created.json()


def _transfer(env, product_id, *, quantity="5", from_name="Warehouse", to_name="Store"):
    return env["client"].post(f"{_base(env)}/transfers", json={
        "product_id": product_id, "quantity": quantity,
        "from_name": from_name, "to_name": to_name,
    })


def _movements(env, product_id):
    with app.state.session_factory() as session:
        return session.scalars(select(StockMovement).where(
            StockMovement.business_id == UUID(env["business_id"]),
            StockMovement.product_id == UUID(product_id),
        ).order_by(StockMovement.created_at)).all()


def _stock(env, product_id):
    rows = _movements(env, product_id)
    return Decimal(str(sum((row.quantity_delta for row in rows), Decimal(0))))


def test_transfer_posts_paired_movements_and_preserves_total(transfer_environment):
    env = transfer_environment
    product = _make_product(env, opening="100")
    before_total = _stock(env, product["id"])
    response = _transfer(env, product["id"], quantity="5")
    assert response.status_code == 201, response.text
    body = response.json()
    assert Decimal(body["quantity"]) == Decimal(5)
    assert body["from_name"] == "Warehouse"
    assert body["to_name"] == "Store"
    assert _stock(env, product["id"]) == before_total
    transfers = _movements(env, product["id"])
    paired = [m for m in transfers if m.movement_type == "transfer"]
    assert len(paired) == 2
    assert [m.quantity_delta for m in paired] == [Decimal(-5), Decimal(5)]
    assert paired[0].reference_type == "stock_transfer"
    assert paired[1].reference_type == "stock_transfer"
    assert paired[0].reference_id == paired[1].reference_id == UUID(body["id"])
    with app.state.session_factory() as session:
        header = session.scalars(select(StockTransfer).where(
            StockTransfer.business_id == UUID(env["business_id"]),
        )).one()
        assert str(header.id) == body["id"]
        assert header.quantity == Decimal(5)
        audits = session.scalars(select(AuditEvent).where(
            AuditEvent.business_id == UUID(env["business_id"]),
            AuditEvent.action == "stock.transfer_recorded",
        )).all()
        assert len(audits) == 1


def test_transfer_requires_source_quantity(transfer_environment):
    env = transfer_environment
    product = _make_product(env, opening="3")
    response = _transfer(env, product["id"], quantity="5")
    assert response.status_code == 422, response.text
    assert _stock(env, product["id"]) == Decimal(3)
    assert [m for m in _movements(env, product["id"])
            if m.movement_type == "transfer"] == []
    with app.state.session_factory() as session:
        assert session.scalars(select(StockTransfer).where(
            StockTransfer.business_id == UUID(env["business_id"]),
        )).all() == []


def test_transfer_requires_owner(transfer_environment):
    env = transfer_environment
    product = _make_product(env, opening="10")
    _as(env, STAFF)
    assert _transfer(env, product["id"]).status_code == 403
    assert env["client"].get(f"{_base(env)}/transfers").status_code == 200
    _as(env, OWNER)
    transfer_id = _transfer(env, product["id"]).json()["id"]
    _as(env, STAFF)
    assert env["client"].get(f"{_base(env)}/transfers/{transfer_id}").status_code == 200


def test_transfer_validates_names_and_quantity(transfer_environment):
    env = transfer_environment
    product = _make_product(env, opening="10")
    assert _transfer(env, product["id"], quantity="0").status_code == 422
    assert _transfer(env, product["id"], from_name="  ").status_code == 422
    assert _transfer(env, product["id"], to_name="").status_code == 422
    assert _stock(env, product["id"]) == Decimal(10)


def test_transfer_untracked_product_refused(transfer_environment):
    env = transfer_environment
    product = _make_product(env, name="Service", opening="0", tracked=False)
    response = _transfer(env, product["id"], quantity="1")
    assert response.status_code == 422, response.text


def test_manual_stock_movements_endpoint_rejects_transfer_type(transfer_environment):
    env = transfer_environment
    product = _make_product(env, opening="10")
    # The manual endpoint's input pattern is the pair-enforcement:
    # 'transfer' can only be created by record_stock_transfer.
    response = env["client"].post(
        f"{_base(env)}/stock-movements",
        json={"product_id": product["id"], "movement_type": "transfer",
              "quantity_delta": "1"},
        headers={"Idempotency-Key": str(uuid4())},
    )
    assert response.status_code == 422, response.text
    assert [m for m in _movements(env, product["id"])
            if m.movement_type == "transfer"] == []
