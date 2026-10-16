"""Compare two saved scene versions against one reference on fixed cameras; CPU evidence, never acceptance."""

import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
from PIL import Image
from scipy.ndimage import binary_erosion
from skimage.metrics import structural_similarity


def provenance(path):
    return {"path": str(path), "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}


def read_json(path):
    return json.loads(path.read_text())


def assertion(assertions, key):
    value = assertions.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"Missing recorded evidence: provide a nonempty explicit assertion for {key}")
    return {"status": "caller_asserted_not_verified", "statement": value}


def unrecorded(value):
    if isinstance(value, dict):
        return not value or any(unrecorded(item) for item in value.values())
    if isinstance(value, list):
        return any(unrecorded(item) for item in value)
    return value is None or value == ""


def objects(manifest):
    if not any(key in manifest for key in ("reconstruction_targets", "objects", "visual_prototypes")):
        raise ValueError("Manifest must contain reconstruction_targets, objects or visual_prototypes")
    items = manifest.get("reconstruction_targets", manifest.get("objects", []) + manifest.get("visual_prototypes", []))
    result = {item["id"]: item for item in items}
    if len(result) != len(items):
        raise ValueError("Manifest object IDs must be unique")
    return result


def load_version(spec, root, camera_bytes):
    directory, manifest_path = [(root / spec[key]).resolve() for key in ("renders", "manifest")]
    if (directory / "cameras.json").read_bytes() != camera_bytes:
        raise ValueError(f"Camera manifest differs: {directory}")
    info_path = directory / "render_info.json"
    info, manifest_record = read_json(info_path), provenance(manifest_path)
    if "manifest_sha256" in info:
        if info["manifest_sha256"] != manifest_record["sha256"]:
            raise ValueError(f"Rendered manifest hash differs from supplied manifest: {directory}")
        binding = {"status": "recorded_hash_matches"}
    else:
        binding = assertion(spec, "manifest_binding_assertion")
    return {"version_id": spec["version_id"], "directory": directory, "info": info, "objects": objects(read_json(manifest_path)),
            "provenance": {"manifest": manifest_record, "render_info": provenance(info_path),
                           "cameras": provenance(directory / "cameras.json"), "manifest_binding": binding,
                           "recorded_worker": {key: info[key] for key in ("session_id", "revision") if key in info}}}


def verify_settings(before, after, cameras, assertions):
    left, right = before["info"], after["info"]
    if left["backend"] != right["backend"]:
        raise ValueError("Before/after render backends differ")
    result = {"backend": left["backend"], "recorded_equal": {}, "assertions": {}}
    fields = {"warmup_render_frames": "warmup_render_frames", "physics_stepped_during_capture": "physics_stepped_during_capture",
              "actual_render_settings": "render_settings", "actual_lighting": "lighting", "actual_exposure": "exposure"}
    fields.update({key: key for key in left.keys() | right.keys() if key.startswith("actual_")
                   and key not in {"actual_intrinsics", "actual_views"} and key not in fields})
    for field, label in fields.items():
        if (field in left) != (field in right):
            raise ValueError(f"Render setting is recorded on only one version: {field}")
        if field not in left or unrecorded(left[field]):
            if left.get(field) != right.get(field):
                raise ValueError(f"Render setting differs: {field}")
            result["assertions"][label] = assertion(assertions, label)
        else:
            if left[field] != right[field]:
                raise ValueError(f"Render setting differs: {field}")
            result["recorded_equal"][field] = left[field]
    for field in ("actual_intrinsics", "actual_views"):
        if (field in left) != (field in right):
            raise ValueError(f"Actual camera evidence is recorded on only one version: {field}")
        if field not in left:
            result["assertions"][field] = assertion(assertions, field)
            continue
        for info in (left, right):
            if field == "actual_intrinsics":
                k = np.asarray(info[field], dtype=float)
                if k.shape != (3, 3) or not np.allclose(k, cameras["intrinsics"], rtol=1e-4, atol=.1):
                    raise ValueError("Actual renderer intrinsics differ from selected cameras")
            else:
                actual = {view["id"]: view for view in info[field]}
                if len(actual) != len(info[field]) or actual.keys() != {view["id"] for view in cameras["views"]}:
                    raise ValueError("Actual renderer view IDs differ from selected cameras")
                for view in cameras["views"]:
                    measured = actual[view["id"]]
                    position, rotation = np.asarray(measured["position"]), np.asarray(measured["orientation_xyzw_opengl"])
                    if position.shape != (3,) or not np.allclose(position, view["position"], atol=1e-4, rtol=0):
                        raise ValueError(f"Actual renderer position differs: {view['id']}")
                    if rotation.shape != (4,) or not np.isclose(np.linalg.norm(rotation), 1, atol=1e-5):
                        raise ValueError(f"Actual renderer orientation is not a unit quaternion: {view['id']}")
                    if not np.isclose(abs(np.dot(rotation, view["orientation_xyzw_opengl"])), 1, atol=1e-5):
                        raise ValueError(f"Actual renderer orientation differs: {view['id']}")
        result["recorded_equal"][field] = "both_match_selected_cameras_with_renderer_tolerance"
    return result


def rgb(path, shape):
    with Image.open(path) as image:
        if image.mode != "RGB" or image.size != (shape[1], shape[0]):
            raise ValueError(f"Expected original-resolution RGB image: {path}")
        return np.asarray(image, dtype=np.float64) / 255


def metrics(reference, candidate, support, ssim_map):
    if not support.any():
        raise ValueError("Selected region has no supported pixels after erosion and alpha filtering")
    difference = candidate[support] - reference[support]
    mse = float(np.mean(difference ** 2))
    ssim_support = binary_erosion(support, structure=np.ones((7, 7), dtype=bool))
    return {"mae": float(np.mean(np.abs(difference))), "mse": mse, "psnr_db": -10 * float(np.log10(mse)) if mse else None,
            "psnr_infinite": mse == 0, "ssim": float(ssim_map[ssim_support].mean()) if ssim_support.any() else None,
            "pixel_count": int(support.sum()), "ssim_pixel_count": int(ssim_support.sum())}


def direction(delta):
    return "improved" if delta < -1e-12 else "degraded" if delta > 1e-12 else "unchanged"


def metric_change(reference, images, support, ssim_maps):
    before, after = [metrics(reference, image, support, ssim_map) for image, ssim_map in zip(images, ssim_maps)]
    delta = {key: after[key] - before[key] if before[key] is not None and after[key] is not None else None
             for key in ("mae", "mse", "psnr_db", "ssim")}
    return {"before": before, "after": after, "delta_after_minus_before": delta, "mae_direction": direction(delta["mae"]),
            "mse_direction": direction(delta["mse"])}


def srgb_to_lab(pixels):
    linear = np.where(pixels <= .04045, pixels / 12.92, ((pixels + .055) / 1.055) ** 2.4)
    matrix = np.array([[.4124564, .3575761, .1804375], [.2126729, .7151522, .0721750], [.0193339, .1191920, .9503041]])
    xyz = linear @ matrix.T / [.95047, 1., 1.08883]
    d = 6 / 29
    f = np.where(xyz > d ** 3, np.cbrt(xyz), xyz / (3 * d ** 2) + 4 / 29)
    return np.column_stack((116 * f[:, 1] - 16, 500 * (f[:, 0] - f[:, 1]), 200 * (f[:, 1] - f[:, 2])))


def color_change(reference, images, support):
    labs = [srgb_to_lab(image[support]) for image in (reference, *images)]
    comparisons = []
    for lab in labs[1:]:
        delta = lab - labs[0]
        chroma_delta = np.linalg.norm(lab[:, 1:], axis=1) - np.linalg.norm(labs[0][:, 1:], axis=1)
        comparisons.append({"mean_signed_delta_L": float(delta[:, 0].mean()), "mean_abs_delta_L": float(np.abs(delta[:, 0]).mean()),
                            "mean_signed_delta_chroma": float(chroma_delta.mean()),
                            "mean_delta_e76": float(np.linalg.norm(delta, axis=1).mean()),
                            "median_delta_e76": float(np.median(np.linalg.norm(delta, axis=1)))})
    delta = comparisons[1]["mean_delta_e76"] - comparisons[0]["mean_delta_e76"]
    return {"encoding_assumption": "sRGB", "white_point": "D65", "pixel_count": int(support.sum()),
            "mean_lab": {name: lab.mean(0).tolist() for name, lab in zip(("reference", "before", "after"), labs)},
            "before_to_reference": comparisons[0], "after_to_reference": comparisons[1],
            "delta_mean_e76_after_minus_before": delta, "delta_e76_direction": direction(delta)}


def region_support(spec, shape, root, alpha_support, erode_px):
    if spec["identity_confirmed"] is not True or sum(key in spec for key in ("mask", "roi_xyxy")) != 1:
        raise ValueError("A region requires identity_confirmed:true and exactly one fixed mask or ROI")
    if "mask" in spec:
        path = (root / spec["mask"]).resolve()
        selected = np.load(path, allow_pickle=False) if path.suffix == ".npy" else np.asarray(Image.open(path))
        if selected.shape != shape or not np.isin(selected, [0, 1, 255]).all():
            raise ValueError("Mask must be an original-resolution binary NPY or grayscale PNG")
        selected = selected.astype(bool)
        evidence = {"mask": provenance(path)}
    else:
        x0, y0, x1, y1 = spec["roi_xyxy"]
        if any(int(v) != v for v in (x0, y0, x1, y1)) or not (0 <= x0 < x1 <= shape[1] and 0 <= y0 < y1 <= shape[0]):
            raise ValueError("ROI must be integer [x0,y0,x1,y1], upper bounds exclusive, inside original image")
        selected = np.zeros(shape, dtype=bool)
        selected[int(y0):int(y1), int(x0):int(x1)] = True
        evidence = {"roi_xyxy": spec["roi_xyxy"]}
    count = int(selected.sum())
    if erode_px:
        selected = binary_erosion(selected, iterations=erode_px)
    support = selected & alpha_support
    return support, {**evidence, "selected_pixel_count": count, "after_erosion_pixel_count": int(selected.sum()),
                     "alpha_excluded_pixel_count": int((selected & ~alpha_support).sum()), "supported_pixel_count": int(support.sum())}


def compare(query_path):
    query_path = Path(query_path).resolve()
    root, query = query_path.parent, read_json(query_path)
    if query["schema_version"] != 1:
        raise ValueError("Expected query schema_version 1")
    camera_path, reference_dir = [(root / query[key]).resolve() for key in ("cameras", "reference")]
    camera_bytes, cameras = camera_path.read_bytes(), read_json(camera_path)
    shape = (cameras["height"], cameras["width"])
    ids = [view["id"] for view in cameras["views"]]
    if min(shape) < 7 or not ids or len(set(ids)) != len(ids):
        raise ValueError("Regression needs distinct camera IDs and image dimensions at least 7 pixels")
    if (reference_dir / "cameras.json").read_bytes() != camera_bytes:
        raise ValueError("Reference camera manifest differs")
    before, after = [load_version(query[key], root, camera_bytes) for key in ("before", "after")]
    if before["version_id"] == after["version_id"]:
        raise ValueError("Before/after version_id must differ")
    settings = verify_settings(before, after, cameras, query.get("unverified_settings", {}))
    params = {"alpha_min": .95, "mask_erode_px": 2, **query.get("parameters", {})}
    if params.keys() != {"alpha_min", "mask_erode_px"} or not np.isfinite(params["alpha_min"]) or not 0 < params["alpha_min"] <= 1:
        raise ValueError("Parameters accept only alpha_min in (0,1] and nonnegative integer mask_erode_px")
    if type(params["mask_erode_px"]) is not int or params["mask_erode_px"] < 0:
        raise ValueError("mask_erode_px must be a nonnegative integer")
    regions = query.get("regions", [])
    if len({spec["id"] for spec in regions}) != len(regions):
        raise ValueError("Region IDs must be unique")
    for spec in regions:
        if spec["view_id"] not in ids or any(spec["object_id"] not in version["objects"] for version in (before, after)):
            raise ValueError("Region view must exist and confirmed object_id must occur in both manifests")
        if spec.get("color", False) and ("mask" not in spec or query.get("rgb_encoding") != "srgb"):
            raise ValueError("Color diagnostics require a fixed mask and explicit rgb_encoding:srgb")
    view_reports, region_reports, files = {}, {}, {}
    for name in ids:
        paths = [directory / f"{name}.png" for directory in (reference_dir, before["directory"], after["directory"])]
        reference, *images = [rgb(path, shape) for path in paths]
        alpha_path = reference_dir / f"{name}.alpha.npy"
        alpha = np.load(alpha_path, allow_pickle=False)
        if alpha.shape != shape or ((alpha[np.isfinite(alpha)] < 0) | (alpha[np.isfinite(alpha)] > 1)).any():
            raise ValueError(f"Reference alpha must match resolution and contain coverage fractions in [0,1]: {name}")
        valid = np.isfinite(alpha) & (alpha >= params["alpha_min"])
        maps = [structural_similarity(reference, image, channel_axis=2, data_range=1., win_size=7, full=True)[1].mean(2)
                for image in images]
        view_reports[name] = {"reference_supported_fraction": float(valid.mean()), **metric_change(reference, images, valid, maps)}
        files[name] = {**{key: provenance(path) for key, path in zip(("reference_rgb", "before_rgb", "after_rgb"), paths)},
                       "reference_alpha": provenance(alpha_path)}
        for spec in (spec for spec in regions if spec["view_id"] == name):
            support, evidence = region_support(spec, shape, root, valid, params["mask_erode_px"])
            record = {"view_id": name, "object_id": spec["object_id"], "identity": "caller_confirmed_not_automatically_verified",
                      "selection": evidence, **metric_change(reference, images, support, maps)}
            if spec.get("color", False):
                record["color"] = color_change(reference, images, support)
            region_reports[spec["id"]] = record
    old, new = before["objects"], after["objects"]
    return {"schema_version": 1, "mode": "fixed_camera_version_regression", "fresh_random_acceptance": False,
            "overall_acceptance": "not_evaluated", "seed": cameras.get("seed"), "parameters": params, "settings_check": settings,
            "versions": {key: {"version_id": version["version_id"], **version["provenance"]}
                         for key, version in (("before", before), ("after", after))},
            "manifest_changes": {"added": sorted(new.keys() - old.keys()), "removed": sorted(old.keys() - new.keys()),
                                 "changed_entries": sorted(key for key in old.keys() & new.keys() if old[key] != new[key])},
            "provenance": {"query": provenance(query_path), "tool": provenance(Path(__file__).resolve()),
                           "cameras": provenance(camera_path), "reference_render_info": provenance(reference_dir / "render_info.json"),
                           "images": files}, "views": view_reports, "regions": region_reports,
            "limitations": ["This fixed-camera regression is not a fresh random batch or whole-scene acceptance.",
                            "Recorded metadata consistency and caller assertions do not independently verify lighting or runtime state.",
                            "Manifest hashes bind recorded or asserted versions, not unrecorded changes to external asset dependencies.",
                            "Metrics use identical alpha-filtered support; SSIM uses 7x7 windows entirely inside that support.",
                            "A null PSNR with psnr_infinite:true means zero MSE; a null SSIM means no complete supported window.",
                            "Fixed object regions can mix occlusion, pose, geometry and appearance; identity is caller-confirmed.",
                            "Lab statistics assume sRGB/D65 rendered appearance, and cannot recover albedo or identify material causes."]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--query", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        raise FileExistsError(args.output)
    report = compare(args.query)
    encoded = json.dumps(report, indent=2, allow_nan=False) + "\n"
    with args.output.open("x") as stream:
        stream.write(encoded)
    print(json.dumps({"report": str(args.output), "views": len(report["views"]), "regions": len(report["regions"]),
                      "overall_acceptance": report["overall_acceptance"]}))


if __name__ == "__main__":
    main()
