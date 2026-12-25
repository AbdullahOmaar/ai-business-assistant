#!/usr/bin/env python3
"""Apply pending Alembic migrations (release-time step, 3A-650 part B).

Runs ``alembic upgrade head`` from the backend directory. This script is
meant to be called from the Vercel API project's Build Command, which is
the only place that holds the decrypted production ``DATABASE_URL`` —
GitHub CI must never receive production secrets, and the app does not
auto-run migrations at startup, so the build step is the release-time
migration hook.

Safety properties (fail-closed):
- Without ``DATABASE_URL`` set, Alembic itself refuses to run (see
  ``migrations/env.py``) and this script exits non-zero before doing
  anything. The URL value is never printed or logged.
- Only ``upgrade head`` is ever run: no downgrade, no revision argument,
  no other Alembic command. Additive-only migrations are the project
  rule; a destructive migration must never be applied through this path.
- A failed migration exits non-zero, which fails the Vercel build, so a
  bad migration blocks the deploy instead of shipping beside it.
- Production only: ``VERCEL_ENV`` must be unset or ``production``. A preview
  deployment shares the same ``DATABASE_URL`` as Production, so any other
  value prints ``skipped`` and exits 0 before Alembic runs — a preview build
  must never migrate the production database.

Usage (from the Vercel Build Command, project root ``backend``)::

    python scripts/apply_migrations.py && <existing build command>

The script changes into the backend directory itself, so it also works
when invoked from the repository root as
``python backend/scripts/apply_migrations.py``.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path


def run(*args: str) -> None:
    print(f"$ {' '.join(args)}", flush=True)
    result = subprocess.run(args, check=False)
    if result.returncode != 0:
        raise SystemExit(result.returncode)


def validate_demo_preview_database(env: dict[str, str]) -> None:
    """Require an exact, explicitly allowlisted Neon demo database target."""
    from sqlalchemy.engine import make_url

    raw_url = env.get("DATABASE_URL", "").strip()
    expected_host = env.get("AIBA_DEMO_DATABASE_HOST", "").strip().lower().rstrip(".")
    expected_name = env.get("AIBA_DEMO_DATABASE_NAME", "").strip()
    if not raw_url or not expected_host or not expected_name:
        raise ValueError("Demo Preview migration requires DATABASE_URL and exact database host/name allowlists.")
    try:
        url = make_url(raw_url)
    except Exception as exc:
        raise ValueError("Demo Preview DATABASE_URL is invalid.") from exc
    host = (url.host or "").lower().rstrip(".")
    if url.get_backend_name() != "postgresql" or url.get_driver_name() not in {"psycopg", "psycopg2"}:
        raise ValueError("Demo Preview migrations require PostgreSQL with psycopg.")
    if not host.endswith(".neon.tech") or host != expected_host:
        raise ValueError("Demo Preview database host does not match the exact Neon allowlist.")
    if (url.database or "").lstrip("/") != expected_name:
        raise ValueError("Demo Preview database name does not match the exact allowlist.")
    if expected_name.lower() in {"postgres", "template0", "template1"}:
        raise ValueError("A system database cannot be used for Demo Preview migrations.")


def main() -> int:
    backend_dir = Path(__file__).resolve().parent.parent
    try:
        import os

        vercel_env = os.environ.get("VERCEL_ENV")
        deployment_mode = os.environ.get("AIBA_DEPLOYMENT_MODE", "").strip().lower()
        demo_opt_in = os.environ.get("AIBA_DEMO_MIGRATIONS_ENABLED", "").strip().lower() == "true"

        if vercel_env == "preview":
            if deployment_mode == "demo" and not demo_opt_in:
                raise SystemExit("Demo Preview migration mode requires explicit AIBA_DEMO_MIGRATIONS_ENABLED=true.")
            if not demo_opt_in:
                print("apply_migrations: skipped (Preview migration opt-in is disabled).", flush=True)
                return 0
            if deployment_mode != "demo":
                raise SystemExit("Preview migrations are allowed only when AIBA_DEPLOYMENT_MODE=demo.")
            try:
                validate_demo_preview_database(dict(os.environ))
            except ValueError as exc:
                print(f"apply_migrations: refused Demo Preview target: {exc}", file=sys.stderr, flush=True)
                return 1
            print("apply_migrations: exact isolated Neon Demo Preview target validated.", flush=True)
        elif deployment_mode == "demo":
            raise SystemExit("Demo-mode migrations require VERCEL_ENV=preview; refusing non-Preview target.")
        elif vercel_env is not None and vercel_env != "production":
            print(
                f"apply_migrations: skipped (VERCEL_ENV={vercel_env}); "
                "only Production or explicitly allowlisted Demo Preview builds may migrate.",
                flush=True,
            )
            return 0

        os.chdir(backend_dir)
        print(f"apply_migrations: backend directory is {backend_dir}", flush=True)
        # Alembic tracks the applied revision in alembic_version. Re-running
        # upgrade head is a no-op once the database is current.
        run(sys.executable, "-m", "alembic", "current")
        run(sys.executable, "-m", "alembic", "upgrade", "head")
        run(sys.executable, "-m", "alembic", "current")
    except SystemExit as exc:
        code = exc.code if isinstance(exc.code, int) else 1
        print(f"apply_migrations: FAILED (exit {code}) — deploy must stop here.",
              file=sys.stderr, flush=True)
        return code
    print("apply_migrations: done — database is at head.", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
