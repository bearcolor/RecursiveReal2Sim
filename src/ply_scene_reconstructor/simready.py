"""Check or prepare USD props for the reconstruction's rigid-body SimReady admission profile."""

import argparse
import hashlib
import json
import math
import os
from pathlib import Path

import numpy as np
from pxr import Gf, Sdf, Usd, UsdGeom, UsdPhysics, UsdShade


PROFILE = "reconstruction-rigid-v1"
MOVABLE = {"PhysicsRevoluteJoint", "PhysicsPrismaticJoint"}
MDL_BUILTINS = {"OmniPBR.mdl", "OmniGlass.mdl", "OmniSurface.mdl", "OmniSurfaceBase.mdl"}


def resources(stage, spec):
    mdl_paths = spec.get("mdl_search_paths", [])+[p for p in os.environ.get("MDL_USER_PATH", "").split(os.pathsep) if p]
    for prim in stage.Traverse():
        for attr in prim.GetAttributes():
            value = attr.Get()
            values = []
            if attr.GetTypeName() == Sdf.ValueTypeNames.Asset and value:
                values = [value]
            elif attr.GetTypeName() == Sdf.ValueTypeNames.AssetArray and value:
                values = value
            for asset in values:
                if not asset.path:
                    continue
                resolved = asset.resolvedPath
                if not resolved and asset.path.endswith(".mdl"):
                    resolved = next((str(Path(p)/Path(asset.path).name) for p in mdl_paths
                                     if (Path(p)/Path(asset.path).name).is_file()), "")
                yield prim, attr, asset.path, resolved


def body_owner(prim, root):
    while prim and prim.GetPath().HasPrefix(root.GetPath()):
        if prim.HasAPI(UsdPhysics.RigidBodyAPI):
            return prim
        prim = prim.GetParent()
    return None


def bounds(prim, local_frame=False):
    cache = UsdGeom.BBoxCache(Usd.TimeCode.Default(), ["default", "render", "proxy"], useExtentsHint=False)
    box = (cache.ComputeUntransformedBound(prim) if local_frame else cache.ComputeLocalBound(prim)).ComputeAlignedRange()
    return np.array(box.GetMin()), np.array(box.GetMax())


def fingerprint(path, spec):
    """Hash authored layers/resources, avoiding USD-version-dependent reserialization of the composed stage."""
    stage = Usd.Stage.Open(str(path.resolve()))
    digest = hashlib.sha256(path.read_bytes())
    digest.update(json.dumps(spec, sort_keys=True).encode())
    layers = sorted(hashlib.sha256(Path(layer.realPath).read_bytes()).hexdigest() for layer in stage.GetUsedLayers() if layer.realPath)
    digest.update(json.dumps(layers).encode())
    # Built-in MDL modules belong to the renderer installation, absent in standalone usd-core.
    assets = {(source, resolved) for _, _, source, resolved in resources(stage, spec) if resolved and source not in MDL_BUILTINS}
    for source, resolved in sorted(assets):
        digest.update(source.encode())
        digest.update(Path(resolved).read_bytes())
    return digest.hexdigest()


def check(path, spec):
    if spec["role"] not in {"dynamic", "fixed", "static"} or spec["required_movable_joints"] < 0:
        raise ValueError("Specify role dynamic/fixed/static and a nonnegative required_movable_joints count")
    stage = Usd.Stage.Open(str(path.resolve()))
    root = stage.GetDefaultPrim()
    issues = []

    def issue(code, prim, detail):
        issues.append({"code": code, "prim": str(prim.GetPath()) if prim else "/", "detail": detail})

    if not root:
        issue("default_prim", None, "Asset needs one default root prim")
        return {"profile": PROFILE, "simready_pass": False, "issues": issues}
    if UsdGeom.GetStageMetersPerUnit(stage) != 1 or UsdGeom.GetStageUpAxis(stage) != "Z":
        issue("units_axes", root, "Convert geometry to Z-up meters; changing metadata alone is insufficient")
    if not stage.HasAuthoredMetadata("kilogramsPerUnit") or UsdPhysics.GetStageKilogramsPerUnit(stage) != 1:
        issue("mass_units", root, "Author kilogramsPerUnit=1")
    prims = list(Usd.PrimRange(root))
    bodies = [p for p in prims if p.HasAPI(UsdPhysics.RigidBodyAPI)]
    colliders = [p for p in prims if p.HasAPI(UsdPhysics.CollisionAPI) and UsdPhysics.CollisionAPI(p).GetCollisionEnabledAttr().Get()]
    joints = [p for p in prims if p.IsA(UsdPhysics.Joint) and UsdPhysics.Joint(p).GetJointEnabledAttr().Get()]
    movable = [p for p in joints if p.GetTypeName() in MOVABLE]
    articulation_roots = [p for p in prims if p.HasAPI(UsdPhysics.ArticulationRootAPI)]
    if not colliders:
        issue("collision_missing", root, "Asset has no enabled collision geometry")
    if spec["role"] != "static" and not bodies:
        issue("body_missing", root, "A movable or fixed prop needs a rigid body")
    if spec["role"] == "static" and bodies:
        issue("static_body", root, "Static architecture must not contain simulated rigid bodies")
    if movable and not articulation_roots:
        issue("articulation_root_missing", root, "Movable door/drawer links need an articulation root")
    for ar in articulation_roots:
        if any(ar != other and ar.GetPath().HasPrefix(other.GetPath()) for other in articulation_roots):
            issue("nested_articulation", ar, "Articulation roots must not be nested")
    if len(movable) < spec["required_movable_joints"]:
        issue("articulation_missing", root, f"Expected at least {spec['required_movable_joints']} movable joints; found {len(movable)}")
    low, high = bounds(root)
    size = high-low
    if not np.isfinite(size).all() or (size <= 0).any():
        issue("geometry_bounds", root, "Asset has empty, nonfinite or zero-volume bounds")
    if "expected_size_xyz_m" in spec and (np.abs(size/np.array(spec["expected_size_xyz_m"])-1) > spec.get("size_tolerance", .15)).any():
        issue("scale_mismatch", root, f"Actual size {size.tolist()} disagrees with the measured asset contract")
    for prim in prims:
        if prim.IsA(UsdGeom.Mesh):
            mesh = UsdGeom.Mesh(prim)
            points = np.asarray(mesh.GetPointsAttr().Get())
            counts, indices = mesh.GetFaceVertexCountsAttr().Get() or [], mesh.GetFaceVertexIndicesAttr().Get() or []
            if not len(points) or not np.isfinite(points).all() or not counts or sum(counts) != len(indices):
                issue("mesh_invalid", prim, "Mesh needs finite vertices and consistent face topology")
            elif min(indices) < 0 or max(indices) >= len(points) or min(counts) < 3:
                issue("mesh_indices", prim, "Mesh has invalid vertex indices or faces")
        if prim.IsA(UsdGeom.Gprim) and UsdGeom.Imageable(prim).ComputeVisibility() != "invisible":
            if UsdGeom.Imageable(prim).ComputePurpose() != "guide":
                material, _ = UsdShade.MaterialBindingAPI(prim).ComputeBoundMaterial()
                if not material or not any(o.HasConnectedSource() for o in material.GetSurfaceOutputs()):
                    issue("visual_material_missing", prim, "Visible geometry needs a bound surface shader; select a native material")
    for prim, attr, source, resolved in resources(stage, spec):
        if not resolved and source not in MDL_BUILTINS:
            issue("dependency_missing", prim, f"Unresolved {attr.GetName()}: {source}")
    for body in bodies:
        rigid = UsdPhysics.RigidBodyAPI(body)
        if not rigid.GetRigidBodyEnabledAttr().Get():
            issue("body_disabled", body, "Rigid body must be enabled")
        if spec["role"] == "dynamic" and rigid.GetKinematicEnabledAttr().Get():
            issue("dynamic_kinematic", body, "A dynamic asset cannot use kinematic rigid bodies")
        parent = body_owner(body.GetParent(), root)
        if parent and not UsdGeom.Xformable(body).GetResetXformStack():
            issue("nested_body", body, "Nested rigid bodies require a reset transform stack")
        if not any(body_owner(p, root) == body for p in colliders):
            issue("body_collision_missing", body, "Physical link has no collision geometry; remove nonphysical metadata links")
        api = UsdPhysics.MassAPI(body)
        mass, inertia, com = api.GetMassAttr().Get(), api.GetDiagonalInertiaAttr().Get(), api.GetCenterOfMassAttr().Get()
        if mass is None or not math.isfinite(mass) or mass <= 0:
            issue("mass_missing", body, "Specify positive mass in kilograms")
        if inertia is None or not np.isfinite(inertia).all() or min(inertia) <= 0 or max(inertia) > sum(inertia)-max(inertia)+1e-6:
            issue("inertia_missing", body, "Specify finite positive principal inertia satisfying the triangle inequality")
        if com is None or not np.isfinite(com).all():
            issue("com_missing", body, "Specify a finite center of mass in the link frame")
        axes = api.GetPrincipalAxesAttr().Get()
        if axes is None or not math.isfinite(axes.GetLength()) or abs(axes.GetLength()-1) > 1e-4:
            issue("inertia_axes", body, "Principal inertia axes must be a unit quaternion")
        if body.HasAPI(UsdPhysics.ArticulationRootAPI) and UsdPhysics.RigidBodyAPI(body).GetKinematicEnabledAttr().Get():
            issue("kinematic_articulation", body, "Use a fixed joint for an anchored articulation, not a kinematic articulation root")
    for collider in colliders:
        owner = body_owner(collider, root)
        if not collider.IsA(UsdGeom.Gprim):
            issue("collision_type", collider, "Collider must be a geometric prim")
        if owner and not UsdPhysics.RigidBodyAPI(owner).GetKinematicEnabledAttr().Get() and collider.IsA(UsdGeom.Mesh):
            mode = UsdPhysics.MeshCollisionAPI(collider).GetApproximationAttr().Get()
            if mode not in {"convexHull", "convexDecomposition", "boundingCube", "boundingSphere", "sdf"}:
                issue("dynamic_triangle_mesh", collider, f"Rigid-body mesh uses unsupported collision approximation: {mode}")
        material, _ = UsdShade.MaterialBindingAPI(collider).ComputeBoundMaterial(materialPurpose="physics")
        if not material or not material.GetPrim().HasAPI(UsdPhysics.MaterialAPI):
            issue("physics_material_missing", collider, "Bind a physics material with friction and restitution")
            continue
        api = UsdPhysics.MaterialAPI(material.GetPrim())
        sf, df, restitution = api.GetStaticFrictionAttr().Get(), api.GetDynamicFrictionAttr().Get(), api.GetRestitutionAttr().Get()
        if not all(v is not None and math.isfinite(v) for v in [sf, df, restitution]) or not 0 <= df <= sf or not 0 <= restitution <= 1:
            issue("physics_material_invalid", collider, "Require 0 <= dynamic friction <= static friction and restitution in [0,1]")
    for joint in joints:
        api = UsdPhysics.Joint(joint)
        targets = api.GetBody0Rel().GetTargets()+api.GetBody1Rel().GetTargets()
        if not targets or any(not stage.GetPrimAtPath(p) or not stage.GetPrimAtPath(p).HasAPI(UsdPhysics.RigidBodyAPI) for p in targets):
            issue("joint_body", joint, "Joint targets must resolve to rigid bodies; an empty side denotes the world")
        if joint in movable:
            lower, upper = joint.GetAttribute("physics:lowerLimit").Get(), joint.GetAttribute("physics:upperLimit").Get()
            if lower is None or upper is None or not math.isfinite(lower) or not math.isfinite(upper) or lower >= upper:
                issue("joint_limits", joint, "Door/drawer joints need finite ordered limits")
            axis = "angular" if joint.IsA(UsdPhysics.RevoluteJoint) else "linear"
            states = [joint.GetAttribute(f"state:{axis}:physics:{field}") for field in ["position", "velocity"]]
            schemas = joint.GetMetadata("apiSchemas")
            if any(attr and attr.HasAuthoredValueOpinion() for attr in states):
                if not schemas or f"PhysicsJointStateAPI:{axis}" not in schemas.GetAppliedItems():
                    issue("joint_state_schema", joint, "Authored initial state requires PhysicsJointStateAPI; bare attributes are ignored by PhysX")
        for value in [api.GetLocalPos0Attr().Get(), api.GetLocalPos1Attr().Get()]:
            if value is None or not np.isfinite(value).all():
                issue("joint_frame", joint, "Joint positions must be finite")
        for value in [api.GetLocalRot0Attr().Get(), api.GetLocalRot1Attr().Get()]:
            if value is None or not math.isfinite(value.GetLength()) or abs(value.GetLength()-1) > 1e-4:
                issue("joint_frame", joint, "Joint rotations must be unit quaternions")
    report = {"profile": PROFILE, "asset_id": spec["id"], "category": spec["category"], "asset": str(path.resolve()),
              "simready_pass": not issues, "issues": issues, "size_xyz_m": size.tolist() if np.isfinite(size).all() else None,
              "bbox_center_local": ((low+high)/2).tolist() if np.isfinite(low+high).all() else None,
              "rigid_bodies": len(bodies), "colliders": len(colliders), "movable_joints": len(movable),
              "asset_fingerprint": fingerprint(path, spec), "physics_estimates": spec.get("estimates", {}),
              "placement": "Loader must anchor the base without freezing movable links" if spec["role"] == "fixed" and movable else spec["role"],
              "runtime_physics": "not verified by this structural check; validate drop/contact and required joint motion in Isaac Sim",
              "certification": "Project admission profile based on USDPhysics; not NVIDIA certification"}
    return report


def convert(source, output, spec):
    if output.exists():
        raise FileExistsError(output)
    original = Usd.Stage.Open(str(source.resolve()))
    if UsdGeom.GetStageMetersPerUnit(original) != 1 or UsdGeom.GetStageUpAxis(original) != "Z":
        raise ValueError("Normalize geometry units and axes in Blender before physical conversion")
    output.parent.mkdir(parents=True, exist_ok=True)
    layer = original.Flatten()
    stage = Usd.Stage.Open(layer)
    root = stage.GetDefaultPrim()
    if not root:
        raise ValueError("Source asset needs a default root prim")
    UsdPhysics.SetStageKilogramsPerUnit(stage, 1)
    changes = []
    if spec.get("strip_og_metadata", False):
        markers = [p.GetPath() for p in Usd.PrimRange(root) if p.GetName().startswith("meta__")]
        for prim in list(Usd.PrimRange(root)):
            if prim.IsA(UsdPhysics.Joint):
                api = UsdPhysics.Joint(prim)
                if any(any(p.HasPrefix(marker) for marker in markers) for p in api.GetBody0Rel().GetTargets()+api.GetBody1Rel().GetTargets()):
                    stage.RemovePrim(prim.GetPath())
        for path in markers:
            stage.RemovePrim(path)
        changes.append({"action": "remove_og_state_metadata", "paths": list(map(str, markers))})
    bodies = [p for p in Usd.PrimRange(root) if p.HasAPI(UsdPhysics.RigidBodyAPI)]
    has_joints = any(p.GetTypeName() in MOVABLE for p in Usd.PrimRange(root))
    has_connections = any(p.IsA(UsdPhysics.Joint) for p in Usd.PrimRange(root))
    if spec["role"] == "static":
        if has_joints:
            raise ValueError("A static conversion cannot discard an existing articulation")
        for body in bodies:
            body.RemoveAPI(UsdPhysics.RigidBodyAPI)
            body.RemoveAPI(UsdPhysics.MassAPI)
        bodies = []
    if not bodies and spec["role"] != "static":
        UsdPhysics.RigidBodyAPI.Apply(root)
        bodies = [root]
    if spec["role"] == "fixed" and not has_connections:
        for body in bodies:
            UsdPhysics.RigidBodyAPI(body).CreateKinematicEnabledAttr(True)
        for prim in Usd.PrimRange(root):
            prim.RemoveAPI(UsdPhysics.ArticulationRootAPI)
    elif spec["role"] != "static":
        for body in bodies:
            UsdPhysics.RigidBodyAPI(body).CreateKinematicEnabledAttr(False)
    if has_connections and not any(p.HasAPI(UsdPhysics.ArticulationRootAPI) for p in Usd.PrimRange(root)):
        UsdPhysics.ArticulationRootAPI.Apply(root)
        changes.append({"action": "add_articulation_root", "path": str(root.GetPath())})
    colliders = [p for p in Usd.PrimRange(root) if p.HasAPI(UsdPhysics.CollisionAPI)]
    if not colliders:
        if spec["collision_strategy"] == "existing":
            raise ValueError("No collision shapes: model collision proxies or explicitly select a mesh conversion strategy")
        if spec.get("preserve_cavities", False) and spec["collision_strategy"] == "convexHull":
            raise ValueError("A whole-object convex hull can seal cavities; provide collision proxies or convex decomposition")
        for prim in list(Usd.PrimRange(root)):
            if prim.IsA(UsdGeom.Mesh):
                UsdPhysics.CollisionAPI.Apply(prim)
                UsdPhysics.MeshCollisionAPI.Apply(prim).CreateApproximationAttr(spec["collision_strategy"])
                colliders.append(prim)
        changes.append({"action": "create_colliders", "approximation": spec["collision_strategy"], "count": len(colliders)})
    material = UsdShade.Material.Define(stage, str(root.GetPath())+"/PhysicsMaterial")
    physics = UsdPhysics.MaterialAPI.Apply(material.GetPrim())
    physics.CreateStaticFrictionAttr(spec["static_friction"])
    physics.CreateDynamicFrictionAttr(spec["dynamic_friction"])
    physics.CreateRestitutionAttr(spec["restitution"])
    for collider in colliders:
        UsdShade.MaterialBindingAPI.Apply(collider).Bind(material, materialPurpose="physics")
    volumes = []
    for body in bodies:
        low, high = bounds(body, local_frame=True)
        size = high-low
        if not np.isfinite(size).all() or (size <= 0).any():
            raise ValueError(f"Cannot estimate mass/inertia for empty physical link {body.GetPath()}")
        volumes.append(float(np.prod(size)))
    for body, volume in zip(bodies, volumes):
        low, high = bounds(body, local_frame=True)
        size = high-low
        mass = spec.get("link_mass_kg", {}).get(str(body.GetPath()), spec["mass_kg"]*volume/sum(volumes))
        inertia = mass/12*np.array([size[1]**2+size[2]**2, size[0]**2+size[2]**2, size[0]**2+size[1]**2])
        api = UsdPhysics.MassAPI.Apply(body)
        old_mass, old_inertia, old_com = api.GetMassAttr().Get(), api.GetDiagonalInertiaAttr().Get(), api.GetCenterOfMassAttr().Get()
        if (not spec.get("reestimate_mass", False) and old_mass and math.isfinite(old_mass) and old_mass > 0
                and old_inertia and np.isfinite(old_inertia).all() and min(old_inertia) > 0
                and old_com is not None and np.isfinite(old_com).all()):
            changes.append({"action": "preserve_authored_mass_inertia", "body": str(body.GetPath())})
            continue
        api.CreateMassAttr(mass)
        api.CreateCenterOfMassAttr(Gf.Vec3f(*((low+high)/2)))
        api.CreateDiagonalInertiaAttr(Gf.Vec3f(*inertia))
        api.CreatePrincipalAxesAttr(Gf.Quatf(1))
        changes.append({"action": "estimate_mass_inertia", "body": str(body.GetPath()), "mass_kg": mass,
                        "inertia_kg_m2": inertia.tolist(), "method": "link bounding-box volume share and box principal inertia"})
    if "native_material" in spec:
        material_source = spec["native_material"]
        mat = UsdShade.Material.Define(stage, str(root.GetPath())+"/Looks/SelectedNative")
        mat.GetPrim().GetReferences().AddReference(str(Path(material_source["usd"]).resolve()), material_source["prim"])
        for prim in Usd.PrimRange(root):
            if prim.IsA(UsdGeom.Gprim) and UsdGeom.Imageable(prim).ComputeVisibility() != "invisible":
                UsdShade.MaterialBindingAPI.Apply(prim).Bind(mat)
        changes.append({"action": "bind_selected_native_material", "source": material_source})
    # Flatten resolves texture and reference paths without changing visual geometry or native shaders.
    layer.Export(str(output.resolve()))
    report = check(output, spec)
    report["conversion"] = {"source": str(source.resolve()), "changes": changes,
                            "articulation_created": False, "visual_meshes_modified": False}
    return report


def require_ready(path, spec_path, report_path):
    spec = json.loads(spec_path.read_text())
    saved = json.loads(report_path.read_text())
    actual = check(path, spec)
    if not saved["simready_pass"] or not actual["simready_pass"] or saved["asset_fingerprint"] != actual["asset_fingerprint"]:
        codes = sorted({item["code"] for item in actual["issues"]})
        raise ValueError(f"SimReady admission rejected {spec['id']}: failed or stale report; current issues={codes}; rerun check")
    return actual


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["check", "convert"])
    parser.add_argument("--usd", type=Path, required=True)
    parser.add_argument("--spec", type=Path, required=True)
    parser.add_argument("--output", type=Path, help="New physical USD, required for convert")
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    spec = json.loads(args.spec.read_text())
    if spec["role"] not in {"dynamic", "fixed", "static"}:
        raise ValueError("Expected role dynamic, fixed or static")
    if args.command == "convert" and args.output is None:
        parser.error("convert requires --output")
    report = convert(args.usd, args.output, spec) if args.command == "convert" else check(args.usd, spec)
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, indent=2, allow_nan=False)+"\n")
    print(json.dumps({"simready_pass": report["simready_pass"], "issues": len(report["issues"]), "report": str(args.report)}))
    return 0 if report["simready_pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
