"""Customer BYOK key crypto + resolution (D5, 3A-961).

The plaintext key exists in exactly two places: the owner's
request body on the way in, and memory while it is encrypted or
used. It is NEVER stored, logged, returned by any API, or written
into an audit event — only the SHA-256 fingerprint and the last
four characters leave the server.

Crypto: Fernet (AES-128-CBC + HMAC-SHA256, authenticated) under
the platform master key ``BYOK_MASTER_KEY`` (a Vercel secret —
see ``docs/BACKEND_HOSTING.md``; there is no value in code and no
default). The master key is read through ``app.durable_env`` so
durable steps (which run in the sandbox) see the LIVE process env,
exactly like the database URL.

Resolution order (the approved paper): the business's ACTIVE BYOK
key when ``byok.enabled`` is on, else the platform
``OPENAI_API_KEY``, else unconfigured. A master-key problem with
an active key present fails CLOSED (503) — it never silently
falls back to the platform key, which would bill the platform for
a business that chose its own key.
"""
from __future__ import annotations

import hashlib
from uuid import UUID

from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import durable_env
from app.byok_settings import byok_enabled
from app.models import ByokKey

SUPPORTED_PROVIDERS = ("openai",)

#: A synthetic test key must look like a real provider key shape
#: (``sk-...``) without ever being one. Real keys are never used in
#: code, tests, logs, tickets, or PRs.
_MIN_KEY_LENGTH = 20


class ByokError(ValueError):
    """A BYOK input problem (bad format, unknown provider, wrong
    state) — the API maps it to 422."""


class ByokUnavailableError(RuntimeError):
    """The key store is misconfigured (master key missing/invalid,
    or a stored key that no longer decrypts) — the API maps it to a
    designed 503, never a stack trace or a silent fallback."""


def validate_key_format(*, provider: str, key: str) -> str:
    """Check the key shape for one provider. Returns the stripped
    key. Raises ByokError — the plaintext is never echoed back in
    the message."""
    if provider not in SUPPORTED_PROVIDERS:
        raise ByokError(f"unsupported provider '{provider}'")
    candidate = (key or "").strip()
    if not candidate.startswith("sk-") or len(candidate) < _MIN_KEY_LENGTH:
        raise ByokError("key format is invalid for provider 'openai'")
    if any(ch.isspace() for ch in candidate):
        raise ByokError("key format is invalid for provider 'openai'")
    return candidate


def fingerprint_key(key: str) -> str:
    """SHA-256 hex of the plaintext key — the display identity. A
    fingerprint cannot recover the key."""
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def _fernet() -> Fernet:
    """Fernet under the platform master key. Raises
    ByokUnavailableError when the master key is missing or
    malformed — never returns a cipher that cannot decrypt."""
    master = durable_env.byok_master_key()
    if not master:
        raise ByokUnavailableError(
            "BYOK is not configured on this deployment (master key missing)."
        )
    try:
        return Fernet(master.encode("utf-8"))
    except ValueError as exc:
        raise ByokUnavailableError(
            "BYOK is not configured on this deployment (master key invalid)."
        ) from exc


def encrypt_key(plaintext: str) -> str:
    """Encrypt one plaintext key. The Fernet token (base64 ASCII)
    is the only form ever stored."""
    return _fernet().encrypt(plaintext.encode("utf-8")).decode("ascii")


def decrypt_key(ciphertext: str) -> str:
    """Decrypt one stored token. A tampered token — or a token
    encrypted under a rotated-away master key — raises
    ByokUnavailableError, never a raw InvalidToken."""
    try:
        return _fernet().decrypt(ciphertext.encode("ascii")).decode("utf-8")
    except InvalidToken as exc:
        raise ByokUnavailableError(
            "The stored key cannot be decrypted with the current master key."
        ) from exc


def active_key_for(
    session: Session, *, business_id: UUID, provider: str = "openai",
) -> ByokKey | None:
    """The business's ACTIVE key for one provider, or None."""
    return session.scalar(select(ByokKey).where(
        ByokKey.business_id == business_id,
        ByokKey.provider == provider,
        ByokKey.status == "active",
    ))


def retire_active_key(
    session: Session, *, business_id: UUID, provider: str = "openai",
) -> ByokKey | None:
    """Mark the current active key ``rotated`` (never deleted) and
    return it, or None when there was none. The caller inserts the
    replacement right after, in the same transaction."""
    active = active_key_for(session, business_id=business_id, provider=provider)
    if active is not None:
        active.status = "rotated"
        session.flush()
    return active


def resolve_provider_key(
    session: Session, *, business_id: UUID,
) -> tuple[str | None, str, UUID | None]:
    """Resolve the provider key for one business.

    Returns ``(api_key, cost_basis, key_id)`` where ``cost_basis``
    is ``"byok"`` (the business's own key, with its row id),
    ``"platform"`` (the platform key), or ``"unconfigured"`` (no key
    at all — the caller shows the "not configured" message).
    """
    if byok_enabled(session, business_id=business_id):
        active = active_key_for(session, business_id=business_id)
        if active is not None:
            return decrypt_key(active.key_ciphertext), "byok", active.id
    platform = durable_env.platform_openai_key()
    if platform:
        return platform, "platform", None
    return None, "unconfigured", None
