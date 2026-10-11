# /// script
# requires-python = ">=3.10"
# dependencies = ["numpy", "scipy", "Pillow", "plyfile"]
# ///
"""Persistent, editable PLY vertex instances from paired renders and optional SAM masks; CPU only."""

import argparse
import hashlib
import json
from pathlib import Path
import re

import numpy as np
from PIL import Image
from plyfile import PlyData
from scipy.ndimage import binary_erosion
from scipy.special import expit
from scipy.spatial.transform import Rotation

from inspect_object_geometry import provenance, read_json, rigid_transform, unique_items


DEFAULTS = {"alpha_min": .95, "depth_tolerance_m": .03, "opacity_min": .5, "max_gaussian_scale_m": .1,
            "mask_erode_px": 2, "association_overlap": .5, "association_margin": .15, "association_min_points": 32}


def safe_id(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", value):
        raise ValueError(f"IDs must contain only letters, digits, underscores or hyphens: {value!r}")
    return value


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n")


def read_points(path, parameters):
    vertices = PlyData.read(path)["vertex"].data
    xyz = np.column_stack([vertices[key] for key in ("x", "y", "z")]).astype(np.float64)
    if not np.isfinite(xyz).all():
        raise ValueError("PLY vertex coordinates must be finite")
    fields = set(vertices.dtype.names)
    gs_fields = {"opacity", "scale_0", "scale_1", "scale_2", "rot_0", "rot_1", "rot_2", "rot_3", "f_dc_0", "f_dc_1", "f_dc_2"}
    is_gs = bool(fields & gs_fields)
    if is_gs and not gs_fields <= fields:
        raise ValueError("Expected standard uncompressed 3DGS properties; decode compressed or incomplete PLY first")
    eligible = np.ones(len(xyz), dtype=bool)
    if is_gs:
        scales = np.column_stack([vertices[f"scale_{axis}"] for axis in range(3)])
        eligible &= np.isfinite(scales).all(1) & np.isfinite(vertices["opacity"])
        eligible &= expit(vertices["opacity"]) >= parameters["opacity_min"]
        eligible &= scales.max(1) <= np.log(parameters["max_gaussian_scale_m"])
    return xyz, eligible, "3dgs" if is_gs else "point_cloud"


def project_visible(xyz, eligible, source, view, parameters):
    """Conservative center projection, NOT per-pixel Gaussian rasterizer contribution attribution."""
    camera = source["camera_data"]
    pose = rigid_transform(view["camera_to_world_opencv"], "camera_to_world_opencv")
    points = (xyz - pose[:3, 3]) @ pose[:3, :3]
    indices = np.flatnonzero(eligible & (points[:, 2] > .05) & (points[:, 2] < 100))
    projected = points[indices] @ np.asarray(camera["intrinsics"]).T
    pixels = np.floor(projected[:, :2] / projected[:, 2, None]).astype(np.int64)
    width, height = camera["width"], camera["height"]
    inside = (pixels[:, 0] >= 0) & (pixels[:, 0] < width) & (pixels[:, 1] >= 0) & (pixels[:, 1] < height)
    indices, pixels = indices[inside], pixels[inside]
    reference = Path(source["reference"])
    depth, alpha = [np.load(reference / f"{view['id']}.{kind}.npy", allow_pickle=False) for kind in ("depth", "alpha")]
    if depth.shape != (height, width) or alpha.shape != depth.shape:
        raise ValueError("Depth and alpha must match original camera resolution")
    d, a = depth[pixels[:, 1], pixels[:, 0]], alpha[pixels[:, 1], pixels[:, 0]]
    error = np.abs(points[indices, 2] - d)
    keep = np.isfinite(d) & (d > 0) & np.isfinite(a) & (a >= parameters["alpha_min"])
    keep &= error <= parameters["depth_tolerance_m"]
    return {"indices": indices[keep], "pixels": pixels[keep], "depth_residual_m": error[keep]}


def selection_indices(selector, sources, projections, root, count):
    kinds = set(selector) & {"point_xy", "box_xyxy", "mask", "point_indices"}
    if len(kinds) != 1:
        raise ValueError("Selection requires exactly one point, box, mask or original point_indices list")
    if "point_indices" in selector:
        values = np.asarray(selector["point_indices"])
        if values.ndim != 1 or not np.isfinite(values).all() or not np.equal(values, np.floor(values)).all():
            raise ValueError("point_indices must be integer original PLY vertex indices")
        if len(values) and (values.min() < 0 or values.max() >= count):
            raise ValueError("Point index outside the source PLY")
        return np.unique(values.astype(np.int64)), {"kind": "explicit_original_vertex_indices"}
    source, view_id = sources[selector["source"]], selector["view"]
    projection = projections[(source["id"], view_id)]
    width, height = source["camera_data"]["width"], source["camera_data"]["height"]
    x, y = projection["pixels"].T
    evidence = {"source": source["id"], "view": view_id, "selector": selector}
    if "mask" in selector:
        path = (root / selector["mask"]).resolve()
        mask = np.asarray(Image.open(path))
        if mask.shape != (height, width):
            raise ValueError("Mask must be a single-channel original-resolution image")
        mask = mask > 0
        erosion = selector.get("erode_px", 0)
        if not isinstance(erosion, int) or erosion < 0:
            raise ValueError("erode_px must be a nonnegative integer")
        if erosion:
            mask = binary_erosion(mask, iterations=erosion)
        keep = mask[y, x]
        evidence["mask"] = provenance(path)
    elif "box_xyxy" in selector:
        x0, y0, x1, y1 = selector["box_xyxy"]
        if not (0 <= x0 < x1 <= width and 0 <= y0 < y1 <= height):
            raise ValueError("Box must have positive area inside the original image; x1/y1 are exclusive")
        keep = (x >= x0) & (x < x1) & (y >= y0) & (y < y1)
    else:
        px, py = selector["point_xy"]
        radius = selector.get("radius_px", 6)
        if not (0 <= px < width and 0 <= py < height and np.isfinite(radius) and radius > 0):
            raise ValueError("Point/radius must be inside the original image with a positive finite radius")
        keep = (x - px) ** 2 + (y - py) ** 2 <= radius ** 2
    residual = projection["depth_residual_m"][keep]
    evidence["depth_residual_p95_m"] = float(np.quantile(residual, .95)) if len(residual) else None
    return projection["indices"][keep], evidence


def new_object(state, clouds, exclusions, category, identifier=None):
    label = state["next_label"]
    identifier = safe_id(identifier or f"instance_{label:06d}")
    if identifier in state["objects"]:
        raise ValueError(f"Object ID already exists, including retired IDs: {identifier}")
    state["next_label"] += 1
    item = {"id": identifier, "label": label, "category": category, "status": "active", "identity_status": "unconfirmed",
            "scene_object_id": None, "observations": [], "lineage": []}
    state["objects"][identifier] = item
    clouds[identifier] = np.empty(0, dtype=np.int64)
    exclusions[identifier] = np.empty(0, dtype=np.int64)
    return item


def association_candidates(state, clouds, indices, category, view_key, parameters):
    matches = []
    for identifier, item in state["objects"].items():
        if item["status"] != "active" or item["category"] != category or not len(clouds[identifier]):
            continue
        if any(obs.get("instance_view_key") == view_key for obs in item["observations"]):
            continue
        overlap = len(np.intersect1d(indices, clouds[identifier], assume_unique=True))
        score = overlap / min(len(indices), len(clouds[identifier])) if len(indices) else 0
        if overlap >= parameters["association_min_points"] and score >= parameters["association_overlap"]:
            matches.append({"object_id": identifier, "overlap": score, "shared_points": overlap})
    return sorted(matches, key=lambda entry: (-entry["overlap"], entry["object_id"]))


def import_observations(state, clouds, exclusions, sources, projections, root):
    seen = {obs["key"] for item in state["objects"].values() for obs in item["observations"] if "key" in obs}
    for source in sources.values():
        if "segmentation" not in source:
            continue
        report_path = Path(source["segmentation"])
        report = read_json(report_path)
        if report["camera_sha256"] != source["camera_sha256"]:
            raise ValueError("SAM observations use different cameras")
        report_hash = provenance(report_path)["sha256"]
        for observation in report["observations"]:
            key = f"{report_hash}:{observation['id']}"
            if key in seen:
                continue
            view_id = observation["view_id"]
            selector = {"source": source["id"], "view": view_id, "mask": str(report_path.parent / observation["mask"]),
                        "erode_px": state["parameters"]["mask_erode_px"]}
            indices, evidence = selection_indices(selector, sources, projections, root, state["source"]["point_count"])
            view_key = source["view_keys"][view_id]
            instance_view_key = f"{report_hash}:{view_key}"
            matches = association_candidates(state, clouds, indices, observation["category"], instance_view_key, state["parameters"])
            unambiguous = matches and (len(matches) == 1 or matches[0]["overlap"] - matches[1]["overlap"] >=
                                      state["parameters"]["association_margin"])
            item = state["objects"][matches[0]["object_id"]] if unambiguous else new_object(
                state, clouds, exclusions, observation["category"])
            identifier = item["id"]
            clouds[identifier] = np.union1d(clouds[identifier], np.setdiff1d(indices, exclusions[identifier], assume_unique=True))
            item["observations"].append({**evidence, "key": key, "view_key": view_key, "instance_view_key": instance_view_key,
                                         "sam_score": observation["score"],
                                         "observation_id": observation["id"], "selected_point_count": len(indices),
                                         "association": "overlapping_vertices_provisional" if unambiguous else "new_unconfirmed_instance",
                                         "association_candidates": matches})
            if item["identity_status"] == "confirmed":
                item["identity_status"] = "review_required_after_new_observation"
            seen.add(key)


def active(state, identifier):
    item = state["objects"][identifier]
    if item["status"] != "active":
        raise ValueError(f"Object is retired: {identifier}")
    return item


def import_proposals(state, clouds, exclusions, path):
    """Seed editable identities from a standalone 3D run without treating geometric fragments as recognized objects."""
    report = read_json(path)
    record = provenance(path)
    imports = state.setdefault("proposal_imports", [])
    if any(item["sha256"] == record["sha256"] for item in imports):
        return
    if report["source"]["sha256"] != state["source"]["sha256"] or report["source"]["point_count"] != state["source"]["point_count"]:
        raise ValueError("3D proposals belong to a different source PLY")
    if report["frame"] != state["frame"] or report["geometry_use"] != "measurement_reference_only":
        raise ValueError("3D proposals require the same verified frame and measurement-only contract")
    for candidate in report["candidates"]:
        point_path = path.parent / candidate["points"]["path"]
        if provenance(point_path)["sha256"] != candidate["points"]["sha256"]:
            raise ValueError("3D proposal point indices changed")
        indices = np.load(point_path, allow_pickle=False)
        if indices.ndim != 1 or not np.issubdtype(indices.dtype, np.integer) or len(indices) != candidate["point_count"]:
            raise ValueError("3D proposal requires a one-dimensional original vertex index array of the recorded length")
        if len(indices) and (indices[0] < 0 or indices[-1] >= state["source"]["point_count"] or (np.diff(indices) <= 0).any()):
            raise ValueError("3D proposal indices must be sorted, unique and within the PLY")
        item = new_object(state, clouds, exclusions, "unknown", candidate["id"])
        clouds[item["id"]] = indices
        item["proposal_kind"] = candidate["proposal_kind"]
        item["observations"].append({"kind": "geometric_3d_proposal", "report": record, "proposal_id": candidate["id"],
                                     "selected_point_count": len(indices), "semantic_identity_confirmed": False})
    imports.append(record)


def apply_edits(state, clouds, exclusions, operations, sources, projections, root, manifest):
    for operation in operations:
        kind = operation["op"]
        if kind == "create":
            new_object(state, clouds, exclusions, operation["category"], operation["object_id"])
            continue
        item = active(state, operation["object_id"])
        identifier = item["id"]
        if kind in {"add", "remove", "split"}:
            indices, evidence = selection_indices(operation["selection"], sources, projections, root, state["source"]["point_count"])
            if "source" in evidence:
                evidence["view_key"] = sources[evidence["source"]]["view_keys"][evidence["view"]]
            if kind in {"remove", "split"}:
                indices = np.intersect1d(indices, clouds[identifier], assume_unique=True)
            if not len(indices):
                raise ValueError(f"{kind} selected no supported source points for {identifier}")
            if kind == "add":
                clouds[identifier] = np.union1d(clouds[identifier], indices)
                exclusions[identifier] = np.setdiff1d(exclusions[identifier], indices, assume_unique=True)
            else:
                clouds[identifier] = np.setdiff1d(clouds[identifier], indices, assume_unique=True)
                exclusions[identifier] = np.union1d(exclusions[identifier], indices)
            item["observations"].append({**evidence, "edit": kind, "selected_point_count": len(indices)})
            if kind == "split":
                child = new_object(state, clouds, exclusions, operation.get("category", item["category"]), operation["new_object_id"])
                clouds[child["id"]] = indices
                child["lineage"].append({"split_from": identifier})
                child["observations"].append({**evidence, "edit": "split", "selected_point_count": len(indices)})
                item["lineage"].append({"split_to": child["id"]})
            item["identity_status"] = "review_required_after_edit"
        elif kind == "merge":
            if not operation["sources"] or identifier in operation["sources"]:
                raise ValueError("Merge needs distinct source IDs excluding the retained target")
            for other_id in operation["sources"]:
                other = active(state, other_id)
                if other["scene_object_id"] not in {None, item["scene_object_id"]}:
                    raise ValueError("Resolve different scene bindings before merging")
                clouds[identifier] = np.union1d(clouds[identifier], clouds[other_id])
                exclusions[identifier] = np.union1d(exclusions[identifier], exclusions[other_id])
                item["observations"].extend(other["observations"])
                other.update(status="merged", merged_into=identifier)
                item["lineage"].append({"merged_from": other_id})
            exclusions[identifier] = np.setdiff1d(exclusions[identifier], clouds[identifier], assume_unique=True)
            item["identity_status"] = "review_required_after_edit"
        elif kind == "bind":
            scene_id = operation["scene_object_id"]
            if scene_id is not None and scene_id not in manifest:
                raise ValueError(f"Scene object is absent from the supplied manifest: {scene_id}")
            if scene_id is not None and any(obj["status"] == "active" and obj["id"] != identifier and
                                            obj["scene_object_id"] == scene_id for obj in state["objects"].values()):
                raise ValueError("A scene object is already bound; merge or unbind the old instance explicitly")
            item["scene_object_id"] = scene_id
        elif kind == "category":
            item["category"] = operation["category"]
            item["identity_status"] = "review_required_after_edit"
        elif kind == "confirm":
            if not operation["review_note"].strip() or not len(clouds[identifier]):
                raise ValueError("Confirmation requires selected points and a review note")
            item.update(identity_status="confirmed", review_note=operation["review_note"])
        else:
            raise ValueError(f"Unknown edit operation: {kind}")


def measure(points):
    if len(points) < 3:
        return None
    low, high = np.quantile(points, [.02, .98], axis=0)
    eigenvalues, axes = np.linalg.eigh(np.cov(points[:, :2].T))
    axis = axes[:, -1]
    if axis[0] < 0:
        axis = -axis
    rotation = np.array([[axis[0], -axis[1], 0], [axis[1], axis[0], 0], [0, 0, 1]])
    local_low, local_high = np.quantile(points @ rotation, [.02, .98], axis=0)
    stable = bool(len(points) >= 32 and eigenvalues[1] > max(1e-8, 1.2 * eigenvalues[0]))
    return {"partial_geometry": True, "basis": "selected_original_vertex_centers", "trim_quantiles": [.02, .98],
            "visible_aabb_min_m": low.tolist(), "visible_aabb_max_m": high.tolist(),
            "visible_obb_center_m": (((local_low + local_high) / 2) @ rotation.T).tolist(),
            "visible_obb_size_xyz_m": (local_high - local_low).tolist(), "obb_rotation": rotation.tolist(),
            "yaw_axis_deg": float(np.degrees(np.arctan2(axis[1], axis[0]))), "yaw_ambiguity_deg": 180,
            "yaw_stable": stable, "complete_object_dimensions_confirmed": False}


def scene_comparison(item, points, manifest):
    scene_id = item["scene_object_id"]
    if scene_id is None:
        return None
    candidate = manifest[scene_id]
    result = {"scene_object_id": scene_id, "candidate": candidate, "status": "candidate_bbox_unavailable"}
    if "bbox_center" in candidate and "size_xyz_m" in candidate and len(points):
        center, size = np.asarray(candidate["bbox_center"]), np.asarray(candidate["size_xyz_m"])
        rotation = Rotation.from_quat(candidate["orientation_xyzw"]).as_matrix() if "orientation_xyzw" in candidate else (
            Rotation.from_euler("z", candidate["yaw_deg"], degrees=True).as_matrix())
        local = (points - center) @ rotation
        visible_extent = np.diff(np.quantile(local, [.02, .98], axis=0), axis=0)[0]
        result.update(status="partial_surface_comparison", visible_extent_in_candidate_axes_m=visible_extent.tolist(),
                      visible_extent_minus_candidate_size_m=(visible_extent - size).tolist(),
                      outside_bbox_fraction=float(np.mean((np.abs(local) > size / 2 + .03).any(1))),
                      visible_median_minus_candidate_center_m=(np.median(points, axis=0) - center).tolist(),
                      note="Visible centers are not the full object's center/size; these are diagnostics, not pose corrections.")
    return result


def load_sources(specs, previous_sources, root, ply_path, ply_hash):
    sources = {item["id"]: item for item in previous_sources}
    for spec in specs:
        identifier = safe_id(spec["id"])
        source = {**spec, **{key: str((root / spec[key]).resolve()) for key in ("cameras", "reference", "candidate")}}
        if "segmentation" in spec:
            source["segmentation"] = str((root / spec["segmentation"]).resolve())
        if identifier in sources:
            raise ValueError("Source IDs are immutable; choose a new ID for a new batch")
        sources[identifier] = source
    for source in sources.values():
        camera_path = Path(source["cameras"])
        camera_bytes = camera_path.read_bytes()
        camera = json.loads(camera_bytes)
        if camera["units"] != "meters" or camera["up_axis"] != "Z":
            raise ValueError("Camera frame must be metric and Z-up")
        k = np.asarray(camera["intrinsics"])
        if k.shape != (3, 3) or not np.isfinite(k).all() or not np.allclose(k[2], [0, 0, 1]) or min(k[0, 0], k[1, 1]) <= 0:
            raise ValueError("Invalid camera intrinsics")
        reference = Path(source["reference"])
        candidate_info = read_json(Path(source["candidate"]) / "render_info.json")
        if candidate_info["backend"] not in {"OmniGibson", "Isaac Sim"}:
            raise ValueError("Candidate must be rendered in OmniGibson or Isaac Sim")
        source["candidate_manifest_sha256"] = candidate_info.get("manifest_sha256")
        reference_info = read_json(reference / "render_info.json")
        if reference_info["depth"] != "Expected camera-space Z, meters":
            raise ValueError("Expected camera-Z depth in meters")
        rendered_ply = Path(reference_info["source"]).resolve()
        if rendered_ply != ply_path and provenance(rendered_ply)["sha256"] != ply_hash:
            raise ValueError("Reference render identifies a different PLY")
        hashes = {}
        for directory in (reference, Path(source["candidate"])):
            if (directory / "cameras.json").read_bytes() != camera_bytes:
                raise ValueError("Both reference and candidate must use identical camera manifests")
            for path in [directory / "render_info.json", directory / "cameras.json"]:
                hashes[str(path)] = provenance(path)["sha256"]
        source["view_keys"] = {}
        if not camera["views"]:
            raise ValueError("At least one paired view is required")
        for view in unique_items(camera["views"]).values():
            safe_id(view["id"])
            rigid_transform(view["camera_to_world_opencv"], "camera_to_world_opencv")
            source["view_keys"][view["id"]] = hashlib.sha256(json.dumps(
                [camera["intrinsics"], view["camera_to_world_opencv"]], sort_keys=True).encode()).hexdigest()
            paths = [reference / f"{view['id']}.{kind}.npy" for kind in ("depth", "alpha")]
            paths += [Path(source[key]) / f"{view['id']}.png" for key in ("reference", "candidate")]
            for path in paths:
                hashes[str(path)] = provenance(path)["sha256"]
                if path.suffix == ".png":
                    with Image.open(path) as image:
                        if image.mode != "RGB" or image.size != (camera["width"], camera["height"]):
                            raise ValueError("Paired images must preserve RGB mode and original camera resolution")
        if "evidence_hashes" in source and source["evidence_hashes"] != hashes:
            raise ValueError(f"Saved render evidence changed: {source['id']}")
        source.update(camera_data=camera, camera_sha256=hashlib.sha256(camera_bytes).hexdigest(), evidence_hashes=hashes)
    return sources


def build(args):
    if args.output.exists():
        raise FileExistsError(f"Write a new revision directory: {args.output}")
    query = read_json(args.query)
    root = args.query.resolve().parent
    previous_path = (root / query["previous"]).resolve() if "previous" in query else None
    previous = read_json(previous_path) if previous_path else None
    parameters = {**DEFAULTS, **(previous["parameters"] if previous else {}), **query.get("parameters", {})}
    if set(parameters) != set(DEFAULTS) or any(not np.isfinite(value) for value in parameters.values()):
        raise ValueError("Unknown or non-finite selection parameters")
    if any(not 0 < parameters[key] <= 1 for key in ("alpha_min", "opacity_min", "association_overlap", "association_margin")):
        raise ValueError("Probability thresholds must be in (0,1]")
    if min(parameters["depth_tolerance_m"], parameters["max_gaussian_scale_m"], parameters["association_min_points"]) <= 0:
        raise ValueError("Depth, scale and association support thresholds must be positive")
    if not isinstance(parameters["mask_erode_px"], int) or parameters["mask_erode_px"] < 0:
        raise ValueError("mask_erode_px must be a nonnegative integer")
    ply_path = (root / query.get("ply", previous["source"]["path"] if previous else "")).resolve()
    ply_info = provenance(ply_path)
    frame = query.get("frame", previous["frame"] if previous else None)
    if not frame or frame["units"] != "meters" or frame["up_axis"] != "Z" or not frame["scale_evidence"].strip():
        raise ValueError("Explicit metric Z-up frame and scale_evidence are required")
    transform = rigid_transform(frame["world_to_scene"], "world_to_scene")
    if not np.allclose(transform[:3, 2], [0, 0, 1]):
        raise ValueError("world_to_scene must preserve the verified Z-up axis")
    if previous and (previous["source"]["sha256"] != ply_info["sha256"] or previous["frame"] != frame or
                     previous["parameters"] != parameters):
        raise ValueError("PLY, coordinate frame and thresholds are immutable across revisions; start a new state")
    xyz, eligible, kind = read_points(ply_path, parameters)
    ply_info.update(point_count=len(xyz), kind=kind)
    state = previous or {"schema_version": 1, "next_label": 1, "objects": {}, "history": []}
    state.update(source=ply_info, frame=frame, parameters=parameters)
    state["parent"] = provenance(previous_path) if previous_path else None
    clouds, exclusions = {}, {}
    for identifier, item in state["objects"].items():
        for files, key in ((clouds, "points"), (exclusions, "excluded_points")):
            path = previous_path.parent / item[key]["path"]
            if provenance(path)["sha256"] != item[key]["sha256"]:
                raise ValueError(f"Saved instance indices changed: {identifier}")
            files[identifier] = np.load(path, allow_pickle=False)
        for observation in item["observations"]:
            if "mask" in observation and provenance(Path(observation["mask"]["path"]))["sha256"] != observation["mask"]["sha256"]:
                raise ValueError("Saved observation mask changed")
    sources = load_sources(query.get("sources", []), state.get("sources", []), root, ply_path, ply_info["sha256"])
    if not sources:
        raise ValueError("At least one paired camera source is required")
    projections = {(source["id"], view["id"]): project_visible(xyz, eligible, source, view, parameters)
                   for source in sources.values() for view in source["camera_data"]["views"]}
    if "proposals" in query:
        import_proposals(state, clouds, exclusions, (root / query["proposals"]).resolve())
    import_observations(state, clouds, exclusions, sources, projections, root)
    manifest_path = query.get("scene_manifest", state.get("scene_manifest", {}).get("path"))
    manifest = {}
    if manifest_path:
        manifest_path = (root / manifest_path).resolve()
        document = read_json(manifest_path)
        manifest = unique_items(document.get("objects", []) + document.get("visual_prototypes", []))
        state["scene_manifest"] = provenance(manifest_path)
    operations = query.get("operations", [])
    if args.edits:
        edit_document = read_json(args.edits)
        if previous_path is None or edit_document["base_sha256"] != provenance(previous_path)["sha256"]:
            raise ValueError("Editor operations belong to a different base state")
        # Browser selections have no filesystem-relative paths. CLI query masks resolve against the query file.
        operations = operations + edit_document["operations"]
    apply_edits(state, clouds, exclusions, operations, sources, projections, root, manifest)
    labels = np.zeros(len(xyz), dtype=np.int32)
    for identifier, item in state["objects"].items():
        if item["status"] == "active":
            ids = clouds[identifier]
            labels[ids] = np.where(labels[ids] == 0, item["label"], -1)
    scene_points = xyz @ transform[:3, :3].T + transform[:3, 3]
    for identifier, item in state["objects"].items():
        ids = clouds[identifier]
        supported = ids[labels[ids] == item["label"]] if item["status"] == "active" else np.empty(0, dtype=np.int64)
        item["point_count"] = len(ids)
        item["uncontested_point_count"] = len(supported)
        item["geometry"] = measure(scene_points[supported])
        supported_views = {source["view_keys"][view["id"]] for source in sources.values() for view in source["camera_data"]["views"]
                           if len(np.intersect1d(supported, projections[(source["id"], view["id"])]["indices"], assume_unique=True)) >= 3}
        item["measurement_support"] = {
            "independent_view_count": len(supported_views),
            "historical_observation_view_count": len({obs["view_key"] for obs in item["observations"] if "view_key" in obs}),
            "includes_manual_indices_without_visibility_filter": any(obs.get("kind") == "explicit_original_vertex_indices"
                                                                     for obs in item["observations"]),
            "contested_point_count": int(np.count_nonzero(labels[ids] == -1)) if item["status"] == "active" else 0,
            "confidence": "unconfirmed" if item["identity_status"] != "confirmed" else "identity_reviewed_geometry_partial",
            "calibrated_probability": None, "hidden_surfaces": "unknown"}
        item["scene_comparison"] = scene_comparison(item, scene_points[supported], manifest) if item["status"] == "active" else None
    state["sources"] = list(sources.values())
    state["history"].append({"query": provenance(args.query), "edits": provenance(args.edits) if args.edits else None,
                             "operations": operations})
    state["summary"] = {"active_instances": sum(item["status"] == "active" for item in state["objects"].values()),
                        "unassigned_points": int(np.count_nonzero(labels == 0)), "contested_points": int(np.count_nonzero(labels == -1)),
                        "assigned_points": int(np.count_nonzero(labels > 0))}
    state["geometry_use"] = "measurement_reference_only"
    state["tool"] = provenance(Path(__file__).resolve())
    state["limitations"] = ["Center projection with alpha/depth gating approximates 3DGS membership; it is not rasterizer attribution.",
                            "Stable IDs and overlapping vertices do not confirm semantic identity or full object dimensions.",
                            "Unseen and ambiguous points stay unknown; scans must not become reconstruction geometry or textures."]
    args.output.mkdir(parents=True, exist_ok=False)
    (args.output / "points").mkdir()
    for identifier, item in state["objects"].items():
        directory = args.output / "points" / safe_id(identifier)
        directory.mkdir()
        for values, key in ((clouds[identifier], "points"), (exclusions[identifier], "excluded_points")):
            path = directory / f"{key}.npy"
            np.save(path, values)
            item[key] = {**provenance(path), "path": str(path.relative_to(args.output))}
    np.save(args.output / "labels.npy", labels)
    state["labels"] = {**provenance(args.output / "labels.npy"), "path": "labels.npy", "unknown": 0, "conflict": -1}
    write_json(args.output / "instances.json", state)
    from point_instance_review import write_review
    write_review(args.output, state, labels, projections)
    print(json.dumps({"output": str(args.output), **state["summary"]}))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--query", type=Path, required=True, help="Frame, PLY, paired sources, optional previous state and operations")
    parser.add_argument("--edits", type=Path, help="Browser-exported edits, bound to the query's previous state hash")
    parser.add_argument("--output", type=Path, required=True, help="New immutable revision directory")
    build(parser.parse_args())


if __name__ == "__main__":
    main()
