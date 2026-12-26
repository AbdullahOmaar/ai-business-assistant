import copy
import json
import sys
import unittest
from pathlib import Path

# CI executes pytest from backend/, so make the repository-level validator importable.
REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
if str(REPOSITORY_ROOT) not in sys.path:
    sys.path.insert(0, str(REPOSITORY_ROOT))

from scripts.s1_09a_evidence_validator import TEMPLATE, validate


class S109AEvidenceValidatorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.template = json.loads(TEMPLATE.read_text(encoding="utf-8"))

    def test_committed_template_is_valid(self):
        self.assertEqual(validate(self.template), [])

    def test_rehearsal_must_remain_not_run(self):
        data = copy.deepcopy(self.template)
        data["rehearsal_status"] = "PASS"
        self.assertTrue(any("rehearsal_status" in error for error in validate(data)))

    def test_live_acceptance_cannot_be_claimed(self):
        data = copy.deepcopy(self.template)
        data["acceptance"]["tenant_a_b_isolation"] = "PASS"
        self.assertTrue(any("must not claim" in error for error in validate(data)))

    def test_owner_gates_cannot_be_opened_by_prep(self):
        data = copy.deepcopy(self.template)
        data["owner_gates"]["s1_09b_live_rehearsal"] = "PASS"
        self.assertTrue(any("owner/Boss-gated" in error for error in validate(data)))

    def test_wrong_trial_duration_is_rejected(self):
        data = copy.deepcopy(self.template)
        data["commercial_invariants"]["trial_days"] = 10
        self.assertTrue(any("commercial invariants" in error for error in validate(data)))

    def test_wrong_whatsapp_caps_are_rejected(self):
        data = copy.deepcopy(self.template)
        data["commercial_invariants"]["whatsapp_service_caps"] = [300, 900, 2000]
        self.assertTrue(any("commercial invariants" in error for error in validate(data)))

    def test_verified_api_requires_full_identity(self):
        data = copy.deepcopy(self.template)
        data["api"]["identity_status"] = "VERIFIED"
        self.assertTrue(any("api cannot be VERIFIED" in error for error in validate(data)))

    def test_unknown_identity_cannot_assert_deployment(self):
        data = copy.deepcopy(self.template)
        data["web"]["deployment_id"] = "preview-123"
        self.assertTrue(any("web UNKNOWN identity" in error for error in validate(data)))

    def test_candidate_sha_must_be_full(self):
        data = copy.deepcopy(self.template)
        data["candidate"]["head_sha"] = "abc123"
        self.assertTrue(any("full lowercase SHA-1" in error for error in validate(data)))

    def test_acceptance_matrix_must_be_complete(self):
        data = copy.deepcopy(self.template)
        del data["acceptance"]["cors_access"]
        self.assertTrue(any("acceptance matrix" in error for error in validate(data)))


if __name__ == "__main__":
    unittest.main()
