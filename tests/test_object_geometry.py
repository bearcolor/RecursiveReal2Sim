"""Analytic geometry fixtures; no scene assets, images or simulator required."""

from pathlib import Path
import sys
import unittest
import warnings

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/reconstruct-ply-scene/scripts"))
from inspect_object_geometry import classify_box_depth, compare_points_to_box, fit_plane, ray_box_intersections
from inspect_object_geometry import rigid_transform, runtime_neighbors, scene_box, unproject


ROTATION = np.array([[.36, -.48, .8], [.8, .6, 0], [-.48, .64, .6]])


class UnprojectionTests(unittest.TestCase):
    def test_pixel_centers_camera_z_and_non_axis_scene_transform(self):
        intrinsics = np.array([[2., 0, 1.5], [0, 4., .5], [0, 0, 1.]])
        pose = np.eye(4)
        pose[:3, :3], pose[:3, 3] = ROTATION, [3, -2, 4]
        points = unproject(np.array([[1, 0], [3, 2], [0, 4]]), np.array([2., 2., 3.]), intrinsics, pose)
        np.testing.assert_allclose(points, [[4.6, -2., 5.2], [4.84, .2, 4.88], [3.42, -1.4, 8.44]], atol=1e-12)

    def test_oblique_rays_preserve_depth_parameter_instead_of_euclidean_range(self):
        point = unproject(np.array([[1, 0]]), np.array([2.]), np.eye(3), np.eye(4))[0]
        np.testing.assert_allclose(point, [3., 1., 2.])
        self.assertGreater(np.linalg.norm(point), 2.)
        directions = np.array([[1.5, .5, 1.], [3., 1., 2.]])
        near, far, hit = ray_box_intersections(np.zeros(3), directions, np.array([3., 1., 2.]), [.6, .2, .4], np.eye(3))
        np.testing.assert_allclose(near, [1.8, .9], atol=1e-12)
        np.testing.assert_allclose(far, [2.2, 1.1], atol=1e-12)
        np.testing.assert_array_equal(hit, [True, True])
        masks = classify_box_depth(np.array([2., 1.]), np.ones(2), near, far, hit)
        np.testing.assert_array_equal(masks["in_volume"], [True, True])

    def test_empty_selection(self):
        points = unproject(np.empty((0, 2), dtype=int), np.empty(0), np.eye(3), np.eye(4))
        self.assertEqual(points.shape, (0, 3))


class RigidTransformTests(unittest.TestCase):
    def test_proper_rotation_and_translation_are_preserved(self):
        pose = np.eye(4)
        pose[:3, :3], pose[:3, 3] = ROTATION, [5., -7., 2.]
        np.testing.assert_allclose(rigid_transform(pose.tolist(), "camera"), pose, atol=1e-12)

    def test_scale_shear_reflection_and_invalid_homogeneous_rows_are_rejected(self):
        scaled, sheared, reflected, perspective, nonfinite = [np.eye(4) for _ in range(5)]
        scaled[0, 0] = 2.
        sheared[0, 1] = .2
        reflected[0, 0] = -1.
        perspective[3, 2] = .1
        nonfinite[0, 3] = np.nan
        for pose in [scaled, sheared, reflected, perspective, nonfinite, np.eye(3)]:
            with self.subTest(pose=pose.tolist()), self.assertRaises(ValueError):
                rigid_transform(pose, "camera")


class RayBoxTests(unittest.TestCase):
    def test_empty_ray_batch(self):
        near, far, hit = ray_box_intersections(np.zeros(3), np.empty((0, 3)), np.zeros(3), [2., 2., 2.], np.eye(3))
        self.assertEqual(near.shape, (0,))
        self.assertEqual(far.shape, (0,))
        self.assertEqual(hit.shape, (0,))
        self.assertEqual(hit.dtype, np.dtype(bool))

    def test_parallel_rays_on_face_and_outside_slab_have_no_warnings_or_nan(self):
        directions = np.array([[0., 1., 0.], [0., -1., 0.], [0., 0., 1.], [1., 0., 0.]])
        with warnings.catch_warnings():
            warnings.simplefilter("error", RuntimeWarning)
            near, far, hit = ray_box_intersections([1., -3., 0.], directions, np.zeros(3), [2., 2., 2.], np.eye(3))
            outside_near, outside_far, outside_hit = ray_box_intersections(
                [1.001, -3., 0.], directions[:1], np.zeros(3), [2., 2., 2.], np.eye(3))
        np.testing.assert_array_equal(hit, [True, False, False, False])
        self.assertAlmostEqual(near[0], 2.)
        self.assertAlmostEqual(far[0], 4.)
        self.assertFalse(outside_hit[0])
        for values in [near, far, outside_near, outside_far]:
            self.assertFalse(np.isnan(values).any())

    def test_rotated_asymmetric_box_keeps_non_unit_ray_parameter(self):
        center = np.array([2., 3., 4.])
        origin = center + ROTATION @ np.array([-4., .5, .25])
        directions = np.array([[2., 0, 0], [2., .2, 0], [0, 0, 1.], [-1., 0, 0]]) @ ROTATION.T
        near, far, hit = ray_box_intersections(origin, directions, center, [2., 4., 6.], ROTATION)
        np.testing.assert_array_equal(hit, [True, True, False, False])
        np.testing.assert_allclose(near[:2], [1.5, 1.5], atol=1e-12)
        np.testing.assert_allclose(far[:2], [2.5, 2.5], atol=1e-12)

    def test_camera_inside_rotated_box_clips_entry_to_zero(self):
        center = np.array([2., 3., 4.])
        directions = np.array([[1., 0, 0], [0, 2., 0], [0, 0, .5], [-1., -1., 0]]) @ ROTATION.T
        near, far, hit = ray_box_intersections(center, directions, center, [2., 4., 6.], ROTATION)
        np.testing.assert_array_equal(hit, [True] * 4)
        np.testing.assert_allclose(near, np.zeros(4), atol=1e-12)
        np.testing.assert_allclose(far, [1., 1., 6., 1.], atol=1e-12)

    def test_tangent_and_backward_intervals_do_not_count_as_hits(self):
        directions = np.array([[1., 1., 0], [-1., 0, 0], [1., 0, 0]])
        near, far, hit = ray_box_intersections([-2., 0, 0], directions, np.zeros(3), [2., 2., 2.], np.eye(3))
        np.testing.assert_array_equal(hit, [False, False, True])
        self.assertAlmostEqual(near[2], 1.)
        self.assertAlmostEqual(far[2], 3.)


class PlaneFitTests(unittest.TestCase):
    def test_exactly_32_well_spread_points_are_sufficient(self):
        x, y = np.meshgrid(np.linspace(-.4, .4, 8), np.linspace(-.3, .3, 4))
        points = np.column_stack([x.ravel(), y.ravel(), np.zeros(x.size)])
        self.assertEqual(fit_plane(points)["status"], "ok")

    def test_rotated_translated_plane_normal_has_explicit_sign_ambiguity(self):
        x, y = np.meshgrid(np.linspace(-.4, .4, 8), np.linspace(-.3, .3, 8))
        local = np.column_stack([x.ravel(), y.ravel(), np.zeros(x.size)])
        report = fit_plane(local @ ROTATION.T + [3., -2., 4.])
        self.assertEqual(report["status"], "ok")
        self.assertTrue(report["normal_sign_ambiguous"])
        normal = np.asarray(report["normal_scene"])
        self.assertAlmostEqual(np.linalg.norm(normal), 1.)
        self.assertAlmostEqual(abs(normal @ ROTATION[:, 2]), 1.)
        self.assertLess(report["rms_m"], 1e-12)
        self.assertLess(report["p95_m"], 1e-12)

    def test_known_small_noise_reports_metric_residuals(self):
        x, y = np.meshgrid(np.linspace(-.4, .4, 8), np.linspace(-.3, .3, 8))
        row, col = np.indices(x.shape)
        noise = .003 * (-1.) ** (row + col)
        points = np.column_stack([x.ravel(), y.ravel(), noise.ravel()]) @ ROTATION.T + [3., -2., 4.]
        report = fit_plane(points)
        self.assertEqual(report["status"], "ok")
        self.assertAlmostEqual(report["rms_m"], .003, places=10)
        self.assertAlmostEqual(report["p95_m"], .003, places=10)
        self.assertAlmostEqual(abs(np.asarray(report["normal_scene"]) @ ROTATION[:, 2]), 1., places=10)
        eigenvalues = np.asarray(report["eigenvalues_m2"])
        self.assertEqual(eigenvalues.shape, (3,))
        self.assertTrue(np.isfinite(eigenvalues).all())
        self.assertTrue((eigenvalues >= 0).all())

    def test_fewer_than_32_points_are_insufficient(self):
        for count in [0, 3, 31]:
            with self.subTest(count=count):
                self.assertEqual(fit_plane(np.zeros((count, 3)))["status"], "insufficient_points")

    def test_line_coincident_points_and_too_narrow_patch_are_degenerate(self):
        line = np.column_stack([np.linspace(-1., 1., 64), np.zeros(64), np.zeros(64)])
        x, y = np.meshgrid(np.linspace(-1., 1., 8), np.linspace(-.001, .001, 8))
        narrow = np.column_stack([x.ravel(), y.ravel(), np.zeros(x.size)])
        for local in [line, np.zeros((64, 3)), narrow]:
            with self.subTest(spread=np.ptp(local, axis=0).tolist()):
                report = fit_plane(local @ ROTATION.T + [3., -2., 4.])
                self.assertEqual(report["status"], "degenerate")
                self.assertTrue(np.isfinite(report["rms_m"]))
                self.assertTrue(np.isfinite(report["p95_m"]))

    def test_curved_surface_is_nonplanar(self):
        x, y = np.meshgrid(np.linspace(-.6, .6, 11), np.linspace(-.6, .6, 11))
        local = np.column_stack([x.ravel(), y.ravel(), (.6 * (x * x + y * y)).ravel()])
        report = fit_plane(local @ ROTATION.T + [3., -2., 4.])
        self.assertEqual(report["status"], "nonplanar")
        self.assertGreater(report["rms_m"], .02)

    def test_isotropic_cloud_cannot_pass_as_plane_only_because_it_is_small(self):
        corners = np.array([[x, y, z] for x in [-1., 1.] for y in [-1., 1.] for z in [-1., 1.]])
        for scale in [.003, .08]:
            with self.subTest(scale=scale):
                report = fit_plane(np.repeat(corners * scale, 8, axis=0) + [3., -2., 4.])
                self.assertIn(report["status"], ["degenerate", "nonplanar"])
                if scale == .08:
                    self.assertEqual(report["status"], "nonplanar")


class BoxDepthClassificationTests(unittest.TestCase):
    def test_categories_are_disjoint_complete_on_hit_rays_and_exclude_misses(self):
        depth = np.array([1.5, 2., 2.5, 3.5, np.nan, 0., 2.5, 2.5, 1.95, 3.05, 2.5, -1., np.inf])
        alpha = np.ones(depth.size)
        alpha[6], alpha[10] = .94, np.nan
        hit = np.ones(depth.size, dtype=bool)
        hit[7] = False
        masks = classify_box_depth(depth, alpha, np.full(depth.size, 2.), np.full(depth.size, 3.), hit)
        expected = {"foreground": [0], "in_volume": [1, 2, 8, 9], "behind": [3], "invalid": [4, 5, 6, 10, 11, 12]}
        self.assertEqual(set(masks), set(expected))
        for name, indices in expected.items():
            with self.subTest(name=name):
                self.assertEqual(masks[name].dtype, np.dtype(bool))
                np.testing.assert_array_equal(np.flatnonzero(masks[name]), indices)
        np.testing.assert_array_equal(sum(mask.astype(int) for mask in masks.values()), hit.astype(int))

    def test_interval_faces_and_alpha_threshold_are_included(self):
        depth = np.array([2., 3., 1.99, 3.01])
        masks = classify_box_depth(depth, np.full(4, .95), np.full(4, 2.), np.full(4, 3.), np.ones(4, bool), tolerance_m=0.)
        np.testing.assert_array_equal(masks["in_volume"], [True, True, False, False])
        np.testing.assert_array_equal(masks["foreground"], [False, False, True, False])
        np.testing.assert_array_equal(masks["behind"], [False, False, False, True])
        self.assertFalse(masks["invalid"].any())


class CandidateComparisonTests(unittest.TestCase):
    def test_quaternion_overrides_yaw_and_dimensions_remain_in_local_axes(self):
        item = {"id": "cabinet", "bbox_center": [10., 20., 30.], "size_xyz_m": [2., 4., 6.], "yaw_deg": 25.,
                "orientation_xyzw": [np.sqrt(.5), 0, 0, np.sqrt(.5)]}
        center, size, rotation = scene_box(item)
        np.testing.assert_allclose(rotation, [[1., 0, 0], [0, 0, -1.], [0, 1., 0]], atol=1e-12)
        points = np.array([[10., 20., 30.], [10., 16., 30.]])
        report = compare_points_to_box(points, item)
        self.assertAlmostEqual(report["inside_fraction"], .5)
        np.testing.assert_allclose(report["observed_span_in_box_axes_m"], [0, 0, 4.], atol=1e-12)
        np.testing.assert_allclose(report["signed_distance_to_box_p10_p50_p90_m"], [-.8, 0, .8], atol=1e-12)

    def test_runtime_neighbor_distance_uses_scene_frame_and_does_not_assert_identity(self):
        points = np.array([[3., 4., 5.], [3., 4.1, 5.]])
        items = [{"id": "far", "aabb_min": [6., 3., 4.], "aabb_max": [7., 5., 6.]},
                 {"id": "overlap", "aabb_min": [2., 3., 4.], "aabb_max": [4., 5., 6.]}]
        report = runtime_neighbors(points, items)
        self.assertEqual([item["id"] for item in report], ["overlap", "far"])
        self.assertAlmostEqual(report[0]["point_fraction_inside"], 1.)
        self.assertAlmostEqual(report[1]["median_distance_to_aabb_m"], 3.)


if __name__ == "__main__":
    unittest.main()
