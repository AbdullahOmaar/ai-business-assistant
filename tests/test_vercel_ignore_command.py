from __future__ import annotations

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
VERCEL_CONFIGS = (
    REPO_ROOT / "frontend" / "vercel.json",
    REPO_ROOT / "backend" / "vercel.json",
)


class VercelDocsOnlyIgnoreCommandTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.commands = tuple(
            json.loads(path.read_text(encoding="utf-8"))["ignoreCommand"]
            for path in VERCEL_CONFIGS
        )
        if cls.commands[0] != cls.commands[1]:
            raise AssertionError("frontend/backend ignoreCommand values must remain identical")

    def run_case(
        self,
        changes: dict[str, str] | None = None,
        *,
        branch: str = "feature/docs",
        previous_sha: str | None = "valid",
        candidate_sha: str | None = "valid",
        deleted: tuple[str, ...] = (),
        rename: tuple[str, str] | None = None,
    ) -> int:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            subprocess.run(["git", "init", "-q", "-b", "main"], cwd=root, check=True)
            subprocess.run(
                ["git", "config", "user.name", "Vercel Ignore Test"],
                cwd=root,
                check=True,
            )
            subprocess.run(
                ["git", "config", "user.email", "vercel-ignore@example.invalid"],
                cwd=root,
                check=True,
            )

            def write(path: str, content: str) -> None:
                target = root / path
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(content, encoding="utf-8")

            write("src/app.py", "BASELINE = True\n")
            write("docs/README.md", "baseline docs\n")
            write("README.md", "baseline root readme\n")
            subprocess.run(["git", "add", "-A"], cwd=root, check=True)
            subprocess.run(["git", "commit", "-qm", "baseline"], cwd=root, check=True)
            base = subprocess.run(
                ["git", "rev-parse", "HEAD"],
                cwd=root,
                check=True,
                capture_output=True,
                text=True,
            ).stdout.strip()

            if branch and branch != "main":
                subprocess.run(
                    ["git", "checkout", "-qb", branch],
                    cwd=root,
                    check=True,
                )

            if rename:
                destination = root / rename[1]
                destination.parent.mkdir(parents=True, exist_ok=True)
                subprocess.run(["git", "mv", *rename], cwd=root, check=True)

            for path, content in (changes or {}).items():
                write(path, content)
            for path in deleted:
                (root / path).unlink()

            subprocess.run(["git", "add", "-A"], cwd=root, check=True)
            staged = subprocess.run(
                ["git", "diff", "--cached", "--name-only"],
                cwd=root,
                check=True,
                capture_output=True,
                text=True,
            ).stdout.strip()
            if staged:
                subprocess.run(
                    ["git", "commit", "-qm", "candidate"],
                    cwd=root,
                    check=True,
                )

            head = subprocess.run(
                ["git", "rev-parse", "HEAD"],
                cwd=root,
                check=True,
                capture_output=True,
                text=True,
            ).stdout.strip()

            previous = base if previous_sha == "valid" else (previous_sha or "")
            if candidate_sha == "valid":
                candidate = head
            elif candidate_sha == "base":
                candidate = base
            else:
                candidate = candidate_sha or ""

            env = os.environ.copy()
            env.update(
                {
                    "VERCEL_GIT_COMMIT_REF": branch,
                    "VERCEL_GIT_PREVIOUS_SHA": previous,
                    "VERCEL_GIT_COMMIT_SHA": candidate,
                }
            )
            results = [
                subprocess.run(
                    command,
                    cwd=root,
                    env=env,
                    shell=True,
                    executable="/bin/bash",
                    check=False,
                ).returncode
                for command in self.commands
            ]
            self.assertEqual(
                results[0],
                results[1],
                "frontend/backend ignoreCommand behavior diverged",
            )
            return results[0]

    def test_allowlisted_markdown_only_changes_skip_build(self) -> None:
        self.assertEqual(self.run_case({"README.md": "updated root readme\n"}), 0)
        self.assertEqual(
            self.run_case({"docs/operations/release-notes.md": "updated notes\n"}),
            0,
        )
        self.assertEqual(
            self.run_case({"docs/security/policy/review.md": "updated policy\n"}),
            0,
        )

    def test_protected_branches_always_run_build(self) -> None:
        for branch in ("main", "demo-preview"):
            with self.subTest(branch=branch):
                self.assertEqual(
                    self.run_case({"README.md": "updated\n"}, branch=branch),
                    1,
                )

    def test_unlisted_docs_and_markdown_paths_run_build(self) -> None:
        paths = (
            "docs/random.md",
            "docs/operations/config.json",
            "docs/operations-notes/release.md",
            "frontend/docs/README.md",
            "backend/README.md",
            "frontend/notes.md",
        )
        for path in paths:
            with self.subTest(path=path):
                self.assertEqual(
                    self.run_case({path: "updated\n"}),
                    1,
                )

    def test_missing_or_unreadable_sha_runs_build(self) -> None:
        cases = (
            {"previous_sha": None},
            {"previous_sha": "not-a-real-commit"},
            {"candidate_sha": None},
            {"candidate_sha": "not-a-real-commit"},
            {"candidate_sha": "short"},
        )
        for values in cases:
            with self.subTest(**values):
                self.assertEqual(
                    self.run_case({"README.md": "updated\n"}, **values),
                    1,
                )

    def test_candidate_sha_must_resolve_to_actual_checkout_head(self) -> None:
        self.assertEqual(
            self.run_case({"README.md": "updated\n"}, candidate_sha="base"),
            1,
        )

    def test_code_config_dependency_and_build_changes_run_build(self) -> None:
        paths = (
            "src/app.py",
            "frontend/vercel.json",
            "backend/vercel.json",
            "frontend/package.json",
            "frontend/package-lock.json",
            "backend/requirements.txt",
            "frontend/scripts/write-build-info.mjs",
        )
        for path in paths:
            with self.subTest(path=path):
                self.assertEqual(
                    self.run_case({path: "changed\n"}),
                    1,
                )

    def test_code_deletion_and_renames_in_both_directions_run_build(self) -> None:
        self.assertEqual(self.run_case(deleted=("src/app.py",)), 1)
        self.assertEqual(
            self.run_case(rename=("src/app.py", "docs/operations/app.md")),
            1,
            "moving code into an allowlisted docs path must not skip the build",
        )
        self.assertEqual(
            self.run_case(rename=("docs/README.md", "src/README.md")),
            1,
            "moving docs into a code path must run the build",
        )

    def test_empty_diff_runs_build(self) -> None:
        self.assertEqual(self.run_case(), 1)

    def test_missing_branch_identity_runs_build(self) -> None:
        self.assertEqual(
            self.run_case({"README.md": "updated\n"}, branch=""),
            1,
        )


if __name__ == "__main__":
    unittest.main()
