# /// script
# requires-python = ">=3.10"
# dependencies = ["numpy", "scipy", "Pillow", "plyfile"]
# ///
"""Model-free 3D PLY proposals: voxelize, isolate planar patches, cluster geometric/color neighbors."""

import argparse
import json
from pathlib import Path
import time

import numpy as np
from plyfile import PlyData
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components, minimum_spanning_tree
from scipy.spatial import cKDTree

from inspect_object_geometry import provenance, rigid_transform
from segment_point_instances import measure, read_points, write_json


DEFAULTS = {"voxel_size_m": .02, "outlier_radius_m": .05, "outlier_min_neighbors": 3,
            "normal_radius_m": .08, "normal_max_neighbors": 32, "normal_min_neighbors": 6,
            "plane_distance_m": .012, "plane_normal_angle_deg": 20., "plane_max_curvature": .035,
            "plane_min_voxels": 150, "plane_min_span_m": .35, "max_planes": 8, "plane_trials": 128,
            "plane_sample_size": 6000, "cluster_radius_m": .045, "normal_angle_deg": 55.,
            "color_distance": .3, "graph_scale": 4., "min_cluster_voxels": 24, "opacity_min": .5, "max_gaussian_scale_m": .1,
            "seed": 0}


def parameters_from(overrides):
    parameters = {**DEFAULTS, **overrides}
    if parameters.keys() != DEFAULTS.keys() or any(not np.isfinite(value) for value in parameters.values()):
        raise ValueError("Unknown or non-finite coarse segmentation parameter")
    integers = [key for key, value in DEFAULTS.items() if isinstance(value, int)]
    if any(not isinstance(parameters[key], int) or isinstance(parameters[key], bool) for key in integers):
        raise ValueError("Counts and seed must be integers")
    if any(value <= 0 for key, value in parameters.items() if key not in {"seed", "max_planes", "color_distance"}):
        raise ValueError("Distances, angles and support counts must be positive")
    if parameters["seed"] < 0 or parameters["max_planes"] < 0 or not 0 <= parameters["color_distance"] <= np.sqrt(3):
        raise ValueError("Seed/plane count must be nonnegative; color distance must be in [0,sqrt(3)]")
    if not 0 < parameters["opacity_min"] <= 1 or max(parameters["normal_angle_deg"], parameters["plane_normal_angle_deg"]) > 90:
        raise ValueError("Opacity must be in (0,1] and unoriented normal angles at most 90 degrees")
    if not 3 <= parameters["normal_min_neighbors"] <= parameters["normal_max_neighbors"]:
        raise ValueError("Normal support must have at least 3 points and fit normal_max_neighbors")
    return parameters


def read_colors(path, kind):
    vertices = PlyData.read(path)["vertex"].data
    if kind == "3dgs":
        colors = np.column_stack([vertices[f"f_dc_{axis}"] for axis in range(3)])
        if not np.isfinite(colors).all():
            raise ValueError("Gaussian DC coefficients must be finite")
        return np.clip(.5 + .28209479177387814 * colors, 0, 1), "clamped_SH_DC_approximation"
    if not {"red", "green", "blue"} <= set(vertices.dtype.names):
        return None, "unavailable_geometry_only"
    colors = np.column_stack([vertices[name] for name in ("red", "green", "blue")])
    if np.issubdtype(colors.dtype, np.integer):
        if colors.min() < 0 or colors.max() > 255:
            raise ValueError("Integer red/green/blue values must be in [0,255]")
        colors = colors.astype(float) / 255
    if not np.isfinite(colors).all() or colors.min() < 0 or colors.max() > 1:
        raise ValueError("Floating red/green/blue values must be finite and in [0,1]")
    return colors, "PLY_RGB"


def voxelize(xyz, colors, eligible, size):
    original = np.flatnonzero(eligible)
    cells, inverse = np.unique(np.floor(xyz[original] / size).astype(np.int64), axis=0, return_inverse=True)
    counts = np.bincount(inverse, minlength=len(cells))
    centers = np.column_stack([np.bincount(inverse, weights=xyz[original, axis], minlength=len(cells)) / counts for axis in range(3)])
    rgb = None if colors is None else np.column_stack([
        np.bincount(inverse, weights=colors[original, axis], minlength=len(cells)) / counts for axis in range(3)])
    return centers, rgb, original, inverse


def estimate_normals(points, parameters):
    """Local PCA on bounded neighborhoods; unsupported or collinear normals remain invalid."""
    normals = np.zeros_like(points)
    curvature = np.ones(len(points))
    valid = np.zeros(len(points), dtype=bool)
    if not len(points):
        return normals, curvature, valid
    tree = cKDTree(points)
    k = min(parameters["normal_max_neighbors"], len(points))
    if k < parameters["normal_min_neighbors"]:
        return normals, curvature, valid
    for start in range(0, len(points), 4096):
        stop = min(start + 4096, len(points))
        distance, neighbors = tree.query(points[start:stop], k=k, distance_upper_bound=parameters["normal_radius_m"])
        supported = np.isfinite(distance)
        local = points[np.minimum(neighbors, len(points) - 1)]
        count = supported.sum(1)
        center = (local * supported[:, :, None]).sum(1) / count[:, None]
        delta = (local - center[:, None]) * supported[:, :, None]
        covariance = np.einsum("nki,nkj->nij", delta, delta) / count[:, None, None]
        values, vectors = np.linalg.eigh(covariance)
        normals[start:stop] = vectors[:, :, 0]
        curvature[start:stop] = np.maximum(values[:, 0], 0) / np.maximum(values.sum(1), 1e-12)
        valid[start:stop] = (count >= parameters["normal_min_neighbors"]) & (values[:, 1] > 1e-10)
    return normals, curvature, valid


def partition_graph(points, edges, weights, scale, minimum):
    """Cut weak links in a minimum spanning forest using component size and internal edge cost."""
    forest = minimum_spanning_tree(coo_matrix((weights + 1e-8, (edges[:, 0], edges[:, 1])), shape=(len(points), len(points)))).tocoo()
    order = np.argsort(forest.data, kind="stable")
    a, b, costs = forest.row[order], forest.col[order], forest.data[order]
    parent = np.arange(len(points))
    sizes = np.ones(len(points), dtype=np.int64)
    internal = np.zeros(len(points))

    def root(index):
        while parent[index] != index:
            parent[index] = parent[parent[index]]
            index = parent[index]
        return index

    for first, second, cost in zip(a, b, costs):
        first, second = root(first), root(second)
        if first != second and cost <= min(internal[first] + scale / sizes[first], internal[second] + scale / sizes[second]):
            parent[second] = first
            sizes[first] += sizes[second]
            internal[first] = cost
    # Attach small fragments along their cheapest surviving geometric edge, retaining isolated noise as unknown.
    for first, second, cost in zip(a, b, costs):
        first, second = root(first), root(second)
        if first != second and min(sizes[first], sizes[second]) < minimum:
            parent[second] = first
            sizes[first] += sizes[second]
    return np.array([root(index) for index in range(len(points))])


def components(points, radius, normals=None, valid=None, colors=None, normal_angle_deg=55., color_distance=.3,
               graph_scale=None, minimum=24):
    """Radius graph, optionally gated by normal agreement and RGB distance; no semantics or trained weights."""
    if not len(points):
        return []
    edges = cKDTree(points).query_pairs(radius, output_type="ndarray")
    if len(edges) and normals is not None:
        a, b = edges.T
        keep = valid[a] & valid[b] & (np.abs(np.sum(normals[a] * normals[b], axis=1)) >= np.cos(np.radians(normal_angle_deg)))
        edges = edges[keep]
    if len(edges) and colors is not None and color_distance > 0:
        edges = edges[np.linalg.norm(colors[edges[:, 0]] - colors[edges[:, 1]], axis=1) <= color_distance]
    if graph_scale is None:
        graph = coo_matrix((np.ones(len(edges), dtype=np.uint8), (edges[:, 0], edges[:, 1])), shape=(len(points), len(points)))
        count, labels = connected_components(graph, directed=False)
    else:
        a, b = edges.T
        weights = .2 * np.linalg.norm(points[a] - points[b], axis=1) / radius
        weights += 1 - np.clip(np.abs(np.sum(normals[a] * normals[b], axis=1)), 0, 1)
        if colors is not None and color_distance > 0:
            weights += np.linalg.norm(colors[a] - colors[b], axis=1)
        _, labels = np.unique(partition_graph(points, edges, weights, graph_scale, minimum), return_inverse=True)
        count = labels.max() + 1
    order = np.argsort(labels, kind="stable")
    return np.split(order, np.cumsum(np.bincount(labels, minlength=count))[:-1])


def plane_regions(points, normals, curvature, valid, parameters):
    """Normal-guided RANSAC: sample plane hypotheses, score, refit and keep connected planar regions."""
    rng = np.random.default_rng(parameters["seed"])
    remaining = np.ones(len(points), dtype=bool)
    groups = []
    cosine = np.cos(np.radians(parameters["plane_normal_angle_deg"]))
    for _ in range(parameters["max_planes"]):
        pool = np.flatnonzero(remaining & valid & (curvature <= parameters["plane_max_curvature"]))
        if len(pool) < parameters["plane_min_voxels"]:
            break
        seeds = rng.choice(pool, min(len(pool), parameters["plane_trials"]), replace=False)
        sample = rng.choice(pool, min(len(pool), parameters["plane_sample_size"]), replace=False)
        axes = normals[seeds]
        offsets = np.sum(points[seeds] * axes, axis=1)
        close = np.abs(points[sample] @ axes.T - offsets) <= parameters["plane_distance_m"]
        close &= np.abs(normals[sample] @ axes.T) >= cosine
        best = int(np.argmax(close.sum(0)))
        axis, offset = axes[best], offsets[best]
        ids = pool[(np.abs(points[pool] @ axis - offset) <= parameters["plane_distance_m"]) &
                   (np.abs(normals[pool] @ axis) >= cosine)]
        if len(ids) < parameters["plane_min_voxels"]:
            break
        center = points[ids].mean(0)
        _, vectors = np.linalg.eigh(np.cov((points[ids] - center).T))
        axis = vectors[:, 0]
        if axis[np.argmax(np.abs(axis))] < 0:
            axis = -axis
        offset = float(center @ axis)
        ids = np.flatnonzero(remaining & valid & (np.abs(points @ axis - offset) <= parameters["plane_distance_m"]) &
                             (np.abs(normals @ axis) >= cosine))
        accepted = []
        for group in components(points[ids], parameters["cluster_radius_m"]):
            group_ids = ids[group]
            if len(group_ids) < parameters["plane_min_voxels"]:
                continue
            spans = np.ptp(points[group_ids] @ vectors[:, 1:], axis=0)
            if spans.min() < parameters["plane_min_span_m"]:
                continue
            accepted.append(group_ids)
            groups.append({"indices": group_ids, "proposal_kind": "planar_patch",
                           "plane_world": {"normal": axis.tolist(), "offset_m": offset,
                                           "residual_p95_m": float(np.quantile(np.abs(points[group_ids] @ axis - offset), .95))}})
        if not accepted:
            break
        remaining[np.concatenate(accepted)] = False
    return groups, remaining


def segment_geometry(xyz, colors, eligible, parameters):
    centers, rgb, original, inverse = voxelize(xyz, colors, eligible, parameters["voxel_size_m"])
    # Density is measured after voxelization so dense splats do not make a single floating voxel look well supported.
    counts = cKDTree(centers).query_ball_point(centers, parameters["outlier_radius_m"], return_length=True)
    retained = counts - 1 >= parameters["outlier_min_neighbors"]
    active_voxels = np.flatnonzero(retained)
    points = centers[active_voxels]
    normals, curvature, normal_valid = estimate_normals(points, parameters)
    groups, remaining = plane_regions(points, normals, curvature, normal_valid, parameters)
    rest = np.flatnonzero(remaining)
    clusters = components(points[rest], parameters["cluster_radius_m"], normals[rest], normal_valid[rest],
                          None if rgb is None else rgb[active_voxels[rest]], parameters["normal_angle_deg"], parameters["color_distance"],
                          parameters["graph_scale"], parameters["min_cluster_voxels"])
    for cluster in clusters:
        if len(cluster) >= parameters["min_cluster_voxels"]:
            groups.append({"indices": rest[cluster], "proposal_kind": "object_candidate"})
    # Stable ordering for a fixed input/seed, independent of cluster traversal order.
    groups.sort(key=lambda group: (group["proposal_kind"] != "planar_patch", -len(group["indices"]), int(group["indices"].min())))
    voxel_labels = np.zeros(len(centers), dtype=np.int32)
    for label, group in enumerate(groups, 1):
        group["voxel_indices"] = active_voxels[group.pop("indices")]
        voxel_labels[group["voxel_indices"]] = label
    labels = np.zeros(len(xyz), dtype=np.int32)
    labels[original] = voxel_labels[inverse]
    return {"labels": labels, "voxel_centers": centers, "voxel_labels": voxel_labels, "groups": groups,
            "stats": {"eligible_points": len(original), "filtered_points": len(xyz) - len(original), "voxel_count": len(centers),
                      "isolated_voxels": int((~retained).sum()), "unsupported_normal_voxels": int((~normal_valid).sum()),
                      "unassigned_points": int(np.count_nonzero(labels == 0))}}


def build(args):
    if args.output.exists():
        raise FileExistsError(f"Write a new proposal directory: {args.output}")
    started = time.perf_counter()
    query = json.loads(args.query.read_text())
    root = args.query.resolve().parent
    parameters = parameters_from(query.get("parameters", {}))
    frame = query["frame"]
    if frame["units"] != "meters" or frame["up_axis"] != "Z" or not frame["scale_evidence"].strip():
        raise ValueError("Explicit metric Z-up frame and scale_evidence are required")
    transform = rigid_transform(frame["world_to_scene"], "world_to_scene")
    if not np.allclose(transform[:3, 2], [0, 0, 1]):
        raise ValueError("world_to_scene must preserve Z-up")
    ply_path = (root / query["ply"]).resolve()
    xyz, eligible, kind = read_points(ply_path, parameters)
    colors, color_source = read_colors(ply_path, kind)
    if not np.any(eligible):
        raise ValueError("No source points remain after the PLY/Gaussian filters")
    print(f"Coarse 3D segmentation: {len(xyz)} source points, {int(eligible.sum())} eligible; no model or cameras", flush=True)
    result = segment_geometry(xyz, colors, eligible, parameters)
    args.output.mkdir(parents=True)
    (args.output / "points").mkdir()
    candidates = []
    labels, centers = result["labels"], result["voxel_centers"]
    order = np.argsort(labels, kind="stable")
    boundaries = np.concatenate(([0], np.cumsum(np.bincount(labels, minlength=len(result["groups"]) + 1))))
    for label, group in enumerate(result["groups"], 1):
        identifier = f"coarse_{label:06d}"
        indices = order[boundaries[label]:boundaries[label + 1]]
        path = args.output / "points" / f"{identifier}.npy"
        np.save(path, indices)
        samples = centers[group["voxel_indices"]] @ transform[:3, :3].T + transform[:3, 3]
        geometry = measure(samples)
        if geometry:
            geometry["basis"] = "voxel_centroids_of_selected_original_vertices"
        candidates.append({"id": identifier, "label": label, "category": "unknown", "proposal_kind": group["proposal_kind"],
                           "identity_status": "unconfirmed", "point_count": len(indices), "voxel_count": len(samples),
                           "points": {**provenance(path), "path": str(path.relative_to(args.output))}, "geometry": geometry,
                           "plane_world": group.get("plane_world"), "complete_object_dimensions_confirmed": False})
    artifacts = {}
    for name, values in (("labels", labels), ("voxel_centers_world", centers), ("voxel_labels", result["voxel_labels"])):
        path = args.output / f"{name}.npy"
        np.save(path, values)
        artifacts[name] = {**provenance(path), "path": path.name}
    report = {"schema_version": 1, "algorithm": "voxel_PCA_normal_guided_RANSAC_adaptive_spanning_forest", "model_required": False,
              "source": {**provenance(ply_path), "point_count": len(xyz), "kind": kind}, "frame": frame,
              "parameters": parameters, "color_source": color_source, "candidates": candidates, "artifacts": artifacts,
              "summary": {**result["stats"], "planar_patches": sum(item["proposal_kind"] == "planar_patch" for item in candidates),
                          "object_candidates": sum(item["proposal_kind"] == "object_candidate" for item in candidates),
                          "total_candidates": len(candidates), "elapsed_seconds": time.perf_counter() - started},
              "query": provenance(args.query), "tool": provenance(Path(__file__).resolve()), "unknown_label": 0,
              "geometry_use": "measurement_reference_only",
              "limitations": ["Geometric candidates are not verified object instances or semantic categories.",
                              "Touching objects may merge; occlusion, colors and sharp edges may split one object.",
                              "Planar patches can be walls, furniture faces or several coplanar surfaces; review before assigning roles.",
                              "Bounds describe selected visible points, not hidden/full geometry; Gaussian centers are not exact surfaces."]}
    write_json(args.output / "proposals.json", report)
    print(json.dumps(report["summary"]), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--query", type=Path, required=True, help="JSON with ply, verified frame and optional parameters")
    parser.add_argument("--output", type=Path, required=True, help="New output directory; original PLY is never modified")
    build(parser.parse_args())


if __name__ == "__main__":
    main()
