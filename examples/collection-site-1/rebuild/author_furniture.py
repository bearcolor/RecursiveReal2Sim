"""Bind selected native materials to independently modeled furniture and add per-part collision."""

import argparse
import json
import os
from pathlib import Path

import numpy as np
from pxr import Gf, Sdf, Tf, Usd, UsdGeom, UsdPhysics, UsdShade, Vt

from author_scene import mesh


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", type=Path, required=True)
    parser.add_argument("--materials", type=Path, required=True)
    args = parser.parse_args()
    path = args.model/"asset.usd"
    if path.exists():
        raise FileExistsError(path)
    stage = Usd.Stage.CreateNew(str(path))
    root = UsdGeom.Xform.Define(stage, "/furniture")
    stage.SetDefaultPrim(root.GetPrim())
    UsdGeom.SetStageUpAxis(stage, "Z")
    UsdGeom.SetStageMetersPerUnit(stage, 1)
    joint_file = args.model/"joints.json"
    joints = json.loads(joint_file.read_text()) if joint_file.exists() else []
    if joints:
        UsdPhysics.ArticulationRootAPI.Apply(root.GetPrim())
    sources = json.loads(args.materials.read_text())
    materials = {}
    for key, source in sources.items():
        mat = UsdShade.Material.Define(stage, f"/furniture/materials/{key}")
        donor = (args.materials.parent/source["source_usd"]).resolve()
        mat.GetPrim().GetReferences().AddReference(os.path.relpath(donor, args.model.resolve()), source["source_material"])
        shader = UsdShade.Shader(stage.GetPrimAtPath(str(mat.GetPath())+"/Shader"))
        if source.get("diffuse_tint") is not None:
            shader.CreateInput("diffuse_tint", Sdf.ValueTypeNames.Color3f).Set(Gf.Vec3f(*source["diffuse_tint"]))
        if "albedo_add" in source:
            shader.CreateInput("albedo_add", Sdf.ValueTypeNames.Float).Set(source["albedo_add"])
        if "frosting_roughness" in source or "glass_color" in source:
            if shader.GetSourceAssetSubIdentifier("mdl") != "OmniGlass":
                raise ValueError(f"Glass parameters require a native OmniGlass material: {key}")
        if "frosting_roughness" in source:
            shader.CreateInput("frosting_roughness", Sdf.ValueTypeNames.Float).Set(source["frosting_roughness"])
        if "glass_color" in source:
            shader.CreateInput("glass_color", Sdf.ValueTypeNames.Color3f).Set(Gf.Vec3f(*source["glass_color"]))
        materials[key] = mat
    parts = json.loads((args.model/"geometry.json").read_text())
    links = {part.get("link", "base_link"): part.get("link_origin", [0,0,0]) for part in parts}
    for name, origin in links.items():
        body = UsdGeom.Xform.Define(stage, f"/furniture/{name}")
        body.AddTranslateOp().Set(Gf.Vec3d(*origin))
        UsdPhysics.RigidBodyAPI.Apply(body.GetPrim()).CreateKinematicEnabledAttr(not bool(joints))
    for part in parts:
        name = Tf.MakeValidIdentifier(part["name"])
        link = part.get("link", "base_link")
        vertices, faces = np.asarray(part["vertices"])-np.asarray(links[link]), part["faces"]
        visual = mesh(stage, f"/furniture/{link}/visuals/{name}", vertices, faces)
        source = sources[part["material"]]
        center, extent = np.array(source["uv_patch_center"]), np.array(source["uv_patch_half_extent"])
        uv = []
        for face in faces:
            q = vertices[face]
            axes = np.argsort(np.ptp(q, axis=0))[-2:]
            span = np.ptp(q[:,axes], axis=0)
            coordinates = (q[:,axes]-q[:,axes].min(0))/np.maximum(span,1e-6)*2-1
            uv.extend(center+coordinates*extent)
        UsdGeom.PrimvarsAPI(visual).CreatePrimvar("st", Sdf.ValueTypeNames.TexCoord2fArray, "faceVarying").Set(
            Vt.Vec2fArray.FromNumpy(np.asarray(uv, dtype=np.float32)))
        UsdShade.MaterialBindingAPI.Apply(visual.GetPrim()).Bind(materials[part["material"]])
        if part["collision"]:
            collider = mesh(stage, f"/furniture/{link}/collisions/{name}", vertices, faces)
            collider.CreateVisibilityAttr("invisible")
            UsdPhysics.CollisionAPI.Apply(collider.GetPrim())
            UsdPhysics.MeshCollisionAPI.Apply(collider.GetPrim()).CreateApproximationAttr("convexHull")
    for entry in joints:
        joint_type = {"revolute": UsdPhysics.RevoluteJoint, "prismatic": UsdPhysics.PrismaticJoint}[entry["type"]]
        joint = joint_type.Define(stage, f"/furniture/joints/{entry['name']}")
        joint.CreateBody0Rel().SetTargets([f"/furniture/{entry['body0']}"])
        joint.CreateBody1Rel().SetTargets([f"/furniture/{entry['body1']}"])
        joint.CreateLocalPos0Attr(Gf.Vec3f(*(np.asarray(entry["origin"], dtype=float)-links[entry["body0"]])))
        joint.CreateLocalPos1Attr(Gf.Vec3f(*(np.asarray(entry["origin"], dtype=float)-links[entry["body1"]])))
        joint.CreateLocalRot0Attr(Gf.Quatf(1))
        joint.CreateLocalRot1Attr(Gf.Quatf(1))
        joint.CreateAxisAttr(entry["axis"])
        joint.CreateLowerLimitAttr(entry["limits"][0])
        joint.CreateUpperLimitAttr(entry["limits"][1])
        joint.CreateCollisionEnabledAttr(False)
    stage.GetRootLayer().Save()
    print(f"Authored {len(parts)} parts and {len(materials)} native material instances: {path}")


if __name__ == "__main__":
    main()
