"""Geometry and checkpoint integrity checks; SAM3 inference is exercised separately on the real scene."""

import json
from pathlib import Path
import sys
import tempfile
import unittest

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/reconstruct-ply-scene/scripts"))
from checkpoint_parts import pack, restore
from segment_ply_views import annotated_pair, associate, lift_mask, visible_geometry


class SegmentationGeometryTests(unittest.TestCase):
    def test_camera_z_unprojection_and_world_transform(self):
        mask = np.ones((14, 14), dtype=bool)
        depth = np.full(mask.shape, 2.0)
        intrinsics = np.array([[10., 0, 7], [0, 10, 7], [0, 0, 1]])
        pose = np.array([[0., -1, 0, 10], [1, 0, 0, 20], [0, 0, 1, 5], [0, 0, 0, 1]])
        points = lift_mask(mask, depth, np.ones(mask.shape), intrinsics, pose)
        self.assertEqual(points.shape, (100, 3))
        np.testing.assert_allclose(points.min(0), [9.1, 19.1, 7], atol=1e-5)
        np.testing.assert_allclose(points.max(0), [10.9, 20.9, 7], atol=1e-5)
        self.assertEqual(len(lift_mask(mask, depth, np.zeros(mask.shape), intrinsics, pose)), 0)
        depth[:] = np.nan
        self.assertEqual(len(lift_mask(mask, depth, np.ones(mask.shape), intrinsics, pose)), 0)

    def test_association_preserves_instances_categories_and_view_conflicts(self):
        cloud = np.array([[x, y, 1.] for x in np.linspace(0, 1, 10) for y in np.linspace(0, 1, 10)])
        observations = [{"id": str(i), "category": category, "view_id": view} for i, (category, view) in enumerate(
            [("bed", "a"), ("bed", "b"), ("bed", "a"), ("cabinet", "c"), ("bed", "c"), ("bed", "d")])]
        clouds = [cloud, cloud + [.01, 0, 0], cloud + [.02, 0, 0], cloud, cloud + [4, 0, 0], np.empty((0, 3))]
        groups, conflicts = associate(observations, clouds)
        self.assertEqual(sorted(map(len, groups)), [1, 1, 1, 1, 2])
        self.assertTrue(conflicts)
        for group in groups:
            self.assertEqual(len({observations[i]["view_id"] for i in group}), len(group))
            self.assertEqual(len({observations[i]["category"] for i in group}), 1)
        self.assertIn([4], groups)
        self.assertIn([5], groups)

    def test_visible_bounds_do_not_claim_complete_dimensions(self):
        points = np.array([[x, y, z] for x in [0., 1., 2.] for y in [0., .2] for z in [0., 1.]])
        geometry = visible_geometry(points)
        self.assertTrue(geometry["partial_geometry"])
        self.assertEqual(geometry["yaw_ambiguity_deg"], 180)
        np.testing.assert_allclose(geometry["visible_obb_size_xyz_m"], [2., .2, 1.])

    def test_annotations_cannot_spill_into_omnigibson_image(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            reference = np.full((40, 80, 3), 120, dtype=np.uint8)
            candidate = np.full((40, 80, 3), 210, dtype=np.uint8)
            Image.fromarray(reference).save(root / "view_000.png")
            Image.fromarray(candidate).save(root / "candidate.png")
            mask = np.zeros((40, 80), dtype=bool)
            mask[10:30, 60:] = True
            detection = {"object_id": "bed_000_long_label", "box_xyxy": [60, 10, 80, 30], "score": .9}
            annotated_pair(root / "view_000.png", root / "candidate.png", [(detection, mask)], root / "pair.png")
            pair = np.asarray(Image.open(root / "pair.png"))
            self.assertEqual(pair.shape, (68, 160, 3))
            np.testing.assert_array_equal(pair[28:, 80:], candidate)
            np.testing.assert_array_equal(pair[28:, :40], reference[:, :40])
            self.assertFalse(np.array_equal(pair[28:, :80], reference))


class CheckpointTests(unittest.TestCase):
    def test_lossless_parts_and_corruption_rejection(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source.pt"
            source.write_bytes(bytes(range(256)) * 3)
            manifest = pack(source, root / "parts", part_bytes=100)
            self.assertEqual(len(manifest["parts"]), 8)
            result = restore(root / "parts/manifest.json", root / "restored.pt")
            self.assertEqual((root / "restored.pt").read_bytes(), source.read_bytes())
            self.assertEqual(result["sha256"], manifest["sha256"])
            with self.assertRaises(FileExistsError):
                restore(root / "parts/manifest.json", root / "restored.pt")
            part = root / "parts" / manifest["parts"][0]["file"]
            part.write_bytes(b"X" * 100)
            with self.assertRaisesRegex(ValueError, "part checksum mismatch"):
                restore(root / "parts/manifest.json", root / "corrupt.pt")
            self.assertFalse((root / "corrupt.pt").exists())


if __name__ == "__main__":
    unittest.main()
