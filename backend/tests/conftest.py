"""Suite-wide fixtures.

The API rate limiter uses production-sized defaults; the test suite raises
its synthetic request ceilings. Legacy integration tests also model
workspaces that existed before platform plan entitlements were introduced.
Their feature grants are seeded explicitly in the test database, while
new-tenant entitlement tests opt out and assert fail-closed defaults.
"""
from __future__ import annotations

import os
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, event, inspect, select, text
from sqlalchemy.orm import Session as OrmSession

from app import core_features_api
from app.models import (
    Base, Business, BusinessSetting, PlatformPlan, PlatformPlanFeature, PlatformPlanLimit,
)

_LEGACY_CORE_FEATURES = ("invoices", "inventory", "accounting", "catalog")
_LEGACY_TEST_FILES = {
    "test_api.py",
    "test_assistant_execution.py",
    "test_api_contracts.py",
    "test_byok_gemini.py",
    "test_byok_keys.py",
    "test_durable_engine.py",
    "test_employee_driver_flag.py",
    "test_employee_wage_basis.py",
    "test_hr_api.py",
    "test_ledger_posting.py",
    "test_mcp_server.py",
    "test_wave_a2_byok_durable.py",
    "test_wave_a3_durable_gaps.py",
    "test_assistant_inventory_coverage.py",
    "test_bulk_operations.py",
    "test_csv_export_formula_injection_api.py",
    "test_customer_csv_import_api.py",
    "test_customer_orders_acceptance.py",
    "test_driver_trips_table.py",
    "test_financial_report_tenant_privacy.py",
    "test_inventory_acceptance.py",
    "test_inventory_count.py",
    "test_inventory_transfers.py",
    "test_invoice_duplicate.py",
    "test_invoice_lifecycle_edges.py",
    "test_invoice_reference_states.py",
    "test_invoice_second_unit.py",
    "test_invoice_transport_block.py",
    "test_operations.py",
    "test_payables_aging.py",
    "test_postgres_financial_concurrency.py",
    "test_product_second_unit.py",
    "test_products_reorder_point_repair.py",
    "test_purchase_order_approval_api.py",
    "test_purchase_order_duplicate.py",
    "test_route_role_tenant_matrix.py",
    "test_sales_return_regressions.py",
    "test_stock_movement_retry_reproduction.py",
    "test_t39_purchase_order_workflow_api.py",
    "test_transport_acceptance_cycle.py",
    "test_transport_settings.py",
    "test_business_tenant_boundaries.py",
    "test_business_timezone_reporting.py",
    "test_cashbox.py",
    "test_core_features_api.py",
    "test_credit_note_issuance.py",
    "test_customer_orders.py",
    "test_customer_statement_query.py",
    "test_extended_route_snapshot_matrix.py",
    "test_foreign_business_workflows.py",
    "test_foreign_invoice_references.py",
    "test_foreign_resource_id_side_effects.py",
    "test_ledger_cutover.py",
    "test_ledger_hooks.py",
    "test_recurring_schedule_customer_active.py",
    "test_recurring_schedule_customer_state.py",
    "test_report_indexes.py",
    "test_services.py",
    "test_stock_movement_idempotency_api.py",
    "test_t39_inventory_movements_api.py",
    "test_t39_purchase_receiving_api.py",
    "test_wave_a1_audit_events_guards.py",
    "test_wave_b1_ledger_gaps.py",
    "test_wave_b2_period_locks.py",
}
_MODULE_LEGACY_WORKSPACE_FILES = {
    # These modules create their database and initial workspace in a
    # module-scoped fixture, before function-scoped autouse fixtures run.
    "test_api_contracts.py",
    "test_byok_gemini.py",
    "test_byok_keys.py",
    "test_durable_engine.py",
    "test_hr_api.py",
    "test_wave_a3_durable_gaps.py",
}
# TestClient executes synchronous route handlers on worker threads.
# Plain module flags intentionally cross that thread boundary; ContextVar
# values set by pytest do not propagate into those worker threads.
_seed_legacy_defaults = False
_seed_default_trial_plan = False


@pytest.fixture(scope="session", autouse=True)
def _raise_rate_limit_ceilings_for_suite():
    for scope in (
        "BUSINESS_CREATE",
        "INVITATION_ACCEPT",
        "ASSISTANT_CHAT",
        "ASSISTANT_EXECUTION",
        "CSV_IMPORT",
    ):
        os.environ.setdefault(f"RATE_LIMIT_{scope}_PER_MINUTE", "100000")
    yield


@pytest.fixture(scope="module", autouse=True)
def _model_module_legacy_workspaces_explicitly(request):
    """Prepare legacy module-scoped DB/client fixtures before they create tenants."""
    global _seed_legacy_defaults, _seed_default_trial_plan
    if request.node.path.name not in _MODULE_LEGACY_WORKSPACE_FILES:
        yield
        return
    previous_legacy = _seed_legacy_defaults
    previous_plan = _seed_default_trial_plan
    previous_assign = core_features_api._assign_default_trial_plan
    _seed_legacy_defaults = True
    _seed_default_trial_plan = False
    # These older modules exercise legacy workflow surfaces, not onboarding.
    # Keep production onboarding strict; only their synthetic API clients omit
    # plan provisioning to preserve the historical fixtures.
    core_features_api._assign_default_trial_plan = lambda *args, **kwargs: None
    try:
        yield
    finally:
        core_features_api._assign_default_trial_plan = previous_assign
        _seed_legacy_defaults = previous_legacy
        _seed_default_trial_plan = previous_plan


@pytest.fixture(autouse=True)
def _model_legacy_workspaces_explicitly(request, monkeypatch):
    """Seed pre-entitlement grants only in tests of existing core workflows."""
    enabled = (
        request.node.path.name in _LEGACY_TEST_FILES
        and request.node.get_closest_marker("new_tenant") is None
        and request.node.name not in {
            "test_workspace_creation_rolls_back_business_owner_identity_and_audit_together",
            "test_workspace_creation_without_selected_default_plan_fails_closed_without_partial_rows",
            "test_workspace_creation_assigns_published_default_plan_and_exact_14_day_trial",
        }
    )
    global _seed_legacy_defaults, _seed_default_trial_plan
    previous_legacy = _seed_legacy_defaults
    previous_plan = _seed_default_trial_plan
    _seed_legacy_defaults = enabled
    # Existing workflow tests model grandfathered pre-plan tenants. New
    # provisioning tests run the production default-plan assignment path.
    _seed_default_trial_plan = (
        request.node.name != "test_workspace_creation_without_selected_default_plan_fails_closed_without_partial_rows"
        and request.node.path.name not in {
            "test_transport_settings.py",
            "test_product_second_unit.py",
            "test_transport_acceptance_cycle.py",
            "test_platform_plans_api.py",
        }
    )
    if enabled:
        monkeypatch.setattr(
            core_features_api, "_assign_default_trial_plan",
            lambda *args, **kwargs: None,
        )
    try:
        yield
    finally:
        _seed_legacy_defaults = previous_legacy
        _seed_default_trial_plan = previous_plan




@pytest.fixture
def isolated_test_engine():
    """Give DB integration tests an isolated schema on CI PostgreSQL.

    Local runs fall back to in-memory SQLite. CI's TEST_DATABASE_URL points
    only at the disposable PostgreSQL service created by the workflow.
    """
    test_url = os.environ.get("TEST_DATABASE_URL", "")
    if test_url.startswith(("postgresql://", "postgresql+")):
        schema = f"aiba_test_{uuid4().hex}"
        admin_engine = create_engine(test_url)
        with admin_engine.begin() as connection:
            connection.execute(text(f'CREATE SCHEMA "{schema}"'))
        engine = create_engine(
            test_url,
            connect_args={"options": f"-csearch_path={schema}"},
        )
        try:
            Base.metadata.create_all(engine)
            yield engine
        finally:
            engine.dispose()
            with admin_engine.begin() as connection:
                connection.execute(text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
            admin_engine.dispose()
        return

    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite+pysqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    try:
        Base.metadata.create_all(engine)
        yield engine
    finally:
        engine.dispose()


@event.listens_for(OrmSession, "before_flush")
def _seed_legacy_core_feature_grants(session, flush_context, instances):
    # Every synthetic workspace receives an explicitly seeded test-only
    # published trial plan, independently of legacy core-feature compatibility.
    # Production never gets this fixture or a default plan.
    pending_businesses = [
        row for row in session.new if isinstance(row, Business)
    ]
    # A number of isolated legacy SQLite harnesses intentionally create
    # only their domain tables. The global Session hook must not query a
    # Platform Plan table those harnesses did not create.
    plan_tables = {"platform_plans", "platform_plan_limits", "platform_plan_features"}
    available_tables = set(inspect(session.connection()).get_table_names()) if pending_businesses else set()
    has_platform_plan_table = (
        bool(pending_businesses)
        and _seed_default_trial_plan
        and plan_tables.issubset(available_tables)
    )
    if has_platform_plan_table:
        with session.no_autoflush:
            default_plan = session.scalar(select(PlatformPlan).where(
                PlatformPlan.is_default_trial.is_(True)
            ))
        if default_plan is None and not any(
            isinstance(row, PlatformPlan) and row.is_default_trial for row in session.new
        ):
            default_plan = PlatformPlan(
                id=uuid4(),
                plan_key="pytest-default-trial", version=1,
                name_ar="خطة اختبار", name_en="Pytest Default Trial",
                status="published", is_default_trial=True,
                created_by_subject="pytest-platform-admin",
                updated_by_subject="pytest-platform-admin",
            )
            session.add(default_plan)
            session.add(PlatformPlanLimit(
                id=uuid4(),
                plan_id=default_plan.id,
                limit_key="whatsapp.trial_days",
                limit_value=14,
            ))
        if default_plan is not None and _seed_legacy_defaults:
            with session.no_autoflush:
                existing_features = set(session.scalars(
                    select(PlatformPlanFeature.feature_key).where(
                        PlatformPlanFeature.plan_id == default_plan.id
                    )
                ).all())
            for feature in _LEGACY_CORE_FEATURES:
                if feature not in existing_features and not any(
                    isinstance(row, PlatformPlanFeature)
                    and row.plan_id == default_plan.id
                    and row.feature_key == feature
                    for row in session.new
                ):
                    session.add(PlatformPlanFeature(
                        plan_id=default_plan.id, feature_key=feature, enabled=True,
                    ))

    # Legacy entitlement compatibility is separately scoped to older tests.
    if not _seed_legacy_defaults:
        return

    # A new explicit setting in the same transaction wins over the
    # compatibility fixture. This also allows tests to opt one module out.
    pending_settings = {
        (row.business_id, row.setting_key): row
        for row in session.new
        if isinstance(row, BusinessSetting)
    }

    for business in tuple(session.new):
        if not isinstance(business, Business):
            continue
        if business.id is None:
            business.id = uuid4()
        business.legacy_core_access = True
        for feature in _LEGACY_CORE_FEATURES:
            key = f"{feature}.enabled"
            if (business.id, key) in pending_settings:
                continue
            with session.no_autoflush:
                existing = session.scalar(
                    select(BusinessSetting).where(
                        BusinessSetting.business_id == business.id,
                        BusinessSetting.setting_key == key,
                    )
                )
            if existing is None:
                seeded = BusinessSetting(
                    business_id=business.id,
                    setting_key=key,
                    setting_value="true",
                )
                seeded._aiba_legacy_test_seed = True
                session.add(seeded)

    # If an older test fixture adds its explicit value after the first
    # flush, update our compatibility row instead of violating the unique
    # (business_id, setting_key) constraint.
    for setting in tuple(session.new):
        if not isinstance(setting, BusinessSetting):
            continue
        if setting.setting_key not in {
            f"{feature}.enabled" for feature in _LEGACY_CORE_FEATURES
        }:
            continue
        with session.no_autoflush:
            existing = session.scalar(
                select(BusinessSetting).where(
                    BusinessSetting.business_id == setting.business_id,
                    BusinessSetting.setting_key == setting.setting_key,
                )
            )
        if existing is not None:
            # Explicit test configuration wins over the compatibility default,
            # even when the seeded row was committed by another test session.
            existing.setting_value = setting.setting_value
            session.expunge(setting)
