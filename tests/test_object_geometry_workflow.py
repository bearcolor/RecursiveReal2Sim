"""Synthetic CLI and multiview evidence checks; no scene assets or image review required."""

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import numpy as np
from PIL import Image

SCRIPTS = Path(__file__).resolve().parents[1] / "skills/reconstruct-ply-scene/scripts"
sys.path.insert(0, str(SCRIPTS))
from inspect_object_geometry import inspect


class ObjectGeometryWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        rotation = np.array([[.36, -.48, .8], [.8, .6, 0], [-.48, .64, .6]])
        first = np.eye(4)
        first[:3, :3], first[:3, 3] = rotation, [1., -2., .5]
        second = first.copy()
        second[:3, 3] += rotation @ [.2, 0, 0]
        transform = np.eye(4)
        transform[:3, :3], transform[:3, 3] = rotation.T, [-.3, .6, -.2]
        cameras = {"width": 24, "height": 24, "units": "meters", "up_axis": "Z",
                   "intrinsics": [[20., 0, 12.], [0, 20., 12.], [0, 0, 1.]],
                   "views": [{"id": "a", "camera_to_world_opencv": first.tolist()},
                             {"id": "b", "camera_to_world_opencv": second.tolist()}]}
        self.reference = self.root / "reference"
        self.reference.mkdir()
        self.write_json("cameras.json", cameras)
        (self.reference / "cameras.json").write_bytes((self.root / "cameras.json").read_bytes())
        self.write_json("reference/render_info.json", {"depth": "Expected camera-space Z, meters"})
        for view in ["a", "b"]:
            np.save(self.reference / f"{view}.depth.npy", np.full((24, 24), 2.))
            np.save(self.reference / f"{view}.alpha.npy", np.ones((24, 24)))
        self.write_json("manifest.json", {"objects": [{"id": "cabinet", "bbox_center": [-1.78, -.76, 3.05],
                                                       "size_xyz_m": [1.6, 1.6, .3], "yaw_deg": 0}]})
        self.query = {"schema_version": 1, "depth_convention": "camera_z_m", "world_to_scene": transform.tolist(),
                      "sources": {view: {"cameras": "cameras.json", "reference": "reference", "view_id": view} for view in ["a", "b"]},
                      "manifest": "manifest.json", "parameters": {"stride_px": 1, "mask_erode_px": 0, "box_stride_px": 1},
                      "selections": [{"id": "a_keys", "view": "a", "keypoints": {"corner": [10, 10], "right": [14, 10]}},
                                     {"id": "b_keys", "view": "b", "keypoints": {"corner": [8, 10], "wrong": [10, 10]}}],
                      "correspondences": [{"id": "corner", "points": [["a_keys", "corner"], ["b_keys", "corner"]],
                                           "tolerance_m": .001}],
                      "relations": [{"id": "width", "from": ["a_keys", "corner"], "to": ["a_keys", "right"]}]}
        self.query_path = self.root / "query.json"
        self.write_json("query.json", self.query)

    def write_json(self, name, value):
        (self.root / name).write_text(json.dumps(value, indent=2) + "\n")

    def report(self):
        self.write_json("query.json", self.query)
        return inspect(self.query_path)

    def run_cli(self, output, check=True):
        self.write_json("query.json", self.query)
        return subprocess.run([sys.executable, str(SCRIPTS / "inspect_object_geometry.py"), "--query", str(self.query_path),
                               "--output", str(output)], check=check, capture_output=True, text=True)

    def test_cli_serializes_multiview_report_and_refuses_output_overwrite(self):
        output = self.root / "report.json"
        first = self.run_cli(output)
        self.assertIn("Saved geometry evidence", first.stdout)
        saved = output.read_bytes()
        report = json.loads(saved)
        self.assertEqual(report["mode"], "read_only_geometry_evidence")
        self.assertEqual(report["correspondences"]["corner"]["status"], "consistent")
        self.assertEqual(report["units"], "meters")
        self.assertEqual(len(report["provenance"]["sources"]), 2)
        second = self.run_cli(output, check=False)
        self.assertNotEqual(second.returncode, 0)
        self.assertIn("FileExistsError", second.stderr)
        self.assertEqual(output.read_bytes(), saved)

    def test_non_axis_cameras_and_explicit_scene_transform_match_labeled_point(self):
        report = self.report()
        for selection in ["a_keys", "b_keys"]:
            point = report["selections"][selection]["keypoints"]["corner"]
            self.assertEqual(point["status"], "ok")
            np.testing.assert_allclose(point["point_scene_m"], [-1.93, -.91, 2.9], atol=1e-12)
        correspondence = report["correspondences"]["corner"]
        self.assertEqual(correspondence["status"], "consistent")
        self.assertLess(correspondence["maximum_pairwise_distance_m"], 1e-12)
        relation = report["relations"]["width"]
        np.testing.assert_allclose(relation["delta_scene_xyz_m"], [.4, 0, 0], atol=1e-12)
        self.assertAlmostEqual(relation["distance_m"], .4)

    def test_deliberate_wrong_correspondence_is_inconsistent(self):
        self.query["correspondences"][0]["points"][1] = ["b_keys", "wrong"]
        correspondence = self.report()["correspondences"]["corner"]
        self.assertEqual(correspondence["status"], "inconsistent")
        self.assertAlmostEqual(correspondence["maximum_pairwise_distance_m"], .2)

    def test_byte_disagreement_between_selected_and_reference_cameras_is_rejected(self):
        reference_camera = self.reference / "cameras.json"
        reference_camera.write_bytes(reference_camera.read_bytes() + b"\n")
        with self.assertRaisesRegex(ValueError, "cameras.json.*match"):
            self.report()

    def test_non_camera_z_render_info_is_rejected(self):
        self.write_json("reference/render_info.json", {"depth": "Euclidean range, meters"})
        with self.assertRaisesRegex(ValueError, "camera-space Z"):
            self.report()

    def test_depth_resolution_mismatch_is_rejected(self):
        np.save(self.reference / "a.depth.npy", np.ones((23, 24)))
        with self.assertRaisesRegex(ValueError, "resolution"):
            self.report()

    def test_grayscale_alpha_is_rejected_instead_of_becoming_full_coverage(self):
        np.save(self.reference / "a.alpha.npy", np.full((24, 24), 255, dtype=np.uint8))
        with self.assertRaisesRegex(ValueError, "coverage fractions"):
            self.report()

    def test_integral_float_roi_has_the_same_sampling_as_integer_roi(self):
        self.query["selections"] = [{"id": "roi", "view": "a", "roi_xyxy": [4., 4., 20., 20.], "fit_plane": True}]
        self.query["correspondences"], self.query["relations"] = [], []
        floating = self.report()["selections"]["roi"]
        self.query["selections"][0]["roi_xyxy"] = [4, 4, 20, 20]
        integer = self.report()["selections"]["roi"]
        self.assertEqual(floating["valid_pixel_count"], 256)
        self.assertEqual(floating["plane"]["status"], "ok")
        np.testing.assert_allclose(floating["geometry"]["visible_obb_size_xyz_m"], integer["geometry"]["visible_obb_size_xyz_m"])

    def test_manifest_position_cannot_substitute_for_bbox_center(self):
        self.write_json("manifest.json", {"objects": [{"id": "cabinet", "position": [-1.78, -.76, 3.05],
                                                       "size_xyz_m": [1.6, 1.6, .3], "yaw_deg": 0}]})
        self.query["box_checks"] = [{"id": "candidate", "scene_object_id": "cabinet", "views": ["a"]}]
        output = self.root / "invalid_report.json"
        result = self.run_cli(output, check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("bbox_center", result.stderr)
        self.assertFalse(output.exists())

    def test_png_npy_masks_and_roi_front_plane_only_report_partial_thickness(self):
        mask = np.zeros((24, 24), dtype=np.uint8)
        mask[4:20, 4:20] = 255
        Image.fromarray(mask).save(self.root / "front.png")
        np.save(self.root / "front.npy", mask.astype(bool))
        self.query["selections"] = [{"id": "png", "view": "a", "mask": "front.png", "fit_plane": True},
                                    {"id": "npy", "view": "a", "mask": "front.npy", "fit_plane": True},
                                    {"id": "roi", "view": "a", "roi_xyxy": [4, 4, 20, 20], "fit_plane": True}]
        self.query["correspondences"], self.query["relations"] = [], []
        self.query["groups"] = [{"id": "front", "selections": ["png", "npy", "roi"], "fit_plane": True,
                                  "scene_object_id": "cabinet"}]
        output = self.root / "surfaces.json"
        self.run_cli(output)
        report = json.loads(output.read_text())
        for name in ["png", "npy", "roi"]:
            selection = report["selections"][name]
            self.assertEqual(selection["status"], "ok")
            self.assertEqual(selection["valid_pixel_count"], 256)
            self.assertEqual(selection["plane"]["status"], "ok")
            geometry = selection["geometry"]
            self.assertTrue(geometry["partial_geometry"])
            self.assertFalse(geometry["complete_object_dimensions_confirmed"])
            self.assertAlmostEqual(geometry["visible_obb_size_xyz_m"][2], 0., places=12)
        front = report["groups"]["front"]
        self.assertEqual(front["plane"]["status"], "ok")
        comparison = front["candidate_comparison"]
        self.assertAlmostEqual(comparison["observed_span_in_box_axes_m"][2], 0., places=12)
        self.assertAlmostEqual(comparison["configured_size_xyz_m"][2], .3)
        self.assertEqual(front["association"], "user_asserted_not_automatically_verified")

    def test_low_alpha_and_depth_boundary_keypoints_do_not_get_fallback_positions(self):
        alpha = np.ones((24, 24))
        alpha[10, 10] = .94
        np.save(self.reference / "a.alpha.npy", alpha)
        depth = np.full((24, 24), 2.)
        depth[10, 14] = 2.3
        np.save(self.reference / "a.depth.npy", depth)
        report = self.report()
        keypoints = report["selections"]["a_keys"]["keypoints"]
        self.assertEqual(keypoints["corner"]["status"], "insufficient_depth")
        self.assertEqual(keypoints["right"]["status"], "unstable_depth")
        self.assertIsNone(keypoints["corner"]["point_scene_m"])
        self.assertIsNone(keypoints["right"]["point_scene_m"])
        self.assertEqual(report["relations"]["width"]["status"], "insufficient_depth")
        self.assertEqual(report["correspondences"]["corner"]["status"], "insufficient_depth")

    def test_patch_median_cannot_replace_disagreeing_center_even_below_spread_limit(self):
        depth = np.full((24, 24), 2.)
        depth[10, 10] = 2.04
        np.save(self.reference / "a.depth.npy", depth)
        point = self.report()["selections"]["a_keys"]["keypoints"]["corner"]
        self.assertEqual(point["status"], "unstable_depth")
        self.assertAlmostEqual(point["central_camera_z_m"], 2.04)
        self.assertAlmostEqual(point["median_minus_center_m"], -.04)
        self.assertLess(point["depth_patch_spread_m"], .05)
        self.assertIsNone(point["point_scene_m"])
        self.query["parameters"]["patch_radius_px"] = 0
        point = self.report()["selections"]["a_keys"]["keypoints"]["corner"]
        self.assertEqual(point["status"], "ok")
        self.assertEqual(point["patch_pixel_count"], 1)
        self.assertAlmostEqual(point["camera_z_m"], 2.04)
        self.assertAlmostEqual(point["central_camera_z_m"], 2.04)
        self.assertAlmostEqual(point["median_minus_center_m"], 0.)
        np.testing.assert_allclose(point["point_scene_m"], [-1.933, -.913, 2.94], atol=1e-12)

    def test_32_of_400_roi_pixels_are_low_support_and_excluded_from_group_inference(self):
        alpha = np.zeros((24, 24))
        alpha[np.ix_([3, 8, 13, 18], [3, 5, 7, 9, 11, 13, 15, 17])] = 1.
        np.save(self.reference / "a.alpha.npy", alpha)
        self.query["selections"] = [{"id": "sparse", "view": "a", "roi_xyxy": [2, 2, 22, 22], "fit_plane": True}]
        self.query["correspondences"], self.query["relations"] = [], []
        self.query["groups"] = [{"id": "front", "selections": ["sparse"], "fit_plane": True, "scene_object_id": "cabinet"}]
        report = self.report()
        selection = report["selections"]["sparse"]
        self.assertEqual(selection["selected_pixel_count"], 400)
        self.assertEqual(selection["valid_pixel_count"], 32)
        self.assertAlmostEqual(selection["valid_fraction"], .08)
        self.assertEqual(selection["status"], "low_support")
        front = report["groups"]["front"]
        self.assertEqual(front["geometry"]["point_count"], 0)
        self.assertEqual(front["geometry"]["status"], "insufficient_points")
        self.assertEqual(front["plane"]["status"], "insufficient_points")
        self.assertEqual(front["candidate_comparison"]["status"], "insufficient_points")

    def test_volume_behind_evidence_and_foreground_occlusion_remain_distinct(self):
        np.save(self.reference / "a.depth.npy", np.full((24, 24), 4.))
        np.save(self.reference / "b.depth.npy", np.ones((24, 24)))
        self.query["selections"], self.query["relations"], self.query["correspondences"] = [], [], []
        self.query["box_checks"] = [{"id": "candidate", "scene_object_id": "cabinet", "views": ["a", "b"]}]
        output = self.root / "volume.json"
        self.run_cli(output)
        report = json.loads(output.read_text())
        check = report["box_checks"]["candidate"]
        views = {view["view"]: view for view in check["views"]}
        self.assertEqual(views["a"]["status"], "depth_contradicts_candidate_volume")
        self.assertEqual(views["b"]["status"], "foreground_occluded")
        for name, category in [("a", "behind"), ("b", "foreground")]:
            view = views[name]
            self.assertGreaterEqual(view["valid_ray_count"], 32)
            self.assertAlmostEqual(view["valid_fraction"], 1.)
            self.assertEqual(view["counts"][category], view["valid_ray_count"])
        self.assertTrue(check["view_status_disagreement"])
        self.assertTrue(check["review_required"])
        self.assertTrue(any("not automatic absence" in text for text in report["limitations"]))

    def test_in_volume_depth_is_compatible_evidence_and_still_requires_review(self):
        self.query["box_checks"] = [{"id": "candidate", "scene_object_id": "cabinet", "views": ["a"]}]
        check = self.report()["box_checks"]["candidate"]
        view = check["views"][0]
        self.assertEqual(view["status"], "depth_compatible_with_candidate_volume")
        self.assertEqual(view["counts"]["in_volume"], view["valid_ray_count"])
        self.assertTrue(check["review_required"])


if __name__ == "__main__":
    unittest.main()
