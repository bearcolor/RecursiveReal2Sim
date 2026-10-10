"""Segment PLY reference renders with local SAM3, lift visible surfaces, and propose cross-view object associations."""

import argparse
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw
from scipy.ndimage import binary_erosion
from scipy.spatial import cKDTree

from make_review_pairs import make_pairs
from sam3_runtime import MODEL_DTYPES, load_model
from segmentation_scope import GRANULARITIES, select_prompts

DEFAULT_PROMPTS = Path(__file__).resolve().parents[1] / "references/evaluation_prompts.json"


def lift_mask(mask, depth, alpha, intrinsics, pose, alpha_min=.95):
    """Camera-Z depth, pixel centers and OpenCV c2w; return observed surfaces, never hidden geometry."""
    if mask.shape != depth.shape or mask.shape != alpha.shape:
        raise ValueError("Mask, depth and alpha dimensions differ")
    valid = binary_erosion(mask, iterations=2) & (alpha >= alpha_min) & np.isfinite(depth) & (depth > .05) & (depth < 100)
    y, x = np.nonzero(valid)
    if len(x) < 32:
        return np.empty((0, 3), dtype=np.float32)
    z = depth[y, x]
    near, far = np.quantile(z, [.02, .98])
    keep = (z >= near) & (z <= far)
    pixels = np.column_stack((x[keep] + .5, y[keep] + .5, np.ones(keep.sum())))
    camera_points = (pixels @ np.linalg.inv(intrinsics).T) * z[keep, None]
    world = camera_points @ pose[:3, :3].T + pose[:3, 3]
    _, indices = np.unique(np.floor(world / .03).astype(np.int64), axis=0, return_index=True)
    return world[indices].astype(np.float32)


def visible_geometry(points):
    """Robust bounds on observed points; PCA provides an axis with 180-degree ambiguity."""
    low, high = np.quantile(points, [.02, .98], axis=0)
    eigenvalues, axes = np.linalg.eigh(np.cov(points[:, :2].T))
    axis = axes[:, -1]
    if axis[0] < 0:
        axis = -axis
    rotation = np.array([[axis[0], -axis[1]], [axis[1], axis[0]]])
    local = np.column_stack((points[:, :2] @ rotation, points[:, 2]))
    local_low, local_high = np.quantile(local, [.02, .98], axis=0)
    return {"center_world_m": np.median(points, axis=0).tolist(), "visible_aabb_min_m": low.tolist(),
            "visible_aabb_max_m": high.tolist(), "visible_obb_size_xyz_m": (local_high - local_low).tolist(),
            "yaw_axis_deg": float(np.degrees(np.arctan2(axis[1], axis[0]))), "yaw_ambiguity_deg": 180,
            "xy_axis_eigenvalues": eigenvalues.tolist(), "partial_geometry": True,
            "note": "Visible-surface estimate; not a complete object size or a verified asset-search measurement."}


def associate(observations, clouds, distance=.12, overlap=.2):
    """Merge only same-category overlapping 3D surfaces across different views; keep same-view instances separate."""
    parents = list(range(len(observations)))
    views = [{item["view_id"]} for item in observations]
    trees = [cKDTree(points) if len(points) else None for points in clouds]
    edges = []
    for i, first in enumerate(observations):
        if trees[i] is None:
            continue
        for j in range(i + 1, len(observations)):
            second = observations[j]
            if first["category"] != second["category"] or first["view_id"] == second["view_id"] or trees[j] is None:
                continue
            fraction_i = float(np.mean(trees[j].query(clouds[i], distance_upper_bound=distance)[0] < distance))
            fraction_j = float(np.mean(trees[i].query(clouds[j], distance_upper_bound=distance)[0] < distance))
            score = min(fraction_i, fraction_j)
            if score >= overlap:
                edges.append((score, i, j))

    def root(index):
        while parents[index] != index:
            index = parents[index]
        return index

    rejected = []
    for score, i, j in sorted(edges, reverse=True):
        a, b = root(i), root(j)
        if a == b:
            continue
        if views[a] & views[b]:
            rejected.append({"first": observations[i]["id"], "second": observations[j]["id"],
                             "overlap": score, "reason": "would_merge_distinct_instances_from_the_same_view"})
            continue
        parents[b] = a
        views[a].update(views[b])
    groups = {}
    for i in range(len(observations)):
        groups.setdefault(root(i), []).append(i)
    return list(groups.values()), rejected


def annotated_pair(reference, candidate, detections, output, backend="OmniGibson"):
    """Diagnostic annotations are additional paired images; untouched review pairs remain available."""
    left = np.asarray(Image.open(reference)).copy()
    width, height = left.shape[1], left.shape[0]
    for item, mask in detections:
        color = np.array(list(hashlib.sha256(item["object_id"].encode()).digest()[:3]), dtype=np.float32) * .7 + 70
        left[mask] = (left[mask] * .75 + color * .25).round().astype(np.uint8)
    left = Image.fromarray(left)
    draw = ImageDraw.Draw(left)
    for item, _ in detections:
        x0, y0, x1, y1 = item["box_xyxy"]
        draw.rectangle((x0, y0, x1, y1), outline="yellow", width=2)
        draw.text((max(0, x0), max(0, y0)), f"{item['object_id']} {item['score']:.2f}",
                  fill="yellow", stroke_width=1, stroke_fill="black")
    panel = Image.new("RGB", (width * 2, height + 28), "white")
    panel.paste(left, (0, 28))
    with Image.open(candidate) as image:
        panel.paste(image, (width, 28))
    draw = ImageDraw.Draw(panel)
    name = reference.stem
    draw.text((8, 7), f"{name} | PLY + SAM3 annotations (diagnostic only)", fill="black")
    draw.text((width + 8, 7), f"{name} | {backend}", fill="black")
    panel.save(output)


def segment(args):
    # The checkpoint is supplied locally. Inference must not resolve or download another model.
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"
    import torch
    from sam3.model.sam3_image_processor import Sam3Processor

    if not args.checkpoint.is_file():
        raise FileNotFoundError(args.checkpoint)
    if not 0 < args.score < 1 or not 0 < args.merge_overlap <= 1 or args.merge_distance <= 0:
        raise ValueError("Score and overlap must be probabilities, and merge distance must be positive")
    cameras = json.loads(args.cameras.read_text())
    if cameras["units"] != "meters" or cameras["up_axis"] != "Z":
        raise ValueError("Expected the reconstruction's Z-up meter world frame")
    source_info = json.loads((args.reference / "render_info.json").read_text())
    if source_info["depth"] != "Expected camera-space Z, meters":
        raise ValueError("Expected camera-Z depth; Euclidean range requires a different unprojection")
    prompts, scope = select_prompts(json.loads(args.prompts.read_text()), args.stage, args.granularity)
    args.output.mkdir(parents=True, exist_ok=False)
    make_pairs(argparse.Namespace(cameras=args.cameras, reference=args.reference, candidate=args.candidate, output=args.output / "review"))
    (args.output / "masks").mkdir()
    (args.output / "surfaces").mkdir()
    (args.output / "annotated_review").mkdir()
    with args.checkpoint.open("rb") as checkpoint:
        checkpoint_hash = hashlib.file_digest(checkpoint, "sha256").hexdigest()
    model, weight_precision = load_model(args.checkpoint, args.model_dtype)
    processor = Sam3Processor(model, device="cuda", confidence_threshold=args.score)
    observations, clouds = [], []
    for view in cameras["views"]:
        name = view["id"]
        image = Image.open(args.reference / f"{name}.png")
        depth = np.load(args.reference / f"{name}.depth.npy")
        alpha = np.load(args.reference / f"{name}.alpha.npy")
        with torch.inference_mode(), torch.autocast("cuda", dtype=torch.bfloat16):
            state = processor.set_image(image)
            for category, prompt in prompts.items():
                processor.reset_all_prompts(state)
                result = processor.set_text_prompt(prompt=prompt["text"], state=state)
                masks = result["masks"][:, 0].cpu().numpy()
                boxes = result["boxes"].float().cpu().numpy()
                scores = result["scores"].float().cpu().numpy()
                for i, (mask, box, score) in enumerate(zip(masks, boxes, scores)):
                    identifier = f"{name}_{category}_{i:03d}"
                    points = lift_mask(mask, depth, alpha, np.array(cameras["intrinsics"]), np.array(view["camera_to_world_opencv"]))
                    Image.fromarray(mask.astype(np.uint8) * 255).save(args.output / "masks" / f"{identifier}.png")
                    np.savez_compressed(args.output / "surfaces" / f"{identifier}.npz", points_world=points)
                    observations.append({"id": identifier, "view_id": name, "category": category, "prompt": prompt["text"],
                                         "asset_categories": prompt.get("asset_categories", []), "score": float(score), "box_xyxy": box.tolist(),
                                         "mask_pixels": int(mask.sum()), "surface_samples": len(points),
                                         "mask": f"masks/{identifier}.png", "surface": f"surfaces/{identifier}.npz",
                                         "geometry": visible_geometry(points) if len(points) >= 32 else None,
                                         "geometry_status": "visible_surface_only" if len(points) >= 32 else "insufficient_depth_support"})
                    clouds.append(points)
                print(f"{name} {category}: {len(masks)} instances", flush=True)
        image.close()
    groups, conflicts = associate(observations, clouds, args.merge_distance, args.merge_overlap)
    objects = []
    for index, group in enumerate(groups):
        members = [observations[i] for i in group]
        category = members[0]["category"]
        identifier = f"{category}_{index:03d}"
        points = np.concatenate([clouds[i] for i in group])
        for item in members:
            item["object_id"] = identifier
        objects.append({"id": identifier, "category": category, "asset_categories": members[0]["asset_categories"],
                        "observations": [item["id"] for item in members], "views": sorted({item["view_id"] for item in members}),
                        "geometry": visible_geometry(points) if len(points) >= 32 else None,
                        "identity_status": "provisional_multiview" if len(members) > 1 else "single_view_unconfirmed",
                        "next_action": "review masks and occlusion; verify full dimensions before strict asset reuse"})
    for view in cameras["views"]:
        name = view["id"]
        detections = [(item, np.asarray(Image.open(args.output / item["mask"])) > 0) for item in observations if item["view_id"] == name]
        annotated_pair(args.reference / f"{name}.png", args.candidate / f"{name}.png", detections,
                       args.output / "annotated_review" / f"{name}_segmented_pair.png",
                       json.loads((args.candidate / "render_info.json").read_text())["backend"])
    report = {"checkpoint_sha256": checkpoint_hash, "sam3_version": importlib.metadata.version("sam3"),
              "model_dtype": args.model_dtype, "autocast_dtype": "bfloat16", "weight_precision": weight_precision,
              "model_loader_sha256": hashlib.sha256(Path(__file__).with_name("sam3_runtime.py").read_bytes()).hexdigest(),
              "camera_sha256": hashlib.sha256(args.cameras.read_bytes()).hexdigest(), "prompts": prompts, "scope": scope,
              "prompt_catalog_sha256": hashlib.sha256(args.prompts.read_bytes()).hexdigest(),
              "score_threshold": args.score, "alpha_threshold": .95, "merge_distance_m": args.merge_distance,
              "merge_overlap": args.merge_overlap, "observations": observations, "objects": objects, "association_conflicts": conflicts,
              "review": "review/review_manifest.json", "geometry_use": "measurement_reference_only",
              "limitations": ["Cross-view identities are hypotheses; never count them as verified scene inventory.",
                              "Occlusion and Gaussian depth mixing can bias visible bounds and yaw.",
                              "Masks and extracted surfaces must not become reconstruction geometry or textures."]}
    (args.output / "objects.json").write_text(json.dumps(report, indent=2, allow_nan=False) + "\n")
    print(f"Saved {len(observations)} observations and {len(objects)} provisional objects to {args.output}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--checkpoint", type=Path, required=True)
    parser.add_argument("--cameras", type=Path, required=True)
    parser.add_argument("--reference", type=Path, required=True)
    parser.add_argument("--candidate", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--prompts", type=Path, default=DEFAULT_PROMPTS)
    parser.add_argument("--stage", type=int, choices=(1, 2, 3, 4), default=1)
    parser.add_argument("--granularity", choices=GRANULARITIES, help="Cumulative prompt scope; default follows the stage")
    parser.add_argument("--model-dtype", choices=MODEL_DTYPES, default="float32",
                        help="Weight dtype; bfloat16 converts CPU weights before CUDA transfer to reduce peak GPU memory")
    parser.add_argument("--score", type=float, default=.5)
    parser.add_argument("--merge-distance", type=float, default=.12)
    parser.add_argument("--merge-overlap", type=float, default=.2)
    segment(parser.parse_args())


if __name__ == "__main__":
    main()
