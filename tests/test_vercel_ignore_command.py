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

    def run_case(
        self,
        changes: dict[str, str],
        *,
        previous_sha: str | None = "valid",
        candidate_sha: str | None = "valid",
        rename: tuple[str, str] | None = None,
    ) -> int:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            subprocess.run(["git", "init", "-q", "-b", "main"], cwd=root, check=True)
            subprocess.run(["git", "config", "user.name", "Vercel Ignore Test"], cwd=root, check=True)
            subprocess.run(["git", "config", "user.email", "vercel-ignore@example.invalid"], cwd=root, check=True)

            def write(path: str, content: str) -> None:
                target = root / path
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(content, encoding="utf-8")

            write("src/app.py", "BASELINE = True\n")
            write("docs/README.md", "baseline docs\n")
            subprocess.run(["git", "add", "-A"], cwd=root, check=True)
            subprocess.run(["git", "commit", "-qm", "baseline"], cwd=root, check=True)
            base = subprocess.run(
                ["git", "rev-parse", "HEAD"], cwd=root, check=True, capture_output=True, text=True
            ).stdout.strip()

            if rename:
                source, destination = rename
                (root / source).parent.mkdir(parents=True, exist_ok=True)
                (root / destination).parent.mkdir(parents=True, exist_ok=True)
                subprocess.run(["git", "mv", source, destination], cwd=root, check=True)
            for path, content in changes.items():
                write(path, content)
            subprocess.run(["git", "add", "-A"], cwd=root, check=True)
            subprocess.run(["git", "commit", "-qm", "candidate"], cwd=root, check=True)
            head = subprocess.run(
                ["git", "rev-parse", "HEAD"], cwd=root, check=True, capture_output=True, text=True
            ).stdout.strip()

            previous = base if previous_sha == "valid" else (previous_sha or "")
            candidate = head if candidate_sha == "valid" else (candidate_sha or "")
            env = os.environ.copy()
            env.update({
                "VERCEL_GIT_PREVIOUS_SHA": previous,
                "VERCEL_GIT_COMMIT_SHA": candidate,
            })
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
            self.assertEqual(results[0], results[1], "frontend/backend ignoreCommand behavior diverged")
            return results[0]

    def test_docs_only_change_skips_build(self) -> None:
        self.assertEqual(self.run_case({"docs/README.md": "updated docs\n"}), 0)

    def test_mixed_docs_and_code_changes_run_build(self) -> None:
        self.assertEqual(
            self.run_case({
                "docs/README.md": "updated docs\n",
                "src/app.py": "UPDATED = True\n",
            }),
            1,
        )

    def test_missing_or_unreadable_sha_runs_build(self) -> None:
        cases = (
            {"previous_sha": None},
            {"previous_sha": "not-a-real-commit"},
            {"candidate_sha": None},
            {"candidate_sha": "not-a-real-commit"},
        )
        for values in cases:
            with self.subTest(**values):
                self.assertEqual(self.run_case({"docs/README.md": "updated docs\n"}, **values), 1)

    def test_code_change_and_code_to_markdown_rename_run_build(self) -> None:
        self.assertEqual(self.run_case({"src/app.py": "UPDATED = True\n"}), 1)
        self.assertEqual(
            self.run_case({}, rename=("src/app.py", "docs/app.md")),
            1,
            "renaming a code file into docs must not hide the deleted code path",
        )


if __name__ == "__main__":
    unittest.main()
