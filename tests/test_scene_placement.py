"""Geometry regressions: empty cavities, containment, tolerance, rotation and safe settling decisions."""

import itertools
from pathlib import Path
import sys
import unittest

import numpy as np
from scipy.spatial.transform import Rotation

from ply_scene_reconstructor.check_scene_placement import check_snapshot, convex, convex_contact
from ply_scene_reconstructor.settle_scene import pose_change, supported, validate_query, within_limits


def box(center, size, yaw=0):
    vertices = np.array(list(itertools.product([-.5, .5], repeat=3))) * size
    return Rotation.from_euler("z", yaw, degrees=True).apply(vertices) + center


def snapshot(objects):
    return {"schema_version": 1, "units": "meters", "up_axis": "Z", "objects": [
        {"id": name, "pieces": [{"id": f"{name}_{i}", "vertices_world_m": vertices.tolist()} for i, vertices in enumerate(pieces)]}
        for name, pieces in objects.items()]}


class CollisionTests(unittest.TestCase):
    def test_touching_and_small_numerical_penetration_are_not_failures(self):
        for z in (1., .999, 1.001):
            report = check_snapshot(snapshot({"floor": [box([0, 0, 0], [4, 4, 1])], "prop": [box([0, 0, z], [1, 1, 1])]}))
            self.assertTrue(report["collision_proxy_check_pass"])
            self.assertTrue(supported(report, "prop", "floor"))

    def test_solid_containment_has_escape_depth_not_small_interval_overlap(self):
        result = convex_contact(convex(box([0, 0, 0], [1, 1, 1])), convex(box([0, 0, 0], [4, 4, 4])), .003)
        self.assertAlmostEqual(result["signed_depth_m"], 2.5)

    def test_obb_narrow_phase_rejects_aabb_false_positive(self):
        offset = Rotation.from_euler("z", 45, degrees=True).apply([0, .3, 0])
        report = check_snapshot(snapshot({"a": [box([0, 0, 0], [3, .1, 1], 45)], "b": [box(offset, [3, .1, 1], 45)]}))
        self.assertEqual(report["broad_phase_pairs"], 1)
        self.assertEqual(report["pairs"], [])

    def test_empty_compound_cavity_is_free_but_side_wall_is_solid(self):
        shelf = [box([-.6, 0, 0], [.1, 1, 1]), box([.6, 0, 0], [.1, 1, 1]), box([0, 0, -.55], [1.3, 1, .1])]
        free = check_snapshot(snapshot({"cabinet": shelf, "inside": [box([0, 0, 0], [.4, .4, .4])]}))
        self.assertTrue(free["collision_proxy_check_pass"])
        self.assertEqual(free["pairs"], [])
        hit = check_snapshot(snapshot({"cabinet": shelf, "inside": [box([.5, 0, 0], [.4, .4, .4])]}))
        self.assertFalse(hit["collision_proxy_check_pass"])
        self.assertAlmostEqual(hit["pairs"][0]["max_piece_penetration_m"], .15)

    def test_depth_is_rotation_invariant_and_mtd_separates_convex_pair(self):
        rotation = Rotation.from_euler("xyz", [24, 31, 17], degrees=True)
        a, b = rotation.apply(box([0, 0, 0], [1, 2, 3])), rotation.apply(box([.8, 0, 0], [1, 2, 3]))
        hit = convex_contact(convex(a), convex(b), .003)
        self.assertAlmostEqual(hit["signed_depth_m"], .2)
        translated = a + np.array(hit["move_first_out_direction"]) * .21
        self.assertIsNone(convex_contact(convex(translated), convex(b), .003))

    def test_unsupported_geometry_never_passes_empty_scene_or_partial_coverage(self):
        data = snapshot({"unsupported": []})
        self.assertFalse(check_snapshot(data)["collision_proxy_check_pass"])
        data = snapshot({"partial": [box([0, 0, 0], [1, 1, 1])]})
        data["coverage_issues"] = [{"reason": "sdf unsupported"}]
        self.assertFalse(check_snapshot(data)["collision_proxy_check_pass"])
        with self.assertRaises(ValueError):
            check_snapshot(snapshot({}))

    def test_exclusions_require_named_pairs_and_evidence(self):
        data = snapshot({"a": [box([0, 0, 0], [1, 1, 1])], "b": [box([0, 0, 0], [1, 1, 1])]})
        report = check_snapshot(data, exclusions=[{"objects": ["a", "b"], "reason": "documented architectural seam"}])
        self.assertTrue(report["collision_proxy_check_pass"])
        self.assertEqual(len(report["excluded_pairs"]), 1)
        with self.assertRaises(ValueError):
            check_snapshot(data, exclusions=[{"objects": ["a", "missing"], "reason": ""}])

    def test_coplanar_piece_fails_coverage_without_hiding_valid_piece_contacts(self):
        flat = box([0, 0, 0], [1, 1, 0])
        data = snapshot({"tray": [flat, box([0, 0, 0], [1, 1, 1])],
                         "prop": [box([.8, 0, 0], [1, 1, 1])]})
        report = check_snapshot(data)
        self.assertFalse(report["collision_proxy_check_pass"])
        self.assertEqual(len(report["coverage_issues"]), 1)
        self.assertEqual(report["coverage_issues"][0]["piece"], "tray_0")
        self.assertEqual(report["coverage_issues"][0]["reason"], "convex_hull_construction_failed")
        self.assertEqual(report["pairs"][0]["status"], "penetrating")
        self.assertAlmostEqual(report["pairs"][0]["max_piece_penetration_m"], .2)

    def test_only_degenerate_pieces_cannot_pass_or_crash(self):
        for vertices in (box([0, 0, 0], [1, 1, 0]), np.zeros((3, 3))):
            report = check_snapshot(snapshot({"flat": [vertices], "solid": [box([4, 0, 0], [1, 1, 1])]}))
            self.assertFalse(report["collision_proxy_check_pass"])
            self.assertFalse(report["full_scene_physics_pass"])
            self.assertEqual(len(report["coverage_issues"]), 1)
            self.assertEqual(report["pairs"], [])

    def test_malformed_coordinates_still_raise(self):
        with self.assertRaises(ValueError):
            check_snapshot(snapshot({"invalid": [np.array([[0, 0, np.nan]])]}))


class SettlingTests(unittest.TestCase):
    def test_lateral_contact_is_not_a_support(self):
        report = check_snapshot(snapshot({"a": [box([0, 0, 0], [1, 1, 1])], "wall": [box([1, 0, 0], [1, 1, 1])]}))
        self.assertFalse(supported(report, "a", "wall"))

    def test_pose_limits_catch_falling_off_and_tipping(self):
        before = {"position": [0, 0, 1], "orientation_xyzw": [0, 0, 0, 1]}
        after = {"position": [0, .3, .9], "orientation_xyzw": Rotation.from_euler("x", 40, degrees=True).as_quat()}
        change = pose_change(before, after)
        self.assertAlmostEqual(change["rotation_deg"], 40)
        self.assertFalse(within_limits(change, {"max_drop_m": .2, "max_horizontal_m": .05, "max_rotation_deg": 10}))
        after = {"position": [0, 0, .9], "orientation_xyzw": [0, 0, 0, -1]}
        self.assertEqual(pose_change(before, after)["rotation_deg"], 0)

    def test_query_requires_bounded_preview_and_support(self):
        query = {"schema_version": 1, "objects": [{"id": "cup", "support_id": "desk", "max_drop_m": .1,
                                                   "max_horizontal_m": .03, "max_rotation_deg": 10}]}
        self.assertEqual(validate_query(query)["max_seconds"], 3)
        query["settings"] = {"max_seconds": 10000}
        with self.assertRaises(ValueError):
            validate_query(query)


if __name__ == "__main__":
    unittest.main()
