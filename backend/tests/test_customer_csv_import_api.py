"""API regression for safe customer CSV duplicate detection."""

import csv
import io
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from test_api import (
    _configure_test_identity,
    _restore_test_identity,
    _sales_return_fixture,
)

from app.data_exchange import parse_import_csv
from app.main import app
from app.models import (
    AuditEvent,
    Business,
    BusinessMembership,
    Customer,
    Expense,
    ImportIdempotency,
    ImportJob,
    Product,
)
from app.security import AuthenticatedPrincipal, MembershipRole


def test_customer_csv_parser_preserves_quoted_commas_and_multiline_fields():
    output = io.StringIO(newline="")
    writer = csv.writer(output, lineterminator="\n")
    writer.writerow(["name", "email", "notes"])
    writer.writerow(["Acme, North", "contact@example.com", "Line one\nLine two"])

    rows = parse_import_csv(output.getvalue(), entity_type="customers")

    assert rows == [{
        "name": "Acme, North",
        "email": "contact@example.com",
        "notes": "Line one\nLine two",
    }]


def test_customer_csv_preview_detects_duplicate_emails_without_writes():
    engine, business_id, _, _ = _sales_return_fixture()
    with Session(engine) as session:
        session.add(Customer(
            business_id=business_id,
            name="Existing email customer",
            email="Existing@Example.com",
        ))
        session.commit()

    previous_factory, previous_resolver = _configure_test_identity(engine)
    client = TestClient(app)
    base = f"/api/v1/businesses/{business_id}/imports/customers.csv"
    duplicate_in_file = (
        "name,email\n"
        "First customer,duplicate@example.com\n"
        "Second customer,DUPLICATE@example.com\n"
    )
    duplicate_existing = "name,email\nNew customer,existing@example.com\n"
    try:
        with Session(engine) as session:
            customer_count_before = session.scalar(
                select(func.count()).select_from(Customer).where(
                    Customer.business_id == business_id,
                )
            )
            audit_count_before = session.scalar(
                select(func.count()).select_from(AuditEvent).where(
                    AuditEvent.business_id == business_id,
                )
            )
            import_job_count_before = session.scalar(
                select(func.count()).select_from(ImportJob).where(
                    ImportJob.business_id == business_id,
                )
            )

        in_file = client.post(
            f"{base}/preview", content=duplicate_in_file,
            headers={"Content-Type": "text/csv", "Idempotency-Key": str(uuid4())},
        )
        assert in_file.status_code == 200, in_file.text
        payload = in_file.json()
        assert payload["valid"] is False
        assert payload["write_performed"] is False
        assert {
            (error["row"], error["field"], error["code"], error.get("first_row"))
            for error in payload["errors"]
        } >= {(3, "email", "duplicate_in_file", 2)}

        existing = client.post(
            f"{base}/preview", content=duplicate_existing,
            headers={"Content-Type": "text/csv"},
        )
        assert existing.status_code == 200, existing.text
        assert existing.json()["valid"] is False
        assert {
            (error["field"], error["code"])
            for error in existing.json()["errors"]
        } >= {("email", "already_exists")}

        denied_import = client.post(
            base, content=duplicate_existing,
            headers={"Content-Type": "text/csv", "Idempotency-Key": str(uuid4())},
        )
        assert denied_import.status_code == 422, denied_import.text

        with Session(engine) as session:
            assert session.scalar(
                select(func.count()).select_from(Customer).where(
                    Customer.business_id == business_id,
                )
            ) == customer_count_before
            assert session.scalar(
                select(func.count()).select_from(AuditEvent).where(
                    AuditEvent.business_id == business_id,
                )
            ) == audit_count_before
            assert session.scalar(
                select(func.count()).select_from(ImportJob).where(
                    ImportJob.business_id == business_id,
                )
            ) == import_job_count_before
    finally:
        _restore_test_identity(previous_factory, previous_resolver)
        engine.dispose()



def test_owner_customer_csv_preview_is_read_only_then_import_records_audit():
    engine, business_id, _, _ = _sales_return_fixture()
    previous_factory, previous_resolver = _configure_test_identity(engine)
    client = TestClient(app)
    csv_text = "name,email,phone\nImported customer,imported@example.com,01000000000\n"
    base = f"/api/v1/businesses/{business_id}/imports/customers.csv"
    try:
        with Session(engine) as session:
            before_customers = session.scalar(
                select(func.count()).select_from(Customer).where(
                    Customer.business_id == business_id,
                )
            )
            before_audits = session.scalar(
                select(func.count()).select_from(AuditEvent).where(
                    AuditEvent.business_id == business_id,
                )
            )

        preview = client.post(
            f"{base}/preview", content=csv_text,
            headers={"Content-Type": "text/csv"},
        )
        assert preview.status_code == 200, preview.text
        assert preview.json()["valid"] is True
        assert preview.json()["row_count"] == 1
        assert preview.json()["write_performed"] is False

        with Session(engine) as session:
            assert session.scalar(
                select(func.count()).select_from(Customer).where(
                    Customer.business_id == business_id,
                )
            ) == before_customers
            assert session.scalar(
                select(func.count()).select_from(AuditEvent).where(
                    AuditEvent.business_id == business_id,
                )
            ) == before_audits

        imported = client.post(
            base, content=csv_text, headers={"Content-Type": "text/csv", "Idempotency-Key": str(uuid4())},
        )
        assert imported.status_code == 202, imported.text
        result = imported.json()
        assert result["entity_type"] == "customers"
        assert result["status"] == "completed"
        assert result["row_count"] == 1

        with Session(engine) as session:
            customer = session.scalar(select(Customer).where(
                Customer.business_id == business_id,
                Customer.email == "imported@example.com",
            ))
            assert customer is not None
            assert customer.name == "Imported customer"
            assert customer.phone == "01000000000"
            assert session.scalar(
                select(func.count()).select_from(Customer).where(
                    Customer.business_id == business_id,
                )
            ) == before_customers + 1
            assert session.scalar(
                select(func.count()).select_from(AuditEvent).where(
                    AuditEvent.business_id == business_id,
                    AuditEvent.action == "data_import.completed",
                )
            ) == 1
    finally:
        _restore_test_identity(previous_factory, previous_resolver)
        engine.dispose()



def test_staff_cannot_preview_or_execute_customer_csv_import():
    engine, business_id, _, _ = _sales_return_fixture()
    with Session(engine) as session:
        membership = session.scalar(select(BusinessMembership).where(
            BusinessMembership.business_id == business_id,
            BusinessMembership.user_subject == "test-subject",
        ))
        assert membership is not None
        membership.role = MembershipRole.STAFF
        session.commit()

    previous_factory, previous_resolver = _configure_test_identity(engine)
    client = TestClient(app)
    base = f"/api/v1/businesses/{business_id}/imports/customers.csv"
    csv_text = "name,email\nStaff customer,staff@example.com\n"
    try:
        with Session(engine) as session:
            customer_count_before = session.scalar(
                select(func.count()).select_from(Customer).where(
                    Customer.business_id == business_id,
                )
            )
            audit_count_before = session.scalar(
                select(func.count()).select_from(AuditEvent).where(
                    AuditEvent.business_id == business_id,
                )
            )

        preview = client.post(
            f"{base}/preview", content=csv_text,
            headers={"Content-Type": "text/csv"},
        )
        imported = client.post(
            base, content=csv_text,
            headers={"Content-Type": "text/csv", "Idempotency-Key": str(uuid4())},
        )
        assert preview.status_code == 403, preview.text
        assert imported.status_code == 403, imported.text

        with Session(engine) as session:
            assert session.scalar(
                select(func.count()).select_from(Customer).where(
                    Customer.business_id == business_id,
                )
            ) == customer_count_before
            assert session.scalar(
                select(func.count()).select_from(AuditEvent).where(
                    AuditEvent.business_id == business_id,
                )
            ) == audit_count_before
    finally:
        _restore_test_identity(previous_factory, previous_resolver)
        engine.dispose()


def test_customer_email_duplicate_check_is_scoped_to_current_business():
    engine, business_id, _, _ = _sales_return_fixture()
    with Session(engine) as session:
        foreign_business = Business(name="Foreign CSV workspace", currency_code="EGP")
        session.add(foreign_business)
        session.flush()
        session.add(Customer(
            business_id=foreign_business.id,
            name="Foreign customer",
            email="shared@example.com",
        ))
        session.commit()

    previous_factory, previous_resolver = _configure_test_identity(engine)
    client = TestClient(app)
    base = f"/api/v1/businesses/{business_id}/imports/customers.csv"
    csv_text = "name,email\nLocal customer,shared@example.com\n"
    try:
        preview = client.post(
            f"{base}/preview", content=csv_text,
            headers={"Content-Type": "text/csv"},
        )
        assert preview.status_code == 200, preview.text
        assert preview.json()["valid"] is True
        assert preview.json()["errors"] == []
        assert preview.json()["write_performed"] is False

        imported = client.post(
            base, content=csv_text, headers={"Content-Type": "text/csv", "Idempotency-Key": str(uuid4())},
        )
        assert imported.status_code == 202, imported.text
        with Session(engine) as session:
            local_customer = session.scalar(select(Customer).where(
                Customer.business_id == business_id,
                Customer.email == "shared@example.com",
            ))
            assert local_customer is not None
            assert local_customer.name == "Local customer"
            assert session.scalar(select(func.count()).select_from(Customer).where(
                Customer.email == "shared@example.com",
            )) == 2
    finally:
        _restore_test_identity(previous_factory, previous_resolver)
        engine.dispose()


def test_nonmember_cannot_export_or_import_customers_without_side_effects():
    engine, business_id, _, _ = _sales_return_fixture()
    with Session(engine) as session:
        membership = session.scalar(select(BusinessMembership).where(
            BusinessMembership.business_id == business_id,
            BusinessMembership.user_subject == "test-subject",
        ))
        assert membership is not None
        session.delete(membership)
        session.commit()

    previous_factory, previous_resolver = _configure_test_identity(engine)
    client = TestClient(app)
    base = f"/api/v1/businesses/{business_id}"
    csv_base = f"{base}/imports/customers.csv"
    csv_text = "name,email\nNonmember customer,nonmember@example.com\n"
    requests = {
        "export customers": lambda: client.get(f"{base}/exports/customers.csv"),
        "preview customer CSV": lambda: client.post(
            f"{csv_base}/preview", content=csv_text,
            headers={"Content-Type": "text/csv"},
        ),
        "execute customer CSV import": lambda: client.post(
            csv_base, content=csv_text,
            headers={"Content-Type": "text/csv", "Idempotency-Key": str(uuid4())},
        ),
    }
    try:
        for name, request in requests.items():
            with Session(engine) as session:
                customers_before = session.scalar(
                    select(func.count()).select_from(Customer).where(
                        Customer.business_id == business_id,
                    )
                )
                import_jobs_before = session.scalar(
                    select(func.count()).select_from(ImportJob).where(
                        ImportJob.business_id == business_id,
                    )
                )
                audits_before = session.scalar(
                    select(func.count()).select_from(AuditEvent).where(
                        AuditEvent.business_id == business_id,
                    )
                )

            response = request()
            assert response.status_code == 403, (
                f"{name}: expected 403, got {response.status_code}: {response.text}"
            )

            with Session(engine) as session:
                assert session.scalar(
                    select(func.count()).select_from(Customer).where(
                        Customer.business_id == business_id,
                    )
                ) == customers_before, f"{name}: must not create or delete customers"
                assert session.scalar(
                    select(func.count()).select_from(ImportJob).where(
                        ImportJob.business_id == business_id,
                    )
                ) == import_jobs_before, f"{name}: must not persist import jobs"
                assert session.scalar(
                    select(func.count()).select_from(AuditEvent).where(
                        AuditEvent.business_id == business_id,
                    )
                ) == audits_before, f"{name}: must not append audit events"
    finally:
        _restore_test_identity(previous_factory, previous_resolver)
        engine.dispose()

def test_nonmember_and_staff_cannot_export_or_import_supported_csv_entities_without_side_effects():
    engine, business_id, _, _ = _sales_return_fixture()
    with Session(engine) as session:
        session.add(BusinessMembership(
            business_id=business_id,
            user_subject="staff-subject",
            role=MembershipRole.STAFF,
        ))
        session.commit()

    previous_factory, previous_resolver = _configure_test_identity(engine)
    client = TestClient(app)
    base = f"/api/v1/businesses/{business_id}"
    customer_csv = "name,email\nCSV security candidate,csv-security@example.com\n"
    product_csv = (
        "name,sku,description,unit,unit_price,is_stock_tracked\n"
        "CSV security product,SEC-CSV-1,security test,unit,12.50,false\n"
    )
    csv_headers = {"Content-Type": "text/csv", "Idempotency-Key": str(uuid4())}
    requests = [
        ("export customers", lambda: client.get(f"{base}/exports/customers.csv")),
        ("export products", lambda: client.get(f"{base}/exports/products.csv")),
        ("export expenses", lambda: client.get(f"{base}/exports/expenses.csv")),
        ("preview customer import", lambda: client.post(
            f"{base}/imports/customers.csv/preview", content=customer_csv, headers=csv_headers,
        )),
        ("execute customer import", lambda: client.post(
            f"{base}/imports/customers.csv", content=customer_csv, headers=csv_headers,
        )),
        ("preview product import", lambda: client.post(
            f"{base}/imports/products.csv/preview", content=product_csv, headers=csv_headers,
        )),
        ("execute product import", lambda: client.post(
            f"{base}/imports/products.csv", content=product_csv, headers=csv_headers,
        )),
    ]

    def snapshot():
        with Session(engine) as session:
            return {
                "customers": session.scalar(
                    select(func.count()).select_from(Customer).where(
                        Customer.business_id == business_id,
                    )
                ),
                "products": session.scalar(
                    select(func.count()).select_from(Product).where(
                        Product.business_id == business_id,
                    )
                ),
                "expenses": session.scalar(
                    select(func.count()).select_from(Expense).where(
                        Expense.business_id == business_id,
                    )
                ),
                "import_jobs": session.scalar(
                    select(func.count()).select_from(ImportJob).where(
                        ImportJob.business_id == business_id,
                    )
                ),
                "audit_events": session.scalar(
                    select(func.count()).select_from(AuditEvent).where(
                        AuditEvent.business_id == business_id,
                    )
                ),
            }

    try:
        for subject in ("nonmember-subject", "staff-subject"):
            app.state.principal_resolver = (
                lambda request, subject=subject: AuthenticatedPrincipal(subject=subject)
            )
            for name, request in requests:
                before = snapshot()
                response = request()
                assert response.status_code == 403, (
                    f"{subject} {name}: expected 403, got {response.status_code}: {response.text}"
                )
                assert snapshot() == before, (
                    f"{subject} {name}: denied request changed protected rows or audit state"
                )
    finally:
        _restore_test_identity(previous_factory, previous_resolver)
        engine.dispose()


def test_owner_can_export_and_preview_supported_csv_entities():
    engine, business_id, _, _ = _sales_return_fixture()
    previous_factory, previous_resolver = _configure_test_identity(engine)
    client = TestClient(app)
    base = f"/api/v1/businesses/{business_id}"
    customer_csv = "name,email\nOwner CSV customer,owner-csv@example.com\n"
    product_csv = (
        "name,sku,description,unit,unit_price,is_stock_tracked\n"
        "Owner CSV product,OWNER-CSV-1,security test,unit,12.50,false\n"
    )
    headers = {"Content-Type": "text/csv"}
    tracked_models = (Customer, Product, Expense, ImportJob, AuditEvent)

    try:
        with Session(engine) as session:
            before = {
                model.__name__: session.scalar(
                    select(func.count()).select_from(model).where(
                        model.business_id == business_id,
                    )
                )
                for model in tracked_models
            }

        for entity in ("customers", "products", "expenses"):
            response = client.get(f"{base}/exports/{entity}.csv")
            assert response.status_code == 200, (
                f"owner export {entity}: expected 200, got {response.status_code}: {response.text}"
            )

        customer_preview = client.post(
            f"{base}/imports/customers.csv/preview",
            content=customer_csv,
            headers=headers,
        )
        assert customer_preview.status_code == 200, customer_preview.text
        assert customer_preview.json()["valid"] is True
        assert customer_preview.json()["write_performed"] is False

        product_preview = client.post(
            f"{base}/imports/products.csv/preview",
            content=product_csv,
            headers=headers,
        )
        assert product_preview.status_code == 200, product_preview.text
        assert product_preview.json()["valid"] is True
        assert product_preview.json()["write_performed"] is False

        with Session(engine) as session:
            after = {
                model.__name__: session.scalar(
                    select(func.count()).select_from(model).where(
                        model.business_id == business_id,
                    )
                )
                for model in tracked_models
            }
        assert after == before, "OWNER exports and previews must not mutate business data or audit state"
    finally:
        _restore_test_identity(previous_factory, previous_resolver)
        engine.dispose()


def test_customer_csv_commit_replays_same_result_without_duplicate_rows_or_audit():
    engine, business_id, _, _ = _sales_return_fixture()
    previous_factory, previous_resolver = _configure_test_identity(engine)
    client = TestClient(app)
    base = f"/api/v1/businesses/{business_id}/imports/customers.csv"
    csv_text = "name,email\nIdempotent customer,idem@example.com\n"
    headers = {"Content-Type": "text/csv", "Idempotency-Key": str(uuid4())}
    try:
        first = client.post(base, content=csv_text, headers=headers)
        second = client.post(base, content=csv_text, headers=headers)
        assert first.status_code == 202, first.text
        assert second.status_code == 202, second.text
        assert second.json() == first.json()
        with Session(engine) as session:
            assert session.scalar(select(func.count()).select_from(Customer).where(
                Customer.business_id == business_id, Customer.email == "idem@example.com",
            )) == 1
            assert session.scalar(select(func.count()).select_from(ImportJob).where(
                ImportJob.business_id == business_id,
            )) == 1
            assert session.scalar(select(func.count()).select_from(ImportIdempotency).where(
                ImportIdempotency.business_id == business_id,
            )) == 1
            assert session.scalar(select(func.count()).select_from(AuditEvent).where(
                AuditEvent.business_id == business_id, AuditEvent.action == "data_import.completed",
            )) == 1
    finally:
        _restore_test_identity(previous_factory, previous_resolver)
        engine.dispose()


def test_customer_csv_idempotency_key_rejects_different_payload_without_writes():
    engine, business_id, _, _ = _sales_return_fixture()
    previous_factory, previous_resolver = _configure_test_identity(engine)
    client = TestClient(app)
    base = f"/api/v1/businesses/{business_id}/imports/customers.csv"
    headers = {"Content-Type": "text/csv", "Idempotency-Key": str(uuid4())}
    try:
        first = client.post(base, content="name\nFirst payload\n", headers=headers)
        second = client.post(base, content="name\nDifferent payload\n", headers=headers)
        assert first.status_code == 202, first.text
        assert second.status_code == 409, second.text
        with Session(engine) as session:
            assert session.scalar(select(func.count()).select_from(Customer).where(
                Customer.business_id == business_id, Customer.name == "First payload",
            )) == 1
            assert session.scalar(select(func.count()).select_from(ImportJob).where(
                ImportJob.business_id == business_id,
            )) == 1
            assert session.scalar(select(func.count()).select_from(AuditEvent).where(
                AuditEvent.business_id == business_id, AuditEvent.action == "data_import.completed",
            )) == 1
    finally:
        _restore_test_identity(previous_factory, previous_resolver)
        engine.dispose()


def test_customer_csv_commit_requires_uuid_idempotency_key():
    engine, business_id, _, _ = _sales_return_fixture()
    previous_factory, previous_resolver = _configure_test_identity(engine)
    client = TestClient(app)
    base = f"/api/v1/businesses/{business_id}/imports/customers.csv"
    try:
        with Session(engine) as session:
            customers_before = session.scalar(select(func.count()).select_from(Customer).where(
                Customer.business_id == business_id,
            ))
        missing = client.post(base, content="name\nMissing key\n", headers={"Content-Type": "text/csv"})
        invalid = client.post(base, content="name\\nInvalid key\\n", headers={
            "Content-Type": "text/csv", "Idempotency-Key": "not-a-uuid",
        })
        assert missing.status_code == 422
        assert invalid.status_code == 422
        with Session(engine) as session:
            assert session.scalar(select(func.count()).select_from(Customer).where(
                Customer.business_id == business_id,
            )) == customers_before
            assert session.scalar(select(func.count()).select_from(ImportJob).where(
                ImportJob.business_id == business_id,
            )) == 0
    finally:
        _restore_test_identity(previous_factory, previous_resolver)
        engine.dispose()


def test_csv_preview_and_commit_share_utf8_byte_limit():
    engine, business_id, _, _ = _sales_return_fixture()
    previous_factory, previous_resolver = _configure_test_identity(engine)
    client = TestClient(app)
    base = f"/api/v1/businesses/{business_id}/imports/customers.csv"
    oversized = "name\\n" + ("ا" * 1_100_000) + "\\n"
    try:
        preview = client.post(base + "/preview", content=oversized, headers={"Content-Type": "text/csv"})
        commit = client.post(base, content=oversized, headers={
            "Content-Type": "text/csv", "Idempotency-Key": str(uuid4()),
        })
        assert preview.status_code == 422
        assert commit.status_code == 422
        with Session(engine) as session:
            assert session.scalar(select(func.count()).select_from(ImportJob).where(
                ImportJob.business_id == business_id,
            )) == 0
            assert session.scalar(select(func.count()).select_from(AuditEvent).where(
                AuditEvent.business_id == business_id, AuditEvent.action == "data_import.completed",
            )) == 0
    finally:
        _restore_test_identity(previous_factory, previous_resolver)
        engine.dispose()
