"""Test observable failure modes of class-wise instance comparison without loading a neural network."""

import argparse
import copy
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image

from ply_scene_reconstructor.evaluate_sam3_views import REFERENCES, annotated_pair, audit_report, compare_category, coverage_audit, evaluate
from ply_scene_reconstructor.segmentation_scope import select_prompts

PROFILE = json.loads((REFERENCES / "segmentation_acceptance.json").read_text())


def rectangle(x, y, width=20, height=30):
    mask = np.zeros((80, 120), dtype=bool)
    mask[y:y + height, x:x + width] = True
    return mask


class InstanceComparisonTests(unittest.TestCase):
    def test_instance_order_does_not_matter(self):
        first, second = rectangle(10, 5), rectangle(80, 30)
        result = compare_category([first, second], [second, first], PROFILE)
        self.assertTrue(result["passed"])
        self.assertEqual(result["penalized_iou"], 1)
        self.assertEqual([(p["reference_index"], p["candidate_index"]) for p in result["matches"]], [(0, 1), (1, 0)])

    def test_missing_extra_and_empty_sides_cannot_score_perfect(self):
        a, b = rectangle(10, 5), rectangle(80, 30)
        for first, second in [([a, b], [a]), ([a], [a, b]), ([a], [a, a]), ([a], []), ([], [a])]:
            result = compare_category(first, second, PROFILE)
            self.assertFalse(result["passed"])
            self.assertLess(result["penalized_iou"], 1)
        empty = compare_category([], [], PROFILE)
        self.assertIsNone(empty["passed"])
        self.assertIsNone(empty["penalized_iou"])
        self.assertEqual(empty["status"], "not_observed")

    def test_disjoint_same_category_is_unmatched_and_motion_is_measured(self):
        a = rectangle(10, 5)
        disjoint = compare_category([a], [rectangle(80, 30)], PROFILE)
        self.assertEqual(disjoint["matches"], [])
        self.assertEqual(disjoint["unmatched_reference"], [0])
        moved = compare_category([a], [rectangle(15, 5)], PROFILE)
        self.assertFalse(moved["passed"])
        self.assertAlmostEqual(moved["matches"][0]["metrics"]["iou"], .6)
        self.assertGreater(moved["matches"][0]["metrics"]["centroid_distance_diagonal"], .01)
        self.assertEqual(moved["matches"][0]["metrics"]["relative_area_error"], 0)

    def test_same_pixels_with_wrong_category_are_missing_and_extra_instances(self):
        mask = rectangle(10, 5)
        bed = compare_category([mask], [], PROFILE)
        cabinet = compare_category([], [mask], PROFILE)
        self.assertFalse(bed["passed"])
        self.assertFalse(cabinet["passed"])
        self.assertEqual(bed["unmatched_reference"], [0])
        self.assertEqual(cabinet["unmatched_candidate"], [0])

    def test_equal_foreground_union_does_not_hide_instance_merge(self):
        a, b = rectangle(10, 5), rectangle(80, 30)
        result = compare_category([a, b], [a | b], PROFILE)
        self.assertFalse(result["passed"])
        self.assertEqual(len(result["unmatched_reference"]), 1)
        self.assertLess(result["penalized_iou"], 1)

    def test_silhouette_change_is_rejected_even_with_identical_center_and_area(self):
        tall = rectangle(35, 20, 10, 40)
        wide = rectangle(20, 35, 40, 10)
        result = compare_category([tall], [wide], PROFILE)
        metrics = result["matches"][0]["metrics"]
        self.assertEqual(metrics["centroid_distance_diagonal"], 0)
        self.assertEqual(metrics["relative_area_error"], 0)
        self.assertLess(metrics["boundary_f1"], .9)
        self.assertFalse(result["passed"])

    def test_invalid_mask_fails_instead_of_disappearing(self):
        with self.assertRaisesRegex(ValueError, "nonempty boolean"):
            compare_category([np.zeros((80, 120), dtype=bool)], [], PROFILE)

    def test_pair_overlays_use_each_sides_masks_without_crossing_divider(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            left, right = np.full((80, 120, 3), 100, np.uint8), np.full((80, 120, 3), 200, np.uint8)
            Image.fromarray(left).save(root / "view.png")
            Image.fromarray(right).save(root / "candidate.png")
            a, b = rectangle(100, 10), rectangle(50, 10)
            result = compare_category([a], [b], PROFILE)
            annotated_pair(root / "view.png", root / "candidate.png", {"very_long_bed_category_name": result},
                           ({"very_long_bed_category_name": [a]}, {"very_long_bed_category_name": [b]}), root / "pair.png")
            pair = np.asarray(Image.open(root / "pair.png"))[28:]
            self.assertEqual(pair.shape, (80, 240, 3))
            np.testing.assert_array_equal(pair[:, 120:160], right[:, :40])
            np.testing.assert_array_equal(pair[:, :90], left[:, :90])
            self.assertFalse(np.array_equal(pair[25:30, 105:110], left[25:30, 105:110]))
            self.assertFalse(np.array_equal(pair[25:30, 175:180], right[25:30, 55:60]))


class CoverageAuditTests(unittest.TestCase):
    def setUp(self):
        self.report = {"evaluation_sha256": "exact-run", "mask_metric_pass": True,
                       "provenance": {"scope": {"final_eligible": True}}, "views": [
            {"id": "view_000", "categories": {"bed": {"reference_count": 1}, "washer": {"reference_count": 0}}}]}
        self.audit = {"evaluation_sha256": "exact-run", "views": {"view_000": {
            "in_scope_objects_covered": True, "all_visible_objects_covered": True, "both_sides_masks_reviewed": True,
            "reference_instances": {"bed": 1, "washer": 0}, "unresolved": []}}}

    def test_coverage_unreviewed_or_common_detector_miss_prevents_acceptance(self):
        self.assertFalse(coverage_audit(self.report, None)["passed"])
        self.assertTrue(coverage_audit(self.report, self.audit)["passed"])
        for field, value in [("in_scope_objects_covered", False), ("all_visible_objects_covered", False),
                             ("both_sides_masks_reviewed", False),
                             ("reference_instances", {"bed": 1, "washer": 1}), ("unresolved", ["missed clothes rack"])]:
            audit = copy.deepcopy(self.audit)
            audit["views"]["view_000"][field] = value
            self.assertFalse(coverage_audit(self.report, audit)["passed"])

    def test_audit_cannot_be_reused_for_changed_inputs_or_omit_categories(self):
        self.audit["evaluation_sha256"] = "old-run"
        with self.assertRaisesRegex(ValueError, "different"):
            coverage_audit(self.report, self.audit)
        self.audit["evaluation_sha256"] = "exact-run"
        del self.audit["views"]["view_000"]["reference_instances"]["washer"]
        with self.assertRaisesRegex(ValueError, "every prompt category"):
            coverage_audit(self.report, self.audit)

    def test_review_cannot_override_failed_masks_and_does_not_overwrite_report(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.report["mask_metric_pass"] = False
            (root / "report.json").write_text(json.dumps(self.report))
            (root / "audit.json").write_text(json.dumps(self.audit))
            args = argparse.Namespace(report=root / "report.json", audit=root / "audit.json", output=root / "reviewed.json")
            self.assertEqual(audit_report(args), 1)
            result = json.loads(args.output.read_text())
            self.assertTrue(result["coverage_audit"]["passed"])
            self.assertFalse(result["segmentation_pass"])
            with self.assertRaises(FileExistsError):
                audit_report(args)

    def test_coarse_success_is_only_a_stage_pass_even_if_all_masks_match(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            _, scope = select_prompts({"bed": {"text": "bed"}}, 4, "coarse")
            self.report["provenance"]["scope"] = scope
            self.audit["views"]["view_000"]["all_visible_objects_covered"] = False
            (root / "report.json").write_text(json.dumps(self.report))
            (root / "audit.json").write_text(json.dumps(self.audit))
            args = argparse.Namespace(report=root / "report.json", audit=root / "audit.json", output=root / "reviewed.json")
            self.assertEqual(audit_report(args), 0)
            result = json.loads(args.output.read_text())
            self.assertTrue(result["stage_segmentation_pass"])
            self.assertFalse(result["segmentation_pass"])

    def test_reviewed_all_scope_can_pass_when_mask_metrics_also_pass(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "report.json").write_text(json.dumps(self.report))
            (root / "audit.json").write_text(json.dumps(self.audit))
            args = argparse.Namespace(report=root / "report.json", audit=root / "audit.json", output=root / "reviewed.json")
            self.assertEqual(audit_report(args), 0)
            result = json.loads(args.output.read_text())
            self.assertTrue(result["stage_segmentation_pass"])
            self.assertTrue(result["segmentation_pass"])


class GranularityTests(unittest.TestCase):
    def test_stage_defaults_are_cumulative_and_final_requires_all(self):
        catalog = json.loads((REFERENCES / "evaluation_prompts.json").read_text())
        selections = [select_prompts(catalog, stage) for stage in range(1, 5)]
        self.assertEqual([scope["granularity"] for _, scope in selections], ["coarse", "coarse", "fine", "all"])
        coarse, fine, detailed = [set(selections[i][0]) for i in [0, 2, 3]]
        self.assertLess(coarse, fine)
        self.assertLess(fine, detailed)
        self.assertIn("bed", coarse)
        self.assertNotIn("pillow", coarse)
        self.assertIn("pillow", fine)
        self.assertNotIn("handle", fine)
        self.assertIn("handle", detailed)
        self.assertEqual(detailed, set(catalog))
        self.assertEqual([scope["final_eligible"] for _, scope in selections], [False, False, False, True])
        selected, scope = select_prompts(catalog, 4, "coarse")
        self.assertEqual(set(selected), coarse)
        self.assertFalse(scope["final_eligible"])
        self.assertEqual(set(scope["excluded_categories"]), detailed - coarse)

    def test_custom_categories_and_legacy_prompt_files(self):
        catalog = {"bed": {"text": "bed"}, "tiny_custom_object": {"text": "thread spool", "min_granularity": "all"}}
        self.assertEqual(set(select_prompts(catalog, 2)[0]), {"bed"})
        self.assertIn("tiny_custom_object", select_prompts(catalog, 4)[0])
        catalog["tiny_custom_object"]["min_granularity"] = "typo"
        with self.assertRaisesRegex(ValueError, "Unknown minimum granularity"):
            select_prompts(catalog, 1)


class PrecisionProvenanceTests(unittest.TestCase):
    def test_changing_dtype_invalidates_audit_even_with_identical_predictions(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for side in ['reference', 'candidate']:
                (root / side).mkdir()
                Image.new('RGB', (120, 80), 'white').save(root / side / 'view.png')
            (root / 'candidate/render_info.json').write_text(json.dumps({'backend': 'OmniGibson'}))
            np.save(root / 'reference/view.alpha.npy', np.ones((80, 120)))
            (root / 'cameras.json').write_text(json.dumps({'width': 120, 'height': 80, 'views': [{'id': 'view'}]}))
            (root / 'profile.json').write_text(json.dumps({**PROFILE, 'required_views': 1}))
            (root / 'prompts.json').write_text(json.dumps({'bed': {'text': 'bed'}}))
            (root / 'checkpoint.pt').write_bytes(b'local-checkpoint')
            mask = rectangle(10, 5)
            fake_inference = ({'bed': [mask]}, {'bed': [{'mask_sha256': 'identical-mask'}]})
            reports = []
            module = SimpleNamespace(Sam3Processor=lambda *args, **kwargs: object())
            with patch.dict(sys.modules, {'sam3.model.sam3_image_processor': module}):
                with patch('ply_scene_reconstructor.evaluate_sam3_views.load_model', return_value=(object(), {'policy': 'test-mixed-policy'})), \
                        patch('ply_scene_reconstructor.evaluate_sam3_views.make_pairs'), \
                        patch('ply_scene_reconstructor.evaluate_sam3_views.importlib.metadata.version', return_value='local-test'), \
                        patch('ply_scene_reconstructor.evaluate_sam3_views.infer_image', return_value=fake_inference) as infer:
                    for dtype in ['float32', 'bfloat16']:
                        args = argparse.Namespace(checkpoint=root / 'checkpoint.pt', cameras=root / 'cameras.json',
                                                  reference=root / 'reference', candidate=root / 'candidate',
                                                  profile=root / 'profile.json', prompts=root / 'prompts.json',
                                                  stage=1, granularity='fine', model_dtype=dtype, output=root / dtype)
                        self.assertEqual(evaluate(args), 1)
                        reports.append(json.loads((args.output / 'report.json').read_text()))
                    self.assertIs(infer.call_args_list[0].args[0], infer.call_args_list[1].args[0])
                    self.assertIs(infer.call_args_list[2].args[0], infer.call_args_list[3].args[0])
            self.assertEqual([r['provenance']['model_dtype'] for r in reports], ['float32', 'bfloat16'])
            self.assertEqual(reports[0]['provenance']['autocast_dtype'], 'bfloat16')
            self.assertEqual(reports[0]['provenance']['weight_precision'], {'policy': 'test-mixed-policy'})
            self.assertEqual(len(reports[0]['provenance']['model_loader_sha256']), 64)
            self.assertNotEqual(reports[0]['evaluation_sha256'], reports[1]['evaluation_sha256'])
            with self.assertRaisesRegex(ValueError, 'different'):
                coverage_audit(reports[1], {'evaluation_sha256': reports[0]['evaluation_sha256']})


if __name__ == "__main__":
    unittest.main()
