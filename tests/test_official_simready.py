"""Evidence integrity tests. Synthetic reports are fixtures, not physics results."""

import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from ply_scene_reconstructor.simready_official import run
from ply_scene_reconstructor.simready_scene import BASE_GATES, check, digest, json_digest, verify_artifact


class SceneEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.usd = self.root / "scene.usda"
        self.usd.write_text("synthetic scene fixture")
        self.asset = self.root / "cabinet.usda"
        self.asset.write_text("synthetic asset fixture")
        self.manifest = self.root / "manifest.json"
        self.write(self.manifest, {"objects": [{"id": "cabinet"}, {"id": "curtain"}]})
        self.snapshot = self.artifact(self.usd, [self.usd, self.asset, self.manifest])
        self.snapshot["manifest"] = str(self.manifest)
        self.write("snapshot.json", {"artifact": self.snapshot})
        features = {"FET_003_STANDARD": {"passed": True}, "FET_004_STANDARD": {"passed": True},
                    "FET_005_STANDARD": {"passed": False, "blocking_failure": False}}
        raw = self.root / "nvidia.json"
        self.write(raw, {str(self.asset): {"features_summary": features, "profile_id": "Robotics-Prop", "profile_version": "4.0.0"}})
        self.official = {"status": "passed", "scope": "asset", "exit_code": 0, "input_unchanged": True,
                         "versions": {"simready-validate": "fixture", "simready-foundation-tier-core": "fixture"},
                         "official_profile_pass": True, "required_features_pass": True,
                         "artifact": self.artifact(self.asset, [self.asset]), "profile": "Robotics-Prop",
                         "profile_version": "4.0.0", "required_features": ["FET_003_STANDARD", "FET_004_STANDARD"],
                         "features_summary": features, "raw_report": {"path": str(raw), "sha256": digest(raw)}}
        self.write("official.json", self.official)
        evidence = self.root / "measurements.json"
        evidence.write_text('{"synthetic_fixture": true}')
        self.contract = {
            "snapshot": "snapshot.json", "delivery_runtime": {"name": "test-only", "version": "1"},
            "validator_versions": self.official["versions"],
            "objects": [{"id": "architecture", "kind": "architecture", "official": None,
                         "official_not_applicable_reason": "static architecture fixture"},
                        {"id": "cabinet", "kind": "articulated", "usd": str(self.asset), "joints": ["/cabinet/door"],
                         "official": {"profile": "Robotics-Prop", "version": "4.0.0", "report": "official.json",
                                      "required_features": ["FET_003_STANDARD", "FET_004_STANDARD"]}},
                        {"id": "curtain", "kind": "cloth", "official": None,
                         "official_not_applicable_reason": "cloth fixture; tested separately"}],
            "gates": {key: {"criteria": {"fixture_limit": 1}, "repeats": 2}
                      for key in BASE_GATES | {"joint_motion", "deformables"}}, "tasks": [], "reports": {}}
        contract_hash = json_digest({k: v for k, v in self.contract.items() if k != "reports"})
        self.reports = {}
        for gate in self.contract["gates"]:
            self.reports[gate] = {"status": "passed", "failures": [], "scope": "whole_scene",
                "scene_fingerprint": self.snapshot["fingerprint"], "contract_sha256": contract_hash,
                "runtime": self.contract["delivery_runtime"], "covered_ids": ["architecture", "cabinet", "curtain"],
                "completed_trials": 2, "command": ["synthetic-test-fixture"], "measurements": {"fixture_value": 0},
                "evidence": [{"path": str(evidence), "sha256": digest(evidence)}],
                "tested_joints": {"cabinet": ["/cabinet/door"]}, "tested_deformables": ["curtain"]}
            self.contract["reports"][gate] = gate + ".json"
        self.save()

    def write(self, path, value):
        (self.root / path).write_text(json.dumps(value))

    def artifact(self, usd, paths):
        data = {"files": [{"path": str(p), "sha256": digest(p)} for p in sorted(paths)], "unresolved": []}
        return {**data, "usd": str(usd), "fingerprint": json_digest(data), "closure_complete": True}

    def save(self):
        self.write("contract.json", self.contract)
        for name, report in self.reports.items():
            self.write(name + ".json", report)

    def outcome(self):
        self.save()
        return check(self.root / "contract.json")

    def test_complete_fixture_and_nonrequired_optional_feature(self):
        result = self.outcome()
        self.assertTrue(result["full_scene_simready_pass"], result)
        self.assertFalse(result["physics_executed_by_this_command"])

    def test_missing_required_gate_is_not_a_pass(self):
        del self.contract["reports"]["joint_motion"]
        self.assertFalse(self.outcome()["full_scene_simready_pass"])

    def test_isolated_deformation_cannot_pass_room(self):
        self.reports["deformables"]["scope"] = "asset"
        self.assertFalse(self.outcome()["full_scene_simready_pass"])

    def test_incomplete_inventory_and_duplicate_ids_rejected(self):
        for rows in [self.contract["objects"][:-1], self.contract["objects"] + [self.contract["objects"][0]]]:
            with self.subTest(rows=rows):
                self.write("contract.json", dict(self.contract, objects=rows))
                with self.assertRaisesRegex(ValueError, "exactly cover"):
                    check(self.root / "contract.json")

    def test_unresolved_dependencies_rejected(self):
        bad = dict(self.snapshot, unresolved=["missing.mdl"], closure_complete=False)
        with self.assertRaisesRegex(ValueError, "closure"):
            verify_artifact(bad)

    def test_dependency_edit_invalidates_room(self):
        self.asset.write_text("changed")
        with self.assertRaisesRegex(ValueError, "Stale"):
            self.outcome()

    def test_measurement_edit_invalidates_evidence(self):
        (self.root / "measurements.json").write_text("changed")
        self.assertFalse(self.outcome()["full_scene_simready_pass"])

    def test_stale_thresholds_and_runtime_rejected(self):
        self.contract["gates"]["navigation"]["criteria"] = {"changed_limit": 2}
        self.assertFalse(self.outcome()["full_scene_simready_pass"])

    def test_missing_objects_wrong_runtime_and_insufficient_resets_rejected(self):
        base = copy.deepcopy(self.reports)
        for key, value in [("covered_ids", ["cabinet"]), ("runtime", {"name": "other", "version": "1"}),
                           ("completed_trials", 1), ("completed_trials", True), ("failures", ["falling"]),
                           ("evidence", []), ("scene_fingerprint", "old")]:
            with self.subTest(key=key):
                self.reports = copy.deepcopy(base)
                self.reports["gravity_and_stability"][key] = value
                self.assertFalse(self.outcome()["full_scene_simready_pass"])

    def test_joint_and_cloth_coverage_required(self):
        self.reports["joint_motion"]["tested_joints"] = {}
        self.reports["deformables"]["tested_deformables"] = []
        result = self.outcome()
        self.assertEqual(result["gates"]["joint_motion"]["status"], "pending_or_failed")
        self.assertEqual(result["gates"]["deformables"]["status"], "pending_or_failed")

    def test_crashed_official_validation_rejected(self):
        self.official["exit_code"] = -11
        self.write("official.json", self.official)
        self.assertFalse(self.outcome()["full_scene_simready_pass"])

    def test_official_profile_version_and_raw_evidence_must_match(self):
        self.official["profile_version"] = "3.0.0"
        self.write("official.json", self.official)
        self.assertFalse(self.outcome()["full_scene_simready_pass"])

    def test_unmet_scene_required_optional_feature_blocks(self):
        self.contract["objects"][1]["official"]["required_features"].append("FET_005_STANDARD")
        self.official["required_features"].append("FET_005_STANDARD")
        self.write("official.json", self.official)
        result = self.outcome()
        self.assertEqual(result["official_assets"]["cabinet"]["status"], "failed")

    def test_official_tool_version_mismatch_rejected(self):
        self.official["versions"] = {"simready-validate": "different", "simready-foundation-tier-core": "fixture"}
        self.write("official.json", self.official)
        self.assertEqual(self.outcome()["official_assets"]["cabinet"]["status"], "failed")

    def test_rigid_objects_cannot_opt_out_of_official_checks(self):
        self.contract["objects"][1]["official"] = None
        self.contract["objects"][1]["official_not_applicable_reason"] = "avoid failure"
        self.assertEqual(self.outcome()["official_assets"]["cabinet"]["status"], "failed")


class WorkerBoundaryTests(unittest.TestCase):
    def test_missing_environment_is_error_and_existing_output_is_never_reused(self):
        with tempfile.TemporaryDirectory() as temp:
            out = Path(temp) / "run"
            result = run({"mode": "doctor"}, "/missing/python", out)
            self.assertEqual(result["status"], "error")
            with self.assertRaises(FileExistsError):
                run({"mode": "doctor"}, sys.executable, out)

    def test_worker_crash_cannot_leave_a_passing_result(self):
        with tempfile.TemporaryDirectory() as temp:
            out = Path(temp) / "run"

            def crash(command, **kwargs):
                Path(command[-1]).write_text('{"status":"passed"}')
                return type("Completed", (), {"returncode": -11})()

            with patch("ply_scene_reconstructor.simready_official.subprocess.run", side_effect=crash):
                self.assertEqual(run({"mode": "doctor"}, sys.executable, out)["status"], "error")


if __name__ == "__main__":
    unittest.main()
