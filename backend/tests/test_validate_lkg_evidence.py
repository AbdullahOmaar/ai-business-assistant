"""CI-collected negative tests for the canonical S1-08A LKG validator."""
import copy
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import validate_lkg_evidence as validator


class ValidateLkgEvidenceCiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.inventory = json.loads(
            (ROOT / "docs/operations/lkg-candidate-inventory-2026-12-26.json").read_text(
                encoding="utf-8"
            )
        )

    def _claim_first_candidate_as_lkg(self, data):
        candidate = data["candidates"][0]
        candidate["verdict"] = "VERIFIED AS LKG"
        data["surface_verdicts"][candidate["surface"]] = "VERIFIED AS LKG"
        return candidate

    def test_current_inventory_is_valid_stop_not_verified_record(self):
        self.assertEqual([], validator.validate_inventory(copy.deepcopy(self.inventory)))

    def test_direct_validator_rejects_incomplete_lkg_evidence(self):
        data = copy.deepcopy(self.inventory)
        candidate = self._claim_first_candidate_as_lkg(data)
        candidate["source_sha"] = None
        errors = validator.validate_inventory(data)
        self.assertTrue(any("falsely claims VERIFIED AS LKG" in error for error in errors))

    def test_direct_validator_rejects_nonmatching_provider_identity(self):
        data = copy.deepcopy(self.inventory)
        candidate = self._claim_first_candidate_as_lkg(data)
        candidate["source_sha"] = "a" * 40
        candidate["provider_correlation"] = {"source_sha": "b" * 40}
        errors = validator.validate_inventory(data)
        self.assertTrue(any("falsely claims VERIFIED AS LKG" in error for error in errors))
        self.assertTrue(any("provider_correlation.source_sha" in error for error in errors))

    def test_direct_validator_rejects_invalid_rollback_authorization(self):
        data = copy.deepcopy(self.inventory)
        data["rollback_authorization"] = "AUTHORIZED"
        errors = validator.validate_inventory(data)
        self.assertIn("rollback_authorization must remain NOT AUTHORIZED", errors)


if __name__ == "__main__":
    unittest.main()
