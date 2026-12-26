import base64
import json
import time

import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from fastapi import HTTPException
from starlette.requests import Request

from app import firebase_auth
from app.main import app, version_info


class _DemoSession:
    def __init__(self, delegated_role=None):
        self.delegated_role = delegated_role

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def scalar(self, _query):
        return self.delegated_role


def _request(headers=(), *, delegated_role=None, with_session_factory=True):
    app = type("TestApp", (), {})()
    app.state = type("TestState", (), {})()
    if with_session_factory:
        app.state.session_factory = lambda: _DemoSession(delegated_role)
    return Request({
        "type": "http",
        "http_version": "1.1",
        "method": "GET",
        "scheme": "https",
        "path": "/api/v1/businesses",
        "raw_path": b"/api/v1/businesses",
        "query_string": b"",
        "headers": list(headers),
        "client": ("127.0.0.1", 12345),
        "server": ("testserver", 443),
        "app": app,
    })


def _b64(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")


@pytest.fixture
def jwks_key(monkeypatch):
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    numbers = private_key.public_key().public_numbers()
    jwk = {
        "kty": "RSA",
        "use": "sig",
        "alg": "RS256",
        "kid": "test-kid",
        "n": _b64(numbers.n.to_bytes((numbers.n.bit_length() + 7) // 8, "big")),
        "e": _b64(numbers.e.to_bytes((numbers.e.bit_length() + 7) // 8, "big")),
    }
    monkeypatch.setenv("AIBA_DEPLOYMENT_MODE", "demo")
    monkeypatch.setenv("DEMO_TENANT_A_EMAIL", "tenant-a@example.test")
    monkeypatch.setenv("DEMO_TENANT_B_EMAIL", "tenant-b@example.test")
    monkeypatch.setattr(firebase_auth, "_firebase_app", lambda: None)
    monkeypatch.setattr(firebase_auth, "_fetch_firebase_jwks", lambda **_kwargs: {"test-kid": jwk})
    return private_key


def _signed_token(private_key, **claim_overrides):
    now = int(time.time())
    claims = {
        "aud": "test-project",
        "iss": "https://securetoken.google.com/test-project",
        "sub": "user-123",
        "iat": now,
        "exp": now + 3600,
        "email": "tenant-a@example.test",
        "email_verified": True,
    }
    claims.update(claim_overrides)
    header = {"alg": "RS256", "kid": "test-kid", "typ": "JWT"}
    encoded_header = _b64(json.dumps(header, separators=(",", ":")).encode())
    encoded_claims = _b64(json.dumps(claims, separators=(",", ":")).encode())
    signing_input = f"{encoded_header}.{encoded_claims}".encode("ascii")
    signature = private_key.sign(signing_input, padding.PKCS1v15(), hashes.SHA256())
    return f"{encoded_header}.{encoded_claims}.{_b64(signature)}"


def test_firebase_resolver_requires_bearer_token(monkeypatch):
    monkeypatch.setenv("FIREBASE_PROJECT_ID", "test-project")
    monkeypatch.setenv("AIBA_DEPLOYMENT_MODE", "demo")
    monkeypatch.setattr(firebase_auth, "_firebase_app", lambda: None)
    with pytest.raises(HTTPException) as error:
        firebase_auth.firebase_principal_resolver(_request())
    assert error.value.status_code == 401


def test_demo_falls_back_to_jwks_when_admin_verification_has_no_adc(monkeypatch, jwks_key):
    import firebase_admin.auth
    from google.auth.exceptions import DefaultCredentialsError

    monkeypatch.setenv("FIREBASE_PROJECT_ID", "test-project")
    monkeypatch.setenv("AIBA_DEPLOYMENT_MODE", "demo")
    monkeypatch.setattr(firebase_auth, "_firebase_app", lambda: object())
    monkeypatch.setattr(
        firebase_admin.auth,
        "verify_id_token",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(DefaultCredentialsError("ADC unavailable")),
    )
    token = _signed_token(jwks_key)
    principal = firebase_auth.firebase_principal_resolver(
        _request([(b"authorization", f"Bearer {token}".encode())])
    )
    assert principal.subject == "firebase:test-project:user-123"


def test_demo_admin_only_operations_return_arabic_coming_soon(monkeypatch):
    monkeypatch.setenv("AIBA_DEPLOYMENT_MODE", "demo")
    monkeypatch.setattr(firebase_auth, "_firebase_app", lambda: object())
    with pytest.raises(HTTPException) as error:
        firebase_auth.get_firebase_admin_app()
    assert error.value.status_code == 503
    assert error.value.detail == "هذه العملية الإدارية غير متاحة في العرض التجريبي حاليًا. قريبًا."


def test_firebase_resolver_prefers_admin_sdk_and_keeps_revocation_check(monkeypatch):
    import firebase_admin.auth

    # This unit test exercises the ordinary Admin verification path, not
    # the public-demo identity policy. Keep inherited CI deployment mode
    # from turning the synthetic claims into a demo-login check.
    monkeypatch.setenv("AIBA_DEPLOYMENT_MODE", "production")
    monkeypatch.delenv("DEMO_TENANT_A_EMAIL", raising=False)
    monkeypatch.delenv("DEMO_TENANT_B_EMAIL", raising=False)
    monkeypatch.setenv("FIREBASE_PROJECT_ID", "test-project")
    monkeypatch.setattr(firebase_auth, "_firebase_app", lambda: object())
    calls = {}

    def verify(token, *, app, check_revoked):
        calls.update(token=token, app=app, check_revoked=check_revoked)
        return {
            "uid": "user-123",
            "aud": "test-project",
            "iss": "https://securetoken.google.com/test-project",
        }

    monkeypatch.setattr(firebase_admin.auth, "verify_id_token", verify)
    principal = firebase_auth.firebase_principal_resolver(
        _request([(b"authorization", b"Bearer valid-token")])
    )
    assert principal.subject == "firebase:test-project:user-123"
    assert calls["token"] == "valid-token"
    assert calls["check_revoked"] is True


def test_firebase_admin_path_rejects_configured_platform_super_admin(monkeypatch):
    import firebase_admin.auth

    monkeypatch.setenv("FIREBASE_PROJECT_ID", "test-project")
    monkeypatch.setenv("AIBA_DEPLOYMENT_MODE", "demo")
    monkeypatch.setenv("DEMO_TENANT_A_EMAIL", "tenant-a@example.test")
    monkeypatch.setenv("DEMO_TENANT_B_EMAIL", "tenant-b@example.test")
    monkeypatch.setenv("PLATFORM_SUPER_ADMIN_UIDS", "firebase:test-project:user-123")
    monkeypatch.setattr(firebase_auth, "_firebase_app", lambda: object())
    monkeypatch.setattr(
        firebase_admin.auth,
        "verify_id_token",
        lambda _token, *, app, check_revoked: {
            "uid": "user-123",
            "aud": "test-project",
            "iss": "https://securetoken.google.com/test-project",
            "email": "tenant-a@example.test",
            "email_verified": False,
        },
    )
    with pytest.raises(HTTPException) as error:
        firebase_auth.firebase_principal_resolver(
            _request([(b"authorization", b"Bearer valid-token")])
        )
    assert error.value.status_code == 403


def test_firebase_admin_path_rejects_active_delegated_platform_role(monkeypatch):
    import firebase_admin.auth

    monkeypatch.setenv("FIREBASE_PROJECT_ID", "test-project")
    monkeypatch.setenv("AIBA_DEPLOYMENT_MODE", "demo")
    monkeypatch.setenv("DEMO_TENANT_A_EMAIL", "tenant-a@example.test")
    monkeypatch.setenv("DEMO_TENANT_B_EMAIL", "tenant-b@example.test")
    monkeypatch.delenv("PLATFORM_SUPER_ADMIN_UIDS", raising=False)
    monkeypatch.setattr(firebase_auth, "_firebase_app", lambda: object())
    monkeypatch.setattr(
        firebase_admin.auth,
        "verify_id_token",
        lambda _token, *, app, check_revoked: {
            "uid": "user-123",
            "aud": "test-project",
            "iss": "https://securetoken.google.com/test-project",
            "email": "tenant-a@example.test",
            "email_verified": False,
        },
    )
    with pytest.raises(HTTPException) as error:
        firebase_auth.firebase_principal_resolver(
            _request(
                [(b"authorization", b"Bearer valid-token")],
                delegated_role="active-role",
            )
        )
    assert error.value.status_code == 403


def test_firebase_resolver_accepts_valid_public_jwks_token(monkeypatch, jwks_key):
    monkeypatch.setenv("FIREBASE_PROJECT_ID", "test-project")
    token = _signed_token(jwks_key)
    principal = firebase_auth.firebase_principal_resolver(
        _request([(b"authorization", f"Bearer {token}".encode())])
    )
    assert principal.subject == "firebase:test-project:user-123"
    assert principal.email == "tenant-a@example.test"
    assert principal.email_verified is True


@pytest.mark.parametrize("email", ["tenant-a@example.test", "tenant-b@example.test"])
def test_demo_identity_accepts_both_configured_tenant_emails_without_verified_flag(monkeypatch, jwks_key, email):
    monkeypatch.setenv("FIREBASE_PROJECT_ID", "test-project")
    token = _signed_token(jwks_key, email=email, email_verified=False)
    principal = firebase_auth.firebase_principal_resolver(
        _request([(b"authorization", f"Bearer {token}".encode())])
    )
    assert principal.subject == "firebase:test-project:user-123"
    assert principal.email == email
    assert principal.email_verified is False

def test_demo_identity_fails_closed_when_either_tenant_email_is_missing(monkeypatch, jwks_key):
    monkeypatch.setenv("FIREBASE_PROJECT_ID", "test-project")
    monkeypatch.setenv("DEMO_TENANT_A_EMAIL", "tenant-a@example.test")
    monkeypatch.delenv("DEMO_TENANT_B_EMAIL", raising=False)
    token = _signed_token(jwks_key, email="tenant-a@example.test")
    with pytest.raises(HTTPException) as error:
        firebase_auth.firebase_principal_resolver(
            _request([(b"authorization", f"Bearer {token}".encode())])
        )
    assert error.value.status_code == 503


@pytest.mark.parametrize(
    "email",
    [
        "someone-else@ai-business-assistant.example",
        "tenant-c@example.test",
        "tenant-a@example.test.attacker.invalid",
        None,
    ],
)
def test_demo_identity_rejects_any_non_exact_email_even_when_verified(monkeypatch, jwks_key, email):
    monkeypatch.setenv("FIREBASE_PROJECT_ID", "test-project")
    monkeypatch.setenv("DEMO_TENANT_A_EMAIL", "tenant-a@example.test")
    monkeypatch.setenv("DEMO_TENANT_B_EMAIL", "tenant-b@example.test")
    token = _signed_token(jwks_key, email=email, email_verified=True)
    with pytest.raises(HTTPException) as error:
        firebase_auth.firebase_principal_resolver(
            _request([(b"authorization", f"Bearer {token}".encode())])
        )
    assert error.value.status_code == 403
    assert error.value.detail == "هذا الحساب غير مصرح له بالدخول إلى بيئة العرض التجريبي."


def test_demo_identity_accepts_missing_platform_role_table_without_admin_sdk(monkeypatch, jwks_key):
    from sqlalchemy.exc import OperationalError

    monkeypatch.setenv("FIREBASE_PROJECT_ID", "test-project")
    monkeypatch.setenv("DEMO_TENANT_A_EMAIL", "tenant-a@example.test")
    monkeypatch.setenv("DEMO_TENANT_B_EMAIL", "tenant-b@example.test")

    class MissingRoleTableSession(_DemoSession):
        def scalar(self, _query):
            raise OperationalError(
                "SELECT platform_role_grants",
                {},
                Exception('no such table: platform_role_grants'),
            )

    request = _request([(b"authorization", f"Bearer {_signed_token(jwks_key)}".encode())])
    request.app.state.session_factory = lambda: MissingRoleTableSession()
    principal = firebase_auth.firebase_principal_resolver(request)
    assert principal.subject == "firebase:test-project:user-123"


def test_jwks_demo_path_rejects_configured_platform_super_admin(monkeypatch, jwks_key):
    monkeypatch.setenv("FIREBASE_PROJECT_ID", "test-project")
    monkeypatch.setenv("PLATFORM_SUPER_ADMIN_UIDS", "firebase:test-project:user-123")
    token = _signed_token(jwks_key)
    with pytest.raises(HTTPException) as error:
        firebase_auth.firebase_principal_resolver(
            _request([(b"authorization", f"Bearer {token}".encode())])
        )
    assert error.value.status_code == 403


def test_jwks_demo_path_rejects_active_delegated_platform_role(monkeypatch, jwks_key):
    monkeypatch.setenv("FIREBASE_PROJECT_ID", "test-project")
    monkeypatch.delenv("PLATFORM_SUPER_ADMIN_UIDS", raising=False)
    token = _signed_token(jwks_key)
    with pytest.raises(HTTPException) as error:
        firebase_auth.firebase_principal_resolver(
            _request([(b"authorization", f"Bearer {token}".encode())], delegated_role="active-role")
        )
    assert error.value.status_code == 403


def test_jwks_demo_path_fails_closed_without_role_store(monkeypatch, jwks_key):
    monkeypatch.setenv("FIREBASE_PROJECT_ID", "test-project")
    monkeypatch.delenv("PLATFORM_SUPER_ADMIN_UIDS", raising=False)
    token = _signed_token(jwks_key)
    with pytest.raises(HTTPException) as error:
        firebase_auth.firebase_principal_resolver(
            _request([(b"authorization", f"Bearer {token}".encode())], with_session_factory=False)
        )
    assert error.value.status_code == 503


@pytest.mark.parametrize("claims", [
    {"aud": "foreign-project"},
    {"iss": "https://securetoken.google.com/foreign-project"},
    {"exp": int(time.time()) - 1},
    {"sub": ""},
    {"sub": "x" * 129},
    {"iat": int(time.time()) + 600},
])
def test_firebase_resolver_rejects_invalid_public_jwks_claims(monkeypatch, jwks_key, claims):
    monkeypatch.setenv("FIREBASE_PROJECT_ID", "test-project")
    token = _signed_token(jwks_key, **claims)
    with pytest.raises(HTTPException) as error:
        firebase_auth.firebase_principal_resolver(
            _request([(b"authorization", f"Bearer {token}".encode())])
        )
    assert error.value.status_code == 401


def test_firebase_resolver_rejects_unknown_kid(monkeypatch, jwks_key):
    monkeypatch.setenv("FIREBASE_PROJECT_ID", "test-project")
    token = _signed_token(jwks_key)
    _header, payload, signature = token.split(".")
    changed_header = _b64(json.dumps({"alg": "RS256", "kid": "unknown-kid"}).encode())
    token = f"{changed_header}.{payload}.{signature}"
    with pytest.raises(HTTPException) as error:
        firebase_auth.firebase_principal_resolver(
            _request([(b"authorization", f"Bearer {token}".encode())])
        )
    assert error.value.status_code == 401


def test_firebase_resolver_rejects_bad_signature(monkeypatch, jwks_key):
    monkeypatch.setenv("FIREBASE_PROJECT_ID", "test-project")
    token = _signed_token(jwks_key)
    header, payload, signature = token.split(".")
    raw_signature = base64.urlsafe_b64decode(signature + "=" * (-len(signature) % 4))
    changed_signature = _b64(raw_signature[:-1] + bytes([raw_signature[-1] ^ 1]))
    token = f"{header}.{payload}.{changed_signature}"
    with pytest.raises(HTTPException) as error:
        firebase_auth.firebase_principal_resolver(
            _request([(b"authorization", f"Bearer {token}".encode())])
        )
    assert error.value.status_code == 401


def test_jwks_fallback_is_not_available_outside_demo_mode(monkeypatch, jwks_key):
    monkeypatch.setenv("FIREBASE_PROJECT_ID", "test-project")
    monkeypatch.setenv("AIBA_DEPLOYMENT_MODE", "production")
    token = _signed_token(jwks_key)
    with pytest.raises(HTTPException) as error:
        firebase_auth.firebase_principal_resolver(
            _request([(b"authorization", f"Bearer {token}".encode())])
        )
    assert error.value.status_code == 503


@pytest.mark.parametrize("failure_kind", ["invalid", "expired", "revoked"])
def test_firebase_resolver_rejects_admin_sdk_token_failures(monkeypatch, failure_kind):
    import firebase_admin.auth

    monkeypatch.setenv("FIREBASE_PROJECT_ID", "test-project")
    monkeypatch.setattr(firebase_auth, "_firebase_app", lambda: object())
    if failure_kind == "revoked":
        token_error = firebase_admin.auth.RevokedIdTokenError("revoked token")
    elif failure_kind == "expired":
        token_error = firebase_admin.auth.ExpiredIdTokenError("expired token", None)
    else:
        token_error = firebase_admin.auth.InvalidIdTokenError("invalid token")

    def reject(_token, *, app, check_revoked):
        assert check_revoked is True
        raise token_error

    monkeypatch.setattr(firebase_admin.auth, "verify_id_token", reject)
    with pytest.raises(HTTPException) as error:
        firebase_auth.firebase_principal_resolver(
            _request([(b"authorization", b"Bearer invalid-token")])
        )
    assert error.value.status_code == 401


def test_firebase_resolver_fails_closed_when_project_is_not_configured(monkeypatch):
    monkeypatch.delenv("FIREBASE_PROJECT_ID", raising=False)
    with pytest.raises(HTTPException) as error:
        firebase_auth.firebase_principal_resolver(_request([(b"authorization", b"Bearer token")]))
    assert error.value.status_code == 503


def test_configure_firebase_auth_does_not_require_service_account_in_demo_mode(monkeypatch):
    from types import SimpleNamespace

    monkeypatch.setenv("FIREBASE_PROJECT_ID", "test-project")
    monkeypatch.setenv("AIBA_DEPLOYMENT_MODE", "demo")
    monkeypatch.delenv("FIREBASE_SERVICE_ACCOUNT_JSON", raising=False)
    monkeypatch.setattr(firebase_auth, "_firebase_app", lambda: None)
    target = SimpleNamespace(state=SimpleNamespace())
    assert firebase_auth.configure_firebase_auth(target) is True
    assert target.state.principal_resolver is firebase_auth.firebase_principal_resolver


def test_configure_firebase_auth_fails_closed_without_admin_credentials_outside_demo(monkeypatch):
    from types import SimpleNamespace

    monkeypatch.setenv("FIREBASE_PROJECT_ID", "test-project")
    monkeypatch.setenv("AIBA_DEPLOYMENT_MODE", "production")
    monkeypatch.setattr(firebase_auth, "_firebase_app", lambda: None)
    target = SimpleNamespace(state=SimpleNamespace())
    assert firebase_auth.configure_firebase_auth(target) is False
    assert not hasattr(target.state, "principal_resolver")


def test_version_info_reports_full_provider_sha_and_explicit_mode(monkeypatch):
    full_sha = "ABCDEF0123456789abcdef0123456789abcdef01"
    monkeypatch.setenv("VERCEL_GIT_COMMIT_SHA", full_sha)
    monkeypatch.setenv("GITHUB_SHA", "fedcba9876543210fedcba9876543210fedcba98")
    monkeypatch.setenv("VERCEL_ENV", "production")
    monkeypatch.setenv("AIBA_DEPLOYMENT_MODE", "demo")
    info = version_info()
    assert info["version"] == app.version
    assert info["commit"] == "abcdef012345"
    assert info["environment"] == "production"
    assert info["deploymentMode"] == "demo"


@pytest.mark.parametrize(
    "invalid_sha",
    [
        "1234567890abcdef",  # short
        "a" * 39,            # one character short
        "a" * 41,            # too long
        "g" * 40,            # non-hexadecimal
        "a" * 39 + "-",      # invalid final character
    ],
)
def test_version_info_fails_closed_for_invalid_preferred_vercel_sha(monkeypatch, invalid_sha):
    monkeypatch.setenv("VERCEL_GIT_COMMIT_SHA", invalid_sha)
    monkeypatch.setenv("GITHUB_SHA", "fedcba9876543210fedcba9876543210fedcba98")
    assert version_info()["commit"] == "unknown"


def test_version_info_uses_full_github_sha_when_vercel_sha_is_absent(monkeypatch):
    monkeypatch.delenv("VERCEL_GIT_COMMIT_SHA", raising=False)
    monkeypatch.setenv("GITHUB_SHA", "fedcba9876543210fedcba9876543210fedcba98")
    assert version_info()["commit"] == "fedcba987654"


def test_version_info_fails_closed_when_both_commit_identities_are_missing(monkeypatch):
    monkeypatch.delenv("VERCEL_GIT_COMMIT_SHA", raising=False)
    monkeypatch.delenv("GITHUB_SHA", raising=False)
    assert version_info()["commit"] == "unknown"


def test_version_info_fails_closed_when_explicit_mode_is_missing(monkeypatch):
    monkeypatch.setenv("VERCEL_ENV", "production")
    monkeypatch.delenv("AIBA_DEPLOYMENT_MODE", raising=False)
    monkeypatch.delenv("VERCEL_GIT_COMMIT_SHA", raising=False)
    monkeypatch.delenv("GITHUB_SHA", raising=False)
    info = version_info()
    assert info["commit"] == "unknown"
    assert info["environment"] == "production"
    assert info["deploymentMode"] == "unknown"


def test_firebase_jwks_cache_reuses_keys_until_server_cache_control_expires(monkeypatch):
    monkeypatch.setattr(firebase_auth, "_jwks_cache", {})
    monkeypatch.setattr(firebase_auth, "_jwks_expires_at", 0.0)
    clock = {"now": 100.0}
    monkeypatch.setattr(firebase_auth.time, "monotonic", lambda: clock["now"])
    calls = []

    class Response:
        headers = {"cache-control": "public, max-age=3600"}

        def raise_for_status(self):
            return None

        def json(self):
            return {"keys": [{"kty": "RSA", "use": "sig", "alg": "RS256", "kid": "cached-key", "n": "AQ", "e": "AQAB"}]}

    def fetch(_url, *, timeout):
        calls.append(timeout)
        return Response()

    monkeypatch.setattr(firebase_auth.httpx, "get", fetch)
    first = firebase_auth._fetch_firebase_jwks()
    clock["now"] = 500.0
    second = firebase_auth._fetch_firebase_jwks()
    assert first is second
    assert calls == [5.0]
    clock["now"] = 3701.0
    firebase_auth._fetch_firebase_jwks()
    assert calls == [5.0, 5.0]


def test_firebase_jwks_cache_caps_server_max_age(monkeypatch):
    monkeypatch.setattr(firebase_auth, "_jwks_cache", {})
    monkeypatch.setattr(firebase_auth, "_jwks_expires_at", 0.0)
    clock = {"now": 10.0}
    monkeypatch.setattr(firebase_auth.time, "monotonic", lambda: clock["now"])

    class Response:
        headers = {"cache-control": "public, max-age=86400"}

        def raise_for_status(self):
            return None

        def json(self):
            return {"keys": [{"kty": "RSA", "use": "sig", "alg": "RS256", "kid": "bounded-key", "n": "AQ", "e": "AQAB"}]}

    monkeypatch.setattr(firebase_auth.httpx, "get", lambda *_args, **_kwargs: Response())
    firebase_auth._fetch_firebase_jwks()
    assert firebase_auth._jwks_expires_at == 10.0 + firebase_auth._JWKS_MAX_TTL_SECONDS
