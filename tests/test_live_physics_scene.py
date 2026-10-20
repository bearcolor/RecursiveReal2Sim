"""Cameras must not replace physics advancement or accumulate timing drift."""
import unittest
import json
import hashlib
from pathlib import Path
import subprocess
import sys
import tempfile
from ply_scene_reconstructor.live_physics_scene import frame_step_target
from ply_scene_reconstructor.bundle_live_runtime import bundle_live_runtime


class LivePhysicsTimingTests(unittest.TestCase):
    def test_frame_budget_tracks_elapsed_physical_time(self):
        for fps, hz, frames, seconds in [
            (24, 120, 1344, 56), (36, 120, 1344, 1344 / 36),
            (24, 240, 1344, 56), (30, 120, 1800, 60),
        ]:
            with self.subTest(fps=fps, hz=hz):
                targets = [frame_step_target(i, fps, hz) for i in range(frames)]
                self.assertGreater(targets[0], 0)
                self.assertTrue(all(a < b for a, b in zip(targets, targets[1:])))
                self.assertLessEqual(abs(targets[-1] / hz - seconds), .5 / hz)
                for i, target in enumerate(targets):
                    self.assertLessEqual(abs(target / hz - (i + 1) / fps), .5 / hz + 1e-12)


    def test_invalid_timing_is_rejected(self):
        for frame, fps, hz in [(-1, 24, 120), (0, 0, 120), (0, 24, 0)]:
            with self.subTest(frame=frame, fps=fps, hz=hz), self.assertRaises(ValueError):
                frame_step_target(frame, fps, hz)


class LiveBundleTests(unittest.TestCase):
    def test_bundle_preserves_loader_and_works_without_source_repo(self):
        with tempfile.TemporaryDirectory() as tmp:
            package = Path(tmp) / "package"
            package.mkdir()
            (package / "scene.usdc").write_bytes(b"immutable scene fixture")
            loader = package / "run_scene.py"
            loader.write_text("# preserved native loader\n")
            cameras = Path(tmp) / "cameras.json"
            cameras.write_text(json.dumps({"views": [{"id": "cover"}]}))
            manifest = bundle_live_runtime(package, cameras)
            self.assertTrue(manifest["autoplay"])
            self.assertEqual(loader.read_text(), "# preserved native loader\n")
            result = subprocess.run([sys.executable, str(package / "launch_scene.py"), "--help"],
                                    cwd=tmp, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("--support-audit", result.stdout)
            self.assertFalse((package.parent / "live_runs").exists())
            self.assertTrue((package / "runtime_live/ply_scene_reconstructor/data/live_physics/live_render.py").exists())
            result = subprocess.run([sys.executable, str(package / "launch_scene.py")],
                                    cwd=tmp, capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("requires a saved settled state", result.stderr)
            self.assertFalse((package.parent / "live_runs").exists())
            state = package / "settled_state"
            state.mkdir()
            (state / "state.npz").write_bytes(b"checkpoint fixture")
            digest = lambda p: hashlib.sha256(p.read_bytes()).hexdigest()
            acceptance = {"settled_delivery_pass": True,
                          "scene_sha256": digest(package / "scene.usdc"),
                          "state_sha256": digest(state / "state.npz")}
            for name in ("support_report", "stability_report", "fresh_reload_report"):
                report = state / (name + ".json")
                report.write_text("{}")
                acceptance[name] = {"file": report.name, "sha256": digest(report)}
            (state / "acceptance.json").write_text(json.dumps(acceptance))
            result = subprocess.run([sys.executable, str(package / "launch_scene.py"),
                                     "--package=unverified-other-package"],
                                    cwd=tmp, capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("uses its accepted package", result.stderr)
            (state / "state.npz").write_bytes(b"changed after acceptance")
            result = subprocess.run([sys.executable, str(package / "launch_scene.py")],
                                    cwd=tmp, capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("missing, failed or stale", result.stderr)
            self.assertFalse((package.parent / "live_runs").exists())
            with self.assertRaises(FileExistsError):
                bundle_live_runtime(package, cameras)


if __name__ == "__main__":
    unittest.main()
