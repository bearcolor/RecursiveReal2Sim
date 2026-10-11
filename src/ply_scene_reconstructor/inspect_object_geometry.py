"""Read-only geometry evidence from saved camera-Z depth, keypoints/ROIs/SAM masks and candidate scene boxes."""

import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
from PIL import Image
from scipy.ndimage import binary_erosion
from scipy.spatial.transform import Rotation

from .segment_ply_views import visible_geometry


DEFAULTS = {"alpha_min": .95, "patch_radius_px": 1, "patch_valid_fraction": .8, "patch_depth_spread_max_m": .05,
            "patch_center_difference_max_m": .02, "surface_valid_fraction": .8,
            "stride_px": 2, "mask_erode_px": 2, "plane_residual_max_m": .02, "plane_min_span_m": .02,
            "box_stride_px": 4, "box_tolerance_m": .1, "box_min_valid_rays": 32, "box_min_valid_fraction": .8,
            "box_contradiction_fraction": .9}


def rigid_transform(value, label):
    matrix = np.asarray(value, dtype=float)
    if matrix.shape != (4, 4) or not np.isfinite(matrix).all() or not np.allclose(matrix[3], [0, 0, 0, 1], atol=1e-7):
        raise ValueError(f"{label} must be a finite homogeneous 4x4 rigid transform")
    rotation = matrix[:3, :3]
    if not np.allclose(rotation.T @ rotation, np.eye(3), atol=1e-6) or not np.isclose(np.linalg.det(rotation), 1, atol=1e-6):
        raise ValueError(f"{label} must use a proper rotation, without scale, shear or reflection")
    return matrix


def camera_rays(xy, intrinsics, camera_to_scene):
    pixels = np.column_stack((np.asarray(xy) + .5, np.ones(len(xy))))
    return pixels @ np.linalg.inv(intrinsics).T @ camera_to_scene[:3, :3].T


def unproject(xy, depth, intrinsics, camera_to_scene):
    """Keep ray length unnormalized so its parameter is camera-Z in meters, not Euclidean range."""
    return camera_rays(xy, intrinsics, camera_to_scene) * np.asarray(depth)[:, None] + camera_to_scene[:3, 3]


def fit_plane(points, residual_max_m=.02, min_span_m=.02):
    points = np.asarray(points, dtype=float)
    if len(points) < 32:
        return {"status": "insufficient_points", "point_count": len(points)}
    center = points.mean(0)
    eigenvalues, axes = np.linalg.eigh(np.cov((points - center).T))
    residual = (points - center) @ axes[:, 0]
    rms, p95 = float(np.sqrt(np.mean(residual ** 2))), float(np.quantile(np.abs(residual), .95))
    report = {"point_count": len(points), "eigenvalues_m2": eigenvalues.tolist(), "rms_m": rms, "p95_m": p95,
              "secondary_span_std_m": float(np.sqrt(max(0, eigenvalues[1]))), "normal_sign_ambiguous": True}
    if eigenvalues[1] < min_span_m ** 2:
        return {**report, "status": "degenerate"}
    if p95 > residual_max_m or eigenvalues[0] / eigenvalues[1] > .1:
        return {**report, "status": "nonplanar"}
    normal = axes[:, 0]
    if normal[np.argmax(np.abs(normal))] < 0:
        normal = -normal
    return {**report, "status": "ok", "center_scene_m": center.tolist(), "normal_scene": normal.tolist(),
            "normal_axis_yaw_deg": float(np.degrees(np.arctan2(normal[1], normal[0]))) if np.linalg.norm(normal[:2]) > .1 else None}


def ray_box_intersections(origin, directions, center, size, rotation):
    """Slab intersections with a closed OBB. Returned t preserves the supplied ray parameterization."""
    half = np.asarray(size) / 2
    local_origin = (np.asarray(origin) - center) @ rotation
    local_directions = np.asarray(directions) @ rotation
    parallel = np.abs(local_directions) < 1e-12
    low = np.full(local_directions.shape, -np.inf)
    high = np.full(local_directions.shape, np.inf)
    np.divide(-half - local_origin, local_directions, out=low, where=~parallel)
    np.divide(half - local_origin, local_directions, out=high, where=~parallel)
    entry = np.where(parallel, -np.inf, np.minimum(low, high)).max(1)
    exit = np.where(parallel, np.inf, np.maximum(low, high)).min(1)
    outside_parallel = (parallel & (np.abs(local_origin) > half + 1e-12)).any(1)
    entry = np.maximum(entry, 0)
    hit = ~outside_parallel & np.isfinite(exit) & (exit > entry)
    return entry, exit, hit


def classify_box_depth(depth, alpha, near, far, hit, alpha_min=.95, tolerance_m=.1):
    valid = hit & np.isfinite(depth) & (depth > 0) & np.isfinite(alpha) & (alpha >= alpha_min)
    return {"invalid": hit & ~valid, "foreground": valid & (depth < near - tolerance_m),
            "in_volume": valid & (depth >= near - tolerance_m) & (depth <= far + tolerance_m),
            "behind": valid & (depth > far + tolerance_m)}


def provenance(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return {"path": str(path), "sha256": digest.hexdigest()}


def read_json(path):
    return json.loads(path.read_text())


def unique_items(items):
    indexed = {item["id"]: item for item in items}
    if len(indexed) != len(items):
        raise ValueError("IDs must be unique")
    return indexed


def load_source(spec, root, world_to_scene):
    camera_path, reference = (root / spec["cameras"]).resolve(), (root / spec["reference"]).resolve()
    if camera_path.read_bytes() != (reference / "cameras.json").read_bytes():
        raise ValueError("Reference cameras.json does not match the selected camera file")
    info_path = reference / "render_info.json"
    info = read_json(info_path)
    if info["depth"] != "Expected camera-space Z, meters":
        raise ValueError("Reference must declare Expected camera-space Z, meters depth")
    cameras = read_json(camera_path)
    if cameras["units"] != "meters" or cameras["up_axis"] != "Z":
        raise ValueError("Camera world must be meters and Z-up")
    k = np.asarray(cameras["intrinsics"], dtype=float)
    if k.shape != (3, 3) or not np.isfinite(k).all() or not np.allclose(k[2], [0, 0, 1]) or min(k[0, 0], k[1, 1]) <= 0:
        raise ValueError("Invalid pixel-center camera intrinsics")
    np.linalg.inv(k)
    view = unique_items(cameras["views"])[spec["view_id"]]
    pose = world_to_scene @ rigid_transform(view["camera_to_world_opencv"], "camera_to_world_opencv")
    depth_path, alpha_path = [reference / f"{spec['view_id']}.{kind}.npy" for kind in ("depth", "alpha")]
    depth, alpha = [np.load(path, allow_pickle=False) for path in (depth_path, alpha_path)]
    if depth.shape != (cameras["height"], cameras["width"]) or alpha.shape != depth.shape:
        raise ValueError("Depth/alpha resolution must match the camera")
    finite_alpha = alpha[np.isfinite(alpha)]
    if ((finite_alpha < 0) | (finite_alpha > 1)).any():
        raise ValueError("Alpha must contain coverage fractions in [0,1], not grayscale values")
    return {"k": k, "pose": pose, "depth": depth, "alpha": alpha,
            "provenance": {"view_id": view["id"], "width": cameras["width"], "height": cameras["height"],
                           "intrinsics": k.tolist(), "camera_to_world_opencv": view["camera_to_world_opencv"],
                           "camera_to_scene_opencv": pose.tolist(), "cameras": provenance(camera_path), "render_info": provenance(info_path),
                           "depth": provenance(depth_path), "alpha": provenance(alpha_path)}}


def valid_depth(source, alpha_min):
    depth, alpha = source["depth"], source["alpha"]
    return np.isfinite(depth) & (depth > 0) & np.isfinite(alpha) & (alpha >= alpha_min)


def pixel(value, width, height):
    xy = np.asarray(value)
    if xy.shape != (2,) or not np.isfinite(xy).all() or not np.equal(xy, np.floor(xy)).all():
        raise ValueError("Keypoints must be integer pixel indices of the original render")
    x, y = xy.astype(int)
    if not (0 <= x < width and 0 <= y < height):
        raise ValueError("Pixel is outside the original render; remove paired-image captions/column offsets explicitly")
    return int(x), int(y)


def measure_keypoints(spec, source, params):
    height, width = source["depth"].shape
    valid = valid_depth(source, params["alpha_min"])
    radius = params["patch_radius_px"]
    records, points = {}, []
    for name, xy in spec["keypoints"].items():
        x, y = pixel(xy, width, height)
        region = np.s_[max(0, y - radius):min(height, y + radius + 1), max(0, x - radius):min(width, x + radius + 1)]
        support = valid[region]
        values = source["depth"][region][support]
        record = {"pixel_xy": [x, y], "valid_pixel_count": int(support.sum()), "patch_pixel_count": int(support.size),
                  "valid_fraction": float(support.mean()), "point_scene_m": None}
        if not valid[y, x] or support.mean() < params["patch_valid_fraction"]:
            records[name] = {**record, "status": "insufficient_depth"}
            continue
        median, spread = float(np.median(values)), float(np.ptp(values))
        central = float(source["depth"][y, x])
        record.update(camera_z_m=median, central_camera_z_m=central, median_minus_center_m=median - central, depth_patch_spread_m=spread)
        if spread > params["patch_depth_spread_max_m"] or abs(median - central) > params["patch_center_difference_max_m"]:
            records[name] = {**record, "status": "unstable_depth"}
            continue
        point = unproject([[x, y]], [median], source["k"], source["pose"])[0]
        records[name] = {**record, "status": "ok", "point_scene_m": point.tolist()}
        points.append(point)
    return {"kind": "keypoints", "status": "ok" if points else "insufficient_depth", "keypoints": records}, np.asarray(points).reshape(-1, 3)


def measure_surface(spec, source, params, root):
    shape = source["depth"].shape
    if "mask" in spec:
        mask_path = (root / spec["mask"]).resolve()
        mask = np.load(mask_path, allow_pickle=False) if mask_path.suffix == ".npy" else np.asarray(Image.open(mask_path))
        if mask.shape != shape or not np.isin(mask, [0, 1, 255]).all():
            raise ValueError("Mask must be a same-resolution binary array or grayscale PNG (0/1/255)")
        selected = mask.astype(bool)
        if params["mask_erode_px"]:
            selected = binary_erosion(selected, iterations=params["mask_erode_px"])
        evidence = {"mask": provenance(mask_path), "kind": "mask"}
    else:
        x0, y0, x1, y1 = spec["roi_xyxy"]
        if any(int(v) != v for v in (x0, y0, x1, y1)) or not (0 <= x0 < x1 <= shape[1] and 0 <= y0 < y1 <= shape[0]):
            raise ValueError("ROI must be integer [x0,y0,x1,y1], upper bounds exclusive, inside original render")
        x0, y0, x1, y1 = map(int, (x0, y0, x1, y1))
        selected = np.zeros(shape, dtype=bool)
        selected[y0:y1, x0:x1] = True
        evidence = {"roi_xyxy": spec["roi_xyxy"], "kind": "roi"}
    sampled = np.zeros(shape, dtype=bool)
    sampled[::params["stride_px"], ::params["stride_px"]] = True
    selected &= sampled
    supported = selected & valid_depth(source, params["alpha_min"])
    y, x = np.nonzero(supported)
    points = unproject(np.column_stack((x, y)), source["depth"][supported], source["k"], source["pose"])
    fraction = float(len(points) / selected.sum()) if selected.any() else 0
    status = "insufficient_depth" if len(points) < 32 else "ok" if fraction >= params["surface_valid_fraction"] else "low_support"
    report = {**evidence, "selected_pixel_count": int(selected.sum()), "valid_pixel_count": len(points),
              "valid_fraction": fraction, "status": status}
    return report, points


def summarize_points(points):
    if len(points) < 3:
        return {"point_count": len(points), "status": "insufficient_points", "partial_geometry": True,
                "complete_object_dimensions_confirmed": False}
    geometry = visible_geometry(points)
    geometry = {key.replace("world", "scene"): value for key, value in geometry.items()}
    values = geometry["xy_axis_eigenvalues"]
    geometry["yaw_axis_reliable"] = bool(values[1] > .02 ** 2 and values[1] >= 2 * max(values[0], 1e-12))
    return {**geometry, "point_count": len(points), "status": "ok", "bounds_quantiles": [.02, .98],
            "complete_object_dimensions_confirmed": False}


def scene_box(item):
    center, size = np.asarray(item["bbox_center"], dtype=float), np.asarray(item["size_xyz_m"], dtype=float)
    if center.shape != (3,) or size.shape != (3,) or not np.isfinite([center, size]).all() or (size <= 0).any():
        raise ValueError("Object box requires finite bbox_center and positive size_xyz_m; position is not a bbox center")
    if "orientation_xyzw" in item:
        quaternion = np.asarray(item["orientation_xyzw"], dtype=float)
        if quaternion.shape != (4,) or not np.isclose(np.linalg.norm(quaternion), 1, atol=1e-6):
            raise ValueError("orientation_xyzw must be a unit quaternion")
        rotation = Rotation.from_quat(quaternion).as_matrix()
    else:
        rotation = Rotation.from_euler("z", item["yaw_deg"], degrees=True).as_matrix()
    pose = np.eye(4)
    pose[:3, :3] = rotation
    rigid_transform(pose, "object rotation")
    return center, size, rotation


def compare_points_to_box(points, item):
    center, size, rotation = scene_box(item)
    if not len(points):
        return {"scene_object_id": item["id"], "status": "insufficient_points"}
    local = (points - center) @ rotation
    offset = np.abs(local) - size / 2
    distance = np.linalg.norm(np.maximum(offset, 0), axis=1) + np.minimum(offset.max(1), 0)
    return {"scene_object_id": item["id"], "bbox_center_scene_m": center.tolist(), "configured_size_xyz_m": size.tolist(),
            "inside_fraction": float((distance <= 0).mean()), "signed_distance_to_box_p10_p50_p90_m": np.quantile(
                distance, [.1, .5, .9]).tolist(), "observed_span_in_box_axes_m": np.ptp(local, axis=0).tolist(),
            "note": "Visible points versus configured volume; this does not verify identity, full size or a surface match."}


def runtime_neighbors(points, items):
    if not len(points):
        return []
    neighbors = []
    for item in items:
        low, high = np.asarray(item["aabb_min"]), np.asarray(item["aabb_max"])
        if low.shape != (3,) or high.shape != (3,) or not np.isfinite([low, high]).all() or (high < low).any():
            raise ValueError("Invalid runtime AABB")
        offset = np.maximum(np.maximum(low - points, points - high), 0)
        distances = np.linalg.norm(offset, axis=1)
        neighbors.append({"id": item["id"], "median_distance_to_aabb_m": float(np.median(distances)),
                          "point_fraction_inside": float((distances == 0).mean())})
    return sorted(neighbors, key=lambda item: item["median_distance_to_aabb_m"])[:5]


def check_box(spec, source, item, params):
    center, size, rotation = scene_box(item)
    height, width = source["depth"].shape
    y, x = np.mgrid[0:height:params["box_stride_px"], 0:width:params["box_stride_px"]]
    xy = np.column_stack((x.ravel(), y.ravel()))
    directions = camera_rays(xy, source["k"], source["pose"])
    origin = source["pose"][:3, 3]
    near, far, hit = ray_box_intersections(origin, directions, center, size, rotation)
    box_hit_count = int(hit.sum())
    if "entry_scene_z_range_m" in spec:
        low, high = spec["entry_scene_z_range_m"]
        if not np.isfinite([low, high]).all() or low >= high:
            raise ValueError("entry_scene_z_range_m must be increasing finite bounds")
        entry_z = origin[2] + directions[:, 2] * near
        hit &= (entry_z >= low) & (entry_z <= high)
    masks = classify_box_depth(source["depth"][xy[:, 1], xy[:, 0]], source["alpha"][xy[:, 1], xy[:, 0]], near, far, hit,
                               params["alpha_min"], params["box_tolerance_m"])
    counts = {key: int(mask.sum()) for key, mask in masks.items()}
    valid_count = sum(counts[key] for key in ("foreground", "in_volume", "behind"))
    hit_count = int(hit.sum())
    fraction = valid_count / hit_count if hit_count else 0
    behind_fraction = counts["behind"] / valid_count if valid_count else 0
    if valid_count < params["box_min_valid_rays"] or fraction < params["box_min_valid_fraction"]:
        status = "insufficient_depth"
    elif behind_fraction >= params["box_contradiction_fraction"]:
        status = "depth_contradicts_candidate_volume"
    elif counts["foreground"] / valid_count >= params["box_contradiction_fraction"]:
        status = "foreground_occluded"
    elif counts["in_volume"] / valid_count >= params["box_contradiction_fraction"]:
        status = "depth_compatible_with_candidate_volume"
    else:
        status = "mixed_depth_evidence"
    behind_xy = xy[masks["behind"]]
    gap = source["depth"][behind_xy[:, 1], behind_xy[:, 0]] - far[masks["behind"]]
    selected_xy = xy[hit]
    return {"view": spec["view"], "status": status, "sampled_ray_count": len(xy), "box_hit_ray_count_before_z_selection": box_hit_count,
            "intersecting_ray_count": hit_count, "valid_ray_count": valid_count,
            "valid_fraction": fraction, "counts": counts, "behind_fraction_of_valid_rays": behind_fraction,
            "camera_inside_box": bool((np.abs((origin - center) @ rotation) < size / 2).all()),
            "sampled_pixel_bounds_xyxy_inclusive": [*selected_xy.min(0).tolist(), *selected_xy.max(0).tolist()] if hit_count else None,
            "behind_camera_z_clearance_p10_p50_p90_m": np.quantile(gap, [.1, .5, .9]).tolist() if len(gap) else None,
            "evidence_pixels_xy": {key: xy[mask][:12].tolist() for key, mask in masks.items()},
            "note": "In-volume depth is compatible, not identity confirmation. Behind-volume depth challenges this solid bbox placement; "
                    "review gaps, transparency and expected-depth mixing."}


def parameters(overrides):
    unknown = overrides.keys() - DEFAULTS.keys()
    if unknown:
        raise ValueError(f"Unknown parameters: {sorted(unknown)}")
    params = {**DEFAULTS, **overrides}
    for key in ("patch_radius_px", "mask_erode_px", "stride_px", "box_stride_px", "box_min_valid_rays"):
        if not isinstance(params[key], int) or params[key] < (0 if key in ("patch_radius_px", "mask_erode_px") else 1):
            raise ValueError(f"{key} must be an integer in its documented range")
    for key in ("alpha_min", "patch_valid_fraction", "surface_valid_fraction", "box_min_valid_fraction", "box_contradiction_fraction"):
        if not np.isfinite(params[key]) or not 0 < params[key] <= 1:
            raise ValueError(f"{key} must be in (0,1]")
    for key in ("patch_depth_spread_max_m", "patch_center_difference_max_m", "plane_residual_max_m", "plane_min_span_m", "box_tolerance_m"):
        if not np.isfinite(params[key]) or params[key] <= 0:
            raise ValueError(f"{key} must be positive and finite")
    return params


def inspect(query_path):
    query_path = Path(query_path).resolve()
    root, query = query_path.parent, read_json(query_path)
    if query["schema_version"] != 1 or query["depth_convention"] != "camera_z_m":
        raise ValueError("Expected schema_version 1 and explicit depth_convention camera_z_m")
    if not query["sources"] or not (query.get("selections") or query.get("box_checks")):
        raise ValueError("Query needs sources and at least one selection or box check")
    transform = rigid_transform(query["world_to_scene"], "world_to_scene")
    params = parameters(query.get("parameters", {}))
    sources = {name: load_source(spec, root, transform) for name, spec in query["sources"].items()}
    manifest_path = (root / query["manifest"]).resolve() if "manifest" in query else None
    runtime_path = (root / query["runtime_objects"]).resolve() if "runtime_objects" in query else None
    manifest = read_json(manifest_path) if manifest_path else {}
    objects = unique_items(manifest.get("objects", []) + manifest.get("visual_prototypes", []))
    runtime = read_json(runtime_path) if runtime_path else None
    selections, clouds = {}, {}
    for name, spec in unique_items(query.get("selections", [])).items():
        if sum(key in spec for key in ("keypoints", "roi_xyxy", "mask")) != 1:
            raise ValueError("Each selection requires exactly one of keypoints, roi_xyxy or mask")
        source = sources[spec["view"]]
        if "keypoints" in spec:
            evidence, points = measure_keypoints(spec, source, params)
        else:
            evidence, points = measure_surface(spec, source, params, root)
        eligible = evidence["status"] == "ok"
        selections[name] = {**evidence, "view": spec["view"], "geometry": summarize_points(points), "eligible_for_group_measurement": eligible}
        if spec.get("fit_plane", False):
            selections[name]["plane"] = fit_plane(points, params["plane_residual_max_m"], params["plane_min_span_m"]) if eligible else {
                "status": "insufficient_depth", "selection_status": evidence["status"]}
        clouds[name] = points if eligible else np.empty((0, 3))
    groups = {}
    for name, spec in unique_items(query.get("groups", [])).items():
        if not spec["selections"] or len(set(spec["selections"])) != len(spec["selections"]):
            raise ValueError("A group needs distinct selection IDs")
        points = np.concatenate([clouds[selection] for selection in spec["selections"]])
        groups[name] = {"selections": spec["selections"], "association": "user_asserted_not_automatically_verified",
                        "point_counts_by_selection": {selection: len(clouds[selection]) for selection in spec["selections"]},
                        "excluded_selections": {selection: selections[selection]["status"] for selection in spec["selections"]
                                                if not selections[selection]["eligible_for_group_measurement"]},
                        "geometry": summarize_points(points)}
        if spec.get("fit_plane", False):
            groups[name]["plane"] = fit_plane(points, params["plane_residual_max_m"], params["plane_min_span_m"])
        if "scene_object_id" in spec:
            groups[name]["candidate_comparison"] = compare_points_to_box(points, objects[spec["scene_object_id"]])
        if runtime is not None:
            groups[name]["runtime_aabb_neighbors"] = runtime_neighbors(points, runtime)
    relations = {}
    for name, spec in unique_items(query.get("relations", [])).items():
        endpoints = [selections[selection]["keypoints"][keypoint] for selection, keypoint in (spec["from"], spec["to"])]
        if any(point["status"] != "ok" for point in endpoints):
            relations[name] = {"status": "insufficient_depth", "from": spec["from"], "to": spec["to"]}
            continue
        delta = np.asarray(endpoints[1]["point_scene_m"]) - endpoints[0]["point_scene_m"]
        relations[name] = {"status": "ok", "from": spec["from"], "to": spec["to"], "delta_scene_xyz_m": delta.tolist(),
                           "distance_m": float(np.linalg.norm(delta)), "horizontal_distance_m": float(np.linalg.norm(delta[:2]))}
    correspondences = {}
    for name, spec in unique_items(query.get("correspondences", [])).items():
        if len(spec["points"]) < 2 or len({tuple(point) for point in spec["points"]}) != len(spec["points"]):
            raise ValueError("Correspondences need at least two distinct keypoints")
        if len({selections[selection]["view"] for selection, _ in spec["points"]}) < 2:
            raise ValueError("Correspondences must span at least two source views")
        tolerance = spec["tolerance_m"]
        if not np.isfinite(tolerance) or tolerance <= 0:
            raise ValueError("Correspondence tolerance_m must be positive and finite")
        endpoints = [selections[selection]["keypoints"][keypoint] for selection, keypoint in spec["points"]]
        record = {"points": spec["points"], "tolerance_m": tolerance, "identity": "user_asserted_same_physical_point"}
        if any(point["status"] != "ok" for point in endpoints):
            correspondences[name] = {**record, "status": "insufficient_depth"}
            continue
        positions = np.asarray([point["point_scene_m"] for point in endpoints])
        max_separation = float(np.linalg.norm(positions[:, None] - positions[None, :], axis=2).max())
        consistent = max_separation <= tolerance
        correspondences[name] = {**record, "status": "consistent" if consistent else "inconsistent",
                                 "maximum_pairwise_distance_m": max_separation, "points_scene_m": positions.tolist(),
                                 "mean_point_scene_m": positions.mean(0).tolist() if consistent else None}
    checks = {}
    for name, spec in unique_items(query.get("box_checks", [])).items():
        item = objects[spec["scene_object_id"]]
        center, size, rotation = scene_box(item)
        views = [check_box({**spec, "view": view}, sources[view], item, params) for view in spec["views"]]
        if not views or len(set(spec["views"])) != len(views):
            raise ValueError("Box checks need distinct source view IDs")
        checks[name] = {"scene_object_id": item["id"], "bbox_center_scene_m": center.tolist(), "size_xyz_m": size.tolist(),
                        "rotation_scene": rotation.tolist(), "views": views, "review_required": True,
                        "view_status_disagreement": len({view["status"] for view in views}) > 1,
                        "selection": {"entry_scene_z_range_m": spec.get("entry_scene_z_range_m")}}
    return {"schema_version": 1, "mode": "read_only_geometry_evidence", "units": "meters", "depth_convention": "camera_z_m",
            "world_to_scene": transform.tolist(), "parameters": params,
            "provenance": {"query": provenance(query_path), "tool": provenance(Path(__file__).resolve()),
                           "visible_geometry_module": provenance(Path(__file__).with_name("segment_ply_views.py")),
                           "manifest": provenance(manifest_path) if manifest_path else None,
                           "runtime_objects": provenance(runtime_path) if runtime_path else None,
                           "sources": {name: source["provenance"] for name, source in sources.items()}},
            "selections": selections, "groups": groups, "relations": relations, "correspondences": correspondences, "box_checks": checks,
            "limitations": ["All bounds describe visible samples, never confirmed full object dimensions.",
                            "Selection/group identity is supplied by the caller, not verified by SAM or geometry.",
                            "Expected Gaussian depth may mix surfaces even at high alpha; no calibrated confidence is claimed.",
                            "Box contradiction is evidence about a proposed solid volume, not automatic absence or deletion."]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--query", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    report = inspect(args.query)
    encoded = json.dumps(report, indent=2, allow_nan=False) + "\n"
    with args.output.open("x") as stream:
        stream.write(encoded)
    print(f"Saved geometry evidence to {args.output}")


if __name__ == "__main__":
    main()
