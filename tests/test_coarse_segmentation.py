"""Model-free 3D proposals: planar retention, instance candidates, color boundaries and original vertex mapping."""

import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import numpy as np
from plyfile import PlyData, PlyElement

SCRIPTS = Path(__file__).resolve().parents[1] / "skills/reconstruct-ply-scene/scripts"
sys.path.insert(0, str(SCRIPTS))
from coarse_segment_ply import build, estimate_normals, parameters_from, read_colors, segment_geometry, voxelize


def sphere(center):
    theta, phi = np.meshgrid(np.linspace(0, 2 * np.pi, 40, endpoint=False), np.linspace(.08, np.pi - .08, 24))
    return np.asarray(center) + .12 * np.column_stack((np.sin(phi).ravel() * np.cos(theta).ravel(),
                                                       np.sin(phi).ravel() * np.sin(theta).ravel(), np.cos(phi).ravel()))


class CoarseSegmentationTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.frame = {"units": "meters", "up_axis": "Z", "scale_evidence": "known metric synthetic scene",
                      "world_to_scene": np.eye(4).tolist()}

    def write_ply(self, xyz, colors=None):
        dtype = [(axis, "f4") for axis in ("x", "y", "z")]
        if colors is not None:
            dtype += [(axis, "u1") for axis in ("red", "green", "blue")]
        data = np.empty(len(xyz), dtype=dtype)
        for i, axis in enumerate(("x", "y", "z")):
            data[axis] = xyz[:, i]
        if colors is not None:
            for i, axis in enumerate(("red", "green", "blue")):
                data[axis] = colors[:, i]
        path = self.root / "source.ply"
        PlyData([PlyElement.describe(data, "vertex")], text=False).write(path)
        return path

    def fixture(self):
        floor = np.array([[x, y, 0.] for x in np.linspace(-1, 1, 81) for y in np.linspace(-.5, .5, 41)])
        left, right = sphere([-.4, 0, .25]), sphere([.4, 0, .25])
        return np.concatenate((floor, left, right, [[8, 8, 8]])), [len(floor), len(left), len(right)]

    def test_floor_is_retained_and_two_objects_are_separate_without_rgb_or_cameras(self):
        points, lengths = self.fixture()
        result = segment_geometry(points, None, np.ones(len(points), dtype=bool), parameters_from({}))
        self.assertEqual([item["proposal_kind"] for item in result["groups"]].count("planar_patch"), 1)
        self.assertEqual([item["proposal_kind"] for item in result["groups"]].count("object_candidate"), 2)
        a, b, c = np.cumsum(lengths)
        labels = result["labels"]
        self.assertGreater(np.mean(labels[:a] == 1), .9)
        left = set(labels[a:b]) - {0}; right = set(labels[b:c]) - {0}
        self.assertEqual(len(left), 1); self.assertEqual(len(right), 1)
        self.assertFalse(left & right)
        self.assertEqual(labels[-1], 0)
        repeated = segment_geometry(points, None, np.ones(len(points), dtype=bool), parameters_from({}))
        np.testing.assert_array_equal(labels, repeated["labels"])

    def test_color_boundary_splits_touching_surfaces_when_planes_disabled(self):
        points = np.array([[x, y, 0.] for x in np.arange(-.2, .201, .02) for y in np.arange(-.2, .201, .02)])
        colors = np.zeros_like(points)
        red = points[:, 0] < -.001
        colors[red] = [1, 0, 0]; colors[~red] = [0, 0, 1]
        parameters = parameters_from({"max_planes": 0, "voxel_size_m": .01})
        result = segment_geometry(points, colors, np.ones(len(points), bool), parameters)
        self.assertEqual(len(result["groups"]), 2)
        self.assertFalse((set(result["labels"][red]) - {0}) & (set(result["labels"][~red]) - {0}))
        result = segment_geometry(points, colors, np.ones(len(points), bool), {**parameters, "color_distance": 0})
        self.assertEqual(len(result["groups"]), 1)

    def test_voxel_mapping_preserves_eligible_original_indices(self):
        xyz = np.array([[.001, 0, 0], [.005, 0, 0], [.1, .1, .1], [99, 0, 0]])
        centers, rgb, original, inverse = voxelize(xyz, None, np.array([True, True, True, False]), .02)
        np.testing.assert_array_equal(original, [0, 1, 2])
        self.assertEqual(inverse[0], inverse[1])
        np.testing.assert_allclose(centers[inverse[0]], [.003, 0, 0])
        self.assertIsNone(rgb)

    def test_collinear_and_sparse_points_do_not_invent_surface_normals(self):
        line = np.column_stack((np.linspace(0, 1, 100), np.zeros((100, 2))))
        _, _, valid = estimate_normals(line, parameters_from({}))
        self.assertFalse(valid.any())
        result = segment_geometry(np.array([[0., 0, 0], [1, 0, 0]]), None, np.ones(2, bool), parameters_from({}))
        self.assertFalse(result["groups"])
        np.testing.assert_array_equal(result["labels"], [0, 0])

    def test_standalone_cli_outputs_source_indices_and_partial_transformed_bounds(self):
        xyz, _ = self.fixture()
        source = self.write_ply(xyz)
        digest = hashlib.sha256(source.read_bytes()).hexdigest()
        self.frame["world_to_scene"][0][3] = 10
        query = {"ply": source.name, "frame": self.frame}
        path = self.root / "query.json"
        path.write_text(json.dumps(query))
        output = self.root / "output"
        process = subprocess.run([sys.executable, str(SCRIPTS / "coarse_segment_ply.py"), "--query", str(path), "--output", str(output)],
                                 capture_output=True, text=True)
        self.assertEqual(process.returncode, 0, process.stderr)
        report = json.loads((output / "proposals.json").read_text())
        self.assertFalse(report["model_required"])
        self.assertEqual(report["source"]["sha256"], digest)
        self.assertEqual(hashlib.sha256(source.read_bytes()).hexdigest(), digest)
        labels = np.load(output / "labels.npy")
        for item in report["candidates"]:
            indices = np.load(output / item["points"]["path"])
            np.testing.assert_array_equal(indices, np.flatnonzero(labels == item["label"]))
            self.assertEqual(item["category"], "unknown")
            self.assertTrue(item["geometry"]["partial_geometry"])
            self.assertGreater(item["geometry"]["visible_obb_center_m"][0], 8)
        with self.assertRaises(FileExistsError):
            build(argparse.Namespace(query=path, output=output))

    def test_rgb_input_and_bad_parameters(self):
        source = self.write_ply(np.array([[0., 0, 0], [1, 0, 0]]), np.array([[255, 0, 0], [0, 0, 255]]))
        colors, kind = read_colors(source, "point_cloud")
        self.assertEqual(kind, "PLY_RGB")
        np.testing.assert_array_equal(colors, [[1, 0, 0], [0, 0, 1]])
        for values in ({"voxel_size_m": 0}, {"normal_angle_deg": 100}, {"plane_trials": 4.5}, {"unknown": 4}):
            with self.assertRaises(ValueError):
                parameters_from(values)


if __name__ == "__main__":
    unittest.main()
