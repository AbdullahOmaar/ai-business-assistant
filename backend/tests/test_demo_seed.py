from types import SimpleNamespace
from uuid import UUID

import pytest
from sqlalchemy import create_engine, select, func
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.demo_seed import DemoSeedError, seed_isolated_demo_tenants
from app.models import Base, Business, BusinessMembership, PlatformRoleGrant

HOST = "ep-twilight-wind-bhe7oehr-pooler.c-10.eu-central-1.aws.neon.tech"
EMAIL_A = "aiba-demo-tenant-a@demo.aiba.invalid"
EMAIL_B = "aiba-demo-tenant-b@demo.aiba.invalid"
BUSINESS_A = UUID("c3a1de26-67f2-5792-b6d6-dfd904b1b05c")
BUSINESS_B = UUID("9a58fe5d-0379-53e6-af76-e5cf2d4ac2c9")


@pytest.fixture
def seed_context():
    engine = create_engine(
        "sqlite+pysqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    env = {
        "VERCEL_ENV": "preview",
        "AIBA_DEPLOYMENT_MODE": "demo",
        "AIBA_DEMO_DATABASE_HOST": HOST,
        "AIBA_DEMO_DATABASE_NAME": "neondb",
        "DATABASE_URL": f"postgresql+psycopg://synthetic:synthetic@{HOST}/neondb",
        "FIREBASE_PROJECT_ID": "ai-business-assistant-48eb9",
        "DEMO_TENANT_A_EMAIL": EMAIL_A,
        "DEMO_TENANT_A_PASSWORD": "synthetic-password-a",
        "DEMO_TENANT_B_EMAIL": EMAIL_B,
        "DEMO_TENANT_B_PASSWORD": "synthetic-password-b",
        "FIREBASE_WEB_API_KEY": "synthetic-public-web-api-key",
        "DEMO_TENANT_A_BUSINESS_ID": str(BUSINESS_A),
        "DEMO_TENANT_B_BUSINESS_ID": str(BUSINESS_B),
    }
    users = {
        EMAIL_A: SimpleNamespace(uid="firebase-uid-a", email=EMAIL_A, id_token="id-token-a", refresh_token="refresh-a", expires_in=3600),
        EMAIL_B: SimpleNamespace(uid="firebase-uid-b", email=EMAIL_B, id_token="id-token-b", refresh_token="refresh-b", expires_in=3600),
    }

    def lookup(email, password):
        if email not in users:
            raise LookupError(email)
        expected = env[f"DEMO_TENANT_{'A' if email == EMAIL_A else 'B'}_PASSWORD"]
        if password != expected:
            raise LookupError("invalid synthetic password")
        return users[email]

    yield factory, engine, env, users, lookup
    engine.dispose()


def test_seed_is_idempotent_across_restarts_and_keeps_tenants_separate(seed_context):
    factory, _, env, _, lookup = seed_context
    seed_isolated_demo_tenants(factory, env=env, lookup_user=lookup)
    seed_isolated_demo_tenants(factory, env=env, lookup_user=lookup)

    with factory() as session:
        businesses = session.scalars(select(Business).order_by(Business.id)).all()
        memberships = session.scalars(select(BusinessMembership).order_by(BusinessMembership.user_subject)).all()  # Stable Tenant A/B assertion order.
        assert {item.id for item in businesses} == {BUSINESS_A, BUSINESS_B}
        assert len(memberships) == 2
        assert memberships[0].business_id == BUSINESS_A
        assert memberships[0].user_subject == "firebase:ai-business-assistant-48eb9:firebase-uid-a"
        assert memberships[1].business_id == BUSINESS_B
        assert memberships[1].user_subject == "firebase:ai-business-assistant-48eb9:firebase-uid-b"
        assert memberships[0].business_id != memberships[1].business_id


def test_seed_reports_missing_firebase_web_api_key_stage_without_values(seed_context):
    factory, _, env, _, lookup = seed_context
    env.pop("FIREBASE_WEB_API_KEY")
    env.pop("AIBA_RUNTIME_FIREBASE_API_KEY", None)

    with pytest.raises(DemoSeedError) as failure:
        seed_isolated_demo_tenants(factory, env=env, lookup_user=lookup)

    assert failure.value.stage == "firebase_api_key_config"
    assert failure.value.reason_code == "firebase_web_api_key_missing"
    assert "synthetic-public-web-api-key" not in str(failure.value)


def test_seed_reports_exact_tenant_identity_stage_without_provider_details(seed_context, caplog):
    factory, _, env, _, _ = seed_context

    def failed_b(email, password):
        if email == EMAIL_B:
            raise RuntimeError("provider response included synthetic-password-b and token-value")
        return SimpleNamespace(uid="firebase-uid-a", email=EMAIL_A, id_token="id-token-a",
                               refresh_token="refresh-a", expires_in=3600)

    with pytest.raises(DemoSeedError) as failure:
        seed_isolated_demo_tenants(factory, env=env, lookup_user=failed_b)

    assert failure.value.stage == "firebase_identity_b"
    assert failure.value.reason_code == "identity_sign_in_failed"
    assert "synthetic-password-b" not in caplog.text
    assert "token-value" not in caplog.text


def test_seed_fails_closed_when_firebase_identity_is_missing_without_partial_rows(seed_context):
    factory, _, env, _, _ = seed_context

    def missing_b(email, password):
        if email == EMAIL_B:
            raise LookupError("not found")
        return SimpleNamespace(uid="firebase-uid-a", email=EMAIL_A, id_token="id-token-a", refresh_token="refresh-a", expires_in=3600)

    with pytest.raises(RuntimeError, match="missing or unavailable"):
        seed_isolated_demo_tenants(factory, env=env, lookup_user=missing_b)
    with factory() as session:
        assert session.scalar(select(func.count()).select_from(Business)) == 0
        assert session.scalar(select(func.count()).select_from(BusinessMembership)) == 0


def test_seed_fails_closed_for_admin_identity_without_partial_rows(seed_context):
    factory, _, env, _, lookup = seed_context
    env["PLATFORM_SUPER_ADMIN_UIDS"] = "firebase-uid-a"

    with pytest.raises(RuntimeError, match="platform administrator"):
        seed_isolated_demo_tenants(factory, env=env, lookup_user=lookup)
    with factory() as session:
        assert session.scalar(select(func.count()).select_from(Business)) == 0


def test_seed_fails_closed_for_delegated_platform_role(seed_context):
    factory, _, env, _, lookup = seed_context
    from app.models import MembershipRole
    seed_isolated_demo_tenants(factory, env=env, lookup_user=lookup)
    with factory() as session:
        session.add(PlatformRoleGrant(
            user_subject="firebase:ai-business-assistant-48eb9:firebase-uid-a",
            role="workspace_operator",
            is_active=True,
            granted_by_subject="firebase:ai-business-assistant-48eb9:bootstrap",
            last_reason="synthetic test",
        ))
        session.commit()

    with pytest.raises(RuntimeError, match="delegated platform role"):
        seed_isolated_demo_tenants(factory, env=env, lookup_user=lookup)


@pytest.mark.parametrize(("key", "value"), [
    ("VERCEL_ENV", "production"),
    ("AIBA_DEMO_DATABASE_HOST", "other.neon.tech"),
    ("AIBA_DEMO_DATABASE_NAME", "otherdb"),
    ("DATABASE_URL", "postgresql+psycopg://synthetic:synthetic@other.neon.tech/neondb"),
    ("DATABASE_URL", f"postgresql+psycopg://synthetic:synthetic@{HOST}/otherdb"),
    ("DEMO_TENANT_A_EMAIL", "wrong@example.invalid"),
    ("DEMO_TENANT_B_PASSWORD", ""),
    ("DEMO_TENANT_B_BUSINESS_ID", "00000000-0000-0000-0000-000000000001"),
])
def test_seed_refuses_any_environment_or_identity_allowlist_mismatch(seed_context, key, value):
    factory, _, env, _, lookup = seed_context
    env[key] = value
    with pytest.raises(RuntimeError):
        seed_isolated_demo_tenants(factory, env=env, lookup_user=lookup)
    with factory() as session:
        assert session.scalar(select(func.count()).select_from(Business)) == 0


def test_seed_fails_closed_when_identity_already_has_cross_tenant_membership(seed_context):
    factory, _, env, _, lookup = seed_context
    from app.models import MembershipRole
    with factory() as session:
        session.add(Business(id=BUSINESS_B, name="AIBA Demo Tenant B", currency_code="EGP",
                             locale="ar", timezone="Africa/Cairo", is_active=True))
        session.add(BusinessMembership(
            business_id=BUSINESS_B,
            user_subject="firebase:ai-business-assistant-48eb9:firebase-uid-a",
            role=MembershipRole.OWNER,
        ))
        session.commit()

    with pytest.raises(RuntimeError, match="conflicting workspace membership"):
        seed_isolated_demo_tenants(factory, env=env, lookup_user=lookup)
    with factory() as session:
        assert session.scalar(select(func.count()).select_from(Business)) == 1
        assert session.scalar(select(func.count()).select_from(BusinessMembership)) == 1
