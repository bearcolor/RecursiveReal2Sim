"""Behavioral checks with synthetic fixtures; no BEHAVIOR assets or key required."""

import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

import numpy as np
from PIL import Image

SCRIPTS = Path(__file__).resolve().parents[1] / "skills/reconstruct-ply-scene/scripts"
sys.path.insert(0, str(SCRIPTS))
import asset_index


class IndexTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.index = self.root / "assets.sqlite"
        for model, bbox in [("correct", [.5, 1, 1]), ("too_large", [4, 4, 4]), ("flat", [1, 1, 0])]:
            path = self.root / "objects/cabinet" / model
            (path / "misc").mkdir(parents=True)
            (path / "usd").mkdir()
            (path / "usd" / f"{model}.usd").write_text("#usda 1.0\n")
            (path / "misc/metadata.json").write_text(json.dumps({
                "bbox_size": bbox, "meta_links": {"base": {}, "door": {}}, "base_link_offset": [0, 0, 0],
            }))
        asset_index.build(argparse.Namespace(dataset=self.root, index=self.index))

    def search(self, **overrides):
        fields = dict(index=self.index, category=["cabinet"], size=[1, .5, 1], tolerance=.1,
                      max_scale_change=0, limit=10, min_links=1, no_yaw_swap=False, purpose="reuse")
        fields.update(overrides)
        return asset_index.search(argparse.Namespace(**fields))

    def test_size_filter_and_upright_rotation(self):
        result = self.search()
        self.assertEqual([x["model"] for x in result["candidates"]], ["correct"])
        self.assertEqual(result["candidates"][0]["yaw_offset_deg"], 90)
        self.assertEqual(result["candidates"][0]["uniform_scale"], 1)
        self.assertEqual(self.search(no_yaw_swap=True)["status"], "no_match")

    def test_no_forced_fit_and_separate_design_reference(self):
        self.assertEqual(self.search(size=[12, 12, 12])["status"], "no_match")
        result = self.search(size=[12, 12, 12], purpose="design-reference")
        self.assertEqual(result["status"], "design_reference_only")
        self.assertTrue(result["candidates"])
        self.assertTrue(all(not x["size_compatible"] for x in result["candidates"]))
        self.assertTrue(all("dataset_object" not in x for x in result["candidates"]))
        self.assertNotIn("flat", [x["model"] for x in result["candidates"]])

    def test_uniform_scale_is_opt_in(self):
        self.assertEqual(self.search(size=[1.1, .55, 1.1], tolerance=.01)["status"], "no_match")
        result = self.search(size=[1.1, .55, 1.1], tolerance=.01, max_scale_change=.11)
        self.assertAlmostEqual(result["candidates"][0]["uniform_scale"], 1.1)

    def test_prototype_cli_returns_ranked_placeholders_without_relaxing_reuse(self):
        command = [sys.executable, str(SCRIPTS / "asset_index.py"), "--index", str(self.index), "search",
                   "--category", "cabinet", "--size", "12", "12", "12"]
        reuse = json.loads(subprocess.run(command, check=True, capture_output=True, text=True).stdout)
        self.assertEqual(reuse["status"], "no_match")
        prototype = json.loads(subprocess.run(command + ["--purpose", "prototype"], check=True, capture_output=True, text=True).stdout)
        self.assertEqual(prototype["status"], "prototype_only")
        self.assertEqual(prototype["tolerance"], reuse["tolerance"])
        self.assertEqual([x["model"] for x in prototype["candidates"]], ["too_large", "correct"])
        for candidate in prototype["candidates"]:
            self.assertEqual(candidate["purpose"], "prototype")
            self.assertFalse(candidate["size_compatible"])
            self.assertEqual(candidate["dataset_object"]["scale"], 1)
            self.assertEqual(candidate["dataset_object"]["model"], candidate["model"])
        self.assertEqual(self.search(purpose="prototype")["status"], "prototype_only")
        self.assertTrue(self.search(purpose="prototype")["candidates"][0]["size_compatible"])
        self.assertEqual(self.search(category=["absent"], purpose="prototype")["status"], "no_match")


class CameraTests(unittest.TestCase):
    def test_seed_clearance_and_camera_coordinate_conventions(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            mask = np.zeros((100, 100), dtype=np.uint8)
            mask[10:90, 10:90] = 255
            Image.fromarray(mask).save(root / "map.png")
            command = [sys.executable, str(SCRIPTS / "sample_views.py"), "--free-space", str(root / "map.png"),
                       "--origin", "-2.5", "-2.5", "--resolution", ".05", "--floor-z", "-.2", "--seed", "123"]
            for name in ("first", "second"):
                subprocess.run(command + ["--output", str(root / f"{name}.json")], check=True, capture_output=True)
            self.assertEqual((root / "first.json").read_bytes(), (root / "second.json").read_bytes())
            manifest = json.loads((root / "first.json").read_text())
            self.assertEqual(len(manifest["views"]), 10)
            from scipy.spatial.transform import Rotation
            for view in manifest["views"]:
                pose = np.array(view["camera_to_world_opencv"])
                self.assertLess(abs(pose[0, 3]), 1.7)
                self.assertLess(abs(pose[1, 3]), 1.7)
                np.testing.assert_allclose(pose[:3, :3].T @ pose[:3, :3], np.eye(3), atol=1e-7)
                rotation = Rotation.from_quat(view["orientation_xyzw_opengl"]).as_matrix()
                np.testing.assert_allclose(rotation, pose[:3, :3] @ np.diag([1, -1, -1]), atol=1e-7)


class ReviewPairTests(unittest.TestCase):
    def test_lossless_single_view_pair_and_reject_mismatched_sources(self):
        from make_review_pairs import make_pairs
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            reference, candidate = root / "reference", root / "candidate"
            reference.mkdir()
            candidate.mkdir()
            cameras = {"width": 96, "height": 64, "views": [{"id": "view_000", "position": [1, 2, 3]}]}
            (root / "cameras.json").write_text(json.dumps(cameras))
            rng = np.random.default_rng(4)
            pixels = [rng.integers(0, 256, (64, 96, 3), dtype=np.uint8) for _ in range(2)]
            for target, array in zip((reference, candidate), pixels):
                shutil.copy(root / "cameras.json", target / "cameras.json")
                Image.fromarray(array).save(target / "view_000.png")
            (reference / "render_info.json").write_text(json.dumps({"backend": "gsplat", "source": "/data/scene.ply"}))
            (candidate / "render_info.json").write_text(json.dumps({"backend": "OmniGibson"}))
            args = argparse.Namespace(cameras=root / "cameras.json", reference=reference, candidate=candidate, output=root / "review")
            make_pairs(args)
            panel = np.asarray(Image.open(args.output / "view_000_pair.png"))
            np.testing.assert_array_equal(panel[28:, :96], pixels[0])
            np.testing.assert_array_equal(panel[28:, 96:], pixels[1])
            report = json.loads((args.output / "review_manifest.json").read_text())
            self.assertEqual(report["layout"], ["PLY", "OmniGibson"])
            self.assertEqual(report["views"], [{"id": "view_000", "image": "view_000_pair.png"}])
            self.assertEqual((args.output / "cameras.json").read_bytes(), args.cameras.read_bytes())
            (candidate / "render_info.json").write_text(json.dumps({"backend": "Isaac Sim"}))
            args.output = root / "isaac_review"
            make_pairs(args)
            self.assertEqual(json.loads((args.output / "review_manifest.json").read_text())["layout"], ["PLY", "Isaac Sim"])
            panel = np.asarray(Image.open(args.output / "view_000_pair.png"))
            np.testing.assert_array_equal(panel[28:, 96:], pixels[1])
            args.output = root / "wrong_camera"
            (candidate / "cameras.json").write_text(json.dumps({**cameras, "views": [{"id": "view_000", "position": [9, 2, 3]}]}))
            with self.assertRaisesRegex(ValueError, "Camera manifest differs"):
                make_pairs(args)
            shutil.copy(args.cameras, candidate / "cameras.json")
            (candidate / "render_info.json").write_text(json.dumps({"backend": "Blender Cycles"}))
            with self.assertRaisesRegex(ValueError, "rendered in OmniGibson"):
                make_pairs(args)
            (candidate / "render_info.json").write_text(json.dumps({"backend": "OmniGibson"}))
            (candidate / "view_000.png").unlink()
            args.output = root / "missing_side"
            with self.assertRaises(FileNotFoundError):
                make_pairs(args)
            Image.new("RGB", (48, 32)).save(candidate / "view_000.png")
            args.output = root / "wrong_size"
            with self.assertRaisesRegex(ValueError, "unchanged RGB 96x64"):
                make_pairs(args)


class ComparisonTests(unittest.TestCase):
    def test_identical_images_pass_but_one_local_defect_fails_the_batch(self):
        from compare_views import DEFAULT_PROFILE, compare
        import torch
        torch.set_num_threads(2)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            reference, candidate = root / "reference", root / "candidate"
            reference.mkdir()
            candidate.mkdir()
            cameras = {"width": 128, "height": 96, "seed": 5, "views": [{"id": f"view_{i:03d}"} for i in range(10)]}
            (root / "cameras.json").write_text(json.dumps(cameras))
            for target in (reference, candidate):
                shutil.copy(root / "cameras.json", target / "cameras.json")
            rng = np.random.default_rng(1)
            for view in cameras["views"]:
                pixels = rng.integers(30, 225, (96, 128, 3), dtype=np.uint8)
                for target in (reference, candidate):
                    Image.fromarray(pixels).save(target / f"{view['id']}.png")
                np.save(reference / f"{view['id']}.alpha.npy", np.ones((96, 128), dtype=np.float32))
            args = argparse.Namespace(cameras=root / "cameras.json", reference=reference, candidate=candidate,
                                      output=root / "same", profile=DEFAULT_PROFILE, device="cpu")
            self.assertEqual(compare(args), 0)
            pixels = np.asarray(Image.open(candidate / "view_004.png")).copy()
            pixels[24:48, 32:64] = 0  # One missing object in one image must not be hidden by the other nine.
            Image.fromarray(pixels).save(candidate / "view_004.png")
            args.output = root / "defect"
            self.assertEqual(compare(args), 1)
            report = json.loads((args.output / "report.json").read_text())
            self.assertFalse(report["metric_pass"])
            self.assertEqual(report["passed_views"], 9)
            self.assertFalse(report["views"][4]["checks"]["tile_psnr"])
            (candidate / "cameras.json").write_text(json.dumps({**cameras, "seed": 6}))
            args.output = root / "wrong_cameras"
            with self.assertRaisesRegex(ValueError, "Camera manifest differs"):
                compare(args)


if __name__ == "__main__":
    unittest.main()
