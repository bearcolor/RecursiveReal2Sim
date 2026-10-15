"""Prepare native textile meshes and dispatch versioned Isaac Sim deformation probes."""

import argparse
import hashlib
import json
from pathlib import Path
import shutil


FORMAT = "deformable-asset-v1"
BUILTIN_MDL = {"OmniPBR.mdl", "OmniGlass.mdl", "OmniSurface.mdl", "OmniSurfaceBase.mdl"}


def write_json(path, value):
    path.write_text(json.dumps(value, indent=2, allow_nan=False) + "\n")


def fingerprint(directory):
    """Hash all deliverable files, including materials; reports live outside this directory."""
    files = {p.relative_to(directory).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
             for p in sorted(directory.rglob("*")) if p.is_file()}
    return hashlib.sha256(json.dumps(files, sort_keys=True).encode()).hexdigest()


def mesh_data(source, mesh_path):
    import numpy as np
    from pxr import Usd, UsdGeom

    stage = Usd.Stage.Open(str(source.resolve()))
    if UsdGeom.GetStageMetersPerUnit(stage) != 1 or UsdGeom.GetStageUpAxis(stage) != "Z":
        raise ValueError("Normalize the source geometry to Z-up meters first")
    mesh = UsdGeom.Mesh(stage.GetPrimAtPath(mesh_path))
    if not mesh:
        raise ValueError(f"Not a mesh: {mesh_path}")
    counts = np.asarray(mesh.GetFaceVertexCountsAttr().Get())
    if not len(counts) or not (counts == 3).all():
        raise ValueError("Triangulate the selected native mesh before preparation")
    vertices = np.asarray(mesh.GetPointsAttr().Get(), dtype=float)
    faces = np.asarray(mesh.GetFaceVertexIndicesAttr().Get(), dtype=int).reshape(-1, 3)
    matrix = np.asarray(UsdGeom.XformCache().GetLocalToWorldTransform(mesh.GetPrim()))
    points = (np.c_[vertices, np.ones(len(vertices))] @ matrix)[:, :3]
    if not np.isfinite(points).all() or faces.min() < 0 or faces.max() >= len(points):
        raise ValueError("Mesh has invalid points or indices")
    return stage, mesh, points, faces


def topology(points, faces):
    import numpy as np
    import trimesh

    mesh = trimesh.Trimesh(points, faces, process=False)
    # Coincident render vertices can be UV seams. Do not change the visual topology here.
    mesh.merge_vertices(digits_vertex=7)
    if (mesh.area_faces <= 1e-12).any():
        raise ValueError("Remove zero-area triangles before conversion")
    triangles = np.asarray(points)[faces]
    volume = np.einsum("ij,ij->i", triangles[:, 0], np.cross(triangles[:, 1], triangles[:, 2])).sum() / 6
    boundary = mesh.edges_unique[np.bincount(mesh.edges_unique_inverse) == 1]
    boundary_components = len(trimesh.graph.connected_components(boundary, nodes=np.unique(boundary))) if len(boundary) else 0
    return {"vertices": len(points), "triangles": len(faces), "welded_vertices": len(mesh.vertices),
            "components": len(mesh.split(only_watertight=False)), "watertight": bool(mesh.is_watertight),
            "consistent_winding": bool(mesh.is_winding_consistent), "signed_volume_m3": float(volume),
            "boundary_components": boundary_components,
            "size_xyz_m": mesh.extents.tolist()}


def select_surface(points, faces, axis):
    """Explicitly adapt a nearly flat solid textile, preserving selected native triangles."""
    import numpy as np
    import trimesh
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components

    index = "xyz".index(axis)
    size = np.ptp(points, axis=0)
    if size[index] > .08 * min(np.delete(size, index)):
        raise ValueError("Facing extraction supports nearly flat textiles only; prepare folded/multipart cloth explicitly")
    tri = points[faces]
    normals = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    normals /= np.linalg.norm(normals, axis=1)[:, None]
    selected = np.flatnonzero(normals[:, index] > .5)
    if not len(selected):
        raise ValueError("No facing triangles found")
    # Steep native wrinkles can face sideways. Fill enclosed excluded patches using their
    # ORIGINAL faces, not invented triangles; retain the main underside/edge component as excluded.
    welded = trimesh.Trimesh(points, faces, process=False)
    welded.merge_vertices(digits_vertex=7)
    excluded = np.ones(len(faces), dtype=bool)
    excluded[selected] = False
    adjacency = welded.face_adjacency
    adjacency = adjacency[excluded[adjacency].all(axis=1)]
    excluded_ids = np.flatnonzero(excluded)
    remap = np.full(len(faces), -1, dtype=int)
    remap[excluded_ids] = np.arange(len(excluded_ids))
    edges = remap[adjacency]
    graph = coo_matrix((np.ones(len(edges)), (edges[:, 0], edges[:, 1])), shape=(len(excluded_ids), len(excluded_ids)))
    count, labels = connected_components(graph, directed=False)
    if count > 1:
        area = np.bincount(labels, weights=welded.area_faces[excluded_ids])
        selected = np.sort(np.r_[selected, excluded_ids[labels != area.argmax()]])
    return selected


def subset_mesh(mesh, points, faces, selected):
    """Subset face/vertex data together; preserve UV seams and face-varying textures."""
    import numpy as np
    from pxr import UsdGeom, Vt

    chosen = faces[selected]
    used, inverse = np.unique(chosen, return_inverse=True)
    for pv in UsdGeom.PrimvarsAPI(mesh).GetPrimvars():
        value = pv.ComputeFlattened()
        if value is None:
            continue
        interpolation = pv.GetInterpolation()
        if interpolation == "constant":
            continue
        values = np.asarray(value)
        if pv.GetElementSize() != 1:
            raise ValueError(f"Unsupported primvar element size: {pv.GetName()}")
        if interpolation == "faceVarying":
            values = values.reshape((len(faces), 3, *values.shape[1:]))[selected].reshape((-1, *values.shape[1:]))
        elif interpolation == "uniform":
            values = values[selected]
        elif interpolation in {"vertex", "varying"}:
            values = values[used]
        else:
            raise ValueError(f"Unsupported primvar interpolation: {interpolation}")
        pv.Set(type(value)(values.tolist()))
        pv.BlockIndices()
    mesh.GetPointsAttr().Set(Vt.Vec3fArray.FromNumpy(points[used].astype(np.float32)))
    mesh.GetFaceVertexCountsAttr().Set([3] * len(selected))
    mesh.GetFaceVertexIndicesAttr().Set(inverse.ravel().tolist())
    return points[used], inverse.reshape(-1, 3)


def package_materials(stage, output, mdl_directory):
    from pxr import UsdUtils

    resources = output / "resources"
    resources.mkdir()
    if mdl_directory:
        shutil.copytree(mdl_directory, output / "materials")

    def copy_resource(path):
        if not path:
            return path
        source = Path(path)
        if source.suffix == ".mdl" and not source.is_file():
            if source.name in BUILTIN_MDL or (output / "materials" / source.name).is_file():
                return source.name
            raise FileNotFoundError(f"Provide --mdl-directory containing {source.name}")
        digest = hashlib.sha256(source.read_bytes()).hexdigest()
        relative = Path("resources") / (digest[:16] + "_" + source.name)
        shutil.copyfile(source, output / relative)
        return relative.as_posix()

    UsdUtils.ModifyAssetPaths(stage.GetRootLayer(), copy_resource)


def prepare(args):
    import numpy as np
    from pxr import Sdf, Usd, UsdGeom, UsdPhysics

    original, source_mesh, points, faces = mesh_data(args.source, args.mesh)
    if args.mass <= 0 or not np.isfinite(args.mass) or not np.isfinite(args.scale).all() or min(args.scale) <= 0:
        raise ValueError("Mass and scale must be finite and positive")
    if UsdGeom.Subset.GetAllGeomSubsets(source_mesh):
        raise ValueError("Material/geometry subsets need explicit preparation; this adapter accepts one material surface")
    points *= np.asarray(args.scale)
    offset = (points.min(0) + points.max(0)) / 2
    offset[2] = points[:, 2].min()
    points -= offset
    before = topology(points, faces)
    selected = np.arange(len(faces))
    if args.surface_axis:
        if args.mode != "cloth":
            raise ValueError("Facing extraction is only for thin cloth")
        selected = select_surface(points, faces, args.surface_axis)
    after = topology(points[np.unique(faces[selected])], np.unique(faces[selected], return_inverse=True)[1].reshape(-1, 3))
    if after["components"] != 1 or not after["consistent_winding"]:
        raise ValueError(f"Require one connected consistently oriented surface: {after}")
    if args.mode == "cloth" and after["watertight"]:
        raise ValueError("A closed solid is not a thin cloth sheet; select its surface or use volume mode")
    if args.mode == "volume" and (not after["watertight"] or after["signed_volume_m3"] <= 0):
        raise ValueError("Volume mode requires a closed outward-oriented mesh after seam welding")
    args.output.mkdir(parents=True, exist_ok=False)
    stage = Usd.Stage.CreateInMemory()
    root = stage.DefinePrim("/Asset", "Xform")
    source_root = original.GetDefaultPrim()
    if not source_mesh.GetPath().HasPrefix(source_root.GetPath()):
        raise ValueError("Select a mesh under the source default prim")
    root.GetReferences().AddReference(str(args.source.resolve()), source_root.GetPath())
    stage = Usd.Stage.Open(stage.Flatten())
    root = stage.GetPrimAtPath("/Asset")
    mesh_path = source_mesh.GetPath().ReplacePrefix(source_root.GetPath(), root.GetPath())
    for prim in list(stage.Traverse())[::-1]:
        path = prim.GetPath()
        if not (mesh_path.HasPrefix(path) or path.HasPrefix(Sdf.Path("/Asset/Looks"))):
            stage.RemovePrim(path)
            continue
        prim.ClearCustomData()
        for schema in list(prim.GetAppliedSchemas()):
            if schema != "MaterialBindingAPI":
                prim.RemoveAppliedSchema(schema)
        for attr in list(prim.GetAttributes()):
            if attr.GetName().startswith(("physics:", "physx", "xformOp:", "normals", "extent")):
                prim.RemoveProperty(attr.GetName())
        if prim.IsA(UsdGeom.Xformable):
            UsdGeom.Xformable(prim).ClearXformOpOrder()
            UsdGeom.Xformable(prim).SetResetXformStack(False)
    mesh = UsdGeom.Mesh(stage.GetPrimAtPath(mesh_path))
    points, faces = subset_mesh(mesh, points, faces, selected)
    mesh.CreateSubdivisionSchemeAttr("none")
    mesh.CreateDoubleSidedAttr(True)
    UsdGeom.SetStageMetersPerUnit(stage, 1)
    UsdGeom.SetStageUpAxis(stage, "Z")
    UsdPhysics.SetStageKilogramsPerUnit(stage, 1)
    stage.SetDefaultPrim(root)
    package_materials(stage, args.output, args.mdl_directory)
    stage.GetRootLayer().Export(str(args.output / "geometry.usda"))
    config = {"format": FORMAT, "status": "prepared", "asset_id": args.asset_id, "mode": args.mode,
              "source_sha256": hashlib.sha256(args.source.read_bytes()).hexdigest(), "source_mesh": args.mesh,
              "mesh_path": str(mesh_path), "scale_xyz": args.scale, "translation_m": (-offset).tolist(),
              "surface_axis": args.surface_axis, "selected_source_faces": selected.tolist(), "before": before,
              "after": topology(points, faces), "mass_kg": args.mass, "backend": "isaac-5.1-physx-107.3-legacy",
              "parameter_origin": "engineering estimates; not BEHAVIOR defaults or measured material properties",
              "cloth": {"stretch": 600., "bend": .1, "shear": 420., "spring_damping": .2,
                        "rest_offset_m": .003, "particle_contact_offset_m": .005, "friction": .6, "damping": 1.},
              "volume": {"youngs_modulus_pa": 3000., "poissons_ratio": .35, "damping_scale": .1,
                         "dynamic_friction": .6, "resolution": 10, "collision_simplification": False,
                         "rest_offset_m": .002, "contact_offset_m": .006}, "solver_position_iterations": 32}
    write_json(args.output / "config.json", config)
    return {"status": "prepared", "package": str(args.output.resolve()), "topology": config["after"],
            "full_scene_simready_pass": False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    inspect = sub.add_parser("inspect", help="Inspect a selected native triangular mesh using CPU dependencies")
    inspect.add_argument("--source", type=Path, required=True)
    inspect.add_argument("--mesh", required=True)
    prep = sub.add_parser("prepare", help="Create a new portable geometry/material package; no simulation yet")
    prep.add_argument("--source", type=Path, required=True)
    prep.add_argument("--mesh", required=True)
    prep.add_argument("--asset-id", required=True)
    prep.add_argument("--mode", choices=["cloth", "volume"], required=True)
    prep.add_argument("--surface-axis", choices=list("xyz"))
    prep.add_argument("--scale", type=float, nargs=3, default=[1., 1., 1.])
    prep.add_argument("--mass", type=float, required=True)
    prep.add_argument("--mdl-directory", type=Path)
    prep.add_argument("--output", type=Path, required=True)
    build = sub.add_parser("build", help="Author physics in Isaac Sim 5.1; preserve an immutable asset.usda")
    build.add_argument("--package", type=Path, required=True)
    test = sub.add_parser("validate", help="Run isolated live-solver probes in Isaac Sim 5.1")
    test.add_argument("--package", type=Path, required=True)
    test.add_argument("--output", type=Path, required=True)
    test.add_argument("--seconds", type=float, default=60.)
    test.add_argument("--repeats", type=int, default=2)
    args = parser.parse_args()
    if args.command == "inspect":
        _, _, points, faces = mesh_data(args.source, args.mesh)
        result = topology(points, faces)
    elif args.command == "prepare":
        result = prepare(args)
    else:
        from .deformable_runtime import run
        result = run(args)
    print(json.dumps(result, indent=2, allow_nan=False))
    return 1 if result.get("isolated_probe_pass") is False else 0


if __name__ == "__main__":
    raise SystemExit(main())
