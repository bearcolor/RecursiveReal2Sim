"""Persistent source-vertex labels, occlusion, identity conflicts, edits and real CLI revision checks."""

import argparse
import copy
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import numpy as np
from PIL import Image
from plyfile import PlyData, PlyElement

SCRIPTS = Path(__file__).resolve().parents[1] / "skills/reconstruct-ply-scene/scripts"
sys.path.insert(0, str(SCRIPTS))
from segment_point_instances import DEFAULTS, association_candidates, build, measure, new_object, read_points, project_visible


class PointInstanceTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.camera = {"units": "meters", "up_axis": "Z", "width": 16, "height": 12, "seed": 17,
                       "intrinsics": [[8, 0, 8], [0, 8, 6], [0, 0, 1]],
                       "views": [{"id": "front", "camera_to_world_opencv": np.eye(4).tolist()}]}
        # Each point projects to a pixel center. The extra point is hidden behind another point.
        self.xyz = np.array([[(x + .5 - 8) / 4, (y + .5 - 6) / 4, 2] for y in range(12) for x in range(16)] + [[.25, .25, 4]])
        self.write_ply(self.root / "source.ply", self.xyz)
        self.save("cameras.json", self.camera)
        for directory, value in (("reference", 100), ("candidate", 200)):
            folder = self.root / directory
            folder.mkdir()
            (folder / "cameras.json").write_bytes((self.root / "cameras.json").read_bytes())
            Image.fromarray(np.full((12, 16, 3), value, dtype=np.uint8)).save(folder / "front.png")
        np.save(self.root / "reference/front.depth.npy", np.full((12, 16), 2.))
        np.save(self.root / "reference/front.alpha.npy", np.ones((12, 16)))
        self.save("reference/render_info.json", {"source": str(self.root / "source.ply"), "depth": "Expected camera-space Z, meters"})
        self.save("candidate/render_info.json", {"backend": "OmniGibson"})
        self.query = {"ply": "source.ply", "frame": {"units": "meters", "up_axis": "Z", "scale_evidence": "metric synthetic fixture",
                      "world_to_scene": np.eye(4).tolist()}, "parameters": {"mask_erode_px": 0, "association_min_points": 3},
                      "scene_manifest": "manifest.json", "sources": [{"id": "a", "cameras": "cameras.json",
                      "reference": "reference", "candidate": "candidate", "segmentation": "sam.json"}]}
        self.save("manifest.json", {"visual_prototypes": [{"id": "bucket_red", "bbox_center": [-1, 0, 2],
                  "size_xyz_m": [2, 3, .2], "yaw_deg": 0, "config": {"category": "bucket", "model": "example"}}]})
        self.sam([("left", "bucket", (0, 0, 8, 12)), ("right", "bucket", (8, 0, 16, 12))])

    def save(self, name, value):
        (self.root / name).write_text(json.dumps(value))

    def write_ply(self, path, xyz, gs=False):
        keys = ["x", "y", "z"] + (["opacity", "scale_0", "scale_1", "scale_2", "rot_0", "rot_1", "rot_2", "rot_3",
                                    "f_dc_0", "f_dc_1", "f_dc_2"] if gs else [])
        vertices = np.zeros(len(xyz), dtype=[(key, "f4") for key in keys])
        for i, key in enumerate(("x", "y", "z")):
            vertices[key] = xyz[:, i]
        if gs:
            vertices["opacity"] = 5
            for axis in range(3):
                vertices[f"scale_{axis}"] = np.log(.01)
            vertices["rot_0"] = 1
            vertices["opacity"][0] = -5
            vertices["scale_1"][1] = np.log(.5)
        PlyData([PlyElement.describe(vertices, "vertex")], text=False).write(path)

    def sam(self, observations, name="sam.json"):
        result = []
        for identifier, category, box in observations:
            mask = np.zeros((12, 16), dtype=np.uint8)
            x0, y0, x1, y1 = box
            mask[y0:y1, x0:x1] = 255
            filename = f"{Path(name).stem}_{identifier}.png"
            Image.fromarray(mask).save(self.root / filename)
            result.append({"id": identifier, "view_id": "front", "category": category, "score": .9, "mask": filename})
        self.save(name, {"camera_sha256": hashlib.sha256((self.root / "cameras.json").read_bytes()).hexdigest(), "observations": result})

    def run_build(self, query, name, edits=None):
        self.save(f"{name}.query.json", query)
        build(argparse.Namespace(query=self.root / f"{name}.query.json", output=self.root / name, edits=edits))
        return json.loads((self.root / name / "instances.json").read_text())

    def test_original_indices_visibility_and_gaussian_filters(self):
        self.write_ply(self.root / "gaussians.ply", self.xyz, gs=True)
        xyz, eligible, kind = read_points(self.root / "gaussians.ply", DEFAULTS)
        self.assertEqual(kind, "3dgs")
        self.assertEqual(np.flatnonzero(~eligible).tolist(), [0, 1])
        source = {"camera_data": self.camera, "reference": str(self.root / "reference")}
        projection = project_visible(xyz, eligible, source, self.camera["views"][0], DEFAULTS)
        np.testing.assert_array_equal(projection["indices"], np.arange(2, 192))
        alpha = np.ones((12, 16)); alpha[0, 2] = .1
        depth = np.full((12, 16), 2.); depth[0, 3] = np.nan; depth[0, 4] = 1.
        np.save(self.root / "reference/front.alpha.npy", alpha)
        np.save(self.root / "reference/front.depth.npy", depth)
        projection = project_visible(xyz, eligible, source, self.camera["views"][0], DEFAULTS)
        np.testing.assert_array_equal(projection["indices"], np.arange(5, 192))

    def test_masks_stable_across_revisions_and_conflicts_not_forced(self):
        first = self.run_build(self.query, "v1")
        self.assertEqual(first["summary"], {"active_instances": 2, "unassigned_points": 1, "contested_points": 0, "assigned_points": 192})
        label_bytes = (self.root / "v1/labels.npy").read_bytes()
        second = self.run_build({"previous": "v1/instances.json"}, "v2")
        self.assertEqual(first["next_label"], second["next_label"])
        self.assertEqual(label_bytes, (self.root / "v2/labels.npy").read_bytes())
        self.assertTrue((self.root / "v2/review/index.html").is_file())
        pair = np.asarray(Image.open(self.root / "v2/review/a/front_pair.png"))
        np.testing.assert_array_equal(pair[28:, 16:], np.full((12, 16, 3), 200))
        third = self.run_build({"previous": "v2/instances.json", "operations": [
            {"op": "add", "object_id": "instance_000001", "selection": {"point_indices": [8]}}]}, "v3")
        labels = np.load(self.root / "v3/labels.npy")
        self.assertEqual(labels[8], -1)
        self.assertEqual(third["summary"]["contested_points"], 1)
        self.assertEqual(third["objects"]["instance_000002"]["uncontested_point_count"], 95)

    def test_repeated_view_new_report_keeps_id_and_negative_edit_persists(self):
        self.run_build(self.query, "v1")
        self.run_build({"previous": "v1/instances.json", "operations": [
            {"op": "remove", "object_id": "instance_000001", "selection": {"point_indices": [0, 1]}}]}, "v2")
        self.sam([("left_again", "bucket", (0, 0, 8, 12)), ("right_again", "bucket", (8, 0, 16, 12))], "sam2.json")
        source = {**self.query["sources"][0], "id": "b", "segmentation": "sam2.json"}
        third = self.run_build({"previous": "v2/instances.json", "sources": [source]}, "v3")
        self.assertEqual(third["summary"]["active_instances"], 2)
        labels = np.load(self.root / "v3/labels.npy")
        np.testing.assert_array_equal(labels[:2], [0, 0])
        self.assertEqual(labels[2], 1)
        self.assertEqual(third["objects"]["instance_000001"]["measurement_support"]["independent_view_count"], 1)

    def test_split_merge_binding_confirmation_and_auditable_lineage(self):
        self.run_build(self.query, "v1")
        operations = [
            {"op": "split", "object_id": "instance_000001", "new_object_id": "bucket_part", "selection": {
                "source": "a", "view": "front", "box_xyxy": [0, 0, 4, 12]}},
            {"op": "merge", "object_id": "instance_000001", "sources": ["bucket_part"]},
            {"op": "bind", "object_id": "instance_000001", "scene_object_id": "bucket_red"},
            {"op": "confirm", "object_id": "instance_000001", "review_note": "Both paired views inspected; only the left bucket."}]
        second = self.run_build({"previous": "v1/instances.json", "operations": operations}, "v2")
        item = second["objects"]["instance_000001"]
        self.assertEqual(item["point_count"], 96)
        self.assertEqual(item["identity_status"], "confirmed")
        self.assertEqual(item["lineage"], [{"split_to": "bucket_part"}, {"merged_from": "bucket_part"}])
        self.assertEqual(second["objects"]["bucket_part"]["merged_into"], item["id"])
        self.assertEqual(item["scene_comparison"]["status"], "partial_surface_comparison")
        self.assertTrue(item["geometry"]["partial_geometry"])
        self.assertFalse(item["geometry"]["complete_object_dimensions_confirmed"])
        self.assertEqual(second["next_label"], 4)

    def test_point_edit_can_create_missed_object_and_cli_accepts_hash_bound_export(self):
        self.run_build(self.query, "v1")
        digest = hashlib.sha256((self.root / "v1/instances.json").read_bytes()).hexdigest()
        operations = [{"op": "create", "object_id": "brush", "category": "tool"},
                      {"op": "add", "object_id": "brush", "selection": {"source": "a", "view": "front", "point_xy": [0, 0], "radius_px": 1}}]
        self.save("edits.json", {"base_sha256": digest, "operations": operations})
        self.save("v2.query.json", {"previous": "v1/instances.json"})
        result = subprocess.run([sys.executable, str(SCRIPTS / "segment_point_instances.py"), "--query", str(self.root / "v2.query.json"),
                                 "--edits", str(self.root / "edits.json"), "--output", str(self.root / "v2")], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        second = json.loads((self.root / "v2/instances.json").read_text())
        self.assertEqual(second["objects"]["brush"]["point_count"], 3)
        self.save("edits.json", {"base_sha256": "incorrect", "operations": operations})
        with self.assertRaisesRegex(ValueError, "different base state"):
            self.run_build({"previous": "v1/instances.json"}, "stale", self.root / "edits.json")
        self.assertFalse((self.root / "stale").exists())

    def test_same_view_instances_and_ambiguous_overlap_never_auto_merge(self):
        state = {"objects": {}, "next_label": 1}
        clouds, exclusions = {}, {}
        for _ in range(2):
            obj = new_object(state, clouds, exclusions, "bucket")
            clouds[obj["id"]] = np.arange(20)
            obj["observations"] = [{"instance_view_key": "same_batch:view"}]
        p = {**DEFAULTS, "association_min_points": 3}
        self.assertEqual(association_candidates(state, clouds, np.arange(20), "bucket", "same_batch:view", p), [])
        matches = association_candidates(state, clouds, np.arange(20), "bucket", "another_batch:view", p)
        self.assertEqual(len(matches), 2)
        self.assertEqual(matches[0]["overlap"], matches[1]["overlap"])
        self.sam([("one", "bucket", (0, 0, 8, 12)), ("two", "bucket", (0, 0, 8, 12))])
        first = self.run_build(self.query, "v1")
        self.assertEqual(first["summary"]["active_instances"], 2)
        self.assertEqual(first["summary"]["contested_points"], 96)
        self.sam([("ambiguous", "bucket", (0, 0, 8, 12))], "sam2.json")
        source = {**self.query["sources"][0], "id": "b", "segmentation": "sam2.json"}
        second = self.run_build({"previous": "v1/instances.json", "sources": [source]}, "v2")
        self.assertEqual(second["summary"]["active_instances"], 3)

    def test_geometry_uses_explicit_scene_transform_and_marks_unstable_yaw(self):
        self.query["frame"]["world_to_scene"][0][3] = 10
        first = self.run_build(self.query, "v1")
        geometry = first["objects"]["instance_000001"]["geometry"]
        self.assertGreater(geometry["visible_aabb_min_m"][0], 8)
        self.assertTrue(geometry["partial_geometry"])
        square = np.array([[x, y, 2.] for x in range(10) for y in range(10)])
        self.assertFalse(measure(square)["yaw_stable"])

    def test_changed_points_masks_and_render_evidence_rejected(self):
        self.run_build(self.query, "v1")
        point_path = self.root / "v1/points/instance_000001/points.npy"
        original = point_path.read_bytes()
        point_path.write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "indices changed"):
            self.run_build({"previous": "v1/instances.json"}, "bad_points")
        point_path.write_bytes(original)
        mask_path = self.root / "sam_left.png"
        original = mask_path.read_bytes()
        Image.fromarray(np.zeros((12, 16), np.uint8)).save(mask_path)
        with self.assertRaisesRegex(ValueError, "mask changed"):
            self.run_build({"previous": "v1/instances.json"}, "bad_mask")
        mask_path.write_bytes(original)
        np.save(self.root / "reference/front.depth.npy", np.full((12, 16), 3.))
        with self.assertRaisesRegex(ValueError, "render evidence changed"):
            self.run_build({"previous": "v1/instances.json"}, "bad_render")

    def test_fail_fast_on_unknown_scale_camera_mismatch_and_bad_edits(self):
        query = copy.deepcopy(self.query)
        del query["frame"]
        with self.assertRaisesRegex(ValueError, "metric Z-up"):
            self.run_build(query, "no_scale")
        (self.root / "candidate/cameras.json").write_text("{}")
        with self.assertRaisesRegex(ValueError, "identical camera"):
            self.run_build(self.query, "wrong_cameras")
        (self.root / "candidate/cameras.json").write_bytes((self.root / "cameras.json").read_bytes())
        self.run_build(self.query, "v1")
        with self.assertRaisesRegex(ValueError, "no supported"):
            self.run_build({"previous": "v1/instances.json", "operations": [{"op": "remove", "object_id": "instance_000001",
                           "selection": {"point_indices": [192]}}]}, "empty_edit")
        with self.assertRaisesRegex(ValueError, "absent"):
            self.run_build({"previous": "v1/instances.json", "operations": [{"op": "bind", "object_id": "instance_000001",
                           "scene_object_id": "absent"}]}, "wrong_binding")
        self.assertFalse((self.root / "wrong_binding").exists())

    def test_standalone_3d_proposals_seed_editable_ids_without_sam_and_remain_editable(self):
        from coarse_segment_ply import build as coarse_build
        self.save("coarse.query.json", {"ply": "source.ply", "frame": self.query["frame"], "parameters": {
            "voxel_size_m": .1, "outlier_radius_m": .4, "normal_radius_m": .6,
            "normal_min_neighbors": 3, "cluster_radius_m": .36, "plane_min_voxels": 30}})
        coarse_build(argparse.Namespace(query=self.root / "coarse.query.json", output=self.root / "coarse"))
        query = copy.deepcopy(self.query)
        del query["sources"][0]["segmentation"]
        query["proposals"] = "coarse/proposals.json"
        first = self.run_build(query, "v1")
        self.assertEqual(first["summary"]["active_instances"], 1)
        self.assertEqual(first["objects"]["coarse_000001"]["category"], "unknown")
        self.assertEqual(first["objects"]["coarse_000001"]["proposal_kind"], "planar_patch")
        next_query = {"previous": "v1/instances.json", "proposals": "coarse/proposals.json", "operations": [
            {"op": "category", "object_id": "coarse_000001", "category": "surface"},
            {"op": "split", "object_id": "coarse_000001", "new_object_id": "left_surface",
             "selection": {"source": "a", "view": "front", "box_xyxy": [0, 0, 8, 12]}}]}
        second = self.run_build(next_query, "v2")
        self.assertEqual(second["summary"]["active_instances"], 2)
        self.assertEqual(second["objects"]["coarse_000001"]["label"], first["objects"]["coarse_000001"]["label"])
        report_path = self.root / "coarse/proposals.json"
        report = json.loads(report_path.read_text())
        report["source"]["sha256"] = "wrong"
        report_path.write_text(json.dumps(report))
        with self.assertRaisesRegex(ValueError, "different source"):
            self.run_build(query, "bad_source")


if __name__ == "__main__":
    unittest.main()
