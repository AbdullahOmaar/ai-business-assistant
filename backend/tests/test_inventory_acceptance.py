"""3A-255 C5 acceptance — the registered scenarios end to end.

(a) The full cycle: opening 100 -> a count finds 98 (variance -2
posts one auditable adjustment) -> a transfer of 10 between two
named points (paired movements, total preserved at 98) -> a reorder
point of 100 puts the product on the low-stock signal -> issuing an
invoice for 5 still deducts stock (98 -> 93) and the signal still
lists it. (b) A transfer before a count does not disturb the count:
counting at the post-transfer total gives variance 0. (c) A count
that finds more than the system (variance +3) posts a positive
adjustment and the new stock is visible to the next sale.
"""
from decimal import Decimal
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.main import app
from app.models import (
    AuditEvent,
    Base,
    Business,
    BusinessMembership,
    BusinessSetting,
    MembershipRole,
    StockMovement,
)
from app.security import AuthenticatedPrincipal

OWNER = "inventory-acceptance-owner"
STAFF = "inventory-acceptance-staff"


@pytest.fixture
def inventory_acceptance_environment(monkeypatch):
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
        created = client.post("/api/v1/businesses", json={"name": "Inventory acceptance test", "currency_code": "EGP"})
        assert created.status_code == 201
        business_id = created.json()["id"]
        enabled = client.put(
            f"/api/v1/businesses/{business_id}/settings/invoices.enabled",
            json={"setting_value": "true"},
        )
        assert enabled.status_code == 200, enabled.text
        inventory_enabled = client.put(
            f"/api/v1/businesses/{business_id}/settings/inventory.enabled",
            json={"setting_value": "true"},
        )
        assert inventory_enabled.status_code == 200, inventory_enabled.text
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


def _base(env):
    return f"/api/v1/businesses/{env['business_id']}"


def _make_customer(env):
    created = env["client"].post(f"{_base(env)}/customers", json={"name": "Store Customer"})
    assert created.status_code == 201, created.text
    return created.json()["id"]


def _make_product(env, *, name="Sand", unit_price="10.00", opening="100"):
    created = env["client"].post(
        f"{_base(env)}/products",
        json={"name": name, "unit_price": unit_price, "is_stock_tracked": True,
              "opening_quantity": opening},
    )
    assert created.status_code == 201, created.text
    return created.json()


def _stock(env, product_id):
    with app.state.session_factory() as session:
        rows = session.scalars(select(StockMovement).where(
            StockMovement.business_id == UUID(env["business_id"]),
            StockMovement.product_id == UUID(product_id),
        )).all()
        return Decimal(str(sum((row.quantity_delta for row in rows), Decimal(0))))


def _count_and_close(env, product_id, counted, *, reason=None):
    opened = env["client"].post(f"{_base(env)}/count-sessions", json={})
    assert opened.status_code == 201, opened.text
    session_id = opened.json()["id"]
    line = {"product_id": product_id, "counted_quantity": counted}
    if reason:
        line["reason"] = reason
    counted_response = env["client"].post(
        f"{_base(env)}/count-sessions/{session_id}/count", json={"counts": [line]})
    assert counted_response.status_code == 200, counted_response.text
    closed = env["client"].post(f"{_base(env)}/count-sessions/{session_id}/close", json={})
    assert closed.status_code == 200, closed.text
    return closed.json()


def _transfer(env, product_id, quantity, *, from_name="Warehouse", to_name="Store"):
    response = env["client"].post(f"{_base(env)}/transfers", json={
        "product_id": product_id, "quantity": quantity,
        "from_name": from_name, "to_name": to_name,
    })
    assert response.status_code == 201, response.text
    return response.json()


def _issue_invoice(env, customer_id, product_id, quantity, *, number="INV-ACC-1"):
    created = env["client"].post(f"{_base(env)}/invoices", json={
        "invoice_number": number, "currency_code": "EGP", "customer_id": customer_id,
        "lines": [{"product_id": product_id, "quantity": quantity, "unit_price": "10.00"}],
    })
    assert created.status_code == 201, created.text
    issued = env["client"].post(
        f"{_base(env)}/invoices/{created.json()['id']}/issue", json={})
    assert issued.status_code == 200, issued.text
    return issued.json()


def test_full_cycle_count_transfer_low_stock_issue(inventory_acceptance_environment):
    env = inventory_acceptance_environment
    customer_id = _make_customer(env)
    product = _make_product(env, opening="100")
    assert _stock(env, product["id"]) == Decimal(100)

    report = _count_and_close(env, product["id"], "98", reason="Two bags damaged")
    assert report["report"]["variances_posted"] == 1
    assert Decimal(report["report"]["total_variance"]) == Decimal(-2)
    assert _stock(env, product["id"]) == Decimal(98)

    _transfer(env, product["id"], "10")
    assert _stock(env, product["id"]) == Decimal(98)

    patched = env["client"].patch(
        f"{_base(env)}/products/{product['id']}", json={"reorder_point": "100"})
    assert patched.status_code == 200, patched.text
    low = env["client"].get(f"{_base(env)}/low-stock").json()
    assert [row["name"] for row in low] == ["Sand"]
    assert low[0]["state"] == "running_low"

    _issue_invoice(env, customer_id, product["id"], "5")
    assert _stock(env, product["id"]) == Decimal(93)
    low = env["client"].get(f"{_base(env)}/low-stock").json()
    assert [row["name"] for row in low] == ["Sand"]

    with app.state.session_factory() as session:
        actions = {row.action for row in session.scalars(select(AuditEvent).where(
            AuditEvent.business_id == UUID(env["business_id"]))).all()}
    assert {"stock.count_opened", "stock.counted", "stock.count_closed",
            "stock.transfer_recorded", "product.reorder_point_set"} <= actions


def test_transfer_before_count_does_not_disturb_the_count(inventory_acceptance_environment):
    env = inventory_acceptance_environment
    product = _make_product(env, opening="50")
    _transfer(env, product["id"], "7", from_name="Main", to_name="Branch")
    assert _stock(env, product["id"]) == Decimal(50)
    report = _count_and_close(env, product["id"], "50")
    assert report["report"]["variances_posted"] == 0
    assert Decimal(report["report"]["total_variance"]) == Decimal(0)
    assert _stock(env, product["id"]) == Decimal(50)


def test_positive_variance_posts_and_feeds_the_next_sale(inventory_acceptance_environment):
    env = inventory_acceptance_environment
    customer_id = _make_customer(env)
    product = _make_product(env, opening="20")
    report = _count_and_close(env, product["id"], "23", reason="Found unrecorded stock")
    assert Decimal(report["report"]["total_variance"]) == Decimal(3)
    assert _stock(env, product["id"]) == Decimal(23)
    _issue_invoice(env, customer_id, product["id"], "23")
    assert _stock(env, product["id"]) == Decimal(0)
    low = env["client"].get(f"{_base(env)}/low-stock").json()
    assert low == []  # no reorder point set: the signal stays silent



def test_catalog_can_run_without_inventory_and_cannot_be_self_granted_across_tenants(
    inventory_acceptance_environment,
):
    env = inventory_acceptance_environment
    client = env["client"]
    business_id = env["business_id"]
    base = _base(env)

    # Reclassify the fixture workspace as a new tenant after its setup
    # settings have been written; new tenants cannot self-grant catalog
    # through either legacy setting.
    with app.state.session_factory() as session:
        session.get(Business, UUID(business_id)).legacy_core_access = False
        session.commit()
    denied = client.post(f"{base}/products", json={
        "name": "Catalog-only product", "unit_price": "12.00",
    })
    assert denied.status_code == 422
    assert denied.json()["detail"] == "Product catalog is disabled for this business."

    # Simulate an explicit catalogue grant on one grandfathered test
    # tenant while inventory remains explicitly OFF.
    with app.state.session_factory() as session:
        business = session.get(Business, UUID(business_id))
        business.legacy_core_access = True
        session.add(BusinessSetting(
            business_id=UUID(business_id),
            setting_key="catalog.enabled",
            setting_value="true",
        ))
        inventory_setting = session.query(BusinessSetting).filter_by(
            business_id=UUID(business_id), setting_key="inventory.enabled"
        ).one()
        inventory_setting.setting_value = "false"
        session.commit()

    created = client.post(f"{base}/products", json={
        "name": "Catalog-only product", "unit_price": "12.00",
    })
    assert created.status_code == 201, created.text
    product_id = created.json()["id"]
    assert created.json()["is_stock_tracked"] is False

    listed = client.get(f"/api/v1/products?business_id={business_id}")
    assert listed.status_code == 200, listed.text
    assert listed.json()[0]["name"] == "Catalog-only product"
    assert listed.json()[0]["is_stock_tracked"] is False
    assert listed.json()[0]["reorder_point"] is None
    assert listed.json()[0]["stock_quantity"] is None

    renamed = client.patch(f"/api/v1/products/{product_id}?business_id={business_id}", json={"description": "Catalog remains enabled"})
    assert renamed.status_code == 200, renamed.text
    assert renamed.json()["description"] == "Catalog remains enabled"

    customer_id = _make_customer(env)
    invoice = client.post(f"{base}/invoices", json={
        "invoice_number": "CATALOG-ONLY-1",
        "currency_code": "EGP",
        "customer_id": customer_id,
        "lines": [{"product_id": product_id, "quantity": "2"}],
    })
    assert invoice.status_code == 201, invoice.text

    inventory_write = client.patch(f"/api/v1/products/{product_id}?business_id={business_id}", json={"reorder_point": "5"})
    assert inventory_write.status_code == 422
    assert inventory_write.json()["detail"] == "Inventory is disabled for this business."

    stock_create = client.post(f"{base}/products", json={
        "name": "Stock-tracked product", "unit_price": "15.00",
        "is_stock_tracked": True, "opening_quantity": "3",
    })
    assert stock_create.status_code == 422
    assert stock_create.json()["detail"] == "Inventory is disabled for this business."

    export = client.get(f"/api/v1/exports/products.csv?business_id={business_id}")
    assert export.status_code == 200, export.text
    assert "is_stock_tracked" not in export.text.splitlines()[0]

    import_preview = client.post(
        f"/api/v1/imports/products.csv/preview?business_id={business_id}",
        content="name,unit_price,is_stock_tracked\\nImported catalog item,4.00,false\\n",
        headers={"Content-Type": "text/csv"},
    )
    assert import_preview.status_code == 200, import_preview.text
    tracked_preview = client.post(
        f"/api/v1/imports/products.csv/preview?business_id={business_id}",
        content="name,unit_price,is_stock_tracked\\nTracked item,4.00,true\\n",
        headers={"Content-Type": "text/csv"},
    )
    assert tracked_preview.status_code == 422
    assert tracked_preview.json()["detail"] == "Inventory is disabled for this business."

    other = client.post("/api/v1/businesses", json={
        "name": "Other isolated tenant", "currency_code": "EGP",
    })
    assert other.status_code == 201, other.text
    with app.state.session_factory() as session:
        session.get(Business, UUID(other.json()["id"])).legacy_core_access = False
        session.commit()
    other_response = client.post(
        f"/api/v1/businesses/{other.json()['id']}/products",
        json={"name": "Must stay closed", "unit_price": "1.00"},
    )
    assert other_response.status_code == 422
    assert other_response.json()["detail"] == "Product catalog is disabled for this business."
