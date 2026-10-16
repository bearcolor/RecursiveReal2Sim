"""Small synthetic CLI smoke tests for fixed-camera regression; no model or simulator startup."""

import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import numpy as np
from PIL import Image
from skimage.color import rgb2lab




class VersionRegressionSmokeTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.cameras = {"width": 12, "height": 12, "units": "meters", "up_axis": "Z", "seed": 123,
                        "intrinsics": [[10, 0, 6], [0, 10, 6], [0, 0, 1]],
                        "views": [{"id": name, "position": [0, 0, 1], "orientation_xyzw_opengl": [0, 0, 0, 1]}
                                  for name in ("better", "worse")]}
        self.write_json("cameras.json", self.cameras)
        self.reference = np.full((12, 12, 3), [80, 100, 120], dtype=np.uint8)
        for version in ("reference", "before", "after"):
            (self.root / version).mkdir()
            (self.root / version / "cameras.json").write_bytes((self.root / "cameras.json").read_bytes())
        for version in ("before", "after"):
            self.write_json(f"{version}/manifest.json", {"objects": [{"id": "cabinet", "position": [0, 0, 1]}]})
            manifest_hash = hashlib.sha256((self.root / version / "manifest.json").read_bytes()).hexdigest()
            self.write_json(f"{version}/render_info.json", {
                "backend": "OmniGibson", "manifest_sha256": manifest_hash, "session_id": "fixture", "revision": version,
                "warmup_render_frames": 32, "physics_stepped_during_capture": False,
                "actual_intrinsics": self.cameras["intrinsics"], "actual_views": self.cameras["views"],
                "actual_render_settings": {"renderer": "fixture", "samples": 16},
                "actual_lighting": {"energy": 1}, "actual_exposure": {"automatic": False, "value": 0}})
        self.write_json("reference/render_info.json", {"backend": "gsplat", "background": "white"})
        for name, offsets in (("better", (50, 10)), ("worse", (10, 50))):
            for version, offset in zip(("reference", "before", "after"), (0, *offsets)):
                Image.fromarray(self.reference + offset).save(self.root / version / f"{name}.png")
            alpha = np.ones((12, 12), dtype=np.float64)
            alpha[1, 1] = .5
            np.save(self.root / "reference" / f"{name}.alpha.npy", alpha)
        Image.fromarray(np.full((12, 12), 255, dtype=np.uint8)).save(self.root / "cabinet.png")
        self.query = {"schema_version": 1, "cameras": "cameras.json", "reference": "reference", "rgb_encoding": "srgb",
                      "before": {"version_id": "v1", "renders": "before", "manifest": "before/manifest.json"},
                      "after": {"version_id": "v2", "renders": "after", "manifest": "after/manifest.json"},
                      "parameters": {"mask_erode_px": 1}, "regions": [
                          {"id": "cabinet_color", "view_id": "better", "object_id": "cabinet", "identity_confirmed": True,
                           "mask": "cabinet.png", "color": True},
                          {"id": "cabinet_roi", "view_id": "worse", "object_id": "cabinet", "identity_confirmed": True,
                           "roi_xyxy": [0, 0, 12, 12]}]}
        self.write_json("query.json", self.query)

    def write_json(self, path, value):
        (self.root / path).write_text(json.dumps(value, indent=2) + "\n")

    def cli(self, output="report.json"):
        return subprocess.run([sys.executable, "-m", "ply_scene_reconstructor", "compare-scene-versions", "--query", str(self.root / "query.json"),
                               "--output", str(self.root / output)], capture_output=True, text=True)

    def test_cli_changes_fixed_masks_and_no_overwrite(self):
        result = self.cli()
        self.assertEqual(result.returncode, 0, result.stderr)
        report_path = self.root / "report.json"
        report = json.loads(report_path.read_text())
        self.assertEqual(report["views"]["better"]["mae_direction"], "improved")
        self.assertEqual(report["views"]["worse"]["mae_direction"], "degraded")
        self.assertGreater(report["views"]["better"]["delta_after_minus_before"]["ssim"], 0)
        self.assertEqual(report["regions"]["cabinet_roi"]["mae_direction"], "degraded")
        color_region = report["regions"]["cabinet_color"]
        self.assertEqual(color_region["selection"]["selected_pixel_count"], 144)
        self.assertEqual(color_region["selection"]["after_erosion_pixel_count"], 100)
        self.assertEqual(color_region["selection"]["alpha_excluded_pixel_count"], 1)
        self.assertEqual(color_region["color"]["pixel_count"], 99)
        self.assertEqual(color_region["color"]["delta_e76_direction"], "improved")
        expected = rgb2lab(self.reference[:1, :1].astype(float) / 255)[0, 0]
        np.testing.assert_allclose(color_region["color"]["mean_lab"]["reference"], expected, atol=.006)
        self.assertEqual(report["versions"]["after"]["manifest_binding"]["status"], "recorded_hash_matches")
        self.assertEqual(report["versions"]["after"]["recorded_worker"]["revision"], "after")
        self.assertEqual(report["overall_acceptance"], "not_evaluated")
        self.assertFalse(report["fresh_random_acceptance"])
        self.assertEqual(report["provenance"]["images"]["better"]["reference_alpha"]["sha256"],
                         hashlib.sha256((self.root / "reference/better.alpha.npy").read_bytes()).hexdigest())
        original = report_path.read_bytes()
        self.assertNotEqual(self.cli().returncode, 0)
        self.assertEqual(report_path.read_bytes(), original)

    def test_cli_rejects_camera_and_recorded_setting_mismatch(self):
        path = self.root / "after/render_info.json"
        original = json.loads(path.read_text())
        cases = [("actual_exposure", {"automatic": False, "value": 1}, "Render setting differs"),
                 ("backend", "Isaac Sim", "backends differ"),
                 ("manifest_sha256", "wrong", "manifest hash differs")]
        for key, value, message in cases:
            with self.subTest(key=key):
                self.write_json("after/render_info.json", {**original, key: value})
                result = self.cli()
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(message, result.stderr)
                self.assertFalse((self.root / "report.json").exists())
        self.write_json("after/render_info.json", original)
        self.write_json("after/cameras.json", {**self.cameras, "seed": 456})
        result = self.cli()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Camera manifest differs", result.stderr)

    def test_cli_compares_visual_prototype_manifests_with_recorded_hashes(self):
        for version in ("before", "after"):
            path = self.root / version / "manifest.json"
            manifest = json.loads(path.read_text())
            manifest["visual_prototypes"] = manifest.pop("objects")
            self.write_json(f"{version}/manifest.json", manifest)
            info = json.loads((self.root / version / "render_info.json").read_text())
            info["manifest_sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
            self.write_json(f"{version}/render_info.json", info)
        result = self.cli()
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads((self.root / "report.json").read_text())
        self.assertEqual(report["regions"]["cabinet_color"]["color"]["delta_e76_direction"], "improved")
        self.assertEqual(report["versions"]["after"]["manifest_binding"]["status"], "recorded_hash_matches")

    def test_cli_requires_explicit_unrecorded_setting_and_binding_assertions(self):
        for version in ("before", "after"):
            path = self.root / version / "render_info.json"
            info = json.loads(path.read_text())
            for key in ("actual_lighting", "actual_exposure", "actual_render_settings", "manifest_sha256"):
                del info[key]
            self.write_json(f"{version}/render_info.json", info)
            self.query[version]["manifest_binding_assertion"] = "Fixture render was captured from this saved manifest."
        self.write_json("query.json", self.query)
        result = self.cli()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("explicit assertion", result.stderr)
        self.query["unverified_settings"] = {key: "Fixture settings are fixed; no runtime measurement is available."
                                            for key in ("lighting", "exposure", "render_settings")}
        self.write_json("query.json", self.query)
        result = self.cli()
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads((self.root / "report.json").read_text())
        self.assertEqual(report["settings_check"]["assertions"]["lighting"]["status"], "caller_asserted_not_verified")
        self.assertEqual(report["versions"]["before"]["manifest_binding"]["status"], "caller_asserted_not_verified")

    def test_cli_keeps_target_regions_after_physical_asset_bundling(self):
        path = self.root / "after/manifest.json"
        target = {"id": "cabinet", "position": [0, 0, 1]}
        manifest = {"objects": [{"id": "physical_bundle"}], "reconstruction_targets": [target]}
        self.write_json("after/manifest.json", manifest)
        info = json.loads((self.root / "after/render_info.json").read_text())
        info["manifest_sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
        self.write_json("after/render_info.json", info)
        result = self.cli()
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads((self.root / "report.json").read_text())
        self.assertEqual(report["manifest_changes"]["added"], [])
        self.assertEqual(report["manifest_changes"]["removed"], [])
        self.assertEqual(report["regions"]["cabinet_color"]["mae_direction"], "improved")
        manifest["reconstruction_targets"].append(target)
        self.write_json("after/manifest.json", manifest)
        info["manifest_sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
        self.write_json("after/render_info.json", info)
        result = self.cli("duplicate.json")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Manifest object IDs must be unique", result.stderr)
        self.assertFalse((self.root / "duplicate.json").exists())


if __name__ == "__main__":
    unittest.main()
