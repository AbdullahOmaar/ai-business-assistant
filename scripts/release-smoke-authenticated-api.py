#!/usr/bin/env python3
"""Exercise the exact candidate API with disposable PostgreSQL and trusted test principals.

This is an in-process HTTP integration smoke, not a live Firebase/Production test.
The test-only principal resolver is installed through FastAPI dependency_overrides;
the production Firebase verifier is covered separately by backend/tests/test_firebase_auth.py.
All database records live only in the ephemeral GitHub Actions PostgreSQL service.
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from uuid import UUID

from sqlalchemy import create_engine, text

from fastapi import HTTPException, Request
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[1] / "backend"
sys.path.insert(0, str(BACKEND_DIR))

# Build the in-process API with the same explicit Demo Preview policy used by
# this synthetic acceptance smoke. Set these before importing app.main because
# its CORS middleware resolves cors_settings() during application construction.
os.environ["VERCEL_ENV"] = "preview"
os.environ["AIBA_DEPLOYMENT_MODE"] = "demo"

from app.dependencies import get_principal
from app.models import Base, PlatformPlan, PlatformPlanLimit
from app.main import app
from app.security import AuthenticatedPrincipal
from app.cors import cors_settings


def fail(message: str) -> None:
    raise RuntimeError(message)


def main() -> None:
    expected_sha = os.environ.get("EXPECTED_API_COMMIT", "").strip()
    actual_sha = subprocess.check_output(
        ["git", "rev-parse", "HEAD"], text=True
    ).strip()
    if not expected_sha or actual_sha != expected_sha:
        fail("Smoke checkout does not match the expected pull-request head SHA.")

    # version_info uses this deployment metadata variable. Bind it to the
    # already verified checkout so the API's own version route proves the
    # process is serving the exact candidate commit.
    os.environ["VERCEL_GIT_COMMIT_SHA"] = actual_sha
    os.environ["VERCEL_ENV"] = "preview"

    run_suffix = (
        f"{os.environ.get('GITHUB_RUN_ID', 'local')}-"
        f"{os.environ.get('GITHUB_RUN_ATTEMPT', '1')}"
    )
    owner_token = f"qa-owner-{run_suffix}"
    other_token = f"qa-other-{run_suffix}"
    principals = {
        owner_token: AuthenticatedPrincipal(
            subject=f"qa:release-smoke:owner:{run_suffix}"
        ),
        other_token: AuthenticatedPrincipal(
            subject=f"qa:release-smoke:other:{run_suffix}"
        ),
    }

    def trusted_test_resolver(request: Request) -> AuthenticatedPrincipal:
        authorization = request.headers.get("authorization", "")
        scheme, _, token = authorization.partition(" ")
        if scheme.lower() != "bearer" or token not in principals:
            raise HTTPException(status_code=401, detail="A test bearer identity is required.")
        return principals[token]

    previous_resolver = getattr(app.state, "principal_resolver", None)
    app.state.principal_resolver = trusted_test_resolver
    app.dependency_overrides[get_principal] = trusted_test_resolver
    # Seed only the disposable CI PostgreSQL DB with an explicit published trial plan.
    database_url = os.environ.get("DATABASE_URL", "").strip()
    if not database_url:
        fail("DATABASE_URL is required to seed the disposable default trial plan.")
    seed_engine = create_engine(database_url)
    try:
        with seed_engine.begin() as connection:
            connection.execute(text("INSERT INTO platform_plans "
                "(id, plan_key, version, name_ar, name_en, status, is_default_trial, "
                "created_by_subject, updated_by_subject) "
                "VALUES (gen_random_uuid(), 'qa-default-trial', 1, 'خطة اختبار', "
                "'QA Default Trial', 'published', TRUE, 'qa-platform-admin', 'qa-platform-admin') "
                "ON CONFLICT (plan_key, version) DO NOTHING"))
            connection.execute(text(
                "INSERT INTO platform_plan_limits (id, plan_id, limit_key, limit_value) "
                "SELECT gen_random_uuid(), id, 'whatsapp.trial_days', 14 "
                "FROM platform_plans WHERE plan_key = 'qa-default-trial' AND version = 1 "
                "ON CONFLICT (plan_id, limit_key) DO UPDATE SET limit_value = 14"
            ))
            connection.execute(text(
                "UPDATE platform_plans SET is_default_trial = FALSE "
                "WHERE plan_key <> 'qa-default-trial' AND is_default_trial = TRUE"
            ))
    finally:
        seed_engine.dispose()
    headers_owner = {"Authorization": f"Bearer {owner_token}"}
    headers_other = {"Authorization": f"Bearer {other_token}"}

    try:
        with TestClient(app) as client:
            # Exercise the application's installed CORS middleware in-process.
            # These are synthetic CI origins, not proof of published provider headers.
            allowed_origins = cors_settings()
            if not allowed_origins:
                fail("Candidate CORS policy returned no exact allowed origins.")
            for allowed_origin in allowed_origins:
                preflight = client.options(
                    "/health",
                    headers={
                        "Origin": allowed_origin,
                        "Access-Control-Request-Method": "GET",
                        "Access-Control-Request-Headers": "content-type",
                    },
                )
                if (
                    preflight.status_code != 200
                    or preflight.headers.get("access-control-allow-origin") != allowed_origin
                ):
                    fail("Exact allowed-origin preflight did not echo only its configured origin.")
                actual = client.get("/health", headers={"Origin": allowed_origin})
                if (
                    actual.status_code != 200
                    or actual.headers.get("access-control-allow-origin") != allowed_origin
                ):
                    fail("Exact allowed-origin health request was not readable by the allowed origin.")

            allowed_host = allowed_origins[0].split("://", 1)[1]
            rejected_origin = f"https://{allowed_host}.attacker.example"
            rejected = client.options(
                "/health",
                headers={
                    "Origin": rejected_origin,
                    "Access-Control-Request-Method": "GET",
                    "Access-Control-Request-Headers": "content-type",
                },
            )
            if (
                rejected.status_code != 400
                or "access-control-allow-origin" in rejected.headers
            ):
                fail("Unlisted lookalike origin was not rejected without ACAO.")

            version = client.get("/version")
            if version.status_code != 200:
                fail(f"Candidate /version returned HTTP {version.status_code}.")
            version_body = version.json()
            if version_body.get("commit") != actual_sha[:12]:
                fail("Candidate API /version does not report the exact checked-out SHA.")

            ready = client.get("/readyz")
            if ready.status_code != 200:
                fail(f"Candidate API /readyz returned HTTP {ready.status_code}.")

            unauthenticated = client.get("/api/v1/businesses")
            if unauthenticated.status_code != 401:
                fail("Unauthenticated workspace listing was not rejected with HTTP 401.")

            def create_workspace(name: str, headers: dict[str, str]) -> str:
                response = client.post(
                    "/api/v1/businesses",
                    headers=headers,
                    json={
                        "name": name,
                        "currency_code": "EGP",
                        "locale": "en",
                        "timezone": "Africa/Cairo",
                    },
                )
                if response.status_code != 201:
                    fail(f"Workspace creation failed with HTTP {response.status_code}: {response.text[:300]}")
                workspace_id = response.json().get("id")
                if not workspace_id:
                    fail("Workspace creation response did not include an ID.")
                return workspace_id

            owner_business_id = create_workspace(
                f"AIBA candidate smoke owner {run_suffix}", headers_owner
            )
            other_business_id = create_workspace(
                f"AIBA candidate smoke other {run_suffix}", headers_other
            )

            # Both newly created workspaces must default closed, and an
            # owner must not self-grant a paid core module through the legacy
            # BusinessSetting endpoint.
            for workspace_id, headers in (
                (owner_business_id, headers_owner),
                (other_business_id, headers_other),
            ):
                features = client.get(
                    f"/api/v1/businesses/{workspace_id}/features", headers=headers
                )
                if features.status_code != 200:
                    fail(f"Feature snapshot failed with HTTP {features.status_code}.")
                for feature in ("invoices", "inventory", "accounting"):
                    if features.json()["features"][feature]["enabled"] is not False:
                        fail(f"New workspace unexpectedly starts with {feature} enabled.")

            blocked_self_grant = client.put(
                f"/api/v1/businesses/{owner_business_id}/settings/invoices.enabled",
                headers=headers_owner,
                json={"setting_value": "true"},
            )
            if blocked_self_grant.status_code != 403:
                fail(
                    "New workspace owner self-grant was not rejected with HTTP 403: "
                    f"received HTTP {blocked_self_grant.status_code}."
                )

            # The rest of this smoke exercises the grandfathered owner path.
            # Mark only the synthetic owner workspace as legacy in this
            # disposable PostgreSQL database; this is a test fixture, never
            # a production mutation or an owner-facing API.
            database_url = os.environ.get("DATABASE_URL", "").strip()
            if not database_url:
                fail("DATABASE_URL is required to prepare the disposable legacy smoke tenant.")
            engine = create_engine(database_url)
            try:
                with engine.begin() as connection:
                    result = connection.execute(
                        text(
                            "UPDATE businesses SET legacy_core_access = TRUE "
                            "WHERE id = :business_id"
                        ),
                        {"business_id": UUID(owner_business_id)},
                    )
                    if result.rowcount != 1:
                        fail("Could not mark the synthetic owner workspace as legacy.")
                    # This disposable workspace must exercise the legacy fallback,
                    # not the newly assigned plan entitlement path.
                    connection.execute(
                        text(
                            "UPDATE platform_plan_assignments SET is_current = FALSE "
                            "WHERE business_id = :business_id AND is_current = TRUE"
                        ),
                        {"business_id": UUID(owner_business_id)},
                    )
            finally:
                engine.dispose()

            invoice_enable = client.put(
                f"/api/v1/businesses/{owner_business_id}/settings/invoices.enabled",
                headers=headers_owner,
                json={"setting_value": "true"},
            )
            if invoice_enable.status_code != 200:
                fail(
                    "Grandfathered synthetic owner could not enable invoices: "
                    f"HTTP {invoice_enable.status_code}."
                )

            owner_workspaces = client.get("/api/v1/businesses", headers=headers_owner)
            other_workspaces = client.get("/api/v1/businesses", headers=headers_other)
            if owner_workspaces.status_code != 200 or {
                row.get("id") for row in owner_workspaces.json()
            } != {owner_business_id}:
                fail("Owner workspace listing leaked or omitted workspace membership.")
            if other_workspaces.status_code != 200 or {
                row.get("id") for row in other_workspaces.json()
            } != {other_business_id}:
                fail("Second identity workspace listing leaked or omitted workspace membership.")

            invoice_number = f"AIBA-SMOKE-{run_suffix}"
            invoice_url = f"/api/v1/businesses/{owner_business_id}/invoices"
            invoice_payload = {
                "invoice_number": invoice_number,
                "currency_code": "EGP",
                "discount_rate": "0",
                "tax_rate": "0",
                "notes": "Automated candidate smoke; non-issued QA draft only.",
                "lines": [{
                    "description": "QA smoke item original",
                    "quantity": "1",
                    "unit_price": "10.00",
                }],
            }
            created = client.post(invoice_url, headers=headers_owner, json=invoice_payload)
            if created.status_code != 201:
                fail(f"Draft invoice creation failed with HTTP {created.status_code}: {created.text[:300]}")
            invoice_id = created.json().get("id")
            if not invoice_id:
                fail("Draft invoice creation response did not include an ID.")

            edited_payload = {
                **invoice_payload,
                "notes": "Automated candidate smoke; edited non-issued QA draft only.",
                "lines": [{
                    "description": "QA smoke item updated",
                    "quantity": "1",
                    "unit_price": "12.00",
                }],
            }
            edited = client.patch(
                f"{invoice_url}/{invoice_id}",
                headers=headers_owner,
                json=edited_payload,
            )
            if edited.status_code != 200:
                fail(f"Draft invoice edit failed with HTTP {edited.status_code}: {edited.text[:300]}")

            listed = client.get(invoice_url, headers=headers_owner)
            if listed.status_code != 200:
                fail(f"Draft invoice list reload failed with HTTP {listed.status_code}: {listed.text[:500]}")
            if not any(row.get("id") == invoice_id for row in listed.json()):
                fail("The edited draft is absent from the authenticated workspace invoice list.")

            reloaded = client.get(
                f"{invoice_url}/{invoice_id}",
                headers=headers_owner,
            )
            if reloaded.status_code != 200:
                fail(
                    f"Draft invoice detail reload failed with HTTP {reloaded.status_code}: "
                    f"{reloaded.text[:500]} (invoice_id={invoice_id}, business_id={owner_business_id})"
                )
            saved = reloaded.json()
            lines = saved.get("lines", [])
            if not (
                saved.get("status") == "draft"
                and saved.get("invoice_number") == invoice_number
                and saved.get("currency_code") == "EGP"
                and float(saved.get("total", 0)) == 12.0
                and len(lines) == 1
                and lines[0].get("description") == "QA smoke item updated"
                and float(lines[0].get("unit_price", 0)) == 12.0
            ):
                fail("Reloaded candidate draft did not match the persisted edit.")

            audit_url = f"/api/v1/businesses/{owner_business_id}/audit-events?target_type=invoice"
            audit_before = client.get(
                audit_url, headers=headers_owner
            )
            if audit_before.status_code != 200:
                fail(f"Invoice audit read failed with HTTP {audit_before.status_code}.")
            audit_items = audit_before.json().get("items", [])
            actions = {
                item.get("action") for item in audit_items
                if item.get("target_id") == invoice_id
            }
            if actions != {"invoice.created", "invoice.draft_updated"}:
                fail("Invoice create/edit audit events are missing or unexpected.")

            cross_tenant = client.get(
                f"{invoice_url}/{invoice_id}",
                headers=headers_other,
            )
            if cross_tenant.status_code != 403:
                fail(f"Cross-tenant invoice read returned HTTP {cross_tenant.status_code}, expected 403.")

            foreign_workspace = client.get(
                f"/api/v1/businesses/{owner_business_id}", headers=headers_other
            )
            if foreign_workspace.status_code != 403:
                fail(f"Cross-tenant workspace read returned HTTP {foreign_workspace.status_code}, expected 403.")

            reverse_foreign_workspace = client.get(
                f"/api/v1/businesses/{other_business_id}", headers=headers_owner
            )
            if reverse_foreign_workspace.status_code != 403:
                fail(
                    "Reverse cross-tenant workspace read returned "
                    f"HTTP {reverse_foreign_workspace.status_code}, expected 403."
                )

            denied_audit = client.get(
                audit_url, headers=headers_other
            )
            if denied_audit.status_code != 403:
                fail(f"Cross-tenant audit read returned HTTP {denied_audit.status_code}, expected 403.")

            audit_after = client.get(
                audit_url, headers=headers_owner
            )
            if audit_after.status_code != 200 or audit_after.json().get("total") != audit_before.json().get("total"):
                fail("Rejected cross-tenant reads changed the owner's audit history.")

            print(
                "PASS: exact candidate API SHA; readiness; unauthenticated denial; "
                "two isolated identities/workspaces; bidirectional cross-tenant workspace denial; "
                "exact-origin CORS positive preflight/GET and lookalike-origin rejection; "
                "EGP draft create/edit/reload; invoice audit events; "
                "cross-tenant invoice/workspace/audit denial."
            )
            print(
                "All test data is confined to the disposable CI PostgreSQL service. "
                "No live Firebase account, Production database, issue/post/void, "
                "payment, deletion, or external message was used."
            )
    finally:
        app.dependency_overrides.pop(get_principal, None)
        app.state.principal_resolver = previous_resolver


if __name__ == "__main__":
    main()
