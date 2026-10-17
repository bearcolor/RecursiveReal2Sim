"""Synthetic acceptance contracts exercise accounting, never certify real physics."""

import copy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from ply_scene_reconstructor.simready_rate import POLICY, SCENE_CHECKS, assess, required_checks, requirements_digest
from ply_scene_reconstructor.simready_scene import digest, json_digest


class RateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.write("scene.usda", "synthetic scene")
        self.write("asset.usda", "synthetic asset")
        self.write("measurement.json", {"synthetic_fixture": True})
        versions = {"simready-validate": "fixture", "simready-foundation-tier-core": "fixture"}
        features = {"FET_003_STANDARD": {"passed": True}, "FET_004_STANDARD": {"passed": True}}
        self.write("raw.json", {str(self.root / "asset.usda"): {"profile_id": "Robotics-Prop",
                   "profile_version": "4.0.0", "features_summary": features}})
        self.official = {"status": "passed", "exit_code": 0, "scope": "asset", "input_unchanged": True,
            "artifact": self.artifact("asset.usda", ["asset.usda"]), "versions": versions,
            "profile": "Robotics-Prop", "profile_version": "4.0.0", "official_profile_pass": True,
            "required_features_pass": True, "required_features": list(features), "features_summary": features,
            "raw_report": {"path": str(self.root / "raw.json"), "sha256": digest(self.root / "raw.json")}}
        self.write("official.json", self.official)
        self.objects = []
        for i, kind in enumerate(["architecture", "rigid", "rigid", "articulated", "cloth"]):
            o = {"id": f"o{i}", "kind": kind, "present": True, "critical": i == 0}
            if kind in {"rigid", "articulated"}:
                o.update(usd="asset.usda", official={"profile": "Robotics-Prop", "version": "4.0.0",
                    "required_features": list(features), "report": "official.json"})
            else:
                o["official_not_applicable_reason"] = "Synthetic static/deformable fixture"
            if kind == "articulated":
                o["joints"] = ["/cabinet/door"]
            self.objects.append(o)
        self.inventory = {"scene_id": "fixture", "objects": self.objects, "scope_deferrals": []}
        self.refresh_inputs()
        all_checks = set().union(*(required_checks(o) for o in self.objects)) | SCENE_CHECKS
        self.contract = {"schema_version": 1, "policy": POLICY, "scene_id": "fixture", "scene_version": "v001",
            "snapshot": "snapshot.json", "target_inventory": {"path": "inventory.json", "sha256": digest(self.root / "inventory.json")},
            "delivery_runtime": {"name": "fixture", "version": "1"}, "validator_versions": versions,
            "checks": {name: {"criteria": {"synthetic_limit": 1}, "repeats": 2} for name in all_checks},
            "reports": {name: f"{name}.json" for name in all_checks}}
        self.reports = {}
        for name in all_checks:
            report = {"check": name, "scope": "whole_scene", "runtime": self.contract["delivery_runtime"],
                "command": ["synthetic-fixture"], "present_ids": [o["id"] for o in self.objects],
                "evidence": [{"path": "measurement.json", "sha256": digest(self.root / "measurement.json")}]}
            result = {"status": "passed", "failures": [], "measurements": {"synthetic_value": 0}, "completed_trials": 2}
            if name in SCENE_CHECKS:
                report["result"] = dict(result, target_ids=[o["id"] for o in self.objects])
            else:
                report["objects"] = {o["id"]: dict(result, tested_joints=o.get("joints", []), representation=o["kind"])
                                     for o in self.objects if name in required_checks(o)}
            self.reports[name] = report
        self.bind()

    def write(self, file, value):
        (self.root / file).write_text(value if isinstance(value, str) else json.dumps(value))

    def artifact(self, usd, paths):
        d = {"files": [{"path": str(self.root / f), "sha256": digest(self.root / f)} for f in paths], "unresolved": []}
        return {**d, "usd": str(self.root / usd), "fingerprint": json_digest(d), "closure_complete": True}

    def refresh_inputs(self):
        self.write("inventory.json", self.inventory)
        self.write("manifest.json", {"scene_id": "fixture", "version": "v001",
                   "objects": [{"id": o["id"]} for o in self.objects if o["present"]]})
        self.snapshot = self.artifact("scene.usda", ["scene.usda", "manifest.json", "asset.usda"])
        self.snapshot["manifest"] = str(self.root / "manifest.json")
        self.write("snapshot.json", {"artifact": self.snapshot})

    def bind(self):
        self.contract["target_inventory"]["sha256"] = digest(self.root / "inventory.json")
        for report in self.reports.values():
            report.update(contract_sha256=requirements_digest(self.contract), scene_fingerprint=self.snapshot["fingerprint"],
                          present_ids=[o["id"] for o in self.objects if o["present"]])

    def save(self):
        self.write("contract.json", self.contract)
        for n, r in self.reports.items():
            self.write(f"{n}.json", r)

    def outcome(self):
        self.save()
        return assess(self.root / "contract.json")

    def test_complete_and_exact_eighty_percent(self):
        self.assertTrue(self.outcome()["all_targets_ready_under_rate_contract"])
        self.reports["deformables"]["objects"]["o4"].update(status="failed", failures=["cloth did not drape"])
        r = self.outcome()
        self.assertEqual(r["summary"]["simready_rate"], .8)
        self.assertEqual(r["summary"]["test_coverage"], 1)
        self.assertTrue(r["release"]["staged_release_pass"])
        self.assertFalse(r["all_targets_ready_under_rate_contract"])
        self.assertFalse(r["physics_executed_by_this_command"])

    def test_missing_and_untested_keep_denominator(self):
        self.objects[4]["present"] = False
        self.refresh_inputs(); self.bind()
        r = self.outcome()
        self.assertEqual((r["summary"]["target_count"], r["summary"]["passed_count"]), (5, 4))
        self.assertEqual(r["objects"][4]["status"], "missing")
        self.assertEqual(r["summary"]["test_coverage"], .8)
        self.assertTrue(r["release"]["staged_release_pass"])
        del self.reports["support_and_penetration"]["objects"]["o3"]
        r = self.outcome()
        self.assertEqual(r["summary"]["simready_rate"], .6)
        self.assertFalse(r["release"]["staged_release_pass"])

    def test_empty_loaded_scene_still_has_target_denominator(self):
        for o in self.objects:
            o["present"] = False
        self.refresh_inputs(); self.bind()
        self.contract["reports"] = {}
        r = self.outcome()
        self.assertEqual(r["summary"]["target_count"], 5)
        self.assertEqual(r["summary"]["simready_rate"], 0)
        self.assertFalse(r["release"]["staged_release_pass"])

    def test_critical_object_or_scene_failure_blocks_high_rate(self):
        self.reports["physical_structure"]["objects"]["o0"].update(status="failed", failures=["floor collision"])
        r = self.outcome()
        self.assertEqual(r["summary"]["simready_rate"], .8)
        self.assertFalse(r["release"]["staged_release_pass"])
        self.assertEqual(r["release"]["blocking_critical_ids"], ["o0"])
        self.reports["physical_structure"]["objects"]["o0"].update(status="passed", failures=[])
        self.reports["navigation"]["result"].update(status="failed", failures=["blocked route"])
        r = self.outcome()
        self.assertEqual(r["summary"]["simready_rate"], 1)
        self.assertFalse(r["release"]["staged_release_pass"])

    def test_stale_partial_isolated_or_insufficient_evidence(self):
        initial = copy.deepcopy(self.reports)
        for change in ({"scope": "asset"}, {"scene_fingerprint": "old"}, {"contract_sha256": "old"},
                       {"runtime": {"name": "other", "version": "1"}}, {"present_ids": ["o1"]}, {"evidence": []}):
            with self.subTest(change=change):
                self.reports = copy.deepcopy(initial)
                self.reports["gravity_and_stability"].update(change)
                self.assertEqual(self.outcome()["summary"]["passed_count"], 1)
        self.reports = initial
        self.reports["joint_motion"]["objects"]["o3"]["tested_joints"] = []
        self.reports["deformables"]["objects"]["o4"]["completed_trials"] = True
        self.assertEqual(self.outcome()["summary"]["passed_count"], 3)

    def test_skipped_is_not_a_pass_or_coverage(self):
        self.reports["deformables"]["objects"]["o4"]["status"] = "skipped"
        r = self.outcome()
        self.assertEqual(r["summary"]["test_coverage"], .8)
        self.assertEqual(r["objects"][4]["status"], "not_tested")

    def test_source_inventory_and_threshold_changes_invalidate(self):
        self.write("measurement.json", {"changed": True})
        self.assertEqual(self.outcome()["summary"]["passed_count"], 0)
        self.write("scene.usda", "changed scene")
        with self.assertRaisesRegex(ValueError, "Stale input"):
            self.outcome()

    def test_threshold_revision_requires_new_evidence(self):
        self.contract["release_threshold"] = .9
        self.assertEqual(self.outcome()["summary"]["passed_count"], 0)
        self.bind()
        self.assertTrue(self.outcome()["release"]["staged_release_pass"])

    def test_hashed_inventory_cannot_shrink_silently(self):
        self.write("inventory.json", dict(self.inventory, objects=self.objects[:-1]))
        with self.assertRaisesRegex(ValueError, "Changed evidence"):
            self.outcome()

    def test_declared_extra_task_gate_and_incremental_reports(self):
        self.contract["extra_scene_checks"] = ["task_execution"]
        self.contract["checks"]["task_execution"] = {"criteria": {"required_task": "pick_place"}, "repeats": 1}
        self.bind()
        r = self.outcome()
        self.assertEqual(r["summary"]["simready_rate"], 1)
        self.assertFalse(r["release"]["staged_release_pass"])
        self.reports["task_execution"] = copy.deepcopy(self.reports["navigation"])
        self.reports["task_execution"]["check"] = "task_execution"
        # Filling the report map changes no frozen requirements or other results.
        self.contract["reports"]["task_execution"] = "task_execution.json"
        self.assertTrue(self.outcome()["release"]["staged_release_pass"])

    def test_nonfinite_measurements_and_wrong_cloth_representation(self):
        self.reports["deformables"]["objects"]["o4"]["representation"] = "rigid"
        self.assertEqual(self.outcome()["objects"][4]["status"], "invalid")
        self.save()
        path = self.root / "gravity_and_stability.json"
        path.write_text(path.read_text().replace('"synthetic_value": 0', '"synthetic_value": 1e999'))
        r = assess(self.root / "contract.json")
        self.assertEqual(r["summary"]["passed_count"], 1)

    def test_duplicate_empty_inventory_and_unapproved_deferral(self):
        for objects, deferred in [([], []), (self.objects + [self.objects[0]], []),
                                  (self.objects, [{"id": "deferred", "reason": "hard"}])]:
            self.write("inventory.json", dict(self.inventory, objects=objects, scope_deferrals=deferred))
            self.bind()
            with self.assertRaises(ValueError):
                self.outcome()

    def test_invalid_threshold_and_required_checks(self):
        for threshold in (True, 0, 1.1, float("nan")):
            self.contract["release_threshold"] = threshold
            with self.subTest(threshold=threshold), self.assertRaises(ValueError):
                self.outcome()
        self.contract.pop("release_threshold")
        self.contract["checks"].pop("joint_motion")
        with self.assertRaisesRegex(ValueError, "Declare exactly"):
            self.outcome()

    def test_official_failure_is_tested_but_crash_is_invalid(self):
        self.official.update(status="failed", exit_code=1, official_profile_pass=False)
        self.write("official.json", self.official)
        r = self.outcome()
        self.assertEqual(r["summary"]["test_coverage"], 1)
        self.assertEqual(r["objects"][1]["status"], "failed")
        self.official["exit_code"] = -11
        self.write("official.json", self.official)
        self.assertEqual(self.outcome()["objects"][1]["status"], "invalid")

    def test_no_html_cli_exit_codes_and_preserved_output(self):
        self.save()
        cmd = [sys.executable, "-m", "ply_scene_reconstructor", "simready-rate", "--contract",
               str(self.root / "contract.json"), "--output", str(self.root / "rate.json")]
        p = subprocess.run(cmd, capture_output=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        saved = (self.root / "rate.json").read_bytes()
        self.assertNotEqual(subprocess.run(cmd, capture_output=True).returncode, 0)
        self.assertEqual(saved, (self.root / "rate.json").read_bytes())
        self.assertFalse(list(self.root.rglob("*.html")))
        self.contract["reports"] = {}
        self.save()
        self.assertEqual(subprocess.run(cmd[:-1] + [str(self.root / "pending.json")], capture_output=True).returncode, 1)
        self.contract["release_threshold"] = "bad"
        self.save()
        self.assertEqual(subprocess.run(cmd[:-1] + [str(self.root / "invalid.json")], capture_output=True).returncode, 2)


if __name__ == "__main__":
    unittest.main()
