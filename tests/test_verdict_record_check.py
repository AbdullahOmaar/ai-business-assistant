from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from check_verdict_record import check  # noqa: E402

HEAD = "a" * 40
UUID = "09de34e6-fcb5-4314-8d0e-dd7eb986f4d6"


class VerdictRecordCheckTests(unittest.TestCase):
    def test_missing_reference_fails(self) -> None:
        self.assertTrue(check("no verdict here", HEAD))
        self.assertTrue(check("", HEAD))

    def test_matching_verdict_passes(self) -> None:
        body = f"verdict-record: {UUID}\nverdict-head: {HEAD}\n"
        self.assertEqual(check(body, HEAD), [])

    def test_stale_head_voids_verdict(self) -> None:
        body = f"verdict-record: {UUID}\nverdict-head: {'b' * 40}\n"
        errors = check(body, HEAD)
        self.assertEqual(len(errors), 1)
        self.assertIn("void", errors[0])

    def test_record_without_head_fails(self) -> None:
        self.assertTrue(check(f"verdict-record: {UUID}\n", HEAD))


if __name__ == "__main__":
    unittest.main()
