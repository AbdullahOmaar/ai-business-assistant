import copy
import json
import sys
import unittest
from pathlib import Path

REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
if str(REPOSITORY_ROOT) not in sys.path:
    sys.path.insert(0, str(REPOSITORY_ROOT))

from scripts.s1_09a_evidence_validator import IDENTITY_FIELDS, TEMPLATE, validate


class TestS109AEvidenceValidator(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.template = json.loads(TEMPLATE.read_text(encoding="utf-8"))

    def verified(self, data, surface):
        candidate_sha = "a" * 40
        data["candidate"]["head_sha"] = candidate_sha
        label = "API" if surface == "api" else "Web"
        data[surface].update({
            "surface": label, "provider": "Vercel" if surface == "api" else "Cloudflare Pages",
            "project": f"{surface}-project", "branch": data["candidate"]["branch"],
            "immutable_url": f"https://{surface}-deployment.provider.test/deployment/immutable-id",
            "environment": "Preview", "deployment_id": f"{surface}-deployment-id",
            "commit_sha": candidate_sha,
            "canonical_origin": f"https://{surface}-deployment.provider.test",
            "identity_status": "VERIFIED",
        })

    def test_committed_template_is_valid(self):
        assert validate(self.template) == []

    def test_rehearsal_must_remain_not_run(self):
        data = copy.deepcopy(self.template)
        data["rehearsal_status"] = "PASS"
        assert any("rehearsal_status" in error for error in validate(data))

    def test_live_acceptance_cannot_be_claimed(self):
        data = copy.deepcopy(self.template)
        data["acceptance"]["tenant_a_b_isolation"] = "PASS"
        assert any("must not claim" in error for error in validate(data))

    def test_owner_gates_cannot_be_opened_by_prep(self):
        data = copy.deepcopy(self.template)
        data["owner_gates"]["s1_09b_live_rehearsal"] = "PASS"
        assert any("owner/Boss-gated" in error for error in validate(data))

    def test_wrong_trial_duration_is_rejected(self):
        data = copy.deepcopy(self.template)
        data["commercial_invariants"]["trial_days"] = 10
        assert any("commercial invariants" in error for error in validate(data))

    def test_wrong_whatsapp_caps_are_rejected(self):
        data = copy.deepcopy(self.template)
        data["commercial_invariants"]["whatsapp_service_caps"] = [300, 900, 2000]
        assert any("commercial invariants" in error for error in validate(data))

    def test_each_surface_requires_every_identity_field_when_verified(self):
        for surface in ("api", "web"):
            for field in IDENTITY_FIELDS:
                data = copy.deepcopy(self.template)
                self.verified(data, surface)
                data[surface].pop(field)
                label = "API" if surface == "api" else "Web"
                assert any(f"{label} VERIFIED identity is missing" in e for e in validate(data)), (surface, field)

    def test_each_surface_rejects_short_and_different_commit_sha(self):
        for surface in ("api", "web"):
            data = copy.deepcopy(self.template)
            self.verified(data, surface)
            data[surface]["commit_sha"] = "a" * 12
            assert any("full 40-character lowercase SHA" in e for e in validate(data))
            data = copy.deepcopy(self.template)
            self.verified(data, surface)
            data[surface]["commit_sha"] = "b" * 40
            assert any("does not match candidate.head_sha" in e for e in validate(data))

    def test_each_surface_rejects_branch_and_immutable_origin_mismatch(self):
        for surface in ("api", "web"):
            data = copy.deepcopy(self.template)
            self.verified(data, surface)
            data[surface]["branch"] = "main"
            assert any("branch does not match candidate" in e for e in validate(data))
            data = copy.deepcopy(self.template)
            self.verified(data, surface)
            data[surface]["canonical_origin"] = "https://other.provider.test"
            assert any("does not match immutable_url origin" in e for e in validate(data))

    def test_api_web_records_cannot_be_swapped(self):
        data = copy.deepcopy(self.template)
        self.verified(data, "api")
        self.verified(data, "web")
        data["api"]["surface"], data["web"]["surface"] = "Web", "API"
        errors = validate(data)
        assert any("API surface identity is mismatched" in e for e in errors)
        assert any("Web surface identity is mismatched" in e for e in errors)

    def test_unknown_identity_cannot_assert_provider_or_deployment(self):
        data = copy.deepcopy(self.template)
        data["web"]["provider"] = "Vercel"
        assert any("UNKNOWN identity cannot contain" in e for e in validate(data))

    def test_acceptance_matrix_must_be_complete(self):
        data = copy.deepcopy(self.template)
        del data["acceptance"]["cors_access"]
        assert any("acceptance matrix" in e for e in validate(data))
