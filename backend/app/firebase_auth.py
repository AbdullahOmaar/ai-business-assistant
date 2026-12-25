"""Firebase ID-token verification adapter for FastAPI.

Firebase ID tokens are verified with Firebase public signing keys in demo mode
when Firebase Admin credentials are unavailable. Admin SDK verification stays
preferred whenever service-account credentials or Google ADC are available;
Admin-only user-directory operations continue to fail closed without them.
"""
from __future__ import annotations

import base64
import json
import os
import re
import threading
import time
from functools import lru_cache
from typing import Any

import httpx
from fastapi import HTTPException, Request

from app.security import AuthenticatedPrincipal

_FIREBASE_JWKS_URL = "https://www.googleapis.com/service_accounts/v1/jwk/securetoken@system.gserviceaccount.com"
_JWKS_TTL_SECONDS = 3600
_JWKS_MAX_TTL_SECONDS = 3600
_jwks_lock = threading.Lock()
_jwks_cache: dict[str, dict[str, Any]] = {}
_jwks_expires_at = 0.0


@lru_cache(maxsize=1)
def _firebase_app():
    project_id = os.getenv("FIREBASE_PROJECT_ID", "").strip()
    if not project_id:
        return None

    import firebase_admin
    from firebase_admin import credentials
    from google.auth.exceptions import DefaultCredentialsError, GoogleAuthError

    raw_credentials = os.getenv("FIREBASE_SERVICE_ACCOUNT_JSON", "").strip()
    if raw_credentials:
        try:
            service_account = json.loads(raw_credentials)
        except json.JSONDecodeError as exc:
            raise RuntimeError("FIREBASE_SERVICE_ACCOUNT_JSON must contain valid JSON.") from exc
        credential = credentials.Certificate(service_account)
    else:
        try:
            credential = credentials.ApplicationDefault()
        except (DefaultCredentialsError, GoogleAuthError):
            return None

    app_name = f"ai-business-assistant-{project_id}"
    try:
        return firebase_admin.get_app(app_name)
    except ValueError:
        try:
            return firebase_admin.initialize_app(
                credential,
                options={"projectId": project_id},
                name=app_name,
            )
        except (DefaultCredentialsError, GoogleAuthError):
            if raw_credentials:
                raise
            return None


def _b64url_decode(value: str) -> bytes:
    if not isinstance(value, str) or not value:
        raise ValueError("Malformed Firebase ID token.")
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


def _fetch_firebase_jwks(*, force_refresh: bool = False) -> dict[str, dict[str, Any]]:
    """Fetch and briefly cache Google's public Firebase Secure Token keys."""
    global _jwks_cache, _jwks_expires_at
    now = time.monotonic()
    with _jwks_lock:
        if not force_refresh and _jwks_cache and now < _jwks_expires_at:
            return _jwks_cache
        try:
            response = httpx.get(_FIREBASE_JWKS_URL, timeout=5.0)
            response.raise_for_status()
            payload = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise RuntimeError("Firebase public signing keys are unavailable.") from exc
        raw_keys = payload.get("keys") if isinstance(payload, dict) else None
        if not isinstance(raw_keys, list):
            raise RuntimeError("Firebase signing keys response is invalid.")
        keys = {
            item["kid"]: item
            for item in raw_keys
            if isinstance(item, dict)
            and item.get("kty") == "RSA"
            and item.get("use", "sig") == "sig"
            and item.get("alg", "RS256") == "RS256"
            and isinstance(item.get("kid"), str)
            and item.get("kid")
            and isinstance(item.get("n"), str)
            and isinstance(item.get("e"), str)
        }
        if not keys:
            raise RuntimeError("Firebase signing keys response contains no usable keys.")
        _jwks_cache = keys
        cache_control = response.headers.get("cache-control", "")
        max_age = re.search(r"(?:^|,)\s*max-age\s*=\s*(\d+)", cache_control, re.IGNORECASE)
        ttl = min(int(max_age.group(1)), _JWKS_MAX_TTL_SECONDS) if max_age else _JWKS_TTL_SECONDS
        _jwks_expires_at = now + ttl
        return _jwks_cache


def _verify_firebase_id_token_with_jwks(token: str, project_id: str) -> dict[str, Any]:
    """Verify RS256 signature and required Firebase project/time claims."""
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import padding, rsa

    if len(token) > 16_384:
        raise ValueError("Firebase ID token is too large.")
    parts = token.split(".")
    if len(parts) != 3:
        raise ValueError("Malformed Firebase ID token.")
    header_raw, payload_raw, signature_raw = parts
    header = json.loads(_b64url_decode(header_raw))
    claims = json.loads(_b64url_decode(payload_raw))
    if not isinstance(header, dict) or not isinstance(claims, dict):
        raise ValueError("Malformed Firebase ID token.")
    if header.get("alg") != "RS256":
        raise ValueError("Unsupported Firebase ID token algorithm.")
    kid = header.get("kid")
    if not isinstance(kid, str) or not kid:
        raise ValueError("Firebase ID token key ID is missing.")

    jwk = _fetch_firebase_jwks().get(kid)
    if jwk is None:
        # A key rotation may have happened since the five-minute cache fill.
        jwk = _fetch_firebase_jwks(force_refresh=True).get(kid)
    if jwk is None:
        raise ValueError("Firebase ID token signing key is unknown.")

    modulus = int.from_bytes(_b64url_decode(jwk["n"]), "big")
    exponent = int.from_bytes(_b64url_decode(jwk["e"]), "big")
    public_key = rsa.RSAPublicNumbers(exponent, modulus).public_key()
    signing_input = f"{header_raw}.{payload_raw}".encode("ascii")
    try:
        public_key.verify(
            _b64url_decode(signature_raw),
            signing_input,
            padding.PKCS1v15(),
            hashes.SHA256(),
        )
    except InvalidSignature as exc:
        raise ValueError("Firebase ID token signature is invalid.") from exc

    now = int(time.time())
    expected_issuer = f"https://securetoken.google.com/{project_id}"
    if claims.get("aud") != project_id or claims.get("iss") != expected_issuer:
        raise ValueError("Firebase ID token belongs to another project.")
    subject = claims.get("sub")
    if not isinstance(subject, str) or not 1 <= len(subject) <= 128:
        raise ValueError("Firebase ID token has no valid user subject.")
    for name in ("exp", "iat"):
        value = claims.get(name)
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError(f"Firebase ID token {name} claim is invalid.")
    if claims["exp"] <= now or claims["iat"] > now + 300 or claims["exp"] - claims["iat"] > 3900:
        raise ValueError("Firebase ID token is expired or not yet valid.")
    if "nbf" in claims:
        not_before = claims["nbf"]
        if isinstance(not_before, bool) or not isinstance(not_before, (int, float)) or not_before > now:
            raise ValueError("Firebase ID token is not yet valid.")
    return claims


def _ensure_demo_principal_not_privileged(
    request: Request, project_id: str, uid: str, email: str | None, email_verified: bool
) -> None:
    """Allow only the two configured synthetic tenant identities in demo mode."""
    configured_emails = {
        os.getenv(name, "").strip().casefold()
        for name in ("DEMO_TENANT_A_EMAIL", "DEMO_TENANT_B_EMAIL")
    }
    if len(configured_emails) != 2 or "" in configured_emails:
        raise HTTPException(
            status_code=503,
            detail="لم يتم إعداد هويتي العرض التجريبي بشكل صحيح. يُرجى مراجعة الإعدادات.",
        )
    # The signed Firebase token is still fully verified (issuer, audience,
    # signature and lifetime). Only the email_verified profile flag is waived
    # for these two exact synthetic tenant identities.
    if not isinstance(email, str) or email.strip().casefold() not in configured_emails:
        raise HTTPException(
            status_code=403,
            detail="هذا الحساب غير مصرح له بالدخول إلى بيئة العرض التجريبي.",
        )

    subject = f"firebase:{project_id}:{uid}"
    configured_admins = {
        item.strip()
        for item in os.getenv("PLATFORM_SUPER_ADMIN_UIDS", "").replace(";", ",").split(",")
        if item.strip()
    }
    if subject in configured_admins:
        raise HTTPException(
            status_code=403,
            detail="لا يمكن استخدام هوية العرض التجريبي بصلاحيات إدارة المنصة.",
        )

    factory = getattr(request.app.state, "session_factory", None)
    if factory is None:
        raise HTTPException(
            status_code=503,
            detail="خدمة التحقق من صلاحيات هوية العرض التجريبي غير متاحة حاليًا.",
        )
    try:
        from sqlalchemy import select
        from sqlalchemy.exc import DBAPIError
        from app.models import PlatformRoleGrant

        with factory() as session:
            try:
                delegated_role = session.scalar(
                    select(PlatformRoleGrant.id).where(
                        PlatformRoleGrant.user_subject == subject,
                        PlatformRoleGrant.is_active.is_(True),
                    ).limit(1)
                )
            except DBAPIError as exc:
                # Fresh preview databases may intentionally have no platform-role
                # migration yet. Treat only a missing role table as "no delegated
                # role"; all other database failures remain closed.
                original = getattr(exc, "orig", exc)
                code = getattr(original, "pgcode", None) or getattr(original, "sqlstate", None)
                message = str(original).casefold()
                missing_role_table = (
                    code == "42P01"
                    or ("no such table" in message and "platform_role_grants" in message)
                    or ("platform_role_grants" in message and "does not exist" in message)
                )
                if missing_role_table:
                    delegated_role = None
                else:
                    raise
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(
            status_code=503,
            detail="تعذر التحقق من صلاحيات هوية العرض التجريبي حاليًا. يُرجى المحاولة لاحقًا.",
        ) from exc
    if delegated_role is not None:
        raise HTTPException(
            status_code=403,
            detail="لا يمكن استخدام هوية العرض التجريبي بصلاحيات إدارة المنصة.",
        )


def firebase_principal_resolver(request: Request) -> AuthenticatedPrincipal:
    """Verify a Firebase ID token and return a project-qualified subject."""
    project_id = os.getenv("FIREBASE_PROJECT_ID", "").strip()
    if not project_id:
        raise HTTPException(status_code=503, detail="Firebase Authentication is not configured.")

    authorization = request.headers.get("authorization", "")
    scheme, _, token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        raise HTTPException(status_code=401, detail="A Firebase ID token is required.")

    try:
        admin_app = _firebase_app()
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Firebase Authentication credentials are unavailable.") from exc

    try:
        if admin_app is not None:
            # Keep the stronger Admin path, including revocation checks, whenever
            # service-account credentials or Google ADC are available.
            from firebase_admin import auth
            from firebase_admin.exceptions import FirebaseError
            from google.auth.exceptions import DefaultCredentialsError, GoogleAuthError

            try:
                claims = auth.verify_id_token(token.strip(), app=admin_app, check_revoked=True)
                uid = claims.get("uid")
            except (DefaultCredentialsError, GoogleAuthError) as exc:
                # Some serverless ADC configurations produce an Admin app
                # object but cannot sign/verify with it. In demo mode, fall
                # back to Google's public keys; never weaken production.
                if os.getenv("AIBA_DEPLOYMENT_MODE", "").strip().lower() != "demo":
                    raise HTTPException(status_code=503, detail="Firebase Admin credentials are unavailable.") from exc
                claims = _verify_firebase_id_token_with_jwks(token.strip(), project_id)
                uid = claims.get("sub")
            except (ValueError, FirebaseError) as exc:
                raise HTTPException(status_code=401, detail="Firebase ID token is invalid or expired.") from exc
        else:
            # Public-key verification cannot query Firebase for revocation or
            # disabled-user state. Permit this weaker path only in explicit demo mode.
            if os.getenv("AIBA_DEPLOYMENT_MODE", "").strip().lower() != "demo":
                raise HTTPException(status_code=503, detail="Firebase Admin credentials are required outside demo mode.")
            claims = _verify_firebase_id_token_with_jwks(token.strip(), project_id)
            uid = claims.get("sub")
            if not isinstance(uid, str) or not uid.strip():
                raise HTTPException(status_code=401, detail="Firebase ID token has no valid user subject.")
        # Apply the public-demo privilege boundary after either verifier. The
        # Admin SDK path must not bypass the guard used by the JWKS fallback.
        if os.getenv("AIBA_DEPLOYMENT_MODE", "").strip().lower() == "demo":
            _ensure_demo_principal_not_privileged(
                request,
                project_id,
                uid,
                claims.get("email"),
                claims.get("email_verified") is True,
            )
    except HTTPException:
        raise
    except (ValueError, TypeError, KeyError, json.JSONDecodeError) as exc:
        raise HTTPException(status_code=401, detail="Firebase ID token is invalid or expired.") from exc
    except (httpx.HTTPError, OSError, RuntimeError) as exc:
        raise HTTPException(status_code=503, detail="Firebase public signing keys are temporarily unavailable.") from exc

    expected_issuer = f"https://securetoken.google.com/{project_id}"
    if claims.get("aud") != project_id or claims.get("iss") != expected_issuer:
        raise HTTPException(status_code=401, detail="Firebase ID token belongs to another project.")
    if not isinstance(uid, str) or not uid.strip():
        raise HTTPException(status_code=401, detail="Firebase ID token has no valid user subject.")

    email = claims.get("email")
    return AuthenticatedPrincipal(
        subject=f"firebase:{project_id}:{uid}",
        email=email.strip().casefold() if isinstance(email, str) and email.strip() else None,
        email_verified=claims.get("email_verified") is True,
    )


def configure_firebase_auth(app) -> bool:
    """Attach the resolver without requiring Admin credentials for demo mode."""
    if not os.getenv("FIREBASE_PROJECT_ID", "").strip():
        return False
    admin_app = _firebase_app()
    if admin_app is None and os.getenv("AIBA_DEPLOYMENT_MODE", "").strip().lower() != "demo":
        return False
    app.state.principal_resolver = firebase_principal_resolver
    return True


def get_firebase_admin_app_for_demo_identity():
    """Allow Firebase Admin only for isolated synthetic-demo identity operations."""
    if os.getenv("AIBA_DEPLOYMENT_MODE", "").strip().lower() != "demo":
        raise RuntimeError("Demo identity Admin access requires explicit demo mode.")
    app = _firebase_app()
    if app is None:
        raise RuntimeError("Firebase Admin credentials are required for isolated demo identity operations.")
    return app


def get_firebase_admin_app():
    """Return the Admin app only outside demo mode for trusted Admin-only calls."""
    if os.getenv("AIBA_DEPLOYMENT_MODE", "").strip().lower() == "demo":
        raise HTTPException(
            status_code=503,
            detail="هذه العملية الإدارية غير متاحة في العرض التجريبي حاليًا. قريبًا.",
        )
    app = _firebase_app()
    if app is None:
        raise HTTPException(
            status_code=503,
            detail="Firebase Admin credentials are required for this operation.",
        )
    return app
