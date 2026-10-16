"""Exercise persistent recording, interruption receipts and actual image playback without Isaac Sim."""

from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image

from ply_scene_reconstructor import scene_recorder as recorder


class RecorderTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.cameras = self.root / "cameras.json"
        recorder.write_json(self.cameras, {"width": 24, "height": 16, "seed": "diagnostic",
                                           "views": [{"id": "front"}, {"id": "side"}]})
        self.reference = self.root / "reference"
        self.capture(self.reference, {"source": "/original/room.ply"}, (60, 70, 80))
        self.log = self.root / "recording"
        recorder.initialize(self.log, self.cameras, self.reference, "Bedroom build — initial")
        self.builder = self.root / "build_scene.py"
        self.builder.write_text("# fixture builder\n")
        self.manifest = self.root / "scene_manifest.json"
        recorder.write_json(self.manifest, {"version": "v1", "current_stage": 1, "visual_prototypes": [
            {"id": "bed", "bbox_center": [0, 1, 2]}, {"id": "chair", "config": {"model": "a"}}]})
        self.candidate = self.root / "candidate"
        self.capture(self.candidate, self.info(), (100, 110, 120))

    def info(self):
        return {"manifest_sha256": recorder.digest(self.manifest), "manifest_path": str(self.manifest), "session_id": "session",
                "revision": 1, "backend": "OmniGibson", "scene_builder": str(self.builder)}

    def capture(self, directory, info, color):
        directory.mkdir()
        shutil.copyfile(self.cameras, directory / "cameras.json")
        recorder.write_json(directory / "render_info.json", info)
        for view in ["front", "side"]:
            Image.new("RGB", (24, 16), color).save(directory / f"{view}.png")

    def first_step(self):
        return recorder.import_capture(self.log, self.manifest, self.candidate, "Initial layout", artifacts=[self.builder])

    def test_physical_asset_bundling_preserves_recorded_reconstruction_targets(self):
        before = {"visual_prototypes": [{"id": "wall"}, {"id": "floor"}, {"id": "chair", "yaw_deg": 90}]}
        after = {"objects": [{"id": "chair"}], "simready": {"architecture": {}, "chair": {}},
                 "reconstruction_targets": [{"id": "wall"}, {"id": "floor"}, {"id": "chair", "yaw_deg": 270}]}
        change = recorder.manifest_changes(before, after, "fine")
        self.assertEqual(change["added"], [])
        self.assertEqual(change["removed"], [])
        self.assertEqual(change["changed"], {"chair": ["yaw_deg"]})
        self.assertEqual(change["values"]["chair"]["yaw_deg"], {"before": 90, "after": 270})
        self.assertIn("simready", change["scene_fields"])
        with self.assertRaisesRegex(ValueError, "unique"):
            recorder.objects({**after, "reconstruction_targets": [{"id": "wall"}, {"id": "wall"}]})

    def test_snapshots_survive_source_deletion_and_changes_include_global_fields(self):
        first = self.first_step()
        manifest = recorder.read_json(self.manifest)
        manifest["version"] = "v2"
        manifest["lights"] = [{"intensity": 500}]
        manifest["visual_prototypes"][0]["bbox_center"] = [3, 1, 2]
        manifest["visual_prototypes"][1] = {"id": "table", "config": {"model": "b"}}
        recorder.write_json(self.manifest, manifest)
        second = self.root / "candidate2"
        self.capture(second, self.info(), (150, 160, 170))
        recorder.import_capture(self.log, self.manifest, second, "Move bed and replace desk", detail="fine")
        shutil.rmtree(self.candidate)
        shutil.rmtree(self.reference)
        self.manifest.unlink()
        self.builder.unlink()
        _, steps = recorder.load_steps(self.log)
        self.assertEqual(first["changes"]["added"], ["bed", "chair"])
        change = steps[1]["changes"]
        self.assertEqual(change["added"], ["table"])
        self.assertEqual(change["removed"], ["chair"])
        self.assertEqual(change["changed"], {"bed": ["bbox_center"]})
        self.assertEqual(change["values"]["bed"]["bbox_center"], {"before": [0, 1, 2], "after": [3, 1, 2]})
        self.assertIn("lights", change["scene_fields"])
        self.assertIsNone(steps[0]["occurred_at"])
        self.assertEqual(steps[0]["origin"], "historical_import")
        out = self.root / "playback"
        recorder.export_timeline(self.log, out, "side", .5, "webp")
        with Image.open(out / "timelapse.webp") as image:
            self.assertEqual(image.n_frames, 2)
            self.assertEqual(image.size, (48, 68))
            image.seek(0)
            self.assertEqual(image.convert("RGB").getpixel((4, 32)), (60, 70, 80))
            self.assertEqual(image.convert("RGB").getpixel((28, 32)), (100, 110, 120))
            image.seek(1)
            self.assertEqual(image.convert("RGB").getpixel((28, 32)), (150, 160, 170))
        self.assertEqual(recorder.read_json(out / "timeline.json")["movie"]["view"], "side")
        self.assertTrue((out / "steps/000001/front_pair.png").is_file())

    def test_rejects_manifest_camera_and_backend_mismatch_without_committing(self):
        wrong = recorder.read_json(self.manifest)
        wrong["version"] = "unrendered"
        recorder.write_json(self.manifest, wrong)
        with self.assertRaisesRegex(ValueError, "manifest hash"):
            self.first_step()
        recorder.write_json(self.candidate / "render_info.json", self.info())
        recorder.write_json(self.candidate / "cameras.json", {"different": True})
        with self.assertRaisesRegex(ValueError, "camera manifest"):
            self.first_step()
        shutil.copyfile(self.cameras, self.candidate / "cameras.json")
        recorder.write_json(self.candidate / "render_info.json", {**self.info(), "backend": "Blender"})
        with self.assertRaisesRegex(ValueError, "OmniGibson or Isaac Sim"):
            self.first_step()
        self.assertEqual(list((self.log / "steps").iterdir()), [])
        self.assertEqual(list((self.log / "pending").iterdir()), [])

    def test_tampering_and_reordered_history_fail_verification(self):
        self.first_step()
        path = self.log / "steps/000001/candidate/front.png"
        original = path.read_bytes()
        path.write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "Recorded file changed"):
            recorder.load_steps(self.log)
        path.write_bytes(original)
        (self.log / "steps/000001").rename(self.log / "steps/000003")
        with self.assertRaisesRegex(ValueError, "sequence"):
            recorder.load_steps(self.log)

    def test_lock_prevents_two_updates_at_once(self):
        with recorder.recording_lock(self.log):
            with self.assertRaises(BlockingIOError):
                with recorder.recording_lock(self.log):
                    self.fail("Second transaction acquired the recording lock")

    def test_failed_capture_preserves_update_receipt_without_retry(self):
        calls = []

        def fake_request(socket_path, payload, timeout):
            calls.append(payload["command"])
            if payload["command"] == "render":
                raise TimeoutError("Capture response timed out")
            return self.info()

        with patch.object(recorder, "request", side_effect=fake_request):
            with self.assertRaises(TimeoutError):
                recorder.record_live(self.log, "socket", "Place bed", scene_dir=self.root)
        self.assertEqual(calls, ["status", "update", "status", "render"])
        pending = next((self.log / "pending").iterdir())
        self.assertTrue((pending / "update.json").exists())
        self.assertEqual(list((self.log / "steps").iterdir()), [])

    def test_live_capture_and_optional_checkpoint_bind_same_worker_revision(self):
        calls = []

        def fake_request(socket_path, payload, timeout):
            calls.append(payload["command"])
            if payload["command"] == "render":
                self.capture(Path(payload["output"]), self.info(), (90, 100, 110))
            if payload["command"] == "export":
                out = Path(payload["output"])
                out.mkdir()
                (out / "scene.usd").write_text("# fixture checkpoint\n")
            return self.info()

        with patch.object(recorder, "request", side_effect=fake_request):
            recorder.record_live(self.log, "socket", "Correct bed height", checkpoint=True)
        _, steps = recorder.load_steps(self.log)
        self.assertEqual(calls, ["status", "status", "render", "export", "status"])
        self.assertEqual(steps[0]["checkpoint"], "checkpoint/scene.usd")
        self.assertEqual(steps[0]["origin"], "live")
        self.assertIsNotNone(steps[0]["occurred_at"])
        self.assertEqual(steps[0]["capture"]["revision"], 1)
        self.assertEqual((self.log / "steps/000001/artifacts/000_build_scene.py").read_text(), self.builder.read_text())

    def test_interleaved_scene_update_is_not_recorded_as_one_state(self):
        def fake_request(socket_path, payload, timeout):
            info = self.info()
            if payload["command"] == "render":
                info["revision"] = 2
                self.capture(Path(payload["output"]), info, (90, 100, 110))
            return info

        with patch.object(recorder, "request", side_effect=fake_request):
            with self.assertRaisesRegex(ValueError, "between status and capture"):
                recorder.record_live(self.log, "socket", "Inconsistent record")
        self.assertEqual(list((self.log / "steps").iterdir()), [])

    def test_bad_reference_or_empty_title_never_mutates_runtime(self):
        with patch.object(recorder, "request") as request:
            with self.assertRaisesRegex(ValueError, "meaningful title"):
                recorder.record_live(self.log, "socket", " ", scene_dir=self.root)
            (self.log / "reference/front.png").write_bytes(b"changed reference")
            with self.assertRaisesRegex(ValueError, "Recorded file changed"):
                recorder.record_live(self.log, "socket", "Edit", scene_dir=self.root)
            request.assert_not_called()

    def test_coarse_change_distinguishes_absent_fields_from_null(self):
        before = {"objects": [{"id": "bed", "optional": None}], "setting": None}
        after = {"objects": [{"id": "bed"}]}
        result = recorder.manifest_changes(before, after, "step")
        self.assertEqual(result["changed"], {"bed": ["optional"]})
        self.assertEqual(result["scene_fields"], ["setting"])
        self.assertNotIn("values", result)


if __name__ == "__main__":
    unittest.main()
