"""Negative and positive S1-08A LKG evidence/STOP guard tests."""
import copy
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import lkg_inventory_validator as validator


class LkgTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.inventory = json.loads(
            (ROOT / "docs/operations/lkg-candidate-inventory-2026-12-26.json").read_text()
        )

    def test_current_inventory_is_stop_and_not_verified(self):
        self.assertEqual([], validator.validate_inventory(copy.deepcopy(self.inventory)))
        self.assertEqual("STOP", self.inventory["decision"])
        self.assertEqual([], self.inventory["recovery_targets"])
        self.assertEqual("STOP", self.inventory["stop_policy"]["missing_read_access"])

    def test_incomplete_candidate_cannot_claim_lkg(self):
        data = copy.deepcopy(self.inventory)
        data["candidates"][0]["verdict"] = "VERIFIED AS LKG"
        data["surface_verdicts"]["API"] = "VERIFIED AS LKG"
        self.assertTrue(any("falsely claims VERIFIED AS LKG" in e
                            for e in validator.validate_inventory(data)))

    def test_origin_url_rejects_path(self):
        c, inventory = complete_pair("API")
        c["origin_url"] += "/nested"
        self.assertIn("origin_url", validator.candidate_is_qualified(c, inventory)[1])

    def test_origin_url_rejects_query_fragment_and_credentials(self):
        for suffix in ("/?q=1", "/#frag", "@user:pass"):
            c, inventory = complete_pair("API")
            c["origin_url"] = "https://" + suffix + ".example.test"
            self.assertIn("origin_url", validator.candidate_is_qualified(c, inventory)[1])

    def test_origin_must_match_immutable_url(self):
        c, inventory = complete_pair("API")
        c["origin_url"] = "https://other.example.test"
        self.assertIn("origin_url_matches_immutable_url",
                      validator.candidate_is_qualified(c, inventory)[1])

    def test_provider_repository_correlation_mismatch_stops(self):
        c, inventory = complete_pair("API")
        c["provider_correlation"]["repository"] = "attacker/other"
        self.assertIn("provider_correlation.repository",
                      validator.candidate_is_qualified(c, inventory)[1])

    def test_provider_pr_project_branch_deployment_sha_all_correlate(self):
        fields = ("pull_request", "project", "branch", "deployment_id", "source_sha")
        for field in fields:
            c, inventory = complete_pair("API")
            c["provider_correlation"][field] = "mismatch"
            self.assertIn("provider_correlation." + field,
                          validator.candidate_is_qualified(c, inventory)[1])

    def test_provider_and_origin_correlation_mismatch_stops(self):
        for field in ("provider", "immutable_url", "origin_url", "environment"):
            c, inventory = complete_pair("API")
            c["provider_correlation"][field] = "mismatch"
            self.assertIn("provider_correlation." + field,
                          validator.candidate_is_qualified(c, inventory)[1])

    def test_recovery_target_requires_exact_inventory_identity(self):
        for field in ("candidate_id", "deployment_id", "immutable_url", "source_sha"):
            c, inventory = complete_pair("API")
            c["recovery_target"][field] = "mismatch"
            self.assertTrue(any("recovery_target." in item
                                for item in validator.candidate_is_qualified(c, inventory)[1]))

    def test_recovery_target_surface_provider_project_must_match_candidate(self):
        for field in ("surface", "provider", "project"):
            c, inventory = complete_pair("API")
            c["recovery_target"][field] = "mismatch"
            self.assertIn("recovery_target." + field + "_match",
                          validator.candidate_is_qualified(c, inventory)[1])

    def test_missing_recovery_record_or_read_access_stops(self):
        c, inventory = complete_pair("API")
        inventory["recovery_targets"] = []
        self.assertIn("recovery_target.candidate_id_exists",
                      validator.candidate_is_qualified(c, inventory)[1])
        c, inventory = complete_pair("API")
        c["recovery_target"]["available"] = False
        self.assertIn("recovery_target.available",
                      validator.candidate_is_qualified(c, inventory)[1])
        c, inventory = complete_pair("API")
        c["recovery_target"]["read_access_verified"] = False
        self.assertIn("recovery_target.read_access_verified",
                      validator.candidate_is_qualified(c, inventory)[1])

    def test_provider_correlation_missing_fields_stop(self):
        for field in ("repository", "pull_request", "provider", "project", "deployment_id",
                      "immutable_url", "origin_url", "environment", "branch", "source_sha", "surface"):
            c, inventory = complete_pair("API")
            c["provider_correlation"].pop(field)
            self.assertIn("provider_correlation." + field,
                          validator.candidate_is_qualified(c, inventory)[1])

    def test_observed_timestamp_missing_invalid_and_future_stop(self):
        for value in (None, "not-a-timestamp", "2026-12-27T00:00:00Z"):
            c, inventory = complete_pair("API")
            c["observed_at"] = value
            self.assertIn("observed_at_valid_non_future",
                          validator.candidate_is_qualified(c, inventory)[1])

    def test_owner_compatibility_and_recovery_timestamps_missing_invalid_future_stop(self):
        mutations = (
            ("owner_acceptance", "timestamp", None),
            ("owner_acceptance", "timestamp", "not-a-timestamp"),
            ("owner_acceptance", "timestamp", "2999-01-01T00:00:00Z"),
            ("compatibility_review", "reviewed_at", None),
            ("compatibility_review", "reviewed_at", "not-a-timestamp"),
            ("compatibility_review", "reviewed_at", "2999-01-01T00:00:00Z"),
            ("compatibility_review", "incident_reviewed_at", None),
            ("compatibility_review", "incident_reviewed_at", "2999-01-01T00:00:00Z"),
            ("recovery_target", "verified_at", None),
            ("recovery_target", "verified_at", "not-a-timestamp"),
            ("recovery_target", "verified_at", "2999-01-01T00:00:00Z"),
        )
        for section, field, value in mutations:
            c, inventory = complete_pair("API")
            c[section][field] = value
            self.assertTrue(validator.candidate_is_qualified(c, inventory)[1],
                            (section, field, value))

    def test_recovery_identity_missing_fields_stop(self):
        for field in ("candidate_id", "deployment_id", "immutable_url", "surface",
                      "provider", "project", "environment", "branch", "source_sha"):
            c, inventory = complete_pair("API")
            c["recovery_target"].pop(field)
            self.assertTrue(any("recovery_target." in item
                                for item in validator.candidate_is_qualified(c, inventory)[1]))

    def test_compatibility_false_stops(self):
        c, inventory = complete_pair("API")
        c["compatibility_review"]["compatible"] = False
        self.assertIn("compatibility_review.compatible",
                      validator.candidate_is_qualified(c, inventory)[1])

    def test_compatibility_requires_all_revisions_and_dependents(self):
        for field in ("current_schema_revision", "candidate_schema_revision",
                      "api_contract_revision", "data_contract_revision",
                      "incident_review_ref", "incident_reviewed_by",
                      "review_ref", "reviewed_by"):
            c, inventory = complete_pair("API")
            c["compatibility_review"][field] = None
            self.assertIn("compatibility_review." + field,
                          validator.candidate_is_qualified(c, inventory)[1])
        c, inventory = complete_pair("API")
        c["compatibility_review"]["dependent_releases"] = None
        self.assertIn("compatibility_review.dependent_releases",
                      validator.candidate_is_qualified(c, inventory)[1])

    def test_future_evidence_stops(self):
        c, inventory = complete_pair("API")
        c["compatibility_review"]["reviewed_at"] = "2999-01-01T00:00:00Z"
        self.assertIn("compatibility_review.reviewed_at",
                      validator.candidate_is_qualified(c, inventory)[1])

    def test_missing_runtime_origin_stops(self):
        c, inventory = complete_pair("API")
        c["runtime"]["origin_url"] = None
        self.assertIn("runtime.origin_url_match",
                      validator.candidate_is_qualified(c, inventory)[1])

    def test_api_web_runtime_identity_cannot_be_cross_used(self):
        c, inventory = complete_pair("API")
        c["runtime"]["build_fingerprint"] = c["source_sha"][:12]
        self.assertIn("runtime.api_web_surface_separation",
                      validator.candidate_is_qualified(c, inventory)[1])
        c, inventory = complete_pair("Web")
        c["runtime"]["version_commit"] = c["source_sha"][:12]
        self.assertIn("runtime.api_web_surface_separation",
                      validator.candidate_is_qualified(c, inventory)[1])

    def test_failed_or_nonterminal_provider_state_stops(self):
        for state in ("FAILURE", "PENDING", "UNKNOWN"):
            c, inventory = complete_pair("API")
            c["terminal_status"] = state
            self.assertIn("terminal_status=SUCCESS",
                          validator.candidate_is_qualified(c, inventory)[1])

    def test_missing_owner_acceptance_stops(self):
        c, inventory = complete_pair("API")
        c["owner_acceptance"] = None
        self.assertIn("owner_acceptance",
                      validator.candidate_is_qualified(c, inventory)[1])

    def test_short_sha_stops(self):
        c, inventory = complete_pair("API")
        c["source_sha"] = "abc123"
        self.assertIn("source_sha", validator.candidate_is_qualified(c, inventory)[1])

    def test_inventory_requires_explicit_stop_policy(self):
        data = copy.deepcopy(self.inventory)
        data["stop_policy"]["unknown_evidence"] = "WARN"
        self.assertTrue(any("stop_policy" in e for e in validator.validate_inventory(data)))

    def test_inventory_rejects_manager_authority(self):
        data = copy.deepcopy(self.inventory)
        data["rollback_authority"]["manager_role_grants_authority"] = True
        self.assertTrue(any("rollback_authority" in e for e in validator.validate_inventory(data)))

    def test_inventory_requires_exact_owner_boss_scope(self):
        data = copy.deepcopy(self.inventory)
        data["rollback_authority"]["scope"] = "GENERAL"
        self.assertTrue(any("rollback_authority" in e for e in validator.validate_inventory(data)))


    def test_compatibility_requires_explicit_incident_review_and_clear_state(self):
        for field in ("incident_review_ref", "incident_reviewed_by", "incident_reviewed_at"):
            c, inventory = complete_pair("API")
            c["compatibility_review"][field] = None
            self.assertIn("compatibility_review." + field,
                          validator.candidate_is_qualified(c, inventory)[1])
        c, inventory = complete_pair("API")
        c["compatibility_review"]["incident_clear"] = False
        self.assertIn("compatibility_review.incident_clear",
                      validator.candidate_is_qualified(c, inventory)[1])
        c, inventory = complete_pair("API")
        c["compatibility_review"]["unresolved_incidents"] = None
        self.assertIn("compatibility_review.unresolved_incidents_must_be_empty",
                      validator.candidate_is_qualified(c, inventory)[1])


    def test_unresolved_incidents_block_lkg_even_when_compatibility_flag_is_true(self):
        c, inventory = complete_pair("API")
        c["compatibility_review"]["unresolved_incidents"] = ["incident-123"]
        self.assertIn("compatibility_review.unresolved_incidents_must_be_empty",
                      validator.candidate_is_qualified(c, inventory)[1])

    def test_recovery_target_environment_must_match_candidate(self):
        c, inventory = complete_pair("API")
        c["recovery_target"]["environment"] = "Production"
        self.assertIn("recovery_target.environment_match",
                      validator.candidate_is_qualified(c, inventory)[1])

    def test_complete_api_candidate_qualifies(self):
        candidate, inventory = complete_pair("API")
        self.assertTrue(validator.candidate_is_qualified(candidate, inventory)[0])

    def test_complete_web_candidate_qualifies(self):
        candidate, inventory = complete_pair("Web")
        self.assertTrue(validator.candidate_is_qualified(candidate, inventory)[0])


def complete_pair(surface):
    sha = "a" * 40
    origin = "https://deployment.example.test"
    candidate = {
        "candidate_id": "candidate-current", "surface": surface, "provider": "TestProvider",
        "project": "aiba-project", "deployment_id": "deployment-current",
        "immutable_url": origin + "/immutable", "origin_url": origin,
        "environment": "Preview", "branch": "aiba/plat-02-trial-01",
        "source_sha": sha, "terminal_status": "SUCCESS",
        "observed_at": "2026-12-25T05:00:00Z", "evidence": "provider-evidence",
        "provider_correlation": {
            "repository": "AbdullahOmaar/ai-business-assistant", "pull_request": 568,
            "provider": "TestProvider", "project": "aiba-project",
            "deployment_id": "deployment-current", "immutable_url": origin + "/immutable",
            "origin_url": origin, "environment": "Preview",
            "branch": "aiba/plat-02-trial-01", "source_sha": sha, "surface": surface,
        },
        "owner_acceptance": {
            "reference": "owner-approval", "timestamp": "2026-12-24T05:00:00Z",
            "surface": surface, "environment": "Preview", "source_sha": sha,
        },
        "compatibility_review": {
            "review_ref": "review-1", "reviewed_by": "reviewer",
            "reviewed_at": "2026-12-25T04:00:00Z",
            "current_schema_revision": "schema-current",
            "candidate_schema_revision": "schema-candidate",
            "api_contract_revision": "api-v1", "data_contract_revision": "data-v1",
            "incident_review_ref": "incident-review-1",
            "incident_reviewed_by": "reviewer",
            "incident_reviewed_at": "2026-12-25T04:15:00Z",
            "unresolved_incidents": [], "incident_clear": True,
            "dependent_releases": [], "compatible": True,
        },
        "recovery_target": {
            "candidate_id": "candidate-recovery", "deployment_id": "deployment-recovery",
            "immutable_url": "https://recovery.example.test/immutable",
            "surface": surface, "provider": "TestProvider", "project": "aiba-project",
            "environment": "Preview", "branch": "aiba/plat-02-trial-01",
            "source_sha": sha, "available": True,
            "verified_at": "2026-12-25T04:30:00Z", "read_access_verified": True,
            "evidence": "read-only-target-evidence",
        },
        "runtime": ({"origin_url": origin, "health_status_code": 200, "health_status": "ok",
                     "ready_status_code": 200, "ready_status": "ready", "version_commit": sha[:12]}
                    if surface == "API" else
                    {"origin_url": origin, "http_status_code": 200, "build_fingerprint": sha[:12]}),
        "verdict": "VERIFIED AS LKG",
    }
    recovery = {key: candidate["recovery_target"][key] for key in
                ("candidate_id", "deployment_id", "immutable_url", "surface", "provider",
                 "project", "environment", "branch", "source_sha", "available",
                 "verified_at", "read_access_verified", "evidence")}
    inventory = {
        "schema_version": 2, "repository": "AbdullahOmaar/ai-business-assistant",
        "pull_request": 568, "branch": "aiba/plat-02-trial-01",
        "recovery_targets": [recovery], "candidates": [candidate],
    }
    return candidate, inventory


if __name__ == "__main__":
    unittest.main()
