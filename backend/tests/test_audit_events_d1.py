"""3A-958 D1: the interactive activity log — actor filter, date-range
filters, business-level CSV export, and the owner-only contract.

The list endpoint stays owner-only (the matrix row pins the denial);
the export mirrors the platform-admin export (same columns and
headers) and is a pure read — exporting writes no audit row.
"""

import csv
import io
from datetime import datetime
from uuid import UUID

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.main import app
from app.models import AuditEvent, Base, BusinessMembership, MembershipRole
from app.security import AuthenticatedPrincipal

OWNER_A = "d1-owner-a"
STAFF_A = "d1-staff-a"
OWNER_B = "d1-owner-b"


def _environment():
    engine = create_engine(
        "sqlite+pysqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    previous_factory = getattr(app.state, "session_factory", None)
    previous_resolver = getattr(app.state, "principal_resolver", None)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    app.state.session_factory = factory
    subject = {"value": OWNER_A}

    def resolver(request):
        return AuthenticatedPrincipal(subject["value"])

    app.state.principal_resolver = resolver
    return factory, subject, previous_factory, previous_resolver


def _restore(previous_factory, previous_resolver):
    if previous_factory is None:
        del app.state.session_factory
    else:
        app.state.session_factory = previous_factory
    if previous_resolver is None:
        del app.state.principal_resolver
    else:
        app.state.principal_resolver = previous_resolver


def _setup():
    factory, subject, previous_factory, previous_resolver = _environment()
    client = TestClient(app, raise_server_exceptions=False)
    business_a = client.post(
        "/api/v1/businesses", json={"name": "D1 A", "currency_code": "EGP"}
    )
    assert business_a.status_code == 201, business_a.text
    a_id = business_a.json()["id"]
    subject["value"] = OWNER_B
    business_b = client.post(
        "/api/v1/businesses", json={"name": "D1 B", "currency_code": "EGP"}
    )
    assert business_b.status_code == 201, business_b.text
    b_id = business_b.json()["id"]
    subject["value"] = OWNER_A
    with factory() as session:
        session.add(
            BusinessMembership(
                business_id=UUID(a_id),
                user_subject=STAFF_A,
                role=MembershipRole.STAFF,
            )
        )
        # Three events: two by the owner (January and March), one by
        # staff (February). Explicit timestamps — SQLite's server-side
        # clock has one-second resolution and ties would make the
        # date-range assertions flaky.
        for action, actor, when in (
            ("invoice.created", OWNER_A, datetime(2026, 1, 10, 9, 0, 0)),
            ("payment.recorded", STAFF_A, datetime(2026, 2, 10, 9, 0, 0)),
            ("customer.created", OWNER_A, datetime(2026, 3, 10, 9, 0, 0)),
        ):
            session.add(
                AuditEvent(
                    business_id=UUID(a_id),
                    actor_subject=actor,
                    action=action,
                    target_type="invoice",
                    target_id="target-1",
                    created_at=when,
                )
            )
        session.add(
            AuditEvent(
                business_id=UUID(b_id),
                actor_subject=OWNER_B,
                action="invoice.created",
                target_type="invoice",
                target_id="target-b",
                created_at=datetime(2026, 2, 10, 9, 0, 0),
            )
        )
        session.commit()
    return client, factory, subject, a_id, b_id, previous_factory, previous_resolver


def _parse_csv(response):
    text = response.text.lstrip("\ufeff")
    return list(csv.reader(io.StringIO(text)))


def test_owner_lists_events_and_actor_filter_is_exact():
    client, _factory, subject, a_id, _b_id, prev_f, prev_r = _setup()
    try:
        subject["value"] = OWNER_A
        page = client.get(f"/api/v1/businesses/{a_id}/audit-events")
        assert page.status_code == 200, page.text
        # 4, not 3: creating the business via the API writes its own
        # business.created row (Wave A ACT-015) alongside the three
        # seeded events.
        assert page.json()["total"] == 4
        staff_only = client.get(
            f"/api/v1/businesses/{a_id}/audit-events",
            params={"actor_subject": STAFF_A},
        )
        assert staff_only.status_code == 200, staff_only.text
        assert staff_only.json()["total"] == 1
        assert staff_only.json()["items"][0]["action"] == "payment.recorded"
        owner_only = client.get(
            f"/api/v1/businesses/{a_id}/audit-events",
            params={"actor_subject": OWNER_A},
        )
        # 3, not 2: the two seeded owner events + business.created.
        assert owner_only.json()["total"] == 3
        nobody = client.get(
            f"/api/v1/businesses/{a_id}/audit-events",
            params={"actor_subject": "no-such-subject"},
        )
        assert nobody.json()["total"] == 0
    finally:
        _restore(prev_f, prev_r)


def test_date_range_filters_and_reversed_range_is_422():
    client, _factory, subject, a_id, _b_id, prev_f, prev_r = _setup()
    try:
        subject["value"] = OWNER_A
        february = client.get(
            f"/api/v1/businesses/{a_id}/audit-events",
            params={
                "start_at": "2026-02-01T00:00:00Z",
                "end_at": "2026-02-28T23:59:59Z",
            },
        )
        assert february.status_code == 200, february.text
        assert february.json()["total"] == 1
        assert february.json()["items"][0]["action"] == "payment.recorded"
        reversed_range = client.get(
            f"/api/v1/businesses/{a_id}/audit-events",
            params={
                "start_at": "2026-03-01T00:00:00Z",
                "end_at": "2026-01-01T00:00:00Z",
            },
        )
        assert reversed_range.status_code == 422, reversed_range.text
    finally:
        _restore(prev_f, prev_r)


def test_staff_outsider_and_cross_tenant_owner_are_denied():
    client, _factory, subject, a_id, _b_id, prev_f, prev_r = _setup()
    try:
        subject["value"] = STAFF_A
        staff = client.get(f"/api/v1/businesses/{a_id}/audit-events")
        assert staff.status_code == 403, staff.text
        subject["value"] = "d1-outsider"
        outsider = client.get(f"/api/v1/businesses/{a_id}/audit-events")
        assert outsider.status_code == 403, outsider.text
        subject["value"] = OWNER_B
        cross = client.get(f"/api/v1/businesses/{a_id}/audit-events")
        assert cross.status_code == 403, cross.text
        # The cross-tenant owner sees only their own business's trail.
        own = client.get(f"/api/v1/businesses/{_b_id}/audit-events")
        assert own.status_code == 200, own.text
        # 2, not 1: the seeded event + business B's own business.created.
        assert own.json()["total"] == 2
        assert {row["target_id"] for row in own.json()["items"]} == {"target-b", str(_b_id)}
    finally:
        _restore(prev_f, prev_r)


def test_export_csv_same_columns_filters_and_headers():
    client, _factory, subject, a_id, _b_id, prev_f, prev_r = _setup()
    try:
        subject["value"] = OWNER_A
        export = client.get(f"/api/v1/businesses/{a_id}/audit-events/export.csv")
        assert export.status_code == 200, export.text
        assert "text/csv" in export.headers["content-type"]
        # "4", not "3": the three seeded events + business.created.
        assert export.headers["x-export-row-count"] == "4"
        assert export.headers["x-export-truncated"] == "false"
        rows = _parse_csv(export)
        assert rows[0] == [
            "created_at", "action", "actor_subject", "business_id",
            "business_name", "target_type", "target_id",
        ]
        assert len(rows) == 5  # header + 4 events
        assert {row[1] for row in rows[1:]} == {
            "invoice.created", "payment.recorded", "customer.created",
            "business.created",
        }
        assert {row[4] for row in rows[1:]} == {"D1 A"}
        # The export honours the same filters as the list endpoint.
        filtered = client.get(
            f"/api/v1/businesses/{a_id}/audit-events/export.csv",
            params={"actor_subject": STAFF_A},
        )
        assert filtered.status_code == 200, filtered.text
        filtered_rows = _parse_csv(filtered)
        assert len(filtered_rows) == 2
        assert filtered_rows[1][1] == "payment.recorded"
        assert filtered.headers["x-export-row-count"] == "1"
        reversed_range = client.get(
            f"/api/v1/businesses/{a_id}/audit-events/export.csv",
            params={
                "start_at": "2026-03-01T00:00:00Z",
                "end_at": "2026-01-01T00:00:00Z",
            },
        )
        assert reversed_range.status_code == 422, reversed_range.text
        # Exporting is a pure read: no audit row is written for it.
        with _factory() as session:
            events = session.scalars(
                select(AuditEvent).where(AuditEvent.business_id == UUID(a_id))
            ).all()
        assert len(events) == 4
    finally:
        _restore(prev_f, prev_r)


def test_export_denies_staff_outsider_and_cross_tenant():
    client, _factory, subject, a_id, _b_id, prev_f, prev_r = _setup()
    try:
        subject["value"] = STAFF_A
        assert client.get(
            f"/api/v1/businesses/{a_id}/audit-events/export.csv"
        ).status_code == 403
        subject["value"] = "d1-outsider"
        assert client.get(
            f"/api/v1/businesses/{a_id}/audit-events/export.csv"
        ).status_code == 403
        subject["value"] = OWNER_B
        assert client.get(
            f"/api/v1/businesses/{a_id}/audit-events/export.csv"
        ).status_code == 403
    finally:
        _restore(prev_f, prev_r)


def test_export_truncation_header_caps_rows():
    client, _factory, subject, a_id, _b_id, prev_f, prev_r = _setup()
    try:
        subject["value"] = OWNER_A
        export = client.get(
            f"/api/v1/businesses/{a_id}/audit-events/export.csv",
            params={"limit": 2},
        )
        assert export.status_code == 200, export.text
        assert export.headers["x-export-truncated"] == "true"
        assert export.headers["x-export-row-count"] == "2"
        assert len(_parse_csv(export)) == 3  # header + 2 rows
    finally:
        _restore(prev_f, prev_r)
