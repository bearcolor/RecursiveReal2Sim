# /// script
# requires-python = ">=3.10"
# dependencies = ["numpy", "scipy", "Pillow"]
# ///
"""Plan target-specific diagnostic cameras, then inspect saved reference depth without launching a renderer."""

import argparse
import json
from pathlib import Path

import numpy as np
from PIL import Image
from scipy.ndimage import distance_transform_edt
from scipy.spatial.transform import Rotation

from inspect_object_geometry import (camera_rays, classify_box_depth, load_source, provenance, ray_box_intersections,
                                     read_json, rigid_transform, scene_box, unique_items)


DEFAULTS = {"width": 960, "height": 640, "vertical_fov_deg": 65., "framing_margin": 1.25, "clearance_m": .35,
            "min_projected_side_px": 64., "min_in_frame_fraction": .95, "stride_px": 4, "alpha_min": .95,
            "depth_tolerance_m": .1, "min_valid_rays": 32, "min_valid_fraction": .8, "min_in_volume_fraction": .5}
LIMITATIONS = ["Diagnostic cameras supplement, and never replace, fresh random ten-view evaluation.",
               "Camera poses use reference world; both rendered scenes must already be aligned to that same world.",
               "Known-map and measured-box clearance do not prove full three-dimensional collision freedom.",
               "In-volume expected depth supports a region, not object identity, complete dimensions or semantic coverage.",
               "Occlusion, gaps, transparency and Gaussian expected-depth mixing require paired visual review."]


def parameters(overrides):
    if overrides.keys() - DEFAULTS.keys():
        raise ValueError(f"Unknown parameters: {sorted(overrides.keys() - DEFAULTS.keys())}")
    values = {**DEFAULTS, **overrides}
    for key in ("width", "height", "stride_px", "min_valid_rays"):
        if not isinstance(values[key], int) or values[key] < 1:
            raise ValueError(f"{key} must be a positive integer")
    for key in ("framing_margin", "min_projected_side_px", "depth_tolerance_m"):
        if not np.isfinite(values[key]) or values[key] <= 0:
            raise ValueError(f"{key} must be positive and finite")
    if values["framing_margin"] < 1 or not np.isfinite(values["clearance_m"]) or values["clearance_m"] < 0:
        raise ValueError("framing_margin must be at least one and clearance_m must be nonnegative and finite")
    if not np.isfinite(values["vertical_fov_deg"]) or not 0 < values["vertical_fov_deg"] < 180:
        raise ValueError("vertical_fov_deg must be in (0,180)")
    for key in ("min_in_frame_fraction", "alpha_min", "min_valid_fraction", "min_in_volume_fraction"):
        if not np.isfinite(values[key]) or not 0 < values[key] <= 1:
            raise ValueError(f"{key} must be in (0,1]")
    return values


def camera_pose(position, target):
    forward = target - position
    forward /= np.linalg.norm(forward)
    right = np.cross(forward, [0, 0, 1])
    right /= np.linalg.norm(right)
    pose = np.eye(4)
    pose[:3, :3], pose[:3, 3] = np.column_stack((right, np.cross(forward, right), forward)), position
    return pose


def point_box_distance(point, item):
    center, size, rotation = scene_box(item)
    return float(np.linalg.norm(np.maximum(np.abs((point - center) @ rotation) - size / 2, 0)))


def projected_box(target, pose, intrinsics, width, height):
    center, size, rotation = scene_box(target)
    corners = np.array([[x, y, z] for x in [-1, 1] for y in [-1, 1] for z in [-1, 1]]) * size / 2
    camera = (corners @ rotation.T + center - pose[:3, 3]) @ pose[:3, :3]
    if (camera[:, 2] <= .05).any():
        return {"status": "crosses_near_plane", "bbox_xyxy_px": None, "in_frame_bbox_fraction": 0., "minimum_side_px": 0.}
    pixels = camera @ intrinsics.T
    pixels = pixels[:, :2] / pixels[:, 2, None]
    low, high = pixels.min(0), pixels.max(0)
    sides = high - low
    clipped = np.maximum(0, np.minimum(high, [width, height]) - np.maximum(low, 0))
    fraction = float(np.prod(clipped) / np.prod(sides))
    return {"status": "projected", "bbox_xyxy_px": [*low.tolist(), *high.tolist()],
            "in_frame_bbox_fraction": fraction, "minimum_side_px": float(sides.min()),
            "note": "Fraction refers to the projected enclosing rectangle, not a semantic object mask."}


def plan(query_path, output):
    if output.exists():
        raise FileExistsError(output)
    query_path = query_path.resolve()
    query, root = read_json(query_path), query_path.parent
    if query["schema_version"] != 1 or query["units"] != "meters" or query["up_axis"] != "Z":
        raise ValueError("Expected schema_version 1, meters and Z-up scene coordinates")
    transform = rigid_transform(query["scene_to_world"], "scene_to_world")
    target, params = query["target"], parameters(query.get("parameters", {}))
    center, size, rotation = scene_box(target)
    if not target["id"] or "yaw_deg" not in target or "orientation_xyzw" in target:
        raise ValueError("Target requires an id and yaw_deg; this planner uses upright scene OBBs")
    map_spec = query["free_space"]
    map_path = (root / map_spec["path"]).resolve()
    resolution = map_spec["resolution_m"]
    origin = np.asarray(map_spec["origin_xy"], dtype=float)
    heights = np.asarray(map_spec["measured_height_range_scene_m"], dtype=float)
    if not np.isfinite(resolution) or resolution <= 0 or origin.shape != (2,) or not np.isfinite(origin).all():
        raise ValueError("Map requires positive resolution_m and finite origin_xy")
    if heights.shape != (2,) or not np.isfinite(heights).all() or heights[0] >= heights[1]:
        raise ValueError("Map requires an increasing measured_height_range_scene_m")
    free = np.asarray(Image.open(map_path).convert("L")) == 255
    distances = distance_transform_edt(np.pad(free, 1, constant_values=False))[1:-1, 1:-1] * resolution
    obstacles_path = (root / query["obstacle_evidence"]).resolve()
    evidence = read_json(obstacles_path)
    if (evidence["schema_version"] != 1 or evidence["units"] != "meters" or evidence["up_axis"] != "Z"
            or evidence["coordinate_frame"] != "scene" or evidence["coverage"] != "partial"):
        raise ValueError("Obstacle evidence requires schema 1, meters, Z-up scene frame and explicit partial coverage")
    obstacles = unique_items(evidence["boxes"])
    for box in obstacles.values():
        scene_box(box)
    focal = params["height"] / (2 * np.tan(np.deg2rad(params["vertical_fov_deg"]) / 2))
    intrinsics = np.array([[focal, 0, params["width"] / 2], [0, focal, params["height"] / 2], [0, 0, 1.]])
    half_fov = min(np.arctan(params["width"] / (2 * focal)), np.deg2rad(params["vertical_fov_deg"]) / 2)
    distance = np.linalg.norm(size / 2) / np.sin(half_fov) * params["framing_margin"] + params["clearance_m"]
    candidates, views = [], []
    for name, bearing, elevation in [("front", 0, 15), ("left", -35, 15), ("right", 35, 15), ("high", 0, 55)]:
        direction = Rotation.from_euler("z", bearing, degrees=True).apply(rotation @ [0, -1, 0])
        position = center + distance * (direction * np.cos(np.deg2rad(elevation)) + [0, 0, np.sin(np.deg2rad(elevation))])
        pose = camera_pose(position, center)
        col = int(np.floor((position[0] - origin[0]) / resolution))
        row = free.shape[0] - 1 - int(np.floor((position[1] - origin[1]) / resolution))
        reasons = []
        map_clearance = None
        if not (0 <= row < free.shape[0] and 0 <= col < free.shape[1]):
            reasons.append("outside_measured_map")
        elif not free[row, col]:
            reasons.append("occupied_or_unknown_map_cell")
        else:
            cell_center = origin + [(col + .5) * resolution, (free.shape[0] - row - .5) * resolution]
            camera_offset = np.linalg.norm(position[:2] - cell_center)
            map_clearance = float(max(0, distances[row, col] - resolution / np.sqrt(2) - camera_offset))
            if map_clearance <= params["clearance_m"]:
                reasons.append("insufficient_map_clearance")
        if not heights[0] <= position[2] <= heights[1]:
            reasons.append("outside_measured_map_height_range")
        obstacle_distances = [{"id": item["id"], "distance_m": point_box_distance(position, item)}
                              for item in obstacles.values()]
        for item in obstacle_distances:
            if item["distance_m"] <= params["clearance_m"]:
                reasons.append(f"measured_obstacle_clearance:{item['id']}")
        target_distance = point_box_distance(position, target)
        if target_distance <= params["clearance_m"]:
            reasons.append("target_volume_clearance")
        projection = projected_box(target, pose, intrinsics, params["width"], params["height"])
        if projection["in_frame_bbox_fraction"] < params["min_in_frame_fraction"]:
            reasons.append("target_not_framed")
        if projection["minimum_side_px"] < params["min_projected_side_px"]:
            reasons.append("target_too_small_in_pixels")
        world_pose = transform @ pose
        identifier = f"diagnostic_{name}"
        candidates.append({"id": identifier, "status": "rejected" if reasons else "candidate_requires_capture",
                           "rejection_reasons": reasons, "position_scene_m": position.tolist(),
                           "camera_to_scene_opencv": pose.tolist(), "target_distance_m": float(distance),
                           "map_clearance_lower_bound_m": map_clearance, "target_box_clearance_m": target_distance,
                           "measured_obstacle_distances": obstacle_distances, "obstacle_coverage": "partial",
                           "collision_free_confirmed": False, "projection": projection})
        if not reasons:
            views.append({"id": identifier, "camera_to_world_opencv": world_pose.tolist(),
                          "position": world_pose[:3, 3].tolist(),
                          "orientation_xyzw_opengl": Rotation.from_matrix(world_pose[:3, :3] @ np.diag([1, -1, -1])).as_quat().tolist()})
    cameras = {"schema_version": 1, "seed": None, "units": "meters", "up_axis": "Z", "width": params["width"],
               "height": params["height"], "vertical_fov_deg": params["vertical_fov_deg"], "intrinsics": intrinsics.tolist(),
               "purpose": "supplemental_fixed_object_diagnostic", "views": views}
    output.mkdir(parents=True, exist_ok=False)
    cameras_path = output.resolve() / "cameras.json"
    cameras_path.write_text(json.dumps(cameras, indent=2, allow_nan=False) + "\n")
    report = {"schema_version": 1, "mode": "read_only_diagnostic_view_plan", "status": "candidates" if views else "no_candidates",
              "units": "meters", "up_axis": "Z", "target": target, "scene_to_world": transform.tolist(), "parameters": params,
              "front_convention": "Target local -Y is the nominal front; semantic front is not inferred.",
              "free_space": map_spec, "candidates": candidates, "cameras": provenance(cameras_path),
              "provenance": {"query": provenance(query_path), "free_space_map": provenance(map_path),
                             "obstacle_evidence": provenance(obstacles_path), "tool": provenance(Path(__file__).resolve()),
                             "geometry_module": provenance(Path(__file__).with_name("inspect_object_geometry.py").resolve())},
              "limitations": LIMITATIONS}
    (output / "plan.json").write_text(json.dumps(report, indent=2, allow_nan=False) + "\n")
    print(f"Saved {len(views)} diagnostic camera candidates and {len(candidates) - len(views)} rejections in {output}")


def validate(plan_path, reference, output):
    if output.exists():
        raise FileExistsError(output)
    plan_path, reference = plan_path.resolve(), reference.resolve()
    report = read_json(plan_path)
    if report["schema_version"] != 1 or report["mode"] != "read_only_diagnostic_view_plan":
        raise ValueError("Expected a schema 1 diagnostic view plan")
    cameras_path = Path(report["cameras"]["path"])
    if provenance(cameras_path)["sha256"] != report["cameras"]["sha256"]:
        raise ValueError("Camera manifest has changed since planning")
    cameras = read_json(cameras_path)
    params, target = parameters(report["parameters"]), report["target"]
    world_to_scene = np.linalg.inv(rigid_transform(report["scene_to_world"], "scene_to_world"))
    center, size, rotation = scene_box(target)
    if Path(read_json(reference / "render_info.json")["source"]).suffix.lower() != ".ply":
        raise ValueError("Reference render must identify its original PLY source")
    if not cameras["views"]:
        raise ValueError("Plan has no camera candidates to validate")
    planned = unique_items(report["candidates"])
    views, sources = [], {}
    for view in cameras["views"]:
        identifier = view["id"]
        candidate = planned[identifier]
        if candidate["status"] != "candidate_requires_capture":
            raise ValueError("Camera is not an eligible planned candidate")
        source = load_source({"cameras": str(cameras_path), "reference": str(reference), "view_id": identifier},
                             plan_path.parent, world_to_scene)
        if not np.allclose(source["pose"], candidate["camera_to_scene_opencv"], atol=1e-7):
            raise ValueError("Captured camera pose differs from the planned scene pose")
        projection = projected_box(target, source["pose"], source["k"], cameras["width"], cameras["height"])
        y, x = np.mgrid[0:cameras["height"]:params["stride_px"], 0:cameras["width"]:params["stride_px"]]
        xy = np.column_stack((x.ravel(), y.ravel()))
        near, far, hit = ray_box_intersections(source["pose"][:3, 3], camera_rays(xy, source["k"], source["pose"]),
                                               center, size, rotation)
        masks = classify_box_depth(source["depth"][xy[:, 1], xy[:, 0]], source["alpha"][xy[:, 1], xy[:, 0]],
                                   near, far, hit, params["alpha_min"], params["depth_tolerance_m"])
        counts = {key: int(mask.sum()) for key, mask in masks.items()}
        valid = sum(counts[key] for key in ("foreground", "in_volume", "behind"))
        valid_fraction = valid / int(hit.sum()) if hit.any() else 0.
        fractions = {key: counts[key] / valid if valid else 0. for key in ("foreground", "in_volume", "behind")}
        framing = (projection["in_frame_bbox_fraction"] >= params["min_in_frame_fraction"]
                   and projection["minimum_side_px"] >= params["min_projected_side_px"])
        if not framing:
            status = "target_not_framed"
        elif valid < params["min_valid_rays"] or valid_fraction < params["min_valid_fraction"]:
            status = "low_support"
        elif fractions["foreground"] >= .8:
            status = "foreground_occluded"
        elif fractions["behind"] >= .8:
            status = "no_volume_depth_support"
        elif fractions["in_volume"] >= params["min_in_volume_fraction"]:
            status = "reference_depth_supported"
        else:
            status = "mixed_depth_unconfirmed"
        views.append({"id": identifier, "status": status, "numeric_diagnostic_checks_pass": status == "reference_depth_supported",
                      "projection": projection, "target_hit_ray_count": int(hit.sum()), "valid_ray_count": valid,
                      "valid_fraction": valid_fraction, "depth_counts": counts, "fractions_of_valid_rays": fractions,
                      "semantic_identity_confirmed": False, "collision_free_confirmed": False, "review_required": True})
        sources[identifier] = source["provenance"]
    result = {"schema_version": 1, "mode": "read_only_diagnostic_capture_evidence", "target": target,
              "scene_to_world": report["scene_to_world"], "parameters": params, "views": views,
              "supported_view_count": sum(view["numeric_diagnostic_checks_pass"] for view in views),
              "provenance": {"plan": provenance(plan_path), "cameras": provenance(cameras_path), "sources": sources,
                             "tool": provenance(Path(__file__).resolve()),
                             "geometry_module": provenance(Path(__file__).with_name("inspect_object_geometry.py").resolve())},
              "limitations": LIMITATIONS}
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("x") as stream:
        stream.write(json.dumps(result, indent=2, allow_nan=False) + "\n")
    print(f"Saved diagnostic capture evidence for {len(views)} views in {output}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    planner = commands.add_parser("plan", help="Write a new directory containing cameras.json and plan.json")
    planner.add_argument("--query", type=Path, required=True)
    planner.add_argument("--output", type=Path, required=True)
    validator = commands.add_parser("validate", help="Read saved reference camera-Z depth/alpha and write a new evidence JSON")
    validator.add_argument("--plan", type=Path, required=True)
    validator.add_argument("--reference", type=Path, required=True)
    validator.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.command == "plan":
        plan(args.query, args.output)
    else:
        validate(args.plan, args.reference, args.output)


if __name__ == "__main__":
    main()
