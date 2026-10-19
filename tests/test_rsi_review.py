"""Exercise review cadence, durable scheduling, tool requests, adoption gates and recorder recovery."""

from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from ply_scene_reconstructor import rsi_review as rsi
from ply_scene_reconstructor import scene_recorder as recorder


class RSIReviewTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        (self.root / "evidence.json").write_text('{"observed":"case"}')
        (self.root / "guide.md").write_text("parent instructions")

    def submit(self, **event):
        return rsi.submit_event(self.root, event)

    def round(self, number):
        return self.submit(action="round", round_id=f"r{number}", evidence=["evidence.json"])

    def request(self, name="one", **values):
        return self.submit(action="request", request_id=name, source="measurement-tool", reason="measurement is uncertain",
                           evidence=["evidence.json"], **values)

    def decide(self, choice="improve", review_id="review_000001", **values):
        decision = {"decision": choice, "reviewer": "agent", "rationale": "review of saved evidence",
                    "checks": {key: "reviewed evidence and applicability" for key in rsi.CHECKS},
                    "evidence": ["evidence.json"], "plan": "add depth validity check",
                    "success_criterion": "correct bound without breaking known-good geometry",
                    "capability_files": ["guide.md"], "resume_condition": "GPU becomes available", **values}
        return self.submit(action="decide", review_id=review_id, decision=decision)

    def resolve(self, outcome="adopted", **values):
        resolution = {"outcome": outcome, "rationale": "reproducer and controls exercised", "evidence": ["evidence.json"],
                      "evaluation_unchanged": True, "trigger_check_passed": True, "regression_checks_passed": True,
                      "capability_files": ["guide.md"], **values}
        return self.submit(action="resolve", review_id="review_000001", resolution=resolution)

    def test_default_cadence_survives_reload_and_duplicate_rounds(self):
        self.assertFalse(self.round(1)["attention_required"])
        self.round(1)
        for i in range(2, 10):
            self.round(i)
        self.submit(action="configure", interval=10)
        self.assertEqual(rsi.status(self.root)["round_count"], 9)
        state = self.round(10)
        self.assertEqual(state["reviews"][0]["round_ids"], [f"r{i}" for i in range(1, 11)])
        self.assertTrue(state["attention_required"])
        self.assertEqual(state["next_periodic_round"], 20)
        self.round(10)
        self.assertEqual(len(rsi.status(self.root)["reviews"]), 1)

    def test_interval_configuration_keeps_pending_reviews(self):
        self.request()
        self.submit(action="configure", interval=2)
        self.round(1)
        state = self.round(2)
        self.assertEqual([r["trigger"] for r in state["reviews"]], ["tool_request", "periodic"])
        for invalid in [0, -1, True, 1.2]:
            with self.assertRaises(ValueError):
                self.submit(action="configure", interval=invalid)
        self.assertEqual(rsi.status(self.root)["interval"], 2)

    def test_immediate_tool_request_does_not_reset_periodic_cadence(self):
        self.submit(action="configure", interval=3)
        self.round(1)
        self.request()
        self.request()
        self.round(2)
        state = self.round(3)
        self.assertEqual(len(state["reviews"]), 2)
        self.assertEqual(state["round_count"], 3)
        with self.assertRaises(ValueError):
            self.request(reproducible=True)

    def test_recurring_and_reproducible_failures_cannot_be_dismissed(self):
        self.request(failure_key="mixed-depth")
        self.request("second", failure_key="mixed-depth")
        with self.assertRaisesRegex(ValueError, "Recurring"):
            self.decide("continue")
        with tempfile.TemporaryDirectory() as directory:
            rsi.submit_event(directory, {"action": "request", "request_id": "repro", "source": "tool", "reason": "failure",
                                        "evidence": [str(self.root / "evidence.json")], "reproducible": True})
            state = rsi.status(directory)
            self.assertTrue(state["attention_required"])

    def test_periodic_no_change_decision_requires_full_review_and_evidence(self):
        self.submit(action="configure", interval=3)
        for i in range(3):
            self.round(i)
        with self.assertRaises(ValueError):
            self.decide("continue", checks={})
        with self.assertRaises(ValueError):
            self.decide("continue", evidence=[])
        self.assertTrue(rsi.status(self.root)["attention_required"])
        self.assertFalse(self.decide("continue")["attention_required"])

    def test_adoption_requires_actual_change_and_passing_controls(self):
        self.request(reproducible=True)
        self.decide()
        with self.assertRaisesRegex(ValueError, "changed capability"):
            self.resolve()
        (self.root / "guide.md").write_text("validated depth validity procedure")
        for key in ["evaluation_unchanged", "trigger_check_passed", "regression_checks_passed"]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.resolve(**{key: False})
        self.assertTrue(rsi.status(self.root)["attention_required"])
        state = self.resolve()
        self.assertFalse(state["attention_required"])
        review = state["reviews"][0]
        self.assertNotEqual(review["decision"]["parent_capability"], review["resolutions"][0]["candidate_capability"])

    def test_reuse_requires_validation_but_no_duplicate_patch(self):
        self.request()
        self.decide("reuse")
        with self.assertRaises(ValueError):
            self.resolve("adopted")
        self.assertFalse(self.resolve("reused")["attention_required"])

    def test_rejected_candidate_retains_unresolved_review(self):
        self.request()
        self.decide()
        self.resolve("rejected", trigger_check_passed=False)
        state = rsi.status(self.root)
        self.assertEqual(state["reviews"][0]["status"], "awaiting_validation")
        self.assertEqual(len(state["reviews"][0]["resolutions"]), 1)

    def test_new_diagnosis_preserves_old_decision_and_rejection(self):
        self.request()
        self.decide()
        self.resolve("rejected", trigger_check_passed=False)
        self.submit(action="reconsider", review_id="review_000001", rationale="new evidence identifies missing runtime",
                    evidence=["evidence.json"])
        state = self.decide("blocked_external")
        review = state["reviews"][0]
        self.assertEqual(review["previous_decisions"][0]["decision"], "improve")
        self.assertEqual(review["resolutions"][0]["outcome"], "rejected")
        self.assertEqual(review["status"], "blocked_external")

    def test_external_dependency_is_not_a_skill_improvement(self):
        self.request()
        self.decide("blocked_external")
        self.assertTrue(rsi.status(self.root)["attention_required"])
        with self.assertRaises(ValueError):
            self.resolve("adopted")
        self.assertFalse(self.resolve("dependency_restored")["attention_required"])

    def test_changed_trigger_evidence_rejects_decision_and_round_reuse(self):
        self.round(1)
        self.request()
        (self.root / "evidence.json").write_text("different case")
        with self.assertRaises(ValueError):
            self.round(1)
        with self.assertRaisesRegex(ValueError, "evidence changed"):
            self.decide()
        self.assertIsNone(rsi.status(self.root)["reviews"][0]["decision"])

    def test_concurrent_tool_calls_do_not_lose_requests(self):
        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(lambda i: self.request(str(i)), range(8)))
        self.assertEqual(len(rsi.status(self.root)["reviews"]), 8)
        state = json.loads((self.root / "rsi/reviews.json").read_text())
        self.assertEqual(len(state["history"]), 8)

    def test_recorder_sync_skips_imports_and_recovers_missing_scheduler_update(self):
        self.submit(action="configure", interval=3)
        records = []
        for i in range(1, 5):
            record = {"id": f"{i:06d}", "origin": "historical_import" if i == 1 else "live"}
            target = self.root / "steps" / record["id"]
            target.mkdir(parents=True)
            (target / "step.json").write_text(json.dumps(record))
            records.append(record)
        rsi.sync_recording(self.root, records[:3])
        self.assertEqual(rsi.status(self.root)["round_count"], 2)
        # A committed step can precede a crash in the scheduler; reconciliation counts it once.
        state = rsi.sync_recording(self.root, records)
        self.assertEqual(state["round_count"], 3)
        self.assertEqual(len(state["reviews"]), 1)
        self.assertEqual(rsi.sync_recording(self.root, records), state)

    def test_recorder_review_error_preserves_committed_step_semantics(self):
        with patch.object(rsi, "sync_recording", side_effect=OSError("disk full")):
            result = recorder.rsi_status(self.root, [])
        self.assertTrue(result["attention_required"])
        self.assertIn("disk full", result["error"])

    def test_public_cli_accepts_tool_request_without_gpu(self):
        event = self.root / "request.json"
        event.write_text(json.dumps({"action": "request", "request_id": "cli", "source": "tool",
                                     "reason": "missing diagnostic", "evidence": ["evidence.json"]}))
        result = subprocess.run([sys.executable, "-m", "ply_scene_reconstructor", "rsi-review", "--workspace", str(self.root),
                                 "submit", "--event", str(event)], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["reviews"][0]["trigger"], "tool_request")


if __name__ == "__main__":
    unittest.main()
