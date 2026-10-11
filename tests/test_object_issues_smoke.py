"""Real ledger CLI smoke tests with saved reports; no inference, assets or simulator."""

import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "skills/reconstruct-ply-scene/scripts/track_object_issues.py"


class ObjectIssueSmokeTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.save("manifest.json", {"objects": [{"id": "cabinet_1"}]})

    def save(self, name, value):
        (self.root / name).write_text(json.dumps(value))
        return name

    def report(self, name, mode, views=("front",)):
        scope = {"stage": 1, "granularity": "coarse", "final_eligible": False}
        report = {"provenance": {"scope": scope}, "views": [], "repair_queue": []}
        for view in views:
            count = 0 if mode == "unseen" else 1
            instances = [{"score": .99, "mask": f"masks/{view}.png", "area_px": 100,
                          "mask_sha256": hashlib.sha256(f"{name}:{view}".encode()).hexdigest()}] if count else []
            pair = {"reference_index": 0, "candidate_index": 0, "passed": mode == "passed",
                    "checks": {"iou": mode == "passed"}, "metrics": {"iou": 1. if mode == "passed" else .5}}
            result = {"reference_count": count, "candidate_count": count, "reference_instances": instances,
                      "candidate_instances": instances, "matches": [pair] if count else [], "unmatched_reference": [],
                      "unmatched_candidate": [], "status": "compared" if count else "not_observed"}
            report["views"].append({"id": view, "categories": {"cabinet": result}})
            if mode == "mismatch":
                report["repair_queue"].append({"view_id": view, "category": "cabinet", "kind": "instance_mismatch",
                                               "reference_index": 0, "candidate_index": 0, "failed_checks": ["iou"], "priority": .5})
        masks = [{"id": view["id"], "categories": {"cabinet": {side: [item["mask_sha256"] for item in
                  view["categories"]["cabinet"][f"{side}_instances"]] for side in ("reference", "candidate")}}}
                 for view in report["views"]]
        report["evaluation_sha256"] = hashlib.sha256(json.dumps([report["provenance"], masks], sort_keys=True).encode()).hexdigest()
        self.save(name, report)
        return report

    def ref(self, report, view="front"):
        return {"evaluation_sha256": report["evaluation_sha256"], "view_id": view, "category": "cabinet", "side": "reference", "index": 0}

    def mapping(self, report, view="front", confirmed=True):
        return {**self.ref(report, view), "scene_object_id": "cabinet_1", "confirmed": confirmed, "review_note": "paired masks reviewed"}

    def run_cli(self, round_id, reports, **options):
        query = {"schema_version": 1, "round_id": round_id, "manifest": "manifest.json", "evaluations": reports, **options}
        query_path = self.root / self.save(f"{round_id}.query.json", query)
        output = self.root / f"{round_id}.ledger.json"
        result = subprocess.run([sys.executable, str(SCRIPT), "--query", str(query_path), "--output", str(output)],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(output.read_text()), output.name

    def test_confirmed_multiview_observations_form_one_stable_object_issue(self):
        report = self.report("sam.json", "mismatch", ("front", "side"))
        (self.root / "pair.png").write_bytes(b"saved paired review evidence")
        ledger, _ = self.run_cli("r1", ["sam.json"], mappings=[self.mapping(report, view) for view in ("front", "side")],
                                 object_reviews=[{"scene_object_id": "cabinet_1", "confirmed": True, "stage": 1, "retention": "keep",
                                                  "review_note": "usable layout", "evidence_files": ["pair.png"]}])
        self.assertEqual(list(ledger["issues"]), ["cabinet_1:instance_mismatch"])
        issue = ledger["issues"]["cabinet_1:instance_mismatch"]
        self.assertEqual((issue["status"], len(issue["evidence"])), ("new", 2))
        self.assertFalse(ledger["unresolved"])
        self.assertEqual(ledger["objects"]["cabinet_1"]["retention"], "keep")
        report_hash = hashlib.sha256((self.root / "sam.json").read_bytes()).hexdigest()
        self.assertEqual(ledger["provenance"]["evaluations"][0]["sha256"], report_hash)

    def test_unconfirmed_mapping_and_geometry_candidate_remain_unresolved(self):
        report = self.report("sam.json", "mismatch")
        candidate = {"scene_object_id": "cabinet_1", "inside_fraction": 1.}
        self.save("geometry.json", {"groups": {"surface": {"candidate_comparison": candidate}}})
        ledger, _ = self.run_cli("r1", ["sam.json"], mappings=[self.mapping(report, confirmed=False)], geometry_reports=["geometry.json"])
        self.assertFalse(ledger["issues"])
        self.assertEqual(len(ledger["unresolved"]), 1)
        self.assertEqual(next(iter(ledger["unresolved"].values()))["reason"], "identity_not_confirmed")
        self.assertEqual(ledger["geometry_candidates"][0]["association"], "candidate_only")
        bad_query = {"schema_version": 1, "round_id": "bad", "manifest": "manifest.json", "evaluations": ["sam.json"],
                     "mappings": [{**self.mapping(report), "evaluation_sha256": "0" * 64}]}
        query = self.root / self.save("bad.query.json", bad_query)
        result = subprocess.run([sys.executable, str(SCRIPT), "--query", str(query), "--output", str(self.root / "bad.json")],
                                capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse((self.root / "bad.json").exists())

    def test_unseen_round_stays_open_then_explicit_resolution_and_new_failure_reappears(self):
        failure = self.report("failure.json", "mismatch")
        _, first = self.run_cli("r1", ["failure.json"], mappings=[self.mapping(failure)])
        self.report("unseen.json", "unseen")
        unseen, second = self.run_cli("r2", ["unseen.json"], previous=first)
        issue_id = "cabinet_1:instance_mismatch"
        self.assertEqual(unseen["issues"][issue_id]["status"], "continuing")
        self.assertFalse(unseen["issues"][issue_id]["observed_this_round"])
        passed = self.report("passed.json", "passed")
        resolved, third = self.run_cli("r3", ["passed.json"], previous=second, mappings=[self.mapping(passed)],
                                       resolutions=[{"issue_id": issue_id, "confirmed": True, "masks_reviewed": True,
                                                     "review_note": "corrected object is visible in reviewed passing pair",
                                                     "observations": [self.ref(passed)]}])
        self.assertEqual(resolved["issues"][issue_id]["status"], "resolved")
        self.assertFalse(resolved["issues"][issue_id]["review_required"])
        recurrence = self.report("recurrence.json", "mismatch")
        reopened, _ = self.run_cli("r4", ["recurrence.json"], previous=third, mappings=[self.mapping(recurrence)])
        issue = reopened["issues"][issue_id]
        self.assertEqual(issue["status"], "reappeared")
        self.assertTrue(issue["review_required"])
        self.assertEqual(len(issue["evidence"]), 2)


if __name__ == "__main__":
    unittest.main()
