"""CI contract checks for acceptance evidence and the LKG decision boundary."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LEDGER = ROOT / "docs" / "ACCEPTANCE_EVIDENCE_AUDIT_2026-12-26.md"
RUNBOOK = ROOT / "docs" / "ROLLBACK_RUNBOOK.md"
TENANT_TESTS = ROOT / "backend" / "tests" / "test_business_tenant_boundaries.py"
CORS_TESTS = ROOT / "backend" / "tests" / "test_cors_origin_policy.py"
DEPLOYMENT_PROCEDURE = ROOT / "docs" / "DEPLOYMENT_IDENTITY_ACCEPTANCE.md"
TENANT_FIXTURE_TESTS = ROOT / "backend" / "tests" / "test_tenant_isolation_synthetic_fixtures.py"
TENANT_ROUTE_MATRIX = ROOT / "backend" / "tests" / "test_route_role_tenant_matrix.py"


def test_acceptance_ledger_keeps_exact_head_ci_separate_from_live_acceptance():
    ledger = LEDGER.read_text(encoding="utf-8")
    required = (
        "3cbf778963a540e01edc24969d910e9b6765b861",
        "Verify [run 51866624872]",
        "13/13 jobs",
        "all-checks-passed",
        "Cloudflare Pages",
        "GitGuardian Security Checks",
        "48 commits scanned",
        "Semaphore push Pipeline FAILURE",
        "database_url_target_mismatch",
        "0 PASS / 1 FAIL / 5 BLOCKED / 3 NOT RUN",
        "Sprint 0 remains **0/10**",
        "390×844",
        "1440×900",
        "Live Tenant A→B and B→A: **NOT RUN**",
        "Published CSP/deployed exact-origin CORS: **NOT VERIFIED**",
        "Rollback: **NOT AUTHORIZED / NOT RUN**",
    )
    missing = [item for item in required if item not in ledger]
    assert not missing, f"Acceptance ledger is missing required boundaries: {missing}"


def test_lkg_runbook_keeps_all_five_qualification_gates():
    runbook = RUNBOOK.read_text(encoding="utf-8")
    required = (
        "Immutable identity",
        "Known accepted baseline",
        "Runtime evidence",
        "Compatibility",
        "Recoverability",
        "NOT VERIFIED AS LKG",
        "Rollback decision and execution record",
        "Select an LKG independently for each affected surface (API and Web)",
        "explicit owner authorization",
    )
    missing = [item for item in required if item not in runbook]
    assert not missing, f"LKG/rollback contract is incomplete: {missing}"

    forward_only = (ROOT / "docs" / "ROLLBACK_FORWARD_ONLY.md").read_text(encoding="utf-8")
    for item in (
        "Database recovery is forward-only",
        "Alembic downgrade or any down/reverse migration against a persistent environment",
        "disposable PostgreSQL in CI",
        "separately authorized",
    ):
        assert item in forward_only, f"Forward-only recovery contract is missing: {item}"


def test_ten01_two_tenant_and_foreign_id_regressions_remain_present():
    source = TENANT_TESTS.read_text(encoding="utf-8")
    required = (
        "def test_synthetic_tenant_a_and_b_cannot_cross_read_or_mutate(",
        "def test_owner_cannot_read_or_mutate_foreign_resource_ids_without_side_effects(",
        "def test_invoice_rejects_customer_and_product_ids_from_another_business(",
        "def test_owner_cannot_cross_read_foreign_customer_statement_reports_or_purchase_orders(",
    )
    missing = [item for item in required if item not in source]
    assert not missing, f"TEN-01 regression inventory is missing: {missing}"


def test_exact_origin_and_read_only_deployment_acceptance_inventory_remains_present():
    cors_source = CORS_TESTS.read_text(encoding="utf-8")
    deployment = DEPLOYMENT_PROCEDURE.read_text(encoding="utf-8")
    required_cors_tests = (
        "def test_demo_uses_only_exact_shared_web_aliases(",
        "def test_demo_rejects_unlisted_provider_aliases_and_lookalikes(",
        "def test_shared_origin_policy_rejects_wildcard_aliases(",
        "def test_production_requires_exact_custom_web_origin(",
        "def test_missing_production_mode_fails_closed(",
    )
    missing = [item for item in required_cors_tests if item not in cors_source]
    assert not missing, f"Exact-origin CORS regressions are missing: {missing}"
    for item in (
        "GET /health", "GET /readyz", "GET /version", "runtime-config.json",
        "Access-Control-Allow-Origin", "Published evidence record and strict PASS rule",
        "Immutable canonical deployment URL", "full 40-character SHA",
        "effective enforced", "unlisted and lookalike origins",
        "BLOCKED/NOT VERIFIED", "Cloudflare Pages", "Vercel Preview",
    ):
        assert item in deployment, f"Read-only deployment procedure is missing: {item}"

    ledger = LEDGER.read_text(encoding="utf-8")
    semaphore = (ROOT / ".semaphore" / "semaphore.yml").read_text(encoding="utf-8")
    frontend_package = (ROOT / "frontend" / "package.json").read_text(encoding="utf-8")
    for item in ("Frontend regression and production build", "npm ci", "npm run build", "22.19.0"):
        assert item in semaphore, f"Semaphore pipeline contract is missing: {item}"
    assert '"build": "npm test && ng build"' in frontend_package

    for item in (
        "EXEC-PULSE-20261226-0158", "11 completed jobs SUCCESS",
        "49 commits scanned", "Cloudflare Pages: FAILURE", "Sprint 1 Phase 1",
        "effective enforced", "byte-for-byte", "0 PASS / 1 FAIL / 5 BLOCKED / 3 NOT RUN",
        "Authenticated 390×844 and 1440×900: **NOT RUN**",
        "Verify run [51868527511]", "COMPLETED / FAILURE",
        "1 failed, 1,746 passed, 2 skipped, 56 warnings",
        "test_exact_origin_and_read_only_deployment_acceptance_inventory_remains_present",
        "ci/semaphoreci/push: Pipeline", "Cloudflare dual-build root cause cannot be derived",
        "API LKG: NOT VERIFIED AS LKG; Web LKG: NOT VERIFIED AS LKG",
    ):
        assert item in ledger, f"Published-origin acceptance ledger is missing: {item}"


def test_approved_commercial_invariants_are_explicit_in_the_ledger():
    ledger = LEDGER.read_text(encoding="utf-8")
    required = (
        "dynamic and admin-configured, default **14 days**, never 10",
        "**300 / 1,000 / 2,000**",
        "**10 / 30 / 60**",
        "**100 units = 490 EGP / 30 SAR**",
    )
    missing = [item for item in required if item not in ledger]
    assert not missing, f"Commercial invariants are missing or drifted: {missing}"



def test_latest_ten01_lkg_and_deployment_identity_checkpoint_keeps_ci_live_boundary():
    ledger = LEDGER.read_text(encoding="utf-8")
    for item in (
        "EXEC-PULSE-20261226-0228",
        "cf7e5f12f164b20cb649d47eaeb41be6d97a8a71",
        "Verify run [51870741862]",
        "COMPLETED / SUCCESS, 13/13 jobs",
        "isolated_demo_seed_failed",
        "database_url_target_mismatch",
        "Live deployed Tenant A→B and B→A: NOT RUN",
        "API LKG",
        "NOT VERIFIED AS LKG",
        "Rollback remains **NOT AUTHORIZED / NOT RUN**",
        "Cloudflare Pages check [160367147930]",
        "Semaphore combined status remains **FAILURE**",
        "390×844 and 1440×900 screenshots",
        "0 PASS / 1 FAIL / 5 BLOCKED / 3 NOT RUN",
        "Sprint 0 remains **0/10**",
    ):
        assert item in ledger, f"Latest TEN-01/LKG checkpoint is missing: {item}"

    deployment = DEPLOYMENT_PROCEDURE.read_text(encoding="utf-8")
    for item in (
        "Provider project/service and deployment ID",
        "Immutable canonical deployment URL",
        "full 40-character SHA",
        "GET /health",
        "GET /readyz",
        "GET /version",
        "runtime-config.json",
        "effective enforced",
        "unlisted and lookalike origins",
        "BLOCKED/NOT VERIFIED",
    ):
        assert item in deployment, f"Deployment identity live criterion is missing: {item}"


def test_ten01_focused_fixture_pins_bidirectional_mutation_and_no_side_effects():
    focused = TENANT_FIXTURE_TESTS.read_text(encoding="utf-8")
    for item in (
        "sqlite+pysqlite://",
        "ten-01-owner-a",
        "ten-01-owner-b",
        "tenant_snapshot((business_a, business_b)) == before_denials",
        "denied_b_workspace_patch",
        "denied_b_customer_patch",
        "foreign_b_customer_patch_through_a",
        "denied_a_workspace_patch",
        "denied_a_customer_patch",
        "foreign_a_customer_patch_through_b",
        "status_code == 403",
        "status_code == 404",
    ):
        assert item in focused, f"Focused TEN-01 fixture is missing: {item}"

    matrix = TENANT_ROUTE_MATRIX.read_text(encoding="utf-8")
    for item in (
        "def test_route_table_matches_matrix_registry(",
        "def test_full_route_role_tenant_denial_matrix(",
        "def test_owner_positive_matrix(",
        "unauthenticated",
        "cross-tenant",
        "full-row snapshot",
    ):
        assert item in matrix, f"Route/role/tenant matrix coverage is missing: {item}"


def test_rollback_runbook_has_no_persistent_downgrade_escape_hatch():
    runbook = RUNBOOK.read_text(encoding="utf-8")
    assert "Persistent database recovery is **forward-only**" in runbook
    assert "Never run `alembic downgrade`" in runbook
    assert "CI migration jobs must use only their" in runbook
    assert "job-owned ephemeral PostgreSQL service" in runbook
    assert "migration or recovery action requires" in runbook
    assert "its own explicit owner authorization" in runbook
    assert "Downgrade a migration (`alembic downgrade <previous>`) only when" not in runbook
    assert "the downgrade runs from the Vercel build environment" not in runbook


def test_static_exact_origin_header_inventory_is_not_misreported_as_live_proof():
    deployment = DEPLOYMENT_PROCEDURE.read_text(encoding="utf-8")
    for item in (
        "Source-level exact-origin and security-header inventory (repository evidence only)",
        "ai-business-assistant-api.vercel.app",
        "ai-business-assistant-api-git-aiba-pl-ca9777-abdullahomarrefaat.vercel.app",
        "identitytoolkit.googleapis.com",
        "securetoken.googleapis.com",
        "X-Frame-Options: DENY",
        "X-Content-Type-Options: nosniff",
        "actual enforced Web",
        "**NOT VERIFIED**",
    ):
        assert item in deployment, f"Static/live deployment identity boundary is missing: {item}"


def test_current_head_deployment_identity_fields_and_published_origin_gate_are_explicit():
    deployment = DEPLOYMENT_PROCEDURE.read_text(encoding="utf-8")
    required = (
        "Current candidate record — exact head 3c009d6062a231e1499b2f50e90ef367d58d52f2",
        "API — Vercel",
        "Web — Cloudflare Pages",
        "Provider deployment ID",
        "Immutable canonical deployment URL",
        "Provider-reported environment",
        "Provider-reported branch",
        "Provider-reported full 40-character SHA",
        "Terminal provider result",
        "Runtime fingerprint",
        "Health/readiness",
        "NOT VERIFIED",
        "BLOCKED",
        "Existing failed deployment: `6b01b214-e07d-47b3-bb41-a5b749dabc4d`",
        "Provider deployment ID",
        "Published-header acceptance",
        "Content-Security-Policy",
        "Access-Control-Allow-Origin",
        "X-Frame-Options",
        "X-Content-Type-Options",
        "Referrer-Policy",
        "Permissions-Policy",
        "Never infer published headers from source configuration",
    )
    missing = [item for item in required if item not in deployment]
    assert not missing, f"Current API/Web identity or published-header fields are missing: {missing}"

    ledger = LEDGER.read_text(encoding="utf-8")
    for item in (
        "EXEC-PULSE-20261226-0313",
        "3c009d6062a231e1499b2f50e90ef367d58d52f2",
        "Verify run [51874876680]: COMPLETED / SUCCESS, 13/13",
        "Cloudflare Pages: FAILURE / Build failed",
        "6b01b214-e07d-47b3-bb41-a5b749dabc4d",
        "Semaphore combined status on this exact SHA:",
        "failing task/step and cause **UNKNOWN**",
        "API deployment identity: BLOCKED / NOT VERIFIED",
        "Web deployment identity: BLOCKED / NOT VERIFIED",
        "Published CSP/deployed exact-origin CORS: NOT VERIFIED",
        "API LKG and Web LKG: NOT VERIFIED AS LKG",
        "Rollback remains **NOT AUTHORIZED / NOT RUN**",
        "Live Tenant A→B and B→A: NOT RUN",
        "Authenticated 390×844 and 1440×900: NOT RUN",
        "ACC remains **0 PASS / 1 FAIL / 5 BLOCKED / 3 NOT RUN**",
        "Sprint 0 remains **0/10**",
    ):
        assert item in ledger, f"Current exact-head deployment identity evidence is missing: {item}"
