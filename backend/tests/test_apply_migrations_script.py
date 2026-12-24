"""Fail-closed behaviour of scripts/apply_migrations.py (3A-650 part B).

The script is the release-time migration hook: it must never print the
database URL and must refuse to proceed without one. The happy path
(running Alembic against a real database) is covered by CI's disposable
PostgreSQL migration checks; this test pins only the safety property
that can be checked without a database.
"""

import os
import subprocess
import sys
from pathlib import Path

import pytest

BACKEND_DIR = Path(__file__).resolve().parent.parent
SCRIPT = BACKEND_DIR / "scripts" / "apply_migrations.py"


def run_script(env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT)],
        capture_output=True,
        text=True,
        env=env,
        timeout=60,
        check=False,
    )


def test_apply_migrations_refuses_without_database_url() -> None:
    env = {k: v for k, v in os.environ.items() if k != "DATABASE_URL"}
    result = run_script(env)
    assert result.returncode != 0
    combined = result.stdout + result.stderr
    assert "DATABASE_URL" in combined
    assert "postgres://" not in combined
    assert "postgresql://" not in combined


@pytest.mark.skipif(
    "DATABASE_URL" in os.environ,
    reason="needs a controlled environment without DATABASE_URL",
)
def test_apply_migrations_refuses_non_postgres_url() -> None:
    env = dict(os.environ)
    env["DATABASE_URL"] = "sqlite:////tmp/aiba-apply-migrations-test.db"
    result = run_script(env)
    assert result.returncode != 0
    assert "DATABASE_URL" in (result.stdout + result.stderr)

def test_apply_migrations_skips_on_preview_deployments() -> None:
    """A preview deployment shares Production's DATABASE_URL, so it must
    never migrate: VERCEL_ENV=preview exits 0 and prints "skipped" before
    any Alembic command runs — it does not even need a database URL."""
    env = {k: v for k, v in os.environ.items() if k != "DATABASE_URL"}
    env["VERCEL_ENV"] = "preview"
    result = run_script(env)
    assert result.returncode == 0
    assert "skipped" in result.stdout
    assert "VERCEL_ENV=preview" in result.stdout
    assert "alembic" not in result.stdout.lower()


def test_apply_migrations_does_not_skip_on_production() -> None:
    """Production is the one environment allowed to migrate: it must not
    take the skip path. Without a DATABASE_URL it still fails closed."""
    env = {k: v for k, v in os.environ.items() if k != "DATABASE_URL"}
    env["VERCEL_ENV"] = "production"
    result = run_script(env)
    assert "skipped" not in result.stdout
    assert result.returncode != 0


def _load_migration_script():
    import importlib.util

    spec = importlib.util.spec_from_file_location("aiba_apply_migrations", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_demo_preview_requires_exact_neon_host_and_database_allowlist() -> None:
    module = _load_migration_script()
    valid = {
        "VERCEL_ENV": "preview",
        "AIBA_DEPLOYMENT_MODE": "demo",
        "AIBA_DEMO_MIGRATIONS_ENABLED": "true",
        "DATABASE_URL": "postgresql+psycopg://user:password@ep-demo-123.eu-central-1.aws.neon.tech/aiba_demo",
        "AIBA_DEMO_DATABASE_HOST": "ep-demo-123.eu-central-1.aws.neon.tech",
        "AIBA_DEMO_DATABASE_NAME": "aiba_demo",
    }
    module.validate_demo_preview_database(valid)

    wrong_host = dict(valid, DATABASE_URL=valid["DATABASE_URL"].replace("ep-demo-123", "ep-production-456"))
    with pytest.raises(ValueError, match="exact Neon allowlist"):
        module.validate_demo_preview_database(wrong_host)

    wrong_database = dict(valid, DATABASE_URL=valid["DATABASE_URL"].replace("/aiba_demo", "/production"))
    with pytest.raises(ValueError, match="database name"):
        module.validate_demo_preview_database(wrong_database)


def test_demo_preview_runs_upgrade_head_only_after_all_guards(monkeypatch, tmp_path) -> None:
    module = _load_migration_script()
    env = {
        "VERCEL_ENV": "preview",
        "AIBA_DEPLOYMENT_MODE": "demo",
        "AIBA_DEMO_MIGRATIONS_ENABLED": "true",
        "DATABASE_URL": "postgresql+psycopg://user:password@ep-demo-123.eu-central-1.aws.neon.tech/aiba_demo",
        "AIBA_DEMO_DATABASE_HOST": "ep-demo-123.eu-central-1.aws.neon.tech",
        "AIBA_DEMO_DATABASE_NAME": "aiba_demo",
    }
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    calls = []
    monkeypatch.setattr(module, "run", lambda *args: calls.append(args))
    monkeypatch.chdir(tmp_path)

    assert module.main() == 0
    assert [call[-2:] for call in calls] == [
        ("-m", "alembic"), ("-m", "alembic"), ("-m", "alembic")
    ]
    assert calls[1][-2:] == ("-m", "alembic")
    assert calls[1][-1] == "alembic"
    assert calls[1][-0] == "alembic"


def test_demo_preview_refuses_wrong_mode_or_missing_opt_in(monkeypatch, capsys) -> None:
    module = _load_migration_script()
    monkeypatch.setenv("VERCEL_ENV", "preview")
    monkeypatch.setenv("AIBA_DEPLOYMENT_MODE", "demo")
    monkeypatch.delenv("AIBA_DEMO_MIGRATIONS_ENABLED", raising=False)
    assert module.main() != 0
    assert "FAILED" in capsys.readouterr().err

    monkeypatch.setenv("AIBA_DEMO_MIGRATIONS_ENABLED", "true")
    monkeypatch.setenv("AIBA_DEPLOYMENT_MODE", "production")
    assert module.main() != 0
