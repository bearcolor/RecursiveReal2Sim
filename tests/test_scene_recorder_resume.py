"""Recover persisted recording transactions across failures and real process death."""

from pathlib import Path
import json
import shutil
import signal
import subprocess
import sys
import unittest
from unittest.mock import patch

from PIL import Image

from ply_scene_reconstructor import scene_recorder as recorder
import test_scene_recorder as fixtures


class RecorderResumeTests(unittest.TestCase):
    setUp = fixtures.RecorderTests.setUp
    info = fixtures.RecorderTests.info
    capture = fixtures.RecorderTests.capture
    first_step = fixtures.RecorderTests.first_step

    def worker(self, socket, payload, timeout):
        self.calls.append(payload["command"])
        if payload["command"] == "render":
            self.capture(Path(payload["output"]), self.state, (90, 100, 110))
        elif payload["command"] == "export":
            output = Path(payload["output"])
            output.mkdir()
            (output / "scene.usd").write_text("# synthetic checkpoint\n")
            recorder.write_json(output / "resident_source.json", self.state)
            recorder.write_json(output / "delivery_status.json", self.state)
        elif payload["command"] == "update":
            self.state = {**self.info(), "revision": self.state["revision"] + 1}
        return dict(self.state)

    def start_worker(self):
        self.calls = []
        self.state = self.info()

    def interrupt_capture(self, checkpoint=False):
        self.start_worker()

        def fail(socket, payload, timeout):
            if payload["command"] == "render":
                self.calls.append("render")
                Path(payload["output"]).mkdir()
                (Path(payload["output"]) / "unfinished.png").write_bytes(b"partial")
                raise TimeoutError("render interrupted")
            return self.worker(socket, payload, timeout)

        with patch.object(recorder, "request", side_effect=fail), self.assertRaises(TimeoutError):
            recorder.record_live(self.log, "socket", "Correct bed height", "Measured against reference depth", "fine",
                                 scene_dir=self.root, checkpoint=checkpoint, artifacts=[self.builder])
        return recorder.pending_directories(self.log)[0]

    def test_incomplete_capture_resumes_without_repeating_update_and_keeps_options(self):
        self.first_step()
        pending = self.interrupt_capture()
        before_hash = recorder.digest(self.log / "steps/000001/step.json")
        self.builder.write_text("# changed after interruption\n")
        self.calls.clear()
        with patch.object(recorder, "request", side_effect=self.worker):
            result = recorder.resume(self.log, "socket")
        self.assertEqual(self.calls, ["status", "status", "render", "status"])
        self.assertEqual(result["step"], "000002")
        _, steps = recorder.load_steps(self.log)
        step = steps[-1]
        self.assertEqual(step["title"], "Correct bed height")
        self.assertEqual(step["note"], "Measured against reference depth")
        self.assertEqual(step["detail"], "fine")
        self.assertEqual(step["origin"], "recovered_capture")
        self.assertEqual(step["transaction_id"], pending.name)
        self.assertEqual((self.log / "steps/000002/artifacts/000_build_scene.py").read_text(), "# fixture builder\n")
        self.assertEqual(before_hash, recorder.digest(self.log / "steps/000001/step.json"))
        self.assertEqual(len(list((self.log / "steps/000002/attempts").glob("*/unfinished.png"))), 1)

    def test_completed_capture_with_lost_reply_recovers_offline_after_sources_deleted(self):
        self.start_worker()

        def lost_reply(socket, payload, timeout):
            result = self.worker(socket, payload, timeout)
            if payload["command"] == "render":
                raise TimeoutError("response lost after rendering")
            return result

        with patch.object(recorder, "request", side_effect=lost_reply), self.assertRaises(TimeoutError):
            recorder.record_live(self.log, "socket", "Initial furniture", note="Keep this note", detail="fine")
        transaction = recorder.pending_directories(self.log)[0].name
        self.manifest.unlink()
        self.builder.unlink()
        with patch.object(recorder, "request", side_effect=AssertionError("Offline recovery must not call the worker")):
            result = recorder.resume(self.log, transaction=transaction)
            again = recorder.resume(self.log, transaction=transaction)
        self.assertEqual(result["step"], "000001")
        self.assertEqual(again["status"], "already_completed")
        self.assertEqual(again["step"], "000001")
        self.assertEqual(again["rsi_review"]["round_count"], 1)
        _, steps = recorder.load_steps(self.log)
        self.assertEqual(steps[0]["origin"], "live")
        self.assertEqual(steps[0]["note"], "Keep this note")
        self.assertEqual(len(steps), 1)
        self.assertEqual(recorder.resume(self.log)["status"], "no_pending")

    def test_inflight_capture_finishes_during_status_without_another_render(self):
        pending = self.interrupt_capture()
        attempt = next(path for path in (pending / "attempts").iterdir() if path.is_dir())

        def finish_inflight(socket, payload, timeout):
            self.assertEqual(payload["command"], "status")
            attempt.rename(attempt.with_name("incomplete-evidence"))
            self.capture(attempt, self.state, (90, 100, 110))
            return self.worker(socket, payload, timeout)

        self.calls.clear()
        with patch.object(recorder, "request", side_effect=finish_inflight):
            recorder.resume(self.log, "socket")
        self.assertEqual(self.calls, ["status"])
        self.assertEqual(recorder.load_steps(self.log)[1][0]["origin"], "live")

    def test_recovery_can_itself_be_interrupted_without_losing_history(self):
        self.first_step()
        pending = self.interrupt_capture()

        def fail_again(socket, payload, timeout):
            if payload["command"] == "render":
                raise ConnectionError("second interruption")
            return self.worker(socket, payload, timeout)

        with patch.object(recorder, "request", side_effect=fail_again), self.assertRaises(ConnectionError):
            recorder.resume(self.log, "socket")
        with patch.object(recorder, "request", side_effect=self.worker):
            recorder.resume(self.log, "socket")
        _, steps = recorder.load_steps(self.log)
        self.assertEqual(len(steps), 2)
        self.assertEqual(steps[-1]["transaction_id"], pending.name)
        attempts = self.log / "steps/000002/attempts"
        self.assertEqual(len([p for p in attempts.glob("*.json") if not p.name.endswith(".result.json")]), 3)

    def test_interrupted_preparation_never_updates_worker_and_allows_retry(self):
        self.start_worker()
        with patch.object(recorder, "sync_tree", side_effect=InterruptedError("snapshot not published")):
            with patch.object(recorder, "request", side_effect=self.worker), self.assertRaises(InterruptedError):
                recorder.record_live(self.log, "socket", "Next version", scene_dir=self.root)
        self.assertEqual(self.calls, ["status"])
        status = recorder.recording_status(self.log)
        self.assertEqual(len(status["unstarted_preparations"]), 1)
        self.assertEqual(status["pending"], [])
        with patch.object(recorder, "request", side_effect=self.worker):
            recorder.record_live(self.log, "socket", "Next version", scene_dir=self.root)
        self.assertEqual(self.calls.count("update"), 1)
        self.assertEqual(len(recorder.load_steps(self.log)[1]), 1)

    def test_partial_pair_assembly_recovers_from_frozen_import_without_source_files(self):
        def broken_pairs(args):
            args.output.mkdir()
            (args.output / "incomplete.png").write_bytes(b"partial")
            raise InterruptedError("pair assembly interrupted")

        with patch.object(recorder, "make_pairs", side_effect=broken_pairs), self.assertRaises(InterruptedError):
            self.first_step()
        shutil.rmtree(self.candidate)
        self.manifest.unlink()
        self.builder.unlink()
        result = recorder.resume(self.log)
        self.assertEqual(result["step"], "000001")
        self.assertFalse((self.log / "steps/000001/review/incomplete.png").exists())
        self.assertEqual(recorder.load_steps(self.log)[1][0]["origin"], "historical_import")

    def test_complete_step_before_atomic_publish_can_be_resumed_repeatedly(self):
        with patch.object(recorder, "commit_step", side_effect=InterruptedError("before rename")), self.assertRaises(InterruptedError):
            self.first_step()
        pending = recorder.pending_directories(self.log)[0]
        original = (pending / "step.json").read_bytes()
        self.assertEqual(recorder.recording_status(self.log)["pending"][0]["state"], "ready_to_commit")
        recorder.resume(self.log, transaction=pending.name)
        self.assertEqual((self.log / "steps/000001/step.json").read_bytes(), original)
        self.assertEqual(recorder.resume(self.log, transaction=pending.name)["status"], "already_completed")

    def test_partial_checkpoint_resumes_only_export_in_same_worker(self):
        self.start_worker()

        def interrupted_export(socket, payload, timeout):
            if payload["command"] == "export":
                self.calls.append("export")
                output = Path(payload["output"])
                output.mkdir()
                (output / "scene.usd").write_text("# incomplete\n")
                raise TimeoutError("checkpoint incomplete")
            return self.worker(socket, payload, timeout)

        with patch.object(recorder, "request", side_effect=interrupted_export), self.assertRaises(TimeoutError):
            recorder.record_live(self.log, "socket", "Physics milestone", checkpoint=True)
        with self.assertRaisesRegex(ValueError, "live worker"):
            recorder.resume(self.log)
        self.calls.clear()
        with patch.object(recorder, "request", side_effect=self.worker):
            result = recorder.resume(self.log, "socket")
        self.assertEqual(self.calls, ["status", "status", "export", "status"])
        self.assertEqual(result["checkpoint"], "checkpoint/scene.usd")
        self.assertEqual((self.log / "steps/000001/checkpoint/scene.usd").read_text(), "# synthetic checkpoint\n")

    def test_lost_export_reply_uses_worker_completion_marker_offline(self):
        self.start_worker()

        def lost_reply(socket, payload, timeout):
            result = self.worker(socket, payload, timeout)
            if payload["command"] == "export":
                raise TimeoutError("lost export receipt")
            return result

        with patch.object(recorder, "request", side_effect=lost_reply), self.assertRaises(TimeoutError):
            recorder.record_live(self.log, "socket", "Export milestone", checkpoint=True)
        self.assertEqual(recorder.resume(self.log)["checkpoint"], "checkpoint/scene.usd")
        recorder.load_steps(self.log)

    def test_worker_restart_recaptures_and_binds_checkpoint_to_new_session(self):
        self.start_worker()

        def export_failed(socket, payload, timeout):
            if payload["command"] == "export":
                raise TimeoutError("worker terminated before export")
            return self.worker(socket, payload, timeout)

        with patch.object(recorder, "request", side_effect=export_failed), self.assertRaises(TimeoutError):
            recorder.record_live(self.log, "socket", "Milestone", checkpoint=True)
        self.state = {**self.state, "session_id": "restarted", "revision": 0}
        self.calls.clear()
        with patch.object(recorder, "request", side_effect=self.worker):
            recorder.resume(self.log, "new_socket")
        self.assertEqual(self.calls, ["status", "status", "render", "export", "status"])
        step = recorder.load_steps(self.log)[1][0]
        self.assertEqual(step["origin"], "recovered_capture")
        self.assertEqual(step["capture"]["session_id"], "restarted")
        checkpoint = recorder.read_json(self.log / "steps/000001/checkpoint.json")
        self.assertEqual(checkpoint["attempt"]["worker"]["session_id"], "restarted")

    def test_update_receipt_loss_does_not_reapply_update(self):
        self.start_worker()

        def lost_update(socket, payload, timeout):
            result = self.worker(socket, payload, timeout)
            if payload["command"] == "update":
                raise TimeoutError("update reply lost")
            return result

        with patch.object(recorder, "request", side_effect=lost_update), self.assertRaises(TimeoutError):
            recorder.record_live(self.log, "socket", "Move bed", scene_dir=self.root)
        self.calls.clear()
        with patch.object(recorder, "request", side_effect=self.worker):
            recorder.resume(self.log, "socket")
        self.assertNotIn("update", self.calls)
        self.assertEqual(recorder.load_steps(self.log)[1][0]["capture"]["revision"], 2)

    def test_update_not_sent_can_run_after_exact_preupdate_state_is_verified(self):
        self.start_worker()
        self.state["manifest_sha256"] = "old-manifest"

        def before_send(socket, payload, timeout):
            if payload["command"] == "update":
                raise ConnectionError("interrupted before sending update")
            return self.worker(socket, payload, timeout)

        with patch.object(recorder, "request", side_effect=before_send), self.assertRaises(ConnectionError):
            recorder.record_live(self.log, "socket", "Next version", scene_dir=self.root)
        self.calls.clear()
        with patch.object(recorder, "request", side_effect=self.worker):
            recorder.resume(self.log, "socket")
        self.assertEqual(self.calls.count("update"), 1)
        self.assertEqual(recorder.load_steps(self.log)[1][0]["manifest_sha256"], recorder.digest(self.manifest))

    def test_changed_worker_is_not_rewound_and_gap_remains_visible_when_continuing(self):
        self.first_step()
        pending = self.interrupt_capture()
        self.state = {**self.state, "revision": 99, "manifest_sha256": "different-version"}
        self.calls.clear()
        with patch.object(recorder, "request", side_effect=self.worker), self.assertRaisesRegex(ValueError, "different manifest"):
            recorder.resume(self.log, "socket")
        self.assertTrue(all(command == "status" for command in self.calls))
        self.assertTrue(pending.exists())
        recorder.mark_gap(self.log, pending.name, "Worker advanced before the interrupted version could be captured")
        self.assertEqual(recorder.resume(self.log, transaction=pending.name)["status"], "gap_recorded")
        self.start_worker()
        with patch.object(recorder, "request", side_effect=self.worker):
            recorder.record_live(self.log, "socket", "Continue after gap")
        output = self.root / "replay"
        recorder.export_timeline(self.log, output, "front", 1, "webp")
        timeline = recorder.read_json(output / "timeline.json")
        self.assertEqual(len(timeline["steps"]), 2)
        self.assertEqual(timeline["gaps"][0]["transaction_id"], pending.name)
        self.assertEqual(timeline["gaps"][0]["after_step"], "000001")
        self.assertEqual(timeline["pending_transactions"], [])
        self.assertTrue((self.log / "gaps" / pending.name / "intent.json").is_file())
        with Image.open(self.root / "replay/timelapse.webp") as animation:
            self.assertEqual(animation.height, 92)

    def test_new_changes_are_blocked_until_pending_transaction_is_resolved(self):
        self.interrupt_capture()
        with patch.object(recorder, "request", side_effect=AssertionError("No mutation allowed")):
            with self.assertRaisesRegex(ValueError, "resume"):
                recorder.record_live(self.log, "socket", "Another edit", scene_dir=self.root)
            with self.assertRaisesRegex(ValueError, "resume"):
                self.first_step()

    def test_tampered_frozen_inputs_fail_without_contacting_worker(self):
        pending = self.interrupt_capture()
        (pending / "scene_manifest.json").write_text('{"objects":[]}')
        with patch.object(recorder, "request", side_effect=AssertionError("No worker call")):
            with self.assertRaisesRegex(ValueError, "Recorded file changed"):
                recorder.resume(self.log, "socket")

    def test_acknowledged_capture_tampering_is_not_silently_recaptured(self):
        self.start_worker()

        def export_failed(socket, payload, timeout):
            if payload["command"] == "export":
                raise TimeoutError("export failed")
            return self.worker(socket, payload, timeout)

        with patch.object(recorder, "request", side_effect=export_failed), self.assertRaises(TimeoutError):
            recorder.record_live(self.log, "socket", "Milestone", checkpoint=True)
        pending = recorder.pending_directories(self.log)[0]
        image = next((pending / "attempts").glob("*/front.png"))
        Image.new("RGB", (24, 16), "red").save(image)
        with self.assertRaisesRegex(ValueError, "Recorded file changed"):
            recorder.resume(self.log)

    def test_truncated_unacknowledged_marker_is_retained_and_new_attempt_can_complete(self):
        pending = self.interrupt_capture()
        attempt = next(path for path in (pending / "attempts").iterdir() if path.is_dir())
        (attempt / "render_info.json").write_text('{"backend":')
        with patch.object(recorder, "request", side_effect=self.worker):
            recorder.resume(self.log, "socket")
        copied = self.log / "steps/000001/attempts" / attempt.name / "render_info.json"
        self.assertEqual(copied.read_text(), '{"backend":')

    def test_interrupted_gap_archival_resumes_without_attempting_capture(self):
        pending = self.interrupt_capture()
        with patch.object(recorder, "archive_gap", side_effect=InterruptedError("before gap rename")):
            with self.assertRaises(InterruptedError):
                recorder.mark_gap(self.log, pending.name, "Version could not be recovered")
        with patch.object(recorder, "request", side_effect=AssertionError("No worker call")):
            self.assertEqual(recorder.resume(self.log)["status"], "gap_recorded")
        self.assertEqual(len(recorder.recording_status(self.log)["gaps"]), 1)
        self.assertEqual(recorder.mark_gap(self.log, pending.name, "Version could not be recovered")["status"], "gap_recorded")

    def test_legacy_history_is_readable_and_incomplete_legacy_intent_is_not_invented(self):
        self.first_step()
        record_path = self.log / "steps/000001/step.json"
        record = recorder.read_json(record_path)
        del record["transaction_id"]
        del record["recovery"]
        recorder.write_json(record_path, record)
        pending = self.log / "pending" / "legacy"
        pending.mkdir()
        recorder.write_json(pending / "intent.json", {"title": "Old interrupted edit", "requested_at": "2026-01-01T00:00:00Z"})
        status = recorder.recording_status(self.log)
        self.assertEqual(status["steps"], 1)
        self.assertEqual(status["pending"][0]["state"], "legacy_requires_explicit_import")
        with self.assertRaisesRegex(ValueError, "Legacy"):
            recorder.resume(self.log)
        recorder.mark_gap(self.log, "legacy", "Legacy intent omitted capture options; preserve available evidence")
        recorder.load_steps(self.log)

    def test_process_kill_after_render_recovers_via_cli_in_fresh_process(self):
        self.first_step()
        info_file = self.root / "worker.json"
        recorder.write_json(info_file, self.info())
        script = self.root / "interrupted_recorder.py"
        script.write_text('''from pathlib import Path
import os, shutil, signal, sys
from PIL import Image
from ply_scene_reconstructor import scene_recorder as r
root = Path(sys.argv[1])
info = r.read_json(root / "worker.json")
def worker(socket, payload, timeout):
    if payload["command"] == "render":
        output = Path(payload["output"])
        output.mkdir()
        shutil.copyfile(root / "cameras.json", output / "cameras.json")
        for view in ("front", "side"):
            Image.new("RGB", (24, 16), (180, 190, 200)).save(output / f"{view}.png")
        r.write_json(output / "render_info.json", info)
        os.kill(os.getpid(), signal.SIGKILL)
    return info
r.request = worker
r.record_live(root / "recording", "socket", "Interrupted real process", note="Keep across restart", detail="fine")
''')
        killed = subprocess.run([sys.executable, str(script), str(self.root)], capture_output=True, text=True)
        self.assertEqual(killed.returncode, -signal.SIGKILL, killed.stderr)
        transaction = recorder.pending_directories(self.log)[0].name
        command = [sys.executable, "-m", "ply_scene_reconstructor", "scene-recorder", "resume", "--log", str(self.log),
                   "--transaction", transaction]
        completed = subprocess.run(command, capture_output=True, text=True, check=True)
        self.assertIn('"step": "000002"', completed.stdout)
        repeated = subprocess.run(command, capture_output=True, text=True, check=True)
        self.assertEqual(json.loads(repeated.stdout)["status"], "already_completed")
        recorder.export_timeline(self.log, self.root / "kill_replay", "front", 1, "webp")
        with Image.open(self.root / "kill_replay/timelapse.webp") as animation:
            self.assertEqual(animation.n_frames, 2)
        self.assertEqual(recorder.load_steps(self.log)[1][-1]["note"], "Keep across restart")


if __name__ == "__main__":
    unittest.main()
