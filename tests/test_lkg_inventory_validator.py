"""Regression tests for LKG identity and evidence guard."""
import copy,json,sys,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]; sys.path.insert(0,str(ROOT/"scripts"))
import lkg_inventory_validator as v
class LkgTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls): cls.data=json.loads((ROOT/"docs/operations/lkg-candidate-inventory-2026-12-26.json").read_text())
 def test_current_inventory_consistent_not_verified(self): self.assertEqual([],v.validate_inventory(copy.deepcopy(self.data)))
 def test_incomplete_lkg_claim_rejected(self):
  d=copy.deepcopy(self.data); d["candidates"][0]["verdict"]="VERIFIED AS LKG"; d["surface_verdicts"]["API"]="VERIFIED AS LKG"
  self.assertTrue(any("falsely claims VERIFIED AS LKG" in x for x in v.validate_inventory(d)))
 def test_ready_without_deployment_id_rejected(self):
  c=copy.deepcopy(self.data["candidates"][0]); c["deployment_id"]=None
  ok,m=v.candidate_is_qualified(c); self.assertFalse(ok); self.assertIn("deployment_id",m)
 def test_short_sha_rejected(self):
  c=copy.deepcopy(self.data["candidates"][0]); c["source_sha"]="fd6eaa1"
  ok,m=v.candidate_is_qualified(c); self.assertFalse(ok); self.assertIn("source_sha",m)
 def test_owner_acceptance_surface_must_match(self):
  c=self.complete("API"); c["owner_acceptance"]["surface"]="Web"
  ok,m=v.candidate_is_qualified(c); self.assertFalse(ok); self.assertIn("owner_acceptance.surface_match",m)
 def test_owner_acceptance_sha_must_match(self):
  c=self.complete("API"); c["owner_acceptance"]["source_sha"]="0"*40
  ok,m=v.candidate_is_qualified(c); self.assertFalse(ok); self.assertIn("owner_acceptance.sha_match",m)
 def test_runtime_fingerprint_must_match(self):
  c=self.complete("API"); c["runtime"]["version_commit"]="0"*12
  ok,m=v.candidate_is_qualified(c); self.assertFalse(ok); self.assertIn("runtime.version_commit_match",m)
 def test_failed_provider_state_rejected(self):
  c=self.complete("API"); c["terminal_status"]="FAILURE"
  ok,m=v.candidate_is_qualified(c); self.assertFalse(ok); self.assertIn("terminal_status=SUCCESS",m)
 def test_compatibility_and_recovery_required(self):
  c=self.complete("Web"); c["compatibility_review"]=None; c["recovery_target"]=None
  ok,m=v.candidate_is_qualified(c); self.assertFalse(ok); self.assertIn("compatibility_review",m); self.assertIn("recovery_target",m)
 def test_complete_api_candidate_qualifies(self): self.assertTrue(v.candidate_is_qualified(self.complete("API"))[0])
 def test_complete_web_candidate_qualifies(self): self.assertTrue(v.candidate_is_qualified(self.complete("Web"))[0])
 @staticmethod
 def complete(surface):
  sha="a"*40
  c={"surface":surface,"provider":"test","deployment_id":"dep-1","immutable_url":"https://deployment.example.test","environment":"Preview","branch":"branch","source_sha":sha,"terminal_status":"SUCCESS","observed_at":"2026-12-26T05:00:00Z","owner_acceptance":{"reference":"owner-approval","timestamp":"2026-12-25T05:00:00Z","surface":surface,"environment":"Preview","source_sha":sha},"compatibility_review":{"reference":"review-1","timestamp":"2026-12-26T04:00:00Z","compatible":True},"recovery_target":{"available":True,"verified_at":"2026-12-26T04:30:00Z"},"runtime":{}}
  c["runtime"]=({"health_status_code":200,"health_status":"ok","ready_status_code":200,"ready_status":"ready","version_commit":sha[:12]} if surface=="API" else {"http_status_code":200,"build_fingerprint":sha[:12]})
  return c
if __name__=="__main__": unittest.main()
