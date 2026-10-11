"""CLI smoke tests for diagnostic planning and saved camera-Z capture evidence; no simulator or GPU."""

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import numpy as np
from PIL import Image


SCRIPT = Path(__file__).resolve().parents[1] / "skills/reconstruct-ply-scene/scripts/plan_object_views.py"


class ObjectViewsSmokeTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        Image.fromarray(np.full((160, 160), 255, dtype=np.uint8)).save(self.root / "free.png")
        self.transform = np.array([[0., -1., 0., 7.], [1., 0., 0., -3.], [0., 0., 1., .2], [0., 0., 0., 1.]])
        self.obstacles = {"schema_version": 1, "units": "meters", "up_axis": "Z", "coordinate_frame": "scene",
                          "coverage": "partial", "boxes": []}
        self.query = {"schema_version": 1, "units": "meters", "up_axis": "Z", "scene_to_world": self.transform.tolist(),
                      "target": {"id": "cabinet", "bbox_center": [0., 0., .5], "size_xyz_m": [.8, .6, .8], "yaw_deg": 0},
                      "free_space": {"path": "free.png", "origin_xy": [-4., -4.], "resolution_m": .05,
                                     "measured_height_range_scene_m": [0., 4.]},
                      "obstacle_evidence": "obstacles.json", "parameters": {"width": 64, "height": 64, "clearance_m": .1,
                                                                            "min_projected_side_px": 12., "stride_px": 1}}
        self.write("query.json", self.query)
        self.write("obstacles.json", self.obstacles)

    def write(self, path, value):
        (self.root / path).write_text(json.dumps(value, indent=2) + "\n")

    def cli(self, *args, check=True):
        return subprocess.run([sys.executable, str(SCRIPT), *map(str, args)], check=check, capture_output=True, text=True)

    def plan(self, output="plan"):
        self.write("query.json", self.query)
        self.write("obstacles.json", self.obstacles)
        self.cli("plan", "--query", self.root / "query.json", "--output", self.root / output)
        return json.loads((self.root / output / "plan.json").read_text())

    def make_capture(self, plan_directory="plan"):
        plan = json.loads((self.root / plan_directory / "plan.json").read_text())
        cameras = json.loads((self.root / plan_directory / "cameras.json").read_text())
        reference = self.root / "reference"
        reference.mkdir()
        (reference / "cameras.json").write_bytes((self.root / plan_directory / "cameras.json").read_bytes())
        self.write("reference/render_info.json", {"source": "/data/original.ply", "depth": "Expected camera-space Z, meters"})
        for index, view in enumerate(cameras["views"]):
            # A plane through the target center is inside most rays of the projected solid box.
            pose = np.asarray(view["camera_to_world_opencv"])
            target_world = (self.transform @ [*self.query["target"]["bbox_center"], 1.])[:3]
            camera_z = float(((target_world - pose[:3, 3]) @ pose[:3, :3])[2])
            depth = camera_z if index == 0 else .1 if index == 1 else 20.
            np.save(reference / f"{view['id']}.depth.npy", np.full((64, 64), depth))
            np.save(reference / f"{view['id']}.alpha.npy", np.zeros((64, 64)) if index == 3 else np.ones((64, 64)))
        return plan, cameras, reference

    def test_cli_pose_and_measured_obstacle_clearance_filter(self):
        initial = self.plan()
        cameras = json.loads((self.root / "plan/cameras.json").read_text())
        self.assertEqual(len(cameras["views"]), 4)
        target_world = (self.transform @ [0., 0., .5, 1.])[:3]
        for view in cameras["views"]:
            pose = np.asarray(view["camera_to_world_opencv"])
            toward = target_world - pose[:3, 3]
            np.testing.assert_allclose(pose[:3, 2], toward / np.linalg.norm(toward), atol=1e-12)
            np.testing.assert_allclose(pose[:3, :3].T @ pose[:3, :3], np.eye(3), atol=1e-12)
            self.assertAlmostEqual(np.linalg.det(pose[:3, :3]), 1.)
        front = initial["candidates"][0]
        self.assertLess(front["position_scene_m"][1], 0.)
        self.obstacles["boxes"] = [{"id": "measured_shelf", "bbox_center": front["position_scene_m"],
                                    "size_xyz_m": [.1, .1, .1], "yaw_deg": 0}]
        filtered = self.plan("filtered")
        self.assertEqual(filtered["candidates"][0]["status"], "rejected")
        self.assertIn("measured_obstacle_clearance:measured_shelf", filtered["candidates"][0]["rejection_reasons"])
        self.assertEqual(len(json.loads((self.root / "filtered/cameras.json").read_text())["views"]), 3)
        self.assertTrue(all(not candidate["collision_free_confirmed"] for candidate in filtered["candidates"]))
        self.assertIn("sha256", filtered["provenance"]["obstacle_evidence"])
        Image.fromarray(np.zeros((160, 160), dtype=np.uint8)).save(self.root / "free.png")
        blocked = self.plan("blocked")
        self.assertEqual(blocked["status"], "no_candidates")
        self.assertTrue(all("occupied_or_unknown_map_cell" in item["rejection_reasons"] for item in blocked["candidates"]))

    def test_actual_saved_reference_depth_support_occlusion_and_unknown_are_distinct(self):
        self.plan()
        _, _, reference = self.make_capture()
        output = self.root / "capture_report.json"
        self.cli("validate", "--plan", self.root / "plan/plan.json", "--reference", reference, "--output", output)
        report = json.loads(output.read_text())
        statuses = {view["id"]: view["status"] for view in report["views"]}
        self.assertEqual(statuses, {"diagnostic_front": "reference_depth_supported", "diagnostic_left": "foreground_occluded",
                                   "diagnostic_right": "no_volume_depth_support", "diagnostic_high": "low_support"})
        self.assertEqual(report["supported_view_count"], 1)
        for view in report["views"]:
            self.assertFalse(view["semantic_identity_confirmed"])
            self.assertFalse(view["collision_free_confirmed"])
            self.assertTrue(view["review_required"])
        self.assertIn("depth", report["provenance"]["sources"]["diagnostic_front"])

    def test_reference_camera_disagreement_fails_before_report(self):
        self.plan()
        _, _, reference = self.make_capture()
        cameras_path = reference / "cameras.json"
        cameras_path.write_bytes(cameras_path.read_bytes() + b"\n")
        output = self.root / "capture_report.json"
        result = self.cli("validate", "--plan", self.root / "plan/plan.json", "--reference", reference, "--output", output, check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("cameras.json does not match", result.stderr)
        self.assertFalse(output.exists())

    def test_plan_and_capture_outputs_refuse_overwrite(self):
        self.plan()
        camera_bytes = (self.root / "plan/cameras.json").read_bytes()
        result = self.cli("plan", "--query", self.root / "query.json", "--output", self.root / "plan", check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("FileExistsError", result.stderr)
        self.assertEqual((self.root / "plan/cameras.json").read_bytes(), camera_bytes)
        _, _, reference = self.make_capture()
        output = self.root / "capture_report.json"
        self.cli("validate", "--plan", self.root / "plan/plan.json", "--reference", reference, "--output", output)
        report_bytes = output.read_bytes()
        result = self.cli("validate", "--plan", self.root / "plan/plan.json", "--reference", reference, "--output", output, check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("FileExistsError", result.stderr)
        self.assertEqual(output.read_bytes(), report_bytes)


if __name__ == "__main__":
    unittest.main()
