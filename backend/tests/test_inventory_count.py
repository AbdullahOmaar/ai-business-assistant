"""3A-255 C5 — inventory count sessions, reorder points, low stock (T46).

A count session freezes the system quantity (the signed sum of the
stock movements ledger) per product at open; the counted quantity is
entered per product; the variance is COMPUTED (counted - system),
never typed. Closing posts one ``adjustment`` movement per non-zero
variance with reference_type 'stock_count' and the session id as its
reference, and returns the count report. One open session per
business; adjustments are owner-only.

Reorder points are per-product thresholds (Product.reorder_point);
the low-stock list is a read-only computed list (current stock <=
reorder_point), and the morning brief uses the per-product threshold
when set, falling back to its global threshold when unset.
"""
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.main import app
from app.models import (
    AuditEvent,
    Base,
    Business,
    PlatformTenantFeatureOverride,
    BusinessMembership,
    MembershipRole,
    Product,
    PurchaseOrder,
    Supplier,
    StockMovement,
    StockMovementIdempotency,
    StockCountLine,
    StockCountSession,
    StockTransfer,
)
from app.security import AuthenticatedPrincipal

OWNER = "inventory-count-test-owner"
STAFF = "inventory-count-test-staff"


@pytest.fixture
def inventory_environment(monkeypatch):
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
        created = client.post("/api/v1/businesses", json={"name": "Count test", "currency_code": "EGP"})
        assert created.status_code == 201
        business_id = created.json()["id"]
        # The test is marked new_tenant, so legacy owner settings must
        # remain fail-closed. Enable only Tenant A through explicit,
        # test-only Platform Admin overrides; Tenant B receives none.
        with app.state.session_factory() as session:
            session.add_all([
                PlatformTenantFeatureOverride(
                    business_id=UUID(business_id),
                    feature_key="catalog",
                    enabled=True,
                    actor_subject="pytest-platform-admin",
                    reason="Enable Tenant A for tenant-isolation acceptance test.",
                ),
                PlatformTenantFeatureOverride(
                    business_id=UUID(business_id),
                    feature_key="inventory",
                    enabled=True,
                    actor_subject="pytest-platform-admin",
                    reason="Enable Tenant A for tenant-isolation acceptance test.",
                ),
            ])
            session.commit()
        with app.state.session_factory() as session:
            session.add(BusinessMembership(
                business_id=UUID(business_id),
                user_subject=STAFF, role=MembershipRole.STAFF,
            ))
            session.commit()
        yield {"client": client, "business_id": business_id, "subject": current_subject, "engine": engine}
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


def _make_product(env, *, name="Sand", unit_price="10.00", opening="100"):
    created = env["client"].post(
        f"{_base(env)}/products",
        json={"name": name, "unit_price": unit_price, "is_stock_tracked": True,
              "opening_quantity": opening},
    )
    assert created.status_code == 201, created.text
    return created.json()


def _open_session(env, note=None):
    return env["client"].post(f"{_base(env)}/count-sessions", json={"note": note} if note else {})


def _count(env, session_id, counts):
    return env["client"].post(
        f"{_base(env)}/count-sessions/{session_id}/count", json={"counts": counts})


def _close(env, session_id):
    return env["client"].post(f"{_base(env)}/count-sessions/{session_id}/close", json={})


def _stock(env, product_id):
    with app.state.session_factory() as session:
        rows = session.scalars(select(StockMovement).where(
            StockMovement.business_id == UUID(env["business_id"]),
            StockMovement.product_id == UUID(product_id),
        )).all()
        return Decimal(str(sum((row.quantity_delta for row in rows), Decimal(0)))), rows


def _audits(env, action):
    with app.state.session_factory() as session:
        return session.scalars(select(AuditEvent).where(
            AuditEvent.business_id == UUID(env["business_id"]),
            AuditEvent.action == action,
        )).all()


def test_open_session_freezes_system_quantities(inventory_environment):
    env = inventory_environment
    product = _make_product(env, opening="100")
    other = _make_product(env, name="Cement", opening="40")
    response = _open_session(env, note="Year-end count")
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["status"] == "open"
    assert body["note"] == "Year-end count"
    lines = {line["product_id"]: line for line in body["lines"]}
    assert lines[product["id"]]["system_quantity"] == "100.000"
    assert lines[other["id"]]["system_quantity"] == "40.000"
    assert lines[product["id"]]["counted_quantity"] is None
    assert lines[product["id"]]["variance"] is None


def test_second_open_session_conflicts(inventory_environment):
    env = inventory_environment
    _make_product(env)
    assert _open_session(env).status_code == 201
    second = _open_session(env)
    assert second.status_code == 409, second.text


def test_count_and_close_posts_variance_adjustment(inventory_environment):
    env = inventory_environment
    product = _make_product(env, opening="100")
    session_id = _open_session(env).json()["id"]
    counted = _count(env, session_id, [
        {"product_id": product["id"], "counted_quantity": "96", "reason": "Damaged bags"},
    ])
    assert counted.status_code == 200, counted.text
    line = counted.json()["lines"][0]
    assert Decimal(line["counted_quantity"]) == Decimal(96)
    closed = _close(env, session_id)
    assert closed.status_code == 200, closed.text
    body = closed.json()
    assert body["status"] == "closed"
    assert body["report"]["lines_counted"] == 1
    assert body["report"]["variances_posted"] == 1
    assert Decimal(body["report"]["total_variance"]) == Decimal(-4)
    assert body["report"]["skipped"] == 0
    assert Decimal(body["lines"][0]["variance"]) == Decimal(-4)
    stock, movements = _stock(env, product["id"])
    assert stock == Decimal(96)
    adjustments = [m for m in movements if m.movement_type == "adjustment"]
    assert len(adjustments) == 1
    assert adjustments[0].quantity_delta == Decimal(-4)
    assert adjustments[0].reference_type == "stock_count"
    assert str(adjustments[0].reference_id) == session_id
    assert adjustments[0].reason == "Damaged bags"
    assert len(_audits(env, "stock.count_opened")) == 1
    assert len(_audits(env, "stock.counted")) == 1
    assert len(_audits(env, "stock.count_closed")) == 1


def test_zero_variance_posts_no_adjustment(inventory_environment):
    env = inventory_environment
    product = _make_product(env, opening="25")
    session_id = _open_session(env).json()["id"]
    assert _count(env, session_id, [
        {"product_id": product["id"], "counted_quantity": "25"},
    ]).status_code == 200
    closed = _close(env, session_id)
    assert closed.status_code == 200, closed.text
    assert closed.json()["report"]["variances_posted"] == 0
    stock, movements = _stock(env, product["id"])
    assert stock == Decimal(25)
    assert [m for m in movements if m.movement_type == "adjustment"] == []


def test_close_refused_while_lines_uncounted(inventory_environment):
    env = inventory_environment
    first = _make_product(env, name="Sand", opening="10")
    _make_product(env, name="Cement", opening="5")
    session_id = _open_session(env).json()["id"]
    assert _count(env, session_id, [
        {"product_id": first["id"], "counted_quantity": "10"},
    ]).status_code == 200
    closed = _close(env, session_id)
    assert closed.status_code == 422, closed.text
    # The session is still open and no adjustment was posted.
    stock, movements = _stock(env, first["id"])
    assert stock == Decimal(10)
    assert [m for m in movements if m.movement_type == "adjustment"] == []


def test_count_session_requires_owner(inventory_environment):
    env = inventory_environment
    _make_product(env)
    _as(env, STAFF)
    assert _open_session(env).status_code == 403
    _as(env, OWNER)
    session_id = _open_session(env).json()["id"]
    _as(env, STAFF)
    assert env["client"].get(f"{_base(env)}/count-sessions").status_code == 200
    assert env["client"].get(f"{_base(env)}/count-sessions/{session_id}").status_code == 200
    assert _count(env, session_id, [
        {"product_id": str(uuid4()), "counted_quantity": "1"},
    ]).status_code == 403
    assert _close(env, session_id).status_code == 403


def test_count_unknown_product_is_rejected(inventory_environment):
    env = inventory_environment
    _make_product(env)
    session_id = _open_session(env).json()["id"]
    response = _count(env, session_id, [
        {"product_id": str(uuid4()), "counted_quantity": "1"},
    ])
    assert response.status_code == 422, response.text


def test_reorder_point_and_low_stock_list(inventory_environment):
    env = inventory_environment
    low = _make_product(env, name="Sand", opening="8")
    ok = _make_product(env, name="Cement", opening="50")
    # Staff cannot set a threshold (inventory control, owner-only).
    _as(env, STAFF)
    denied = env["client"].patch(
        f"{_base(env)}/products/{low['id']}", json={"reorder_point": "10"})
    assert denied.status_code == 403, denied.text
    _as(env, OWNER)
    updated = env["client"].patch(
        f"{_base(env)}/products/{low['id']}", json={"reorder_point": "10"})
    assert updated.status_code == 200, updated.text
    assert Decimal(updated.json()["reorder_point"]) == Decimal(10)
    assert len(_audits(env, "product.reorder_point_set")) == 1
    # A threshold above current stock does not flag a well-stocked product.
    env["client"].patch(f"{_base(env)}/products/{ok['id']}", json={"reorder_point": "10"})
    listed = env["client"].get(f"{_base(env)}/low-stock")
    assert listed.status_code == 200, listed.text
    rows = listed.json()
    assert [row["name"] for row in rows] == ["Sand"]
    assert Decimal(rows[0]["stock_quantity"]) == Decimal(8)
    assert Decimal(rows[0]["reorder_point"]) == Decimal(10)
    assert rows[0]["state"] == "running_low"
    # Clearing the threshold removes the product from the signal.
    env["client"].patch(f"{_base(env)}/products/{low['id']}", json={"reorder_point": None})
    assert env["client"].get(f"{_base(env)}/low-stock").json() == []


def test_brief_uses_per_product_threshold(inventory_environment):
    env = inventory_environment
    # Stock 40, global threshold 10: without its own threshold this
    # product would NOT appear; with reorder_point 50 it must.
    high_threshold = _make_product(env, name="Sand", opening="40")
    env["client"].patch(
        f"{_base(env)}/products/{high_threshold['id']}", json={"reorder_point": "50"})
    # Stock 8, no threshold: appears on the global threshold (10).
    # (The product is only needed in the DB, not bound to a name.)
    _make_product(env, name="Cement", opening="8")
    # Stock 60 with threshold 50: above its own threshold, absent.
    above = _make_product(env, name="Gravel", opening="60")
    env["client"].patch(
        f"{_base(env)}/products/{above['id']}", json={"reorder_point": "50"})
    response = env["client"].get(f"{_base(env)}/assistant/brief")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["enabled"] is True
    names = [row["name"] for row in body["low_stock"]]
    assert "Sand" in names, body["low_stock"]
    assert "Cement" in names
    assert "Gravel" not in names
    sand = next(row for row in body["low_stock"] if row["name"] == "Sand")
    assert sand["reorder_point"] == "50.000"
    cement = next(row for row in body["low_stock"] if row["name"] == "Cement")
    assert cement["reorder_point"] is None



def test_inventory_feature_gate_blocks_reads_and_writes_without_side_effects(inventory_environment):
    env = inventory_environment
    client = env["client"]
    base = _base(env)
    product = _make_product(env, opening="20")
    count = _open_session(env)
    assert count.status_code == 201, count.text
    count_id = count.json()["id"]
    transfer = client.post(f"{base}/transfers", json={
        "product_id": product["id"], "quantity": "2",
        "from_name": "Warehouse", "to_name": "Store",
    })
    assert transfer.status_code == 201, transfer.text
    transfer_id = transfer.json()["id"]

    disabled = client.put(
        f"{base}/settings/inventory.enabled",
        json={"setting_value": "false"},
    )
    assert disabled.status_code == 200, disabled.text

    # This fixture grants inventory through a Platform Admin override.
    # New-tenant legacy settings cannot supersede that entitlement, so
    # disable the authoritative override for this gate-off acceptance case.
    with app.state.session_factory() as session:
        inventory_override = session.scalar(select(PlatformTenantFeatureOverride).where(
            PlatformTenantFeatureOverride.business_id == UUID(env["business_id"]),
            PlatformTenantFeatureOverride.feature_key == "inventory",
            PlatformTenantFeatureOverride.is_active.is_(True),
        ))
        assert inventory_override is not None
        inventory_override.enabled = False
        inventory_override.actor_subject = "pytest-platform-admin"
        inventory_override.reason = "Disable Tenant A for inventory gate-off acceptance test."
        session.commit()

    with env["engine"].connect() as connection:
        before = {
            "movements": connection.execute(select(func.count()).select_from(StockMovement)).scalar_one(),
            "counts": connection.execute(select(func.count()).select_from(StockCountSession)).scalar_one(),
            "count_lines": connection.execute(select(func.count()).select_from(StockCountLine)).scalar_one(),
            "transfers": connection.execute(select(func.count()).select_from(StockTransfer)).scalar_one(),
            "idempotency": connection.execute(select(func.count()).select_from(StockMovementIdempotency)).scalar_one(),
            "audit": connection.execute(select(func.count()).select_from(AuditEvent)).scalar_one(),
            "products": connection.execute(select(func.count()).select_from(Product)).scalar_one(),
            "suppliers": connection.execute(select(func.count()).select_from(Supplier)).scalar_one(),
            "purchase_orders": connection.execute(select(func.count()).select_from(PurchaseOrder)).scalar_one(),
        }

    reads = [
        client.get(f"{base}/count-sessions"),
        client.get(f"{base}/count-sessions/{count_id}"),
        client.get(f"{base}/transfers"),
        client.get(f"{base}/transfers/{transfer_id}"),
        client.get(f"{base}/low-stock"),
        client.get(f"{base}/inventory/movements"),
        client.get(f"{base}/suppliers"),
        client.get(f"{base}/sales-returns"),
        client.get(f"{base}/purchase-orders"),
        client.get(f"{base}/purchase-orders/{count_id}"),
        client.get(f"{base}/purchase-orders/{count_id}/receipts"),
        client.get(f"{base}/purchase-orders/{count_id}/activity"),
    ]
    for response in reads:
        assert response.status_code == 422, response.text
        assert response.json()["detail"] == "Inventory is disabled for this business."

    catalog_reads = [
        client.get(f"{base}/products"),
        client.get(f"{base}/products/{product['id']}"),
    ]
    for response in catalog_reads:
        assert response.status_code == 200, response.text
        body = response.json()
        if isinstance(body, list):
            assert body[0]["stock_quantity"] is None
            assert body[0]["reorder_point"] is None
        else:
            assert body["stock_quantity"] is None
            assert body["reorder_point"] is None

    exported = client.get(f"{base}/exports/products.csv")
    assert exported.status_code == 200, exported.text
    assert "is_stock_tracked" not in exported.text.splitlines()[0]
    catalog_import_preview = client.post(
        f"{base}/imports/products.csv/preview",
        content="name,unit_price\nCatalog-only import,1.00\n",
        headers={"Content-Type": "text/csv"},
    )
    assert catalog_import_preview.status_code == 200, catalog_import_preview.text
    assert catalog_import_preview.json()["valid"] is True
    assert catalog_import_preview.json()["write_performed"] is False

    writes = [
        client.post(f"{base}/count-sessions", json={}),
        client.post(f"{base}/count-sessions/{count_id}/count", json={
            "counts": [{"product_id": product["id"], "counted_quantity": "19"}],
        }),
        client.post(f"{base}/count-sessions/{count_id}/close", json={}),
        client.post(f"{base}/transfers", json={
            "product_id": product["id"], "quantity": "1",
            "from_name": "Warehouse", "to_name": "Store",
        }),
        client.post(
            f"{base}/stock-movements",
            headers={"Idempotency-Key": str(uuid4())},
            json={"product_id": product["id"], "movement_type": "adjustment",
                  "quantity_delta": "1", "reason": "disabled gate"},
        ),
        client.post(f"{base}/suppliers", json={"name": "Blocked supplier"}),
        client.post(f"{base}/sales-returns", json={
            "invoice_id": str(uuid4()), "reason": "Blocked return",
            "lines": [{"invoice_line_id": str(uuid4()), "quantity": "1"}],
        }),
        client.post(f"{base}/purchase-orders", json={
            "supplier_id": str(uuid4()), "order_number": "BLOCKED-PO",
            "currency_code": "EGP",
            "lines": [{"product_id": product["id"], "quantity": "1", "unit_cost": "2"}],
        }),
        client.post(f"{base}/purchase-orders/{count_id}/duplicate"),
        client.put(f"{base}/purchase-orders/{count_id}", json={
            "supplier_id": str(uuid4()), "order_number": "BLOCKED-EDIT",
            "currency_code": "EGP",
            "lines": [{"product_id": product["id"], "quantity": "1", "unit_cost": "2"}],
        }),
        client.post(f"{base}/purchase-orders/{count_id}/cancel"),
        client.post(f"{base}/purchase-orders/{count_id}/receive", headers={
            "Idempotency-Key": str(uuid4()),
        }, json={"lines": [{"line_id": str(uuid4()), "quantity": "1"}]}),
        client.post(f"{base}/products", json={
            "name": "Blocked stock product", "unit_price": "2.00",
            "is_stock_tracked": True, "opening_quantity": "0",
        }),
        client.patch(f"{base}/products/{product['id']}", json={"reorder_point": "5"}),
    ]
    for response in writes:
        assert response.status_code == 422, response.text
        assert response.json()["detail"] == "Inventory is disabled for this business."

    # The product catalogue remains independently available when inventory is off.
    catalog_product = client.post(f"{base}/products", json={
        "name": "Catalog-only product", "unit_price": "2.00",
    })
    assert catalog_product.status_code == 201, catalog_product.text
    assert catalog_product.json()["is_stock_tracked"] is False
    assert "reorder_point" not in catalog_product.json()  # create response omits inventory-only fields
    deactivated = client.delete(f"{base}/products/{product['id']}")
    assert deactivated.status_code == 204, deactivated.text

    with env["engine"].connect() as connection:
        after = {
            "movements": connection.execute(select(func.count()).select_from(StockMovement)).scalar_one(),
            "counts": connection.execute(select(func.count()).select_from(StockCountSession)).scalar_one(),
            "count_lines": connection.execute(select(func.count()).select_from(StockCountLine)).scalar_one(),
            "transfers": connection.execute(select(func.count()).select_from(StockTransfer)).scalar_one(),
            "idempotency": connection.execute(select(func.count()).select_from(StockMovementIdempotency)).scalar_one(),
            "audit": connection.execute(select(func.count()).select_from(AuditEvent)).scalar_one(),
            "products": connection.execute(select(func.count()).select_from(Product)).scalar_one(),
            "suppliers": connection.execute(select(func.count()).select_from(Supplier)).scalar_one(),
            "purchase_orders": connection.execute(select(func.count()).select_from(PurchaseOrder)).scalar_one(),
        }
    expected_after = dict(before)
    expected_after["products"] += 1  # catalog-only product creation is permitted
    expected_after["audit"] += 2  # product.created + product.deactivated
    assert after == expected_after


@pytest.mark.new_tenant
def test_inventory_http_gate_is_isolated_between_tenants(inventory_environment):
    env = inventory_environment
    client = env["client"]
    enabled_base = _base(env)
    product = _make_product(env, opening="7")

    other = client.post("/api/v1/businesses", json={
        "name": "Inventory disabled tenant", "currency_code": "EGP",
    })
    assert other.status_code == 201, other.text
    disabled_id = other.json()["id"]
    disabled_base = f"/api/v1/businesses/{disabled_id}"

    assert client.get(f"{enabled_base}/inventory/movements").status_code == 200
    assert client.get(f"{enabled_base}/products").status_code == 200
    assert client.get(f"{enabled_base}/suppliers").status_code == 200
    inventory_disabled_reads = [
        client.get(f"{disabled_base}/inventory/movements"),
        client.get(f"{disabled_base}/count-sessions"),
        client.get(f"{disabled_base}/low-stock"),
        client.get(f"{disabled_base}/suppliers"),
        client.get(f"{disabled_base}/sales-returns"),
        client.get(f"{disabled_base}/purchase-orders"),
    ]
    for response in inventory_disabled_reads:
        assert response.status_code == 422, response.text
        assert response.json()["detail"] == "Inventory is disabled for this business."

    catalog_disabled = client.get(f"{disabled_base}/products")
    assert catalog_disabled.status_code == 422
    assert catalog_disabled.json()["detail"] == "Product catalog is disabled for this business."

    blocked = client.post(f"{disabled_base}/transfers", json={
        "product_id": product["id"], "quantity": "1",
        "from_name": "A", "to_name": "B",
    })
    assert blocked.status_code == 422
    assert blocked.json()["detail"] == "Inventory is disabled for this business."
    blocked_product = client.post(f"{disabled_base}/products", json={
        "name": "Tenant B disabled product", "unit_price": "5.00",
    })
    assert blocked_product.status_code == 422
    assert blocked_product.json()["detail"] == "Product catalog is disabled for this business."
    blocked_supplier = client.post(f"{disabled_base}/suppliers", json={
        "name": "Tenant B disabled supplier",
    })
    assert blocked_supplier.status_code == 422
    assert blocked_supplier.json()["detail"] == "Inventory is disabled for this business."
