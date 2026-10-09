"""Author USD Physics explicitly; Blender object parenting alone does not create articulations."""

import argparse
import json
from pathlib import Path
import shutil

import numpy as np
from pxr import Gf, Sdf, Usd, UsdGeom, UsdPhysics, UsdShade, Vt


def mesh(stage, path, vertices, faces):
    result = UsdGeom.Mesh.Define(stage, path)
    result.CreatePointsAttr(Vt.Vec3fArray.FromNumpy(np.asarray(vertices, dtype=np.float32)))
    result.CreateFaceVertexCountsAttr([len(f) for f in faces])
    result.CreateFaceVertexIndicesAttr(np.concatenate(faces).astype(np.int32).tolist())
    result.CreateSubdivisionSchemeAttr("none")
    result.CreateDoubleSidedAttr(True)
    return result


def material(stage, path, color=None, captured=False):
    result = UsdShade.Material.Define(stage, path)
    shader = UsdShade.Shader.Define(stage, path + "/Shader")
    shader.CreateIdAttr("UsdPreviewSurface")
    shader.CreateInput("roughness", Sdf.ValueTypeNames.Float).Set(0.45)
    if captured:
        shader.CreateInput("diffuseColor", Sdf.ValueTypeNames.Color3f).Set(Gf.Vec3f(0))
        reader = UsdShade.Shader.Define(stage, path + "/UV")
        reader.CreateIdAttr("UsdPrimvarReader_float2")
        reader.CreateInput("varname", Sdf.ValueTypeNames.Token).Set("st")
        reader.CreateOutput("result", Sdf.ValueTypeNames.Float2)
        texture = UsdShade.Shader.Define(stage, path + "/Texture")
        texture.CreateIdAttr("UsdUVTexture")
        texture.CreateInput("file", Sdf.ValueTypeNames.Asset).Set("./scan_color.png")
        texture.CreateInput("sourceColorSpace", Sdf.ValueTypeNames.Token).Set("sRGB")
        texture.CreateInput("st", Sdf.ValueTypeNames.Float2).ConnectToSource(reader.ConnectableAPI(), "result")
        texture.CreateOutput("rgb", Sdf.ValueTypeNames.Float3)
        shader.CreateInput("emissiveColor", Sdf.ValueTypeNames.Color3f).ConnectToSource(texture.ConnectableAPI(), "rgb")
    else:
        shader.CreateInput("diffuseColor", Sdf.ValueTypeNames.Color3f).Set(Gf.Vec3f(*color))
    shader.CreateOutput("surface", Sdf.ValueTypeNames.Token)
    result.CreateSurfaceOutput().ConnectToSource(shader.ConnectableAPI(), "surface")
    return result


def stage_at(path, name):
    stage = Usd.Stage.CreateNew(str(path))
    root = UsdGeom.Xform.Define(stage, "/" + name)
    stage.SetDefaultPrim(root.GetPrim())
    UsdGeom.SetStageUpAxis(stage, "Z")
    UsdGeom.SetStageMetersPerUnit(stage, 1)
    return stage, root


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--prepared", type=Path, required=True)
    parser.add_argument("--model", type=Path, required=True)
    args = parser.parse_args()
    for name in ["static_scan.usd", "washer.usd"]:
        if (args.model / name).exists():
            raise FileExistsError(args.model / name)
    data = np.load(args.prepared / "scan.npz")
    shutil.copyfile(args.prepared / "scan_color.png", args.model / "scan_color.png")
    stage, _ = stage_at(args.model / "static_scan.usd", "static_scan")
    base = UsdGeom.Xform.Define(stage, "/static_scan/base_link")
    UsdPhysics.RigidBodyAPI.Apply(base.GetPrim()).CreateKinematicEnabledAttr(True)
    surface = mesh(stage, "/static_scan/base_link/visuals/surface", data["vertices"], data["faces"])
    UsdGeom.PrimvarsAPI(surface).CreatePrimvar("st", Sdf.ValueTypeNames.TexCoord2fArray, "vertex").Set(
        Vt.Vec2fArray.FromNumpy(data["uv"].astype(np.float32)))
    UsdShade.MaterialBindingAPI.Apply(surface.GetPrim()).Bind(material(stage, "/static_scan/materials/scan", captured=True))
    collision = mesh(stage, "/static_scan/base_link/collisions/surface", data["collision_vertices"], data["collision_faces"])
    collision.CreateVisibilityAttr("invisible")
    UsdPhysics.CollisionAPI.Apply(collision.GetPrim())
    UsdPhysics.MeshCollisionAPI.Apply(collision.GetPrim()).CreateApproximationAttr("none")
    stage.GetRootLayer().Save()
    data = json.loads((args.model / "washer_geometry.json").read_text())
    stage, root = stage_at(args.model / "washer.usd", "washer")
    UsdPhysics.ArticulationRootAPI.Apply(root.GetPrim())
    materials = {}
    for name, parts in data["links"].items():
        link_path = "/washer/" + name
        link = UsdGeom.Xform.Define(stage, link_path)
        if name == "door":
            link.AddTranslateOp().Set(Gf.Vec3d(*data["hinge"]))
        UsdPhysics.RigidBodyAPI.Apply(link.GetPrim())
        mass = UsdPhysics.MassAPI.Apply(link.GetPrim())
        mass.CreateMassAttr(2 if name == "door" else 55)
        mass.CreateCenterOfMassAttr(Gf.Vec3f(-0.25, 0, 0) if name == "door" else Gf.Vec3f(0))
        mass.CreateDiagonalInertiaAttr(Gf.Vec3f(0.025, 0.05, 0.025) if name == "door" else Gf.Vec3f(4, 4, 4))
        for part in parts:
            path = f"{link_path}/visuals/{part['name']}"
            visual = mesh(stage, path, part["vertices"], part["faces"])
            color = tuple(part["color"])
            if color not in materials:
                materials[color] = material(stage, f"/washer/materials/color_{len(materials)}", color)
            mat = materials[color]
            UsdShade.MaterialBindingAPI.Apply(visual.GetPrim()).Bind(mat)
            if part["collision"]:
                collider = UsdGeom.Mesh.Define(stage, f"{link_path}/collisions/{part['name']}")
                collider.GetPrim().GetReferences().AddInternalReference(path)
                collider.CreateVisibilityAttr("invisible")
                UsdPhysics.CollisionAPI.Apply(collider.GetPrim())
                UsdPhysics.MeshCollisionAPI.Apply(collider.GetPrim()).CreateApproximationAttr("convexHull")
    joint = UsdPhysics.RevoluteJoint.Define(stage, "/washer/joints/door_hinge")
    joint.CreateBody0Rel().SetTargets(["/washer/base_link"])
    joint.CreateBody1Rel().SetTargets(["/washer/door"])
    joint.CreateAxisAttr("Z")
    joint.CreateLocalPos0Attr(Gf.Vec3f(*data["hinge"]))
    joint.CreateLocalPos1Attr(Gf.Vec3f(0))
    # The reference has a flipped joint frame: positive rotation about local Z is world -Z.
    joint.CreateLocalRot0Attr(Gf.Quatf(0, 0, 1, 0))
    joint.CreateLocalRot1Attr(Gf.Quatf(0, 0, 1, 0))
    joint.CreateLowerLimitAttr(0)
    joint.CreateUpperLimitAttr(90)
    joint.CreateCollisionEnabledAttr(False)
    drive = UsdPhysics.DriveAPI.Apply(joint.GetPrim(), "angular")
    drive.CreateTypeAttr("force")
    drive.CreateStiffnessAttr(0)
    drive.CreateDampingAttr(0.2)
    drive.CreateMaxForceAttr(10)
    drive.CreateTargetPositionAttr(0)
    stage.GetRootLayer().Save()
    print("Authored static collision mesh and two-link PhysicsRevoluteJoint appliance")


if __name__ == "__main__":
    main()
