"""Export an initialized OmniGibson scene for standalone Isaac Sim; run inside the live scene builder."""

import hashlib
import json
import math
from pathlib import Path
import shutil


def set_exported_pose(prim, matrix):
    from pxr import Gf, UsdGeom

    transform = Gf.Transform(Gf.Matrix4d(matrix))
    xf = UsdGeom.Xformable(prim)
    xf.ClearXformOpOrder()
    for attr in prim.GetAttributes():
        if attr.GetName().startswith("xformOp:"):
            prim.RemoveProperty(attr.GetName())
    xf.AddTranslateOp().Set(transform.GetTranslation())
    # PhysX writes float quaternions during simulation. Remove stale double-precision ops.
    xf.AddOrientOp().Set(Gf.Quatf(transform.GetRotation().GetQuat()))
    xf.AddScaleOp().Set(Gf.Vec3f(transform.GetScale()))


def set_exported_joint_state(prim, position, velocity):
    """Persist live SI joint state; PhysX articulation initialization otherwise resets joints to zero."""
    from pxr import Sdf, UsdPhysics

    if prim.IsA(UsdPhysics.RevoluteJoint):
        axis, factor, units = "angular", 180 / math.pi, "degrees"
    elif prim.IsA(UsdPhysics.PrismaticJoint):
        axis, factor, units = "linear", 1, "meters"
    else:
        raise ValueError(f"Joint state export requires a revolute or prismatic joint: {prim.GetPath()}")
    # PhysicsJointStateAPI is the schema token for PhysxSchema.JointStateAPI, also writable using usd-core.
    prim.AddAppliedSchema(f"PhysicsJointStateAPI:{axis}")
    prim.CreateAttribute(f"state:{axis}:physics:position", Sdf.ValueTypeNames.Float, custom=False).Set(position * factor)
    prim.CreateAttribute(f"state:{axis}:physics:velocity", Sdf.ValueTypeNames.Float, custom=False).Set(velocity * factor)
    low = prim.GetAttribute("physics:lowerLimit").Get()
    high = prim.GetAttribute("physics:upperLimit").Get()
    tolerance = .02 * (high - low) if math.isfinite(low) and math.isfinite(high) else (1 if axis == "angular" else .01)
    return {"path": str(prim.GetPath()), "axis": axis, "position": position * factor, "velocity": velocity * factor,
            "units": units, "settling_tolerance": tolerance}


def export_scene(env, output):
    import omnigibson as og
    import omnigibson.lazy as lazy
    from omnigibson.utils.usd_utils import get_local_pose_with_scale
    from pxr import Usd, UsdGeom, UsdPhysics, UsdUtils

    output = Path(output)
    output.mkdir(parents=True, exist_ok=False)
    materials = output / "materials"
    materials.mkdir()
    native_materials = Path(og.__file__).parent / "materials"
    for source in native_materials.glob("*.mdl"):
        shutil.copy2(source, materials / source.name)
    layer = og.sim.stage.Flatten()
    stage = Usd.Stage.Open(layer)
    # Render products / synthetic-data graphs are process resources, not scene assets.
    for path in ("/Render", "/Replicator", "/Orchestrator"):
        stage.RemovePrim(path)
    stage.SetDefaultPrim(stage.GetPrimAtPath("/World"))
    UsdGeom.SetStageUpAxis(stage, "Z")
    UsdGeom.SetStageMetersPerUnit(stage, 1)
    objects = []
    joint_states = []
    floor_probe = None
    for obj in env.scene.objects:
        if obj.name == "floor_contact_probe":
            low, high = obj.aabb
            # The cached visual AABB can lag render-free physics steps. Read the live rigid-body pose.
            position = obj.get_position_orientation()[0].tolist()
            radius = float((high-low).max()/2)
            floor_probe = {"position": [*position[:2], position[2]+.3], "radius": radius,
                           "expected_center_z": position[2], "tolerance_m": .01}
            stage.RemovePrim(obj.prim_path)
            continue
        # Dynamic transforms live in Fabric, not necessarily in the authored USD layer.
        for item in [obj, *obj.links.values()]:
            matrix = get_local_pose_with_scale(item.prim_path).T.cpu().numpy().tolist()
            set_exported_pose(stage.GetPrimAtPath(item.prim_path), matrix)
        for joint in obj.joints.values():
            position, velocity, _ = joint.get_state()
            joint_states.append(set_exported_joint_state(stage.GetPrimAtPath(joint.prim_path), float(position[0]), float(velocity[0])))
        low, high = obj.aabb
        objects.append({"name": obj.name, "path": obj.prim_path, "aabb_min": low.tolist(), "aabb_max": high.tolist(),
                        "joint_count": len(obj.joints)})
    resources, copied, builtin_mdl = output / "resources", {}, set()
    resources.mkdir()

    def package(path):
        if not path:
            return path
        source = Path(path)
        if source.suffix.lower() == ".mdl":
            if (materials / source.name).is_file():
                return source.name  # MDL_USER_PATH points to the exported materials directory.
            if not source.is_file():
                if source.name not in {"OmniPBR.mdl", "OmniGlass.mdl", "OmniSurface.mdl", "OmniSurfaceBase.mdl"}:
                    raise FileNotFoundError(f"Unresolved MDL dependency: {path}")
                builtin_mdl.add(source.name)
                return source.name
        if path in copied:
            return copied[path]["path"]
        content = source.read_bytes()
        digest = hashlib.sha256(content).hexdigest()
        relative = "resources/" + digest[:16] + "_" + source.name
        (output / relative).write_bytes(content)
        copied[path] = {"path": relative, "sha256": digest, "bytes": len(content)}
        return relative

    UsdUtils.ModifyAssetPaths(layer, package)
    if not layer.Export(str(output / "scene.usd")):
        raise RuntimeError("Could not export standalone scene")
    settings = lazy.carb.settings.get_settings()
    keys = ["/rtx/rtx/modes/rt/enabled", "/rtx/rtx/modes/rt2/enabled", "/rtx/rendermode",
            "/rtx/raytracing/fractionalCutoutOpacity", "/rtx/reflections/enabled", "/rtx/indirectDiffuse/enabled",
            "/rtx/post/dlss/execMode", "/rtx/ambientOcclusion/enabled", "/rtx/directLighting/sampledLighting/enabled",
            "/rtx/raytracing/showLights", "/rtx/sceneDb/ambientLightIntensity", "/rtx/post/tonemap/op"]
    report = {"format": "standalone-isaac-scene-v2", "source_builder": "OmniGibson", "runtime_requires_omnigibson": False,
              "scene": "scene.usd", "mdl_search_path": "materials", "builtin_mdl": sorted(builtin_mdl),
              "resources": list(copied.values()), "objects": objects, "joint_states": joint_states,
              "floor_probe": floor_probe,
              "physics_scenes": [str(p.GetPath()) for p in stage.Traverse() if p.IsA(UsdPhysics.Scene)],
              "render_settings": {key: settings.get(key) for key in keys if settings.get(key) is not None},
              "validation": "Export complete; standalone rendering and physical validation still required."}
    (output / "scene_package.json").write_text(json.dumps(report, indent=2) + "\n")
    print(f"Exported {len(objects)} objects and {len(copied)} resources to {output}", flush=True)
    return report
