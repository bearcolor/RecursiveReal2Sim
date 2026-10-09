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
    body = UsdGeom.Xform.Define(stage, "/furniture/base_link")
    UsdPhysics.RigidBodyAPI.Apply(body.GetPrim()).CreateKinematicEnabledAttr(True)
    sources = json.loads(args.materials.read_text())
    materials = {}
    for key, source in sources.items():
        mat = UsdShade.Material.Define(stage, f"/furniture/materials/{key}")
        donor = (args.materials.parent/source["source_usd"]).resolve()
        mat.GetPrim().GetReferences().AddReference(os.path.relpath(donor, args.model.resolve()), source["source_material"])
        shader = UsdShade.Shader(stage.GetPrimAtPath(str(mat.GetPath())+"/Shader"))
        shader.CreateInput("diffuse_tint", Sdf.ValueTypeNames.Color3f).Set(Gf.Vec3f(*source["diffuse_tint"]))
        shader.CreateInput("albedo_add", Sdf.ValueTypeNames.Float).Set(source["albedo_add"])
        materials[key] = mat
    parts = json.loads((args.model/"geometry.json").read_text())
    for part in parts:
        name = Tf.MakeValidIdentifier(part["name"])
        vertices, faces = np.asarray(part["vertices"]), part["faces"]
        visual = mesh(stage, f"/furniture/base_link/visuals/{name}", vertices, faces)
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
            collider = mesh(stage, f"/furniture/base_link/collisions/{name}", vertices, faces)
            collider.CreateVisibilityAttr("invisible")
            UsdPhysics.CollisionAPI.Apply(collider.GetPrim())
            UsdPhysics.MeshCollisionAPI.Apply(collider.GetPrim()).CreateApproximationAttr("convexHull")
    stage.GetRootLayer().Save()
    print(f"Authored {len(parts)} parts and {len(materials)} native material instances: {path}")


if __name__ == "__main__":
    main()
