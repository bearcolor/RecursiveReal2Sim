"""Independently segment paired PLY / OmniGibson renders and evaluate class-wise instance correspondence."""

import argparse
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw
from scipy.ndimage import binary_erosion, distance_transform_edt
from scipy.optimize import linear_sum_assignment

from make_review_pairs import make_pairs
from sam3_runtime import MODEL_DTYPES, load_model
from segmentation_scope import GRANULARITIES, select_prompts

REFERENCES = Path(__file__).resolve().parents[1] / "references"


def digest(path):
    checksum = hashlib.sha256()
    with path.open("rb") as stream:
        while block := stream.read(8 * 1024 * 1024):
            checksum.update(block)
    return checksum.hexdigest()


def mask_metrics(reference, candidate, tolerance):
    intersection = int(np.count_nonzero(reference & candidate))
    a, b = int(reference.sum()), int(candidate.sum())
    if not a or not b:
        raise ValueError("Cannot score an empty instance mask")
    edges = [mask & ~binary_erosion(mask) for mask in (reference, candidate)]
    precision = float(np.mean(distance_transform_edt(~edges[0])[edges[1]] <= tolerance))
    recall = float(np.mean(distance_transform_edt(~edges[1])[edges[0]] <= tolerance))
    centers = [np.argwhere(mask).mean(axis=0) for mask in (reference, candidate)]
    return {"iou": intersection / (a + b - intersection), "dice": 2 * intersection / (a + b),
            "boundary_f1": 2 * precision * recall / (precision + recall) if precision + recall else 0.,
            "centroid_distance_diagonal": float(np.linalg.norm(centers[0] - centers[1]) / np.hypot(*reference.shape)),
            "relative_area_error": abs(b - a) / a, "reference_area_px": a, "candidate_area_px": b}


def compare_category(reference, candidate, profile):
    """Maximum-cardinality matching above the IoU floor, then maximum IoU; unmatched instances remain failures."""
    n, m = len(reference), len(candidate)
    masks = reference + candidate
    if masks and any(mask.dtype != bool or mask.shape != masks[0].shape or not mask.any() for mask in masks):
        raise ValueError("Expected nonempty boolean instance masks of equal resolution")
    ious = np.zeros((n, m))
    for i, a in enumerate(reference):
        for j, b in enumerate(candidate):
            intersection = int(np.count_nonzero(a & b))
            ious[i, j] = intersection / (int(a.sum()) + int(b.sum()) - intersection)
    pairs = []
    if n and m:
        weights = (ious >= profile["match_iou_floor"]) * (min(n, m) + 1 + ious)
        rows, columns = linear_sum_assignment(weights, maximize=True)
        for i, j in zip(rows, columns):
            if not weights[i, j]:
                continue
            metrics = mask_metrics(reference[i], candidate[j], profile["boundary_tolerance_px"])
            checks = {"iou": metrics["iou"] >= profile["min_instance_iou"],
                      "boundary": metrics["boundary_f1"] >= profile["min_boundary_f1"],
                      "centroid": metrics["centroid_distance_diagonal"] <= profile["max_centroid_distance_diagonal"],
                      "area": metrics["relative_area_error"] <= profile["max_relative_area_error"]}
            pairs.append({"reference_index": int(i), "candidate_index": int(j), "metrics": metrics,
                          "checks": checks, "passed": all(checks.values())})
    missing = sorted(set(range(n)) - {p["reference_index"] for p in pairs})
    extra = sorted(set(range(m)) - {p["candidate_index"] for p in pairs})
    return {"reference_count": n, "candidate_count": m, "matches": pairs,
            "unmatched_reference": missing, "unmatched_candidate": extra,
            "matched_reference_fraction": len(pairs) / n if n else None,
            "matched_candidate_fraction": len(pairs) / m if m else None,
            "penalized_iou": sum(p["metrics"]["iou"] for p in pairs) / max(n, m) if max(n, m) else None,
            "status": "compared" if max(n, m) else "not_observed",
            "passed": bool(n and m and not missing and not extra and all(p["passed"] for p in pairs)) if max(n, m) else None}


def coverage_audit(report, audit):
    """No default assertion of detection completeness; reviews are bound to the exact inputs and predictions."""
    if audit is None:
        return {"passed": False, "issues": ["coverage_and_masks_not_reviewed"]}
    if audit["evaluation_sha256"] != report["evaluation_sha256"]:
        raise ValueError("Coverage audit belongs to different images, masks, cameras, weights, prompts or thresholds")
    if set(audit["views"]) != {v["id"] for v in report["views"]}:
        raise ValueError("Coverage audit must include every evaluated view")
    issues = []
    for view in report["views"]:
        entry = audit["views"][view["id"]]
        if set(entry["reference_instances"]) != set(view["categories"]):
            raise ValueError("Audit counts must explicitly cover every prompt category")
        if entry["in_scope_objects_covered"] is not True or entry["both_sides_masks_reviewed"] is not True or entry["unresolved"]:
            issues.append(f"{view['id']}: incomplete coverage or unresolved mask errors")
        if report["provenance"]["scope"]["final_eligible"] and entry["all_visible_objects_covered"] is not True:
            issues.append(f"{view['id']}: all-object coverage unconfirmed for final acceptance")
        for category, result in view["categories"].items():
            expected = entry["reference_instances"][category]
            if type(expected) is not int or expected < 0 or expected != result["reference_count"]:
                issues.append(f"{view['id']}/{category}: verified visible instance count absent or inconsistent")
    return {"passed": not issues, "issues": issues}


def annotated_pair(reference, candidate, categories, masks, output, backend="OmniGibson"):
    panels = []
    for side, path in enumerate((reference, candidate)):
        with Image.open(path) as image:
            pixels = np.asarray(image).copy()
        labels = []
        for category, result in categories.items():
            matching = {p['reference_index' if side == 0 else 'candidate_index']: k for k, p in enumerate(result["matches"])}
            for index, mask in enumerate(masks[side][category]):
                label = f"{category}/M{matching[index]:02d}" if index in matching else f"{category}/{'R' if side == 0 else 'C'}{index:02d} unmatched"
                color = np.frombuffer(hashlib.sha256(label.encode()).digest()[:3], dtype=np.uint8).astype(float) * .7 + 70
                if index not in matching:
                    color = np.array([255, 80, 80] if side == 0 else [255, 80, 255])
                pixels[mask] = (pixels[mask] * .78 + color * .22).round().astype(np.uint8)
                y, x = np.nonzero(mask)
                labels.append((label, (int(x.min()), int(y.min()), int(x.max()), int(y.max())), tuple(color.astype(int))))
        panel = Image.fromarray(pixels)
        draw = ImageDraw.Draw(panel)
        for label, box, color in labels:
            draw.rectangle(box, outline=color, width=2)
            draw.text(box[:2], label, fill="white", stroke_width=1, stroke_fill="black")
        panels.append(panel)
    width, height = panels[0].size
    pair = Image.new("RGB", (width * 2, height + 28), "white")
    draw = ImageDraw.Draw(pair)
    for i, (panel, source) in enumerate(zip(panels, ("PLY", backend))):
        pair.paste(panel, (i * width, 28))
        draw.text((i * width + 8, 7), f"{reference.stem} | {source} + independent SAM3 masks", fill="black")
    pair.save(output)


def infer_image(processor, path, prompts, output, side, name):
    import torch

    masks, records = {}, {}
    with Image.open(path) as image, torch.inference_mode(), torch.autocast("cuda", dtype=torch.bfloat16):
        state = processor.set_image(image)
        for category, prompt in prompts.items():
            processor.reset_all_prompts(state)
            result = processor.set_text_prompt(prompt=prompt["text"], state=state)
            predicted = result["masks"][:, 0].cpu().numpy()
            scores = result["scores"].float().cpu().numpy()
            masks[category], records[category] = [], []
            for index, (mask, score) in enumerate(zip(predicted, scores)):
                if not mask.any():
                    raise ValueError(f"SAM3 returned an empty instance: {name}/{side}/{category}/{index}")
                filename = f"masks/{side}/{name}_{category}_{index:03d}.png"
                Image.fromarray(mask.astype(np.uint8) * 255).save(output / filename)
                masks[category].append(mask)
                records[category].append({"score": float(score), "mask": filename, "area_px": int(mask.sum()),
                                          "mask_sha256": hashlib.sha256(mask.tobytes()).hexdigest()})
    print(f"{name} {side}: {sum(map(len, masks.values()))} instances", flush=True)
    return masks, records


def repair_items(name, category, result):
    items = []
    for side in ("reference", "candidate"):
        for index in result[f"unmatched_{side}"]:
            items.append({"view_id": name, "category": category, "kind": f"unmatched_{side}", "index": index,
                          "priority": 1., "next_action": "check detector errors, then missing/extra objects or severe pose/occlusion differences"})
    for pair in result["matches"]:
        if not pair["passed"]:
            items.append({"view_id": name, "category": category, "kind": "instance_mismatch",
                          "reference_index": pair["reference_index"], "candidate_index": pair["candidate_index"],
                          "failed_checks": [key for key, value in pair["checks"].items() if not value],
                          "priority": 1 - pair["metrics"]["iou"],
                          "next_action": "verify masks; adjust pose, scale, silhouette or occluding objects, then compare again"})
    return items


def evaluate(args):
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"
    import torch
    from sam3.model.sam3_image_processor import Sam3Processor

    cameras = json.loads(args.cameras.read_text())
    backend = json.loads((args.candidate / "render_info.json").read_text())["backend"]
    profile = json.loads(args.profile.read_text())
    prompts, scope = select_prompts(json.loads(args.prompts.read_text()), args.stage, args.granularity)
    if len(cameras["views"]) != profile["required_views"]:
        raise ValueError(f"Expected exactly {profile['required_views']} views")
    args.output.mkdir(parents=True, exist_ok=False)
    make_pairs(argparse.Namespace(cameras=args.cameras, reference=args.reference, candidate=args.candidate, output=args.output / "review"))
    for directory in ("masks/reference", "masks/candidate", "annotated_review", "category_review"):
        (args.output / directory).mkdir(parents=True)
    fingerprint = {"camera_sha256": digest(args.cameras), "checkpoint_sha256": digest(args.checkpoint),
                   "profile": profile, "prompts": prompts, "sam3_version": importlib.metadata.version("sam3"),
                   "torch_version": torch.__version__, "evaluator_sha256": digest(Path(__file__)),
                   "model_dtype": args.model_dtype, "autocast_dtype": "bfloat16",
                   "model_loader_sha256": digest(Path(__file__).with_name("sam3_runtime.py")),
                   "prompt_catalog_sha256": digest(args.prompts), "scope": scope, "images": {}}
    print(f"Stage {args.stage}, granularity {scope['granularity']}: {len(prompts)} categories", flush=True)
    torch.manual_seed(0)
    model, fingerprint["weight_precision"] = load_model(args.checkpoint, args.model_dtype)
    processor = Sam3Processor(model, device="cuda", confidence_threshold=profile["score_threshold"])
    views, repairs = [], []
    for view in cameras["views"]:
        name = view["id"]
        reference, candidate = args.reference / f"{name}.png", args.candidate / f"{name}.png"
        alpha_path = args.reference / f"{name}.alpha.npy"
        alpha = np.load(alpha_path)
        if (alpha.shape != (cameras["height"], cameras["width"]) or not np.isfinite(alpha).all()
                or alpha.min() < 0 or alpha.max() > 1.00001):
            raise ValueError(f"Invalid reference alpha: {name}")
        coverage = float(np.mean(alpha >= .95))
        fingerprint["images"][name] = {"reference": digest(reference), "candidate": digest(candidate), "alpha": digest(alpha_path)}
        a, records_a = infer_image(processor, reference, prompts, args.output, "reference", name)
        b, records_b = infer_image(processor, candidate, prompts, args.output, "candidate", name)
        categories = {}
        for category in prompts:
            result = compare_category(a[category], b[category], profile)
            result["reference_instances"], result["candidate_instances"] = records_a[category], records_b[category]
            if result["status"] == "compared":
                result["review"] = f"category_review/{name}_{category}_pair.png"
                annotated_pair(reference, candidate, {category: result}, (a, b), args.output / result["review"], backend)
            categories[category] = result
            repairs.extend(repair_items(name, category, result))
        active = [result for result in categories.values() if result["status"] == "compared"]
        has_reference = any(result["reference_count"] for result in active)
        passed = has_reference and all(result["passed"] for result in active) and coverage >= profile["min_reference_coverage"]
        review = f"annotated_review/{name}_masks_pair.png"
        annotated_pair(reference, candidate, categories, (a, b), args.output / review, backend)
        views.append({"id": name, "mask_metric_pass": bool(passed), "reference_coverage": coverage,
                      "has_reference_detections": has_reference, "categories": categories, "review": review,
                      "mean_penalized_iou": float(np.mean([r["penalized_iou"] for r in active])) if active else None})
        print(f"{name}: mask_metric_pass={passed}; {len(active)} observed categories", flush=True)
    mask_hashes = [{"id": view["id"], "categories": {c: {side: [x["mask_sha256"] for x in r[f'{side}_instances']]
                    for side in ("reference", "candidate")} for c, r in view["categories"].items()}} for view in views]
    evaluation_hash = hashlib.sha256(json.dumps([fingerprint, mask_hashes], sort_keys=True).encode()).hexdigest()
    report = {"evaluation_sha256": evaluation_hash, "provenance": fingerprint, "views": views,
              "mask_metric_pass": all(v["mask_metric_pass"] for v in views),
              "passed_views": sum(v["mask_metric_pass"] for v in views),
              "repair_queue": sorted(repairs, key=lambda x: x["priority"], reverse=True),
              "limitations": ["Prompts do not guarantee exhaustive detection. Missing/extra masks can be detector errors.",
                              "Matching IDs are local to one view; overlapping categories and object parts are not unique scene objects.",
                              "Visible-mask differences mix pose, geometry and occlusion; colors, materials and joints need separate checks."]}
    report["coverage_audit"] = coverage_audit(report, None)
    report["stage_segmentation_pass"] = False
    report["segmentation_pass"] = False
    template = {"evaluation_sha256": evaluation_hash, "views": {v["id"]: {
        "in_scope_objects_covered": False, "all_visible_objects_covered": False, "both_sides_masks_reviewed": False,
        "reference_instances": {category: None for category in prompts}, "unresolved": ["review coverage and masks"]} for v in views}}
    (args.output / "coverage_audit.template.json").write_text(json.dumps(template, indent=2) + "\n")
    (args.output / "report.json").write_text(json.dumps(report, indent=2, allow_nan=False) + "\n")
    print(json.dumps({"segmentation_pass": report["segmentation_pass"], "mask_metric_pass": report["mask_metric_pass"],
                      "passed_views": report["passed_views"], "report": str(args.output / 'report.json')}))
    return 0 if report["segmentation_pass"] else 1


def audit_report(args):
    report, audit = json.loads(args.report.read_text()), json.loads(args.audit.read_text())
    report["coverage_audit"] = coverage_audit(report, audit)
    report["stage_segmentation_pass"] = report["mask_metric_pass"] and report["coverage_audit"]["passed"]
    report["segmentation_pass"] = report["stage_segmentation_pass"] and report["provenance"]["scope"]["final_eligible"]
    report["reviewed_audit"] = audit
    report["audit_sha256"] = digest(args.audit)
    report["source_report_sha256"] = digest(args.report)
    with args.output.open("x") as stream:
        stream.write(json.dumps(report, indent=2, allow_nan=False) + "\n")
    print(json.dumps({"segmentation_pass": report["segmentation_pass"], "stage_segmentation_pass": report["stage_segmentation_pass"],
                      "coverage_audit": report["coverage_audit"],
                      "report": str(args.output)}))
    return 0 if report["stage_segmentation_pass"] else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    compare_parser = commands.add_parser("compare", help="Segment both sides and produce metrics, pairs and an audit template")
    for name in ("checkpoint", "cameras", "reference", "candidate", "output"):
        compare_parser.add_argument(f"--{name}", type=Path, required=True)
    compare_parser.add_argument("--prompts", type=Path, default=REFERENCES / "evaluation_prompts.json")
    compare_parser.add_argument("--profile", type=Path, default=REFERENCES / "segmentation_acceptance.json")
    compare_parser.add_argument("--stage", type=int, choices=(1, 2, 3, 4), default=4, help="Default scope: stages 1/2 coarse, 3 fine, 4 all")
    compare_parser.add_argument("--granularity", choices=GRANULARITIES, help="Override prompt scope; final acceptance requires stage 4 + all")
    compare_parser.add_argument("--model-dtype", choices=MODEL_DTYPES, default="float32",
                                help="Weight dtype; bfloat16 converts CPU weights before CUDA transfer to reduce peak GPU memory")
    audit_parser = commands.add_parser("audit", help="Apply a completed coverage review to an existing report without rerunning SAM3")
    for name in ("report", "audit", "output"):
        audit_parser.add_argument(f"--{name}", type=Path, required=True)
    args = parser.parse_args()
    raise SystemExit(evaluate(args) if args.command == "compare" else audit_report(args))


if __name__ == "__main__":
    main()
