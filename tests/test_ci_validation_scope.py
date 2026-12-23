from __future__ import annotations

import os
import subprocess
import tempfile
import textwrap
import unittest
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = REPO_ROOT / ".github" / "workflows" / "ci.yml"


def selector_source() -> str:
    workflow = WORKFLOW.read_text(encoding="utf-8")
    marker = "          python - <<'PY'\n"
    start = workflow.index(marker) + len(marker)
    end = workflow.index("\n          PY\n", start)
    return textwrap.dedent(workflow[start:end])


class ChangeAwareValidationScopeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        subprocess.run(["git", "init", "-b", "main"], cwd=self.root, check=True, capture_output=True)
        subprocess.run(["git", "config", "user.name", "CI Scope Test"], cwd=self.root, check=True)
        subprocess.run(["git", "config", "user.email", "ci-scope@example.invalid"], cwd=self.root, check=True)
        self.write("README.md", "baseline\n")
        self.write("backend/tests/test_api.py", "def test_baseline():\n    assert True\n")
        self.write("backend/tests/conftest.py", "# baseline fixtures\n")
        self.write("backend/app/security.py", "VALUE = 1\n")
        self.write("frontend/src/app/customer-directory.component.ts", "export const value = 1;\n")
        self.write("frontend/src/app/customer-directory.spec.ts", "import test from 'node:test';\n")
        self.write("frontend/package-lock.json", "{}\n")
        self.write("docs/README.md", "docs baseline\n")
        self.commit("baseline")
        self.base = self.git("rev-parse", "HEAD")

    def tearDown(self) -> None:
        self.temp.cleanup()

    def git(self, *args: str) -> str:
        result = subprocess.run(["git", *args], cwd=self.root, check=True, capture_output=True, text=True)
        return result.stdout.strip()

    def write(self, relative: str, content: str) -> None:
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")

    def commit(self, message: str) -> str:
        self.git("add", "-A")
        self.git("commit", "-m", message)
        return self.git("rev-parse", "HEAD")

    def run_selector(self, base: str | None = None, *, head_repo: str = "owner/repo", event_name: str = "pull_request") -> dict[str, str]:
        head = self.git("rev-parse", "HEAD")
        output = self.root.parent / f"{self.root.name}-github-output.txt"
        env = os.environ.copy()
        env.update({
            "GITHUB_OUTPUT": str(output),
            "EVENT_NAME": event_name,
            "PR_BASE_SHA": base or self.base,
            "PUSH_BEFORE": "",
            "HEAD_SHA": head,
            "PR_HEAD_REF": "test-change-aware-scope",
            "PR_HEAD_REPO": head_repo,
            "REPOSITORY": "owner/repo",
            "REF_NAME": "refs/pull/1/merge",
        })
        result = subprocess.run(
            ["python", "-c", selector_source()],
            cwd=self.root,
            env=env,
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        values: dict[str, str] = {}
        lines = output.read_text(encoding="utf-8").splitlines()
        index = 0
        while index < len(lines):
            line = lines[index]
            if "<<EOF" in line:
                key = line.split("<<EOF", 1)[0]
                index += 1
                block = []
                while index < len(lines) and lines[index] != "EOF":
                    block.append(lines[index])
                    index += 1
                values[key] = "\n".join(block)
            elif "=" in line:
                key, value = line.split("=", 1)
                values[key] = value
            index += 1
        output.unlink(missing_ok=True)
        return values

    def test_authenticated_api_smoke_runs_for_same_repository_pull_requests(self) -> None:
        plan = self.run_selector()
        self.assertEqual(plan["api_smoke"], "true")

    def test_authenticated_api_smoke_skips_fork_pull_requests(self) -> None:
        plan = self.run_selector(head_repo="contributor/fork")
        self.assertEqual(plan["api_smoke"], "false")

    def test_selector_and_backend_audit_verify_exact_candidate_sha(self) -> None:
        workflow = WORKFLOW.read_text(encoding="utf-8")
        detect_job = workflow.split("  detect-changes:", 1)[1].split("  project-knowledge:", 1)[0]
        backend_audit = workflow.split("  backend-dependency-audit:", 1)[1].split("  backend-container:", 1)[0]
        exact_sha_check = 'test "$(git rev-parse HEAD)" = "${{ github.event.pull_request.head.sha || github.sha }}"'
        self.assertIn(exact_sha_check, detect_job)
        self.assertIn(exact_sha_check, backend_audit)

    def test_frontend_component_runs_its_spec_and_build(self) -> None:
        self.write("frontend/src/app/customer-directory.component.ts", "export const value = 2;\n")
        self.commit("frontend component")
        plan = self.run_selector()
        self.assertEqual(plan["frontend_tests"], "true")
        self.assertEqual(plan["frontend_full"], "false")
        self.assertIn("frontend/src/app/customer-directory.spec.ts", plan["frontend_specs"])
        self.assertEqual(plan["frontend_build"], "true")
        self.assertEqual(plan["docs_validation"], "false")
        self.assertEqual(plan["backend_tests"], "false")

    def test_frontend_spec_only_change_skips_production_build(self) -> None:
        self.write(
            "frontend/src/app/customer-directory.spec.ts",
            "import test from 'node:test';\\ntest('updated assertion', () => {});\\n",
        )
        self.commit("frontend spec only")
        plan = self.run_selector()
        self.assertEqual(plan["frontend_tests"], "true")
        self.assertEqual(plan["frontend_full"], "false")
        self.assertIn("frontend/src/app/customer-directory.spec.ts", plan["frontend_specs"])
        self.assertEqual(plan["frontend_build"], "false")
        self.assertEqual(plan["docs_validation"], "false")

    def test_frontend_auth_spec_change_runs_full_suite(self) -> None:
        self.write("frontend/src/app/auth-session.spec.ts", "import test from 'node:test';\\n")
        self.commit("frontend auth spec")
        plan = self.run_selector()
        self.assertEqual(plan["frontend_tests"], "true")
        self.assertEqual(plan["frontend_full"], "true")
        self.assertEqual(plan["frontend_build"], "false")

    def test_frontend_locale_data_change_runs_full_suite_and_build(self) -> None:
        self.write("frontend/public/i18n/ar.json", "{\\n  \"app.title\": \"تطبيق\"\\n}\\n")
        self.commit("frontend locale data")
        plan = self.run_selector()
        self.assertEqual(plan["frontend_tests"], "true")
        self.assertEqual(plan["frontend_full"], "true")
        self.assertEqual(plan["frontend_build"], "true")

    def test_docs_validation_is_not_selected_for_app_only_changes(self) -> None:
        self.write("backend/tests/test_api.py", "def test_targeted():\\n    assert 3 == 3\\n")
        self.commit("backend test only")
        plan = self.run_selector()
        self.assertEqual(plan["docs_validation"], "false")

    def test_ci_meta_tests_run_without_application_regression(self) -> None:
        for path in (
            "tests/test_ci_validation_scope.py",
            "tests/test_project_knowledge_validator.py",
            "tests/test_github_actions_slack_failure.py",
        ):
            with self.subTest(path=path):
                self.git("reset", "--hard", self.base)
                self.git("clean", "-fd")
                self.write(path, "def test_ci_meta():\\n    assert True\\n")
                self.commit(f"update {path}")
                plan = self.run_selector()
                self.assertEqual(plan["docs_validation"], "true")
                self.assertEqual(plan["backend_tests"], "false")
                self.assertEqual(plan["frontend_tests"], "false")
                self.assertEqual(plan["backend_container"], "false")
                self.assertEqual(plan["frontend_build"], "false")

    def test_backend_test_module_is_targeted(self) -> None:
        self.write("backend/tests/test_t39_inventory_movements_api.py", "def test_targeted():\n    assert 2 == 2\n")
        self.commit("backend test module")
        plan = self.run_selector()
        self.assertEqual(plan["backend_tests"], "true")
        self.assertEqual(plan["backend_full"], "false")
        self.assertEqual(plan["backend_container"], "false")
        self.assertEqual(plan["migrations"], "true")

    def test_targeted_backend_pytest_runs_from_repository_root(self) -> None:
        workflow = WORKFLOW.read_text(encoding="utf-8")
        step = workflow.split("      - name: Run changed backend test modules", 1)[1].split(
            "      - name: Upload backend test results", 1
        )[0]
        self.assertIn("working-directory: backend", step)
        self.assertIn("sed 's#^backend/##'", step)
        self.assertIn('python -m pytest -q "${files[@]}" --junitxml=test-results/pytest.xml', step)
        self.assertIn("test_t39_receipt_idempotency_postgres_schema.py", workflow)
        self.assertIn("Path(p).name in postgres_schema_tests", workflow)

    def test_postgres_idempotency_module_selects_migrations(self) -> None:
        self.write(
            "backend/tests/test_t39_receipt_idempotency_postgres_schema.py",
            "def test_targeted():\\n    assert True\\n",
        )
        self.commit("backend PostgreSQL idempotency test module")
        plan = self.run_selector()
        self.assertEqual(plan["backend_tests"], "true")
        self.assertEqual(plan["backend_full"], "false")
        self.assertEqual(plan["migrations"], "true")

    def test_backend_shared_test_helpers_run_full_suite(self) -> None:
        shared_modules = (
            "backend/tests/test_api.py",
            "backend/tests/test_t39_purchase_receiving_api.py",
            "backend/tests/test_platform_admin_api.py",
        )
        for path in shared_modules:
            with self.subTest(path=path):
                self.git("reset", "--hard", self.base)
                self.git("clean", "-fd")
                self.write(path, "# changed shared test helper\n")
                self.commit(f"change shared helper {path}")
                plan = self.run_selector()
                self.assertEqual(plan["backend_tests"], "true")
                self.assertEqual(plan["backend_full"], "true")
                self.assertEqual(plan["backend_container"], "false")

    def test_backend_fixture_or_conftest_change_runs_full_suite(self) -> None:
        self.write("backend/tests/conftest.py", "# changed shared fixture\n")
        self.commit("backend test fixture")
        plan = self.run_selector()
        self.assertEqual(plan["backend_tests"], "true")
        self.assertEqual(plan["backend_full"], "true")

    def test_backend_security_change_runs_full_backend_and_container(self) -> None:
        self.write("backend/app/security.py", "VALUE = 2\n")
        self.commit("backend security")
        plan = self.run_selector()
        self.assertEqual(plan["backend_full"], "true")
        self.assertEqual(plan["backend_container"], "true")

    def test_migration_change_runs_full_backend_and_migration_check(self) -> None:
        self.write("backend/migrations/versions/0008_test.py", "revision = '0008'\n")
        self.commit("migration")
        plan = self.run_selector()
        self.assertEqual(plan["backend_full"], "true")
        self.assertEqual(plan["migrations"], "true")

    def test_backend_dependency_change_runs_tests_container_and_audit(self) -> None:
        self.write("backend/requirements.txt", "pytest>=9\n")
        self.commit("backend dependencies")
        plan = self.run_selector()
        self.assertEqual(plan["backend_full"], "true")
        self.assertEqual(plan["backend_container"], "true")
        self.assertEqual(plan["backend_audit"], "true")

    def test_frontend_lockfile_change_runs_full_tests_build_and_audit(self) -> None:
        self.write("frontend/package-lock.json", '{"lockfileVersion": 3}\n')
        self.commit("frontend dependencies")
        plan = self.run_selector()
        self.assertEqual(plan["frontend_full"], "true")
        self.assertEqual(plan["frontend_build"], "true")
        self.assertEqual(plan["frontend_audit"], "true")
        self.assertEqual(plan["docs_validation"], "false")

    def test_docs_only_change_runs_project_knowledge_validation(self) -> None:
        self.write("docs/README.md", "updated docs\n")
        self.commit("docs only")
        plan = self.run_selector()
        self.assertEqual(plan["docs_validation"], "true")
        self.assertEqual(plan["frontend_tests"], "false")
        self.assertEqual(plan["backend_tests"], "false")

    def test_unknown_path_falls_back_to_full_regression(self) -> None:
        self.write("infra/custom.tf", "resource = true\n")
        self.commit("unknown path")
        plan = self.run_selector()
        for key in ("backend_tests", "backend_full", "backend_container", "backend_audit",
                    "migrations", "frontend_tests", "frontend_full", "frontend_build",
                    "frontend_audit"):
            self.assertEqual(plan[key], "true", key)
        self.assertEqual(plan["docs_validation"], "false")

    def test_unknown_markdown_path_falls_back_to_full_regression(self) -> None:
        self.write("infra/README.md", "unknown documentation path\\n")
        self.commit("unknown markdown path")
        plan = self.run_selector()
        for key in ("backend_tests", "backend_full", "backend_container", "backend_audit",
                    "migrations", "frontend_tests", "frontend_full", "frontend_build",
                    "frontend_audit"):
            self.assertEqual(plan[key], "true", key)
        self.assertEqual(plan["docs_validation"], "false")
    def test_deleted_path_falls_back_to_full_regression(self) -> None:
        (self.root / "README.md").unlink()
        self.commit("delete path")
        plan = self.run_selector()
        self.assertEqual(plan["backend_full"], "true")
        self.assertEqual(plan["frontend_full"], "true")

    def test_renamed_path_falls_back_to_full_regression(self) -> None:
        self.git("mv", "README.md", "RENAMED.md")
        self.commit("rename path")
        plan = self.run_selector()
        self.assertEqual(plan["backend_full"], "true")
        self.assertEqual(plan["frontend_full"], "true")

    def test_answer_eval_scope(self) -> None:
        # A golden-set change selects the eval gate. It is backend data, not
        # a test module, so the selector also runs the full backend suite.
        self.write("backend/answer_eval/golden_en.json", '{"version": 1}\n')
        self.commit("golden change")
        plan = self.run_selector()
        self.assertEqual(plan["answer_eval"], "true")
        self.assertEqual(plan["backend_tests"], "true")
        self.assertEqual(plan["backend_full"], "true")

    def test_assistant_answer_path_selects_eval(self) -> None:
        self.write("backend/app/assistant_reads.py", "VALUE = 2\n")
        self.commit("assistant change")
        plan = self.run_selector()
        self.assertEqual(plan["answer_eval"], "true")
        self.assertEqual(plan["backend_tests"], "true")

    def test_unrelated_backend_change_skips_eval(self) -> None:
        self.write("backend/app/security.py", "VALUE = 2\n")
        self.commit("unrelated backend change")
        plan = self.run_selector()
        self.assertEqual(plan["answer_eval"], "false")
        self.assertEqual(plan["backend_tests"], "true")

    def test_unavailable_merge_base_falls_back_to_full_regression(self) -> None:
        self.write("frontend/src/app/customer-directory.component.ts", "export const value = 3;\n")
        self.commit("frontend change")
        plan = self.run_selector(base="deadbeef")
        self.assertEqual(plan["backend_full"], "true")
        self.assertEqual(plan["frontend_full"], "true")
        self.assertEqual(plan["backend_container"], "true")

class LiveReleaseWorkflowContractTests(unittest.TestCase):
    def setUp(self) -> None:
        self.workflow = (REPO_ROOT / ".github" / "workflows" / "live-release-smoke.yml").read_text(encoding="utf-8")
        self.live_job = self.workflow.split("  live:", 1)[1]

    def test_production_smoke_is_not_triggered_by_pull_requests(self) -> None:
        triggers = self.workflow.split("permissions:", 1)[0]
        self.assertIn("  push:", triggers)
        self.assertIn("branches: [main]", triggers)
        self.assertIn("  workflow_dispatch:", triggers)
        self.assertIn("  pull_request:", triggers)
        self.assertIn("if: github.event_name != 'pull_request' && github.ref == 'refs/heads/main'", self.live_job)
        preview_job = self.workflow.split("  preview-readonly:", 1)[1]
        self.assertIn("github.event_name == 'pull_request'", preview_job)
        self.assertIn("github.event.pull_request.head.ref == 'aiba/platform-tenant-identity-theme'", preview_job)
        self.assertIn("github.event.pull_request.head.repo.full_name == github.repository", preview_job)
        self.assertIn("preview-readonly-smoke.mjs --skip-write", preview_job)

    def test_live_release_checks_exact_main_sha_and_requires_persistent_origins(self) -> None:
        self.assertIn("ref: ${{ github.sha }}", self.live_job)
        self.assertIn('test "$(git rev-parse HEAD)" = "${{ github.sha }}"', self.live_job)
        self.assertIn("AIBA_LIVE_WEB_URL", self.live_job)
        self.assertIn("AIBA_LIVE_API_URL", self.live_job)
        self.assertIn("refusing preview or fallback routing", self.live_job)
        self.assertIn("Cloudflare PR preview aliases are forbidden", self.live_job)
        self.assertIn("Legacy Vercel and Pages preview API hosts are forbidden", self.live_job)
        self.assertNotIn("CF_ACCESS_CLIENT_SECRET", self.live_job)

    def test_production_smoke_is_read_only_and_requires_authenticated_viewport_evidence(self) -> None:
        self.assertIn("production_smoke.py --skip-write --api", self.live_job)
        self.assertIn("Capture authenticated live screenshots at 390px and 1440px", self.live_job)
        self.assertIn("node tools/live-release-smoke.mjs", self.live_job)
        browser_smoke = (REPO_ROOT / "frontend" / "tools" / "live-release-smoke.mjs").read_text(encoding="utf-8")
        self.assertIn(".demo-login-button:visible", browser_smoke)
        self.assertIn("'Authenticated workspace: ' + (authenticated ? 'PASS' : 'NOT AVAILABLE')", browser_smoke)
        self.assertIn("'Authenticated workspace: FAIL'", browser_smoke)
        self.assertIn("live-390.png", browser_smoke)
        self.assertIn("live-1440.png", browser_smoke)

if __name__ == "__main__":
    unittest.main()
