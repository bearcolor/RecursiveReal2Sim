"""Check inter-object penetration using individual cooked convex collision pieces, without advancing physics."""

import argparse
import hashlib
import itertools
import json
from pathlib import Path

import numpy as np
from scipy.spatial import ConvexHull, QhullError
from scipy.spatial.transform import Rotation


def directions(vectors):
    vectors = np.asarray(vectors, dtype=float).reshape(-1, 3)
    lengths = np.linalg.norm(vectors, axis=1)
    vectors = vectors[lengths > 1e-10] / lengths[lengths > 1e-10, None]
    # Opposite signs represent the same SAT axis. Rounding only deduplicates directions.
    vectors *= np.where(vectors[np.arange(len(vectors)), np.argmax(abs(vectors), axis=1)] < 0, -1, 1)[:, None]
    _, indices = np.unique(np.round(vectors, 9), axis=0, return_index=True)
    return vectors[indices]


def convex(vertices):
    points = np.asarray(vertices, dtype=float)
    if points.ndim != 2 or points.shape[1] != 3 or not np.isfinite(points).all():
        raise ValueError("Convex vertices must be finite world XYZ coordinates")
    hull = ConvexHull(points)
    edges = []
    for face_index, triangle in enumerate(hull.simplices):
        for opposite, neighbor in enumerate(hull.neighbors[face_index]):
            if abs(np.dot(hull.equations[face_index, :3], hull.equations[neighbor, :3])) < 1 - 1e-9:
                a, b = np.delete(triangle, opposite)
                edges.append(points[b] - points[a])
    points = points[hull.vertices]
    return {"vertices": points, "normals": directions(hull.equations[:, :3]), "edges": directions(edges),
            "low": points.min(0), "high": points.max(0)}


def convex_contact(a, b, tolerance):
    """SAT minimum translation for one convex pair, including solid containment; not a compound-object MTD."""
    if np.any(np.minimum(a["high"], b["high"]) - np.maximum(a["low"], b["low"]) < -tolerance):
        return None
    axes = directions(np.vstack((a["normals"], b["normals"], np.cross(a["edges"][:, None], b["edges"]).reshape(-1, 3))))
    best_depth, best_axis = float("inf"), None
    for offset in range(0, len(axes), 256):
        chunk = axes[offset:offset + 256]
        pa, pb = a["vertices"] @ chunk.T, b["vertices"] @ chunk.T
        negative, positive = pa.max(0) - pb.min(0), pb.max(0) - pa.min(0)
        depth = np.minimum(negative, positive)
        if depth.min() < -tolerance:
            return None
        index = int(depth.argmin())
        if depth[index] < best_depth:
            best_depth = float(depth[index])
            best_axis = chunk[index] * (-1 if negative[index] <= positive[index] else 1)
    return {"signed_depth_m": best_depth, "move_first_out_direction": best_axis.tolist(),
            "location_world_m": ((np.maximum(a["low"], b["low"]) + np.minimum(a["high"], b["high"])) / 2).tolist(),
            "location_kind": "overlap_AABB_center_not_contact_point"}


def check_snapshot(snapshot, tolerance=.003, exclusions=()):
    if not np.isfinite(tolerance) or tolerance < 0:
        raise ValueError("tolerance_m must be finite and nonnegative")
    if snapshot["schema_version"] != 1 or snapshot["units"] != "meters" or snapshot["up_axis"] != "Z":
        raise ValueError("Expected schema 1, Z-up meters")
    objects = snapshot["objects"]
    names = [obj["id"] for obj in objects]
    if len(set(names)) != len(names) or not names:
        raise ValueError("Expected nonempty, unique object IDs")
    ignored = {}
    for exclusion in exclusions:
        pair = tuple(sorted(exclusion["objects"]))
        if len(pair) != 2 or pair[0] == pair[1] or not set(pair) <= set(names) or not exclusion["reason"].strip():
            raise ValueError("Each exclusion needs two distinct existing objects and a reason")
        ignored[pair] = exclusion["reason"]
    geometry, issues = {}, list(snapshot.get("coverage_issues", []))
    for obj in objects:
        geometry[obj["id"]] = []
        for piece in obj["pieces"]:
            try:
                hull = convex(piece["vertices_world_m"])
            except QhullError as error:
                # Do not perturb or thicken cooked geometry to manufacture coverage.
                # Other pieces remain checkable, but this incomplete check cannot pass.
                issues.append({"object": obj["id"], "piece": piece["id"],
                               "reason": "convex_hull_construction_failed",
                               "detail": str(error).strip().splitlines()[0]})
                continue
            geometry[obj["id"]].append((piece, hull))
        if not obj["pieces"]:
            issues.append({"object": obj["id"], "reason": "no_supported_enabled_collision_pieces"})
    pairs, broad_pairs, excluded = [], 0, []
    for first, second in itertools.combinations(objects, 2):
        a, b = geometry[first["id"]], geometry[second["id"]]
        key = tuple(sorted((first["id"], second["id"])))
        if key in ignored:
            excluded.append({"objects": list(key), "reason": ignored[key]})
            continue
        if not a or not b:
            continue
        low_a, high_a = np.min([g["low"] for _, g in a], 0), np.max([g["high"] for _, g in a], 0)
        low_b, high_b = np.min([g["low"] for _, g in b], 0), np.max([g["high"] for _, g in b], 0)
        if np.any(np.minimum(high_a, high_b) - np.maximum(low_a, low_b) < -tolerance):
            continue
        broad_pairs += 1
        contacts = []
        lows_b, highs_b = np.array([h['low'] for _, h in b]), np.array([h['high'] for _, h in b])
        for piece_a, hull_a in a:
            candidates = np.flatnonzero(np.all(np.minimum(hull_a['high'], highs_b) - np.maximum(hull_a['low'], lows_b) >= -tolerance, axis=1))
            for index in candidates:
                piece_b, hull_b = b[index]
                result = convex_contact(hull_a, hull_b, tolerance)
                if result is not None:
                    contacts.append({"pieces": [piece_a["id"], piece_b["id"]], **result})
        if contacts:
            worst = max(contacts, key=lambda c: c["signed_depth_m"])
            depth = max(0., worst["signed_depth_m"])
            pairs.append({"objects": [first["id"], second["id"]], "status": "penetrating" if depth > tolerance else "within_tolerance",
                          "max_piece_penetration_m": depth, "contacts": contacts})
    return {"schema_version": 1, "tolerance_m": tolerance, "object_count": len(objects), "broad_phase_pairs": broad_pairs,
            "pairs": pairs, "coverage_issues": issues, "excluded_pairs": excluded,
            "collision_proxy_check_pass": not issues and not any(p["status"] == "penetrating" for p in pairs),
            "physics_stepped": False, "full_scene_physics_pass": False,
            "limitations": ["Checks inter-object collision proxies; self-collision within one object is not checked.",
                            "Per-piece SAT depths are not a global displacement solution for compound objects.",
                            "Visual meshes, contact/rest offsets, collision filtering, navigation and joint behavior require separate checks."]}


def capture_collision_snapshot(env, source=None):
    """Read live Fabric transforms and PhysX cooking results; never fill a concave object's cavity with one hull."""
    import omnigibson as og
    from omnigibson.utils.usd_utils import get_world_pose_with_scale
    from omni.physx import get_physx_cooking_interface
    from omni.physx.bindings._physx import PhysxCollisionRepresentationResult
    from pxr import PhysicsSchemaTools, UsdGeom, UsdPhysics, UsdUtils

    og.sim.update_handles()
    stage = og.sim.stage
    if UsdGeom.GetStageMetersPerUnit(stage) != 1 or UsdGeom.GetStageUpAxis(stage) != "Z":
        raise ValueError("Runtime must use Z-up meters")
    stage_id = UsdUtils.StageCache.Get().GetId(stage).ToLongInt()
    objects, issues = [], []
    for obj in env.scene.objects:
        pieces = []
        for link in obj.links.values():
            if not hasattr(link, "collision_meshes"):
                issues.append({"object": obj.name, "link": link.prim_path, "reason": "non_rigid_link_unsupported"})
                continue
            # Render-free physics can leave Fabric's world matrix stale. Preserve the body-relative shape transform
            # and scale, but replace the link's rigid transform with the live PhysX pose.
            authored_link = get_world_pose_with_scale(link.prim_path).cpu().numpy()
            scale = np.linalg.norm(authored_link[:3, :3], axis=0)
            basis = authored_link[:3, :3] / scale
            if not np.allclose(basis.T @ basis, np.eye(3), atol=1e-5) or np.linalg.det(basis) <= 0:
                raise ValueError(f"Sheared or reflected rigid-link transform is unsupported: {link.prim_path}")
            position, orientation = link.get_position_orientation()
            live_link = np.eye(4)
            live_link[:3, :3] = Rotation.from_quat(orientation.cpu().numpy()).as_matrix() * scale
            live_link[:3, 3] = position.cpu().numpy()
            for mesh in link.collision_meshes.values():
                prim = mesh.prim
                if not UsdPhysics.CollisionAPI(prim).GetCollisionEnabledAttr().Get():
                    continue
                matrix = live_link @ np.linalg.inv(authored_link) @ get_world_pose_with_scale(mesh.prim_path).cpu().numpy()
                local_pieces = []
                if prim.IsA(UsdGeom.Cube):
                    size = float(UsdGeom.Cube(prim).GetSizeAttr().Get())
                    local_pieces = [np.array(list(itertools.product([-.5, .5], repeat=3))) * size]
                    mode = "Cube"
                elif prim.IsA(UsdGeom.Mesh):
                    mode = UsdPhysics.MeshCollisionAPI(prim).GetApproximationAttr().Get()
                    if mode in {"convexHull", "convexDecomposition"}:
                        def cooked(result, hulls):
                            if result != PhysxCollisionRepresentationResult.RESULT_VALID or not hulls:
                                raise RuntimeError(f"PhysX cooking failed for {mesh.prim_path}: {result}")
                            local_pieces.extend(np.array([[p.x, p.y, p.z] for p in hull.vertices]) for hull in hulls)
                        get_physx_cooking_interface().request_convex_collision_representation(
                            stage_id=stage_id, collision_prim_id=PhysicsSchemaTools.sdfPathToInt(mesh.prim_path),
                            run_asynchronously=False, on_result=cooked)
                        if not local_pieces:
                            raise RuntimeError(f"PhysX did not return synchronous cooking data for {mesh.prim_path}")
                    elif mode == "boundingCube":
                        points = np.asarray(UsdGeom.Mesh(prim).GetPointsAttr().Get())
                        local_pieces = [np.array(list(itertools.product(*zip(points.min(0), points.max(0)))))]
                else:
                    mode = prim.GetTypeName()
                if not local_pieces:
                    issues.append({"object": obj.name, "collider": mesh.prim_path, "reason": "unsupported_collision_representation",
                                   "representation": mode})
                for index, vertices in enumerate(local_pieces):
                    world = vertices @ matrix[:3, :3].T + matrix[:3, 3]
                    pieces.append({"id": f"{mesh.prim_path}#{index}", "link": link.prim_path, "representation": mode,
                                   "vertices_world_m": world.tolist()})
        objects.append({"id": obj.name, "prim_path": obj.prim_path, "pieces": pieces})
    return {"schema_version": 1, "units": "meters", "up_axis": "Z", "source": source, "objects": objects, "coverage_issues": issues}


def write_check(env, output, settings, source):
    output = Path(output)
    output.mkdir(parents=True, exist_ok=False)
    snapshot = capture_collision_snapshot(env, source)
    path = output / "collision_snapshot.json"
    path.write_text(json.dumps(snapshot, indent=2) + "\n")
    report = check_snapshot(snapshot, **settings)
    report.update(snapshot_sha256=hashlib.sha256(path.read_bytes()).hexdigest(), source=source,
                  tool_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest())
    (output / "report.json").write_text(json.dumps(report, indent=2) + "\n")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    inputs = parser.add_mutually_exclusive_group(required=True)
    inputs.add_argument("--socket", type=Path)
    inputs.add_argument("--snapshot", type=Path, help="Previously captured collision_snapshot.json; CPU-only replay")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--tolerance-m", type=float, default=.003)
    parser.add_argument("--exclusions", type=Path, help="JSON list of object pairs with explicit reasons")
    args = parser.parse_args()
    settings = {"tolerance": args.tolerance_m, "exclusions": json.loads(args.exclusions.read_text()) if args.exclusions else []}
    if args.socket:
        from ..og_scene_service import request
        report = request(args.socket, {"command": "check_placement", "output": str(args.output.resolve()), "settings": settings})
    else:
        report = check_snapshot(json.loads(args.snapshot.read_text()), **settings)
        report.update(snapshot_sha256=hashlib.sha256(args.snapshot.read_bytes()).hexdigest(),
                      tool_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest())
        args.output.mkdir(parents=True, exist_ok=False)
        (args.output / "report.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({"collision_proxy_check_pass": report["collision_proxy_check_pass"], "report": str(args.output / "report.json")}))
    raise SystemExit(0 if report["collision_proxy_check_pass"] else 1)


if __name__ == "__main__":
    main()
