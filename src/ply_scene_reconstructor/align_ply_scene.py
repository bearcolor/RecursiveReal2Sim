"""Check room axes and rigidly align RGB / standard 3DGS PLY with matching cameras."""

import argparse
from copy import deepcopy
import hashlib
import json
import math
from pathlib import Path

import numpy as np
from plyfile import PlyData
from scipy.special import lpmv
from scipy.spatial.transform import Rotation

from .coarse_segment_ply import estimate_normals, parameters_from, plane_regions, voxelize
from .inspect_object_geometry import provenance, rigid_transform
from .segment_point_instances import read_points, write_json


def unit(value, label):
    vector = np.asarray(value, dtype=float)
    if vector.shape != (3,) or not np.isfinite(vector).all() or np.linalg.norm(vector) < 1e-8:
        raise ValueError(f"{label} must be a finite nonzero 3-vector")
    return vector / np.linalg.norm(vector)


def plane_frame(normal, offset, heading):
    """Rows are aligned-world axes in source coordinates; the floor maps exactly to z=0."""
    normal = unit(normal, "floor normal")
    x = unit(np.asarray(heading) - np.dot(heading, normal) * normal, "floor-plane heading")
    matrix = np.eye(4)
    matrix[:3, :3] = np.stack([x, np.cross(normal, x), normal])
    matrix[2, 3] = -float(offset)
    return matrix


def inspect(query_path, output):
    query_path = query_path.resolve()
    if output.exists():
        raise FileExistsError(output)
    query = json.loads(query_path.read_text())
    frame = query["frame"]
    if frame["units"] != "meters" or not frame["scale_evidence"]:
        raise ValueError("Establish metric scale before alignment; rigid alignment never rescales data")
    up = unit(frame["up_hint_source"], "up_hint_source")
    floor_point = np.asarray(frame["floor_point_source"], dtype=float)
    if floor_point.shape != (3,) or not np.isfinite(floor_point).all() or not frame["floor_point_evidence"]:
        raise ValueError("A confirmed floor point and its evidence are required; do not infer the floor from the largest plane")
    source = (query_path.parent / query["ply"]).resolve()
    parameters = parameters_from({"voxel_size_m": .03, "normal_radius_m": .12, "cluster_radius_m": .07,
                                  "plane_distance_m": .02, "plane_min_span_m": 1., "max_planes": 12,
                                  **query.get("parameters", {})})
    xyz, eligible, kind = read_points(source, parameters)
    centers, _, _, _ = voxelize(xyz, None, eligible, parameters["voxel_size_m"])
    normals, curvature, valid = estimate_normals(centers, parameters)
    groups, _ = plane_regions(centers, normals, curvature, valid, parameters)
    floors = []
    for group in groups:
        plane = group["plane_world"]
        n, d = np.asarray(plane["normal"]), plane["offset_m"]
        if abs(n @ up) >= math.cos(math.radians(25)) and abs(n @ floor_point - d) <= .08:
            floors.append(group)
    if not floors:
        raise ValueError("No supported floor plane near the supplied floor point; inspect reference coverage and up direction")
    floor = max(floors, key=lambda item: len(item["indices"]))
    normal = np.asarray(floor["plane_world"]["normal"])
    offset = floor["plane_world"]["offset_m"]
    if normal @ up < 0:
        normal, offset = -normal, -offset
    heading = frame.get("heading_hint_source", [1., 0, 0])
    if "heading_hint_source" not in frame and abs(np.dot(heading, normal)) > .95:
        heading = [0., 1, 0]  # Source X is vertical; source Y defines the provisional horizontal axis.
    level = plane_frame(normal, offset, heading)
    walls = []
    for group in groups:
        plane = group["plane_world"]
        n = level[:3, :3] @ plane["normal"]
        if abs(n[2]) < math.sin(math.radians(10)):
            walls.append({"normal_source": plane["normal"], "offset_source_m": plane["offset_m"],
                          "support_voxels": len(group["indices"]), "angle_rad": float(np.arctan2(n[1], n[0]))})
    if not walls:
        raise ValueError("No supported wall directions; a room heading cannot be established from furniture PCA alone")
    weights = np.asarray([item["support_voxels"] for item in walls], dtype=float)
    angles = np.asarray([item["angle_rad"] for item in walls])
    direction = np.sum(weights * np.exp(4j * angles)) / weights.sum()
    if abs(direction) < .8:
        raise ValueError("Competing wall directions; split independently oriented rooms or supply a justified room-specific input")
    yaw = float(np.angle(direction) / 4)
    x = np.array([math.cos(yaw), math.sin(yaw), 0.]) @ level[:3, :3]
    transform = plane_frame(normal, offset, x)
    residuals = np.abs((angles - yaw + np.pi / 4) % (np.pi / 2) - np.pi / 4)
    support = float(weights[residuals <= np.deg2rad(2)].sum() / weights.sum())
    if support < .8:
        raise ValueError("Dominant walls do not agree within 2 degrees; verify planes before defining a common room frame")
    tilt = float(np.rad2deg(np.arccos(np.clip(normal[2], -1, 1))))
    for wall, residual in zip(walls, residuals):
        wall["aligned_axis_error_deg"] = float(np.rad2deg(residual))
    report = {"schema_version": 1, "source": provenance(source), "query": provenance(query_path), "kind": kind,
              "units": "meters", "scale_evidence": frame["scale_evidence"], "parameters": parameters,
              "floor": {"normal_source": normal.tolist(), "offset_source_m": offset,
                        "point_source": floor_point.tolist(), "point_evidence": frame["floor_point_evidence"],
                        "support_voxels": len(floor["indices"]), "residual_p95_m": floor["plane_world"]["residual_p95_m"]},
              "walls": walls, "wall_axis_concentration": float(abs(direction)), "wall_axis_support_fraction": support,
              "source_to_aligned": transform.tolist(), "aligned_to_source": np.linalg.inv(transform).tolist(),
              "source_floor_tilt_deg": tilt, "heading_correction_from_hint_deg": -float(np.rad2deg(yaw)),
              "already_aligned": bool(np.allclose(transform[:3, :3], np.eye(3), atol=1e-3) and abs(offset) <= .01),
              "axis_selection": "Nearest orthogonal wall axes to heading_hint_source; 90/180 degree semantic front is not inferred",
              "alignment_ready": True, "reconstruction_acceptance": "not_evaluated",
              "limitations": ["Plane identity requires reference review; large planar furniture can resemble walls.",
                              "A rigid transform preserves non-orthogonal walls, sloped surfaces and multiple floor levels."]}
    output.parent.mkdir(parents=True, exist_ok=True)
    write_json(output, report)
    return report


def sh_basis(directions, degree):
    """Orthonormal real SH, ordered l=0..L, m=-l..l, including the Condon-Shortley phase used by 3DGS."""
    directions = np.asarray(directions, dtype=float)
    z = np.clip(directions[:, 2], -1, 1)
    phi = np.arctan2(directions[:, 1], directions[:, 0])
    columns = []
    for order in range(degree + 1):
        for m in range(-order, order + 1):
            a = abs(m)
            normalization = math.sqrt((2 * order + 1) / (4 * math.pi) * math.factorial(order - a) / math.factorial(order + a))
            value = normalization * lpmv(a, order, z)
            if m:
                value *= math.sqrt(2) * (np.sin(a * phi) if m < 0 else np.cos(a * phi))
            columns.append(value)
    return np.column_stack(columns)


def sh_rotation(rotation, degree):
    """Fit each exact finite SH band in float64; coefficient maps preserve appearance under a world rotation."""
    index = np.arange(128)
    z = 1 - 2 * (index + .5) / len(index)
    angle = index * math.pi * (3 - math.sqrt(5))
    directions = np.column_stack([np.sqrt(1 - z*z) * np.cos(angle), np.sqrt(1 - z*z) * np.sin(angle), z])
    new_basis, old_basis = sh_basis(directions, degree), sh_basis(directions @ rotation, degree)
    matrix = np.zeros(((degree + 1)**2, (degree + 1)**2))
    for order in range(degree + 1):
        band = slice(order**2, (order + 1)**2)
        matrix[band, band] = np.linalg.lstsq(new_basis[:, band], old_basis[:, band], rcond=None)[0]
    if not np.allclose(new_basis @ matrix, old_basis, atol=1e-10):
        raise ValueError("SH rotation failed its basis consistency check")
    return matrix


def transform_ply(source, output, transform):
    if output.exists():
        raise FileExistsError(output)
    transform = rigid_transform(transform, "source_to_aligned")
    data = PlyData.read(source, mmap=False)
    vertices = data["vertex"].data
    names = set(vertices.dtype.names)
    if not {"x", "y", "z"} <= names:
        raise ValueError("Expected explicit XYZ vertices; decode packed or compressed PLY first")
    required = {"opacity", *(f"f_dc_{i}" for i in range(3)), *(f"scale_{i}" for i in range(3)), *(f"rot_{i}" for i in range(4))}
    is_gs = bool(names & required)
    if is_gs and not required <= names:
        raise ValueError("Only standard uncompressed 3DGS PLY is supported; decode compressed or incomplete schemas first")
    if any(vertices.dtype[key].kind != "f" for key in ("x", "y", "z")):
        raise ValueError("PLY coordinates must be floating point to retain a rigid transform")
    normal_fields = {"nx", "ny", "nz"}
    if names & normal_fields and not normal_fields <= names:
        raise ValueError("PLY normals require all of nx, ny and nz")
    rest = sorted((key for key in names if key.startswith("f_rest_")), key=lambda key: int(key[7:]))
    degree = math.isqrt(1 + len(rest) // 3) - 1
    if rest and not is_gs:
        raise ValueError("SH fields without a complete Gaussian schema")
    if is_gs and (rest != [f"f_rest_{i}" for i in range(len(rest))] or len(rest) != 3*((degree + 1)**2 - 1) or degree > 4):
        raise ValueError("Expected contiguous complete 3DGS SH bands of degree 0 through 4")
    directional = (names & normal_fields) | ({*(f"rot_{i}" for i in range(4)), *rest} if is_gs else set())
    if any(vertices.dtype[key].kind != "f" for key in directional):
        raise ValueError("Normals, Gaussian rotations and SH coefficients must be floating point")
    rotation, translation = transform[:3, :3], transform[:3, 3]
    sh = sh_rotation(rotation, degree)[1:, 1:] if rest else None
    world_rotation = Rotation.from_matrix(rotation)
    for start in range(0, len(vertices), 65536):
        block = vertices[start:start + 65536]
        xyz = np.column_stack([block[key] for key in ("x", "y", "z")]).astype(float)
        if not np.isfinite(xyz).all():
            raise ValueError("PLY coordinates must be finite")
        for key, values in zip(("x", "y", "z"), (xyz @ rotation.T + translation).T):
            block[key] = values
        if normal_fields <= names:
            normals = np.column_stack([block[key] for key in ("nx", "ny", "nz")]).astype(float) @ rotation.T
            for key, values in zip(("nx", "ny", "nz"), normals.T):
                block[key] = values
        if is_gs:
            quats = np.column_stack([block[f"rot_{i}"] for i in (1, 2, 3, 0)]).astype(float)
            if not np.isfinite(quats).all() or np.any(np.linalg.norm(quats, axis=1) < 1e-12):
                raise ValueError("Gaussian wxyz rotations must be finite and nonzero")
            transformed = (world_rotation * Rotation.from_quat(quats)).as_quat()[:, [3, 0, 1, 2]]
            for i in range(4):
                block[f"rot_{i}"] = transformed[:, i]
            if rest:
                coefficients = np.column_stack([block[key] for key in rest]).reshape(len(block), 3, -1).astype(float)
                if not np.isfinite(coefficients).all():
                    raise ValueError("SH coefficients must be finite")
                rotated = np.einsum("ij,ncj->nci", sh, coefficients).reshape(len(block), -1)
                for i, key in enumerate(rest):
                    block[key] = rotated[:, i]
    data.write(output)
    return {"kind": "3dgs" if is_gs else "point_cloud", "vertices": len(vertices), "sh_degree": degree if is_gs else None,
            "vertex_order_preserved": True, "scale_changed": False, "opacity_changed": False}


def transform_cameras(data, transform, convention=None):
    """Canonical camera manifests stay canonical; training transforms become canonical without stale source-frame bounds."""
    transform = rigid_transform(transform, "camera source_to_aligned")
    if "source_to_aligned" in data:
        raise ValueError("Camera manifest is already aligned; supply the raw source-frame cameras to avoid a double transform")
    result = deepcopy(data)
    if "views" not in data:
        if convention not in {"opencv", "opengl"}:
            raise ValueError("Training transforms require an explicit opencv or opengl convention")
        if data.get("camera_model", "PINHOLE").upper() != "PINHOLE" or any(data.get(key, 0) != 0 for key in ("k1", "k2", "k3", "k4", "p1", "p2")):
            raise ValueError("Undistort source cameras before converting to the shared pinhole manifest")
        result = {"width": data["w"], "height": data["h"],
                  "intrinsics": [[data["fl_x"], 0, data["cx"]], [0, data["fl_y"], data["cy"]], [0, 0, 1]], "views": []}
        flip = np.diag([1, -1, -1, 1]) if convention == "opengl" else np.eye(4)
        for split in ("frames", "test_frames"):
            for index, view in enumerate(data.get(split, [])):
                pose = rigid_transform(view["transform_matrix"], "training transform") @ flip
                result["views"].append({"id": f"{split}_{index:06d}", "source_image": view["file_path"], "split": split,
                                        "is_bad": view.get("is_bad", False), "camera_to_world_opencv": pose.tolist()})
    for view in result["views"]:
        source_pose = rigid_transform(view["camera_to_world_opencv"], "camera_to_world_opencv")
        if "position" in view and not np.allclose(view["position"], source_pose[:3, 3], atol=1e-5):
            raise ValueError("Camera position disagrees with its source pose")
        if "orientation_xyzw_opengl" in view:
            actual = Rotation.from_quat(view["orientation_xyzw_opengl"]).as_matrix()
            if not np.allclose(actual, source_pose[:3, :3] @ np.diag([1, -1, -1]), atol=1e-5):
                raise ValueError("Camera quaternion disagrees with its source pose")
        pose = transform @ source_pose
        view["camera_to_world_opencv"] = pose.tolist()
        view["position"] = pose[:3, 3].tolist()
        view["orientation_xyzw_opengl"] = Rotation.from_matrix(pose[:3, :3] @ np.diag([1, -1, -1])).as_quat().tolist()
    if "sampling" in result:
        result["source_sampling_provenance"] = result.pop("sampling")  # Old raster map / floor heights are not valid in the new frame.
    for key in ("aabb_range", "bbox_min", "bbox_max", "world_to_scene"):
        if key in result:
            raise ValueError(f"Canonical cameras contain unhandled world metadata: {key}; regenerate it in the aligned frame")
    result.update(schema_version=1, units="meters", up_axis="Z", source_to_aligned=transform.tolist())
    return result


def apply(alignment_path, output, cameras=()):
    if output.exists():
        raise FileExistsError(output)
    report = json.loads(alignment_path.read_text())
    if not report["alignment_ready"]:
        raise ValueError("Alignment is unresolved")
    query_path = Path(report["query"]["path"])
    if provenance(query_path)["sha256"] != report["query"]["sha256"]:
        raise ValueError("Alignment query changed after inspection")
    source = Path(report["source"]["path"])
    if provenance(source)["sha256"] != report["source"]["sha256"]:
        raise ValueError("Source PLY changed after alignment inspection")
    transform = rigid_transform(report["source_to_aligned"], "source_to_aligned")
    normal = unit(report["floor"]["normal_source"], "floor normal")
    if not np.allclose(transform[:3, :3] @ normal, [0, 0, 1], atol=1e-6) or not np.isclose(
            (transform @ np.r_[normal * report["floor"]["offset_source_m"], 1])[2], 0, atol=1e-6):
        raise ValueError("Transform does not map the recorded floor plane to z=0")
    wall_normals = np.asarray([item["normal_source"] for item in report["walls"]]) @ transform[:3, :3].T
    weights = np.asarray([item["support_voxels"] for item in report["walls"]])
    axis_errors = np.abs((np.arctan2(wall_normals[:, 1], wall_normals[:, 0]) + np.pi / 4) % (np.pi / 2) - np.pi / 4)
    if weights[axis_errors <= np.deg2rad(2)].sum() < .8 * weights.sum():
        raise ValueError("Transform does not align the recorded dominant wall axes")
    query = json.loads(query_path.read_text())
    camera_specs = [*query.get("cameras", []), *({"path": str(path)} for path in cameras)]
    camera_outputs = []
    for index, spec in enumerate(camera_specs):
        path = (Path(report["query"]["path"]).parent / spec["path"]).resolve()
        converted = transform_cameras(json.loads(path.read_text()), transform, spec.get("convention"))
        camera_outputs.append((f"cameras_{index:03d}.json", converted, provenance(path)))
    output.mkdir(parents=True)
    transformed = transform_ply(source, output / "aligned.ply", transform)
    for name, converted, original in camera_outputs:
        converted["source_camera"] = original
        write_json(output / name, converted)
    result = {"schema_version": 1, "alignment": provenance(alignment_path), "source": report["source"],
              "source_to_aligned": transform.tolist(), "aligned_to_source": np.linalg.inv(transform).tolist(),
              "frame_id": hashlib.sha256(np.asarray(transform, dtype="<f8").tobytes() + report["source"]["sha256"].encode()).hexdigest(),
              "output": provenance(output / "aligned.ply"), "ply": transformed,
              "cameras": [{"output": name, "source": original} for name, _, original in camera_outputs],
              "floor_z_m": 0., "up_axis": "Z", "units": "meters", "alignment_applied": True,
              "method": "Rigid reference-coordinate normalization; no reconstruction geometry or texture is created",
              "next_action": "Verify axes and equivalent paired source/aligned renders, then regenerate measurements and segmentation"}
    write_json(output / "alignment.json", result)  # Completion marker; partial output must never be used as an aligned source.
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    check = commands.add_parser("inspect", help="Fit a confirmed floor and dominant wall axes; save a source-bound alignment proposal")
    check.add_argument("--query", type=Path, required=True)
    check.add_argument("--output", type=Path, required=True)
    convert = commands.add_parser("apply", help="Write a new aligned PLY and cameras; preserve raw inputs")
    convert.add_argument("--alignment", type=Path, required=True)
    convert.add_argument("--output", type=Path, required=True)
    convert.add_argument("--cameras", type=Path, action="append", default=[], help="Additional shared camera manifests in source coordinates")
    args = parser.parse_args()
    result = inspect(args.query.resolve(), args.output.resolve()) if args.command == "inspect" else apply(
        args.alignment.resolve(), args.output.resolve(), [path.resolve() for path in args.cameras])
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
