#!/usr/bin/env python3
"""Re-encrypt every stored BYOK key under a new master key (D5, 3A-961).

Rotation procedure (see ``docs/BACKEND_HOSTING.md``): generate a new
Fernet master key, run this script with the old master in
``BYOK_MASTER_KEY_OLD`` and the new master in ``BYOK_MASTER_KEY``,
then swap the ``BYOK_MASTER_KEY`` platform secret and redeploy.

Safety properties (fail-closed):
- Either variable missing, or both masters identical, exits non-zero
  before touching any row.
- Every row is decrypted under the old master and re-encrypted under
  the new one in ONE transaction: a single undecryptable row aborts
  the whole rotation (nothing is written). A row encrypted under the
  new master is never re-encrypted again — re-running the script
  after a successful rotation fails on the first row instead of
  double-encrypting.
- Plaintext keys exist only in memory, inside this process. Nothing
  key-shaped is ever printed or logged — only the row count.
- The script takes ``DATABASE_URL`` from the environment like the
  migration script; it never receives or prints a secret on the
  command line.

Usage (from the backend directory, with the two masters exported
from the secret store)::

    BYOK_MASTER_KEY_OLD=<old> BYOK_MASTER_KEY=<new> \\
        python scripts/rotate_byok_master_key.py

Tested on synthetic keys only (see ``tests/test_byok_keys.py``).
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

BACKEND_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND_DIR))


def reencrypt_all(session: Session, *, old_master: str, new_master: str) -> int:
    """Re-encrypt every ``byok_keys`` row from ``old_master`` to
    ``new_master``. Returns the row count. Raises ValueError when the
    masters are identical or either is empty, and InvalidToken (via
    ``cryptography``) when any row fails to decrypt — the caller
    rolls back, so a failed rotation writes nothing."""
    from cryptography.fernet import Fernet, InvalidToken

    from app.models import ByokKey

    if not old_master or not new_master:
        raise ValueError("both masters are required")
    if old_master == new_master:
        raise ValueError("the new master must differ from the old master")
    old_fernet = Fernet(old_master.encode("utf-8"))
    new_fernet = Fernet(new_master.encode("utf-8"))
    rows = session.scalars(select(ByokKey)).all()
    for row in rows:
        try:
            plaintext = old_fernet.decrypt(row.key_ciphertext.encode("ascii"))
        except InvalidToken as exc:
            raise InvalidToken(
                f"byok_keys row {row.id} does not decrypt under the old master"
            ) from exc
        row.key_ciphertext = new_fernet.encrypt(plaintext).decode("ascii")
    session.flush()
    return len(rows)


def main() -> int:
    from app.database import create_database_engine

    old_master = os.environ.get("BYOK_MASTER_KEY_OLD", "").strip()
    new_master = os.environ.get("BYOK_MASTER_KEY", "").strip()
    database_url = os.environ.get("DATABASE_URL", "").strip()
    if not database_url:
        print("rotate_byok_master_key: DATABASE_URL is not set.", file=sys.stderr)
        return 2
    if not old_master or not new_master:
        print(
            "rotate_byok_master_key: BYOK_MASTER_KEY_OLD and BYOK_MASTER_KEY"
            " are both required.",
            file=sys.stderr,
        )
        return 2
    from sqlalchemy.orm import sessionmaker

    engine = create_database_engine()
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    session = factory()
    try:
        count = reencrypt_all(
            session, old_master=old_master, new_master=new_master
        )
        session.commit()
    except Exception as exc:  # noqa: BLE001 - report + non-zero, no key material
        session.rollback()
        print(
            "rotate_byok_master_key: FAILED — nothing was written:"
            f" {exc.__class__.__name__}",
            file=sys.stderr,
        )
        return 1
    finally:
        session.close()
        engine.dispose()
    print(
        f"rotate_byok_master_key: re-encrypted {count} key(s) under the"
        " new master. Swap the BYOK_MASTER_KEY platform secret and"
        " redeploy, then verify one key before deleting the old master.",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
