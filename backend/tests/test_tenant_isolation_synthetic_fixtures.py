"""Two-tenant isolation acceptance using synthetic, disposable SQLite fixtures only.

No Firebase sign-in, demo-session endpoint, provider, live database, or external
side effect is used. Every write is confined to this test's in-memory SQLite DB.
"""
from uuid import UUID

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.main import app
from app.models import Base
from app.security import AuthenticatedPrincipal


def test_two_synthetic_tenants_cannot_read_each_others_customers():
    engine = create_engine(
        "sqlite+pysqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    previous_factory = getattr(app.state, "session_factory", None)
    previous_resolver = getattr(app.state, "principal_resolver", None)
    app.state.session_factory = sessionmaker(bind=engine, expire_on_commit=False)
    actor = {"subject": "ten-01-owner-a", "authenticated": True}

    def resolve_principal(_request):
        if not actor["authenticated"]:
            return None
        return AuthenticatedPrincipal(actor["subject"])

    app.state.principal_resolver = resolve_principal

    def as_actor(subject: str | None) -> None:
        actor["authenticated"] = subject is not None
        actor["subject"] = subject or ""

    def tenant_snapshot(business_ids: tuple[str, str]):
        """Capture both tenants' business-scoped rows for no-side-effect assertions."""
        ids = tuple(UUID(item) for item in business_ids)
        with app.state.session_factory() as session:
            rows = []
            for table in Base.metadata.sorted_tables:
                if "business_id" in table.c:
                    statement = table.select().where(table.c.business_id.in_(ids))
                elif table.name == "businesses":
                    statement = table.select().where(table.c.id.in_(ids))
                else:
                    continue
                primary_key = list(table.primary_key.columns)
                if primary_key:
                    statement = statement.order_by(*primary_key)
                rows.append((table.name, tuple(tuple(row) for row in session.execute(statement).all())))
            return tuple(rows)

    try:
        client = TestClient(app, raise_server_exceptions=False)

        as_actor("ten-01-owner-a")
        created_a = client.post(
            "/api/v1/businesses",
            json={"name": "TEN01 Synthetic Workspace A", "currency_code": "EGP"},
        )
        assert created_a.status_code == 201, created_a.text
        business_a = created_a.json()["id"]
        customer_a = client.post(
            f"/api/v1/businesses/{business_a}/customers",
            json={"name": "TEN01 Synthetic Customer A"},
        )
        assert customer_a.status_code == 201, customer_a.text
        customer_a_id = customer_a.json()["id"]

        as_actor("ten-01-owner-b")
        created_b = client.post(
            "/api/v1/businesses",
            json={"name": "TEN01 Synthetic Workspace B", "currency_code": "EGP"},
        )
        assert created_b.status_code == 201, created_b.text
        business_b = created_b.json()["id"]
        customer_b = client.post(
            f"/api/v1/businesses/{business_b}/customers",
            json={"name": "TEN01 Synthetic Customer B"},
        )
        assert customer_b.status_code == 201, customer_b.text
        customer_b_id = customer_b.json()["id"]

        base_a = f"/api/v1/businesses/{business_a}"
        base_b = f"/api/v1/businesses/{business_b}"
        before_denials = tenant_snapshot((business_a, business_b))

        as_actor("ten-01-owner-a")
        list_a = client.get(f"{base_a}/customers")
        assert list_a.status_code == 200, list_a.text
        assert {item["id"] for item in list_a.json()} == {customer_a_id}
        assert "TEN01 Synthetic Customer B" not in list_a.text
        denied_b_list = client.get(f"{base_b}/customers")
        assert denied_b_list.status_code == 403, denied_b_list.text
        denied_b_detail = client.get(f"{base_b}/customers/{customer_b_id}")
        assert denied_b_detail.status_code == 403, denied_b_detail.text
        denied_b_workspace_patch = client.patch(base_b, json={"name": "TEN01 Cross-Tenant A-to-B"})
        assert denied_b_workspace_patch.status_code == 403, denied_b_workspace_patch.text
        denied_b_customer_patch = client.patch(
            f"{base_b}/customers/{customer_b_id}",
            json={"name": "TEN01 Cross-Tenant A-to-B"},
        )
        assert denied_b_customer_patch.status_code == 403, denied_b_customer_patch.text
        foreign_b_customer_patch_through_a = client.patch(
            f"{base_a}/customers/{customer_b_id}",
            json={"name": "TEN01 Foreign-ID A-to-B"},
        )
        assert foreign_b_customer_patch_through_a.status_code == 404, foreign_b_customer_patch_through_a.text
        assert tenant_snapshot((business_a, business_b)) == before_denials

        as_actor("ten-01-owner-b")
        list_b = client.get(f"{base_b}/customers")
        assert list_b.status_code == 200, list_b.text
        assert {item["id"] for item in list_b.json()} == {customer_b_id}
        assert "TEN01 Synthetic Customer A" not in list_b.text
        denied_a_list = client.get(f"{base_a}/customers")
        assert denied_a_list.status_code == 403, denied_a_list.text
        denied_a_detail = client.get(f"{base_a}/customers/{customer_a_id}")
        assert denied_a_detail.status_code == 403, denied_a_detail.text
        denied_a_workspace_patch = client.patch(base_a, json={"name": "TEN01 Cross-Tenant B-to-A"})
        assert denied_a_workspace_patch.status_code == 403, denied_a_workspace_patch.text
        denied_a_customer_patch = client.patch(
            f"{base_a}/customers/{customer_a_id}",
            json={"name": "TEN01 Cross-Tenant B-to-A"},
        )
        assert denied_a_customer_patch.status_code == 403, denied_a_customer_patch.text
        foreign_a_customer_patch_through_b = client.patch(
            f"{base_b}/customers/{customer_a_id}",
            json={"name": "TEN01 Foreign-ID B-to-A"},
        )
        assert foreign_a_customer_patch_through_b.status_code == 404, foreign_a_customer_patch_through_b.text
        assert tenant_snapshot((business_a, business_b)) == before_denials

        as_actor(None)
        assert client.get(f"{base_a}/customers").status_code == 401
        assert client.get(f"{base_b}/customers").status_code == 401
        assert tenant_snapshot((business_a, business_b)) == before_denials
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
