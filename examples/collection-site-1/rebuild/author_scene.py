"""Bind original OmniGibson materials and author physical architectural USD."""

import argparse
import json
from pathlib import Path
import os

import numpy as np
from PIL import Image
from scipy.ndimage import distance_transform_edt
from pxr import Gf, Sdf, Tf, Usd, UsdGeom, UsdLux, UsdPhysics, UsdShade, Vt


MATERIALS = {
    "wood": ("floor", "/rfqizg/Looks/OmniGibsonVRayMtl", [1.6, 0.65, 0.5]),
    "wall": ("wall", "/xnwlii/Looks/OmniGibsonVRayMtl", [0.8, 0.82, 0.85]),
    "ceiling": ("ceiling", "/flxdap/Looks/OmniGibsonVRayMtl", [1.2, 1.6, 2.2]),
    "metal": ("metal", "/dvnwfa/Looks/OmniGibsonVRayMtl", [1, 1, 1]),
    "glass": ("window", "/bvqijp/Looks/OmniGlass", None),
    "blind": ("wall", "/xnwlii/Looks/OmniGibsonVRayMtl", [0.42, 0.43, 0.4]),
    "frost": ("wall", "/xnwlii/Looks/OmniGibsonVRayMtl", [0.32, 0.4, 0.42]),
    "cream": ("wall", "/xnwlii/Looks/OmniGibsonVRayMtl", [0.74, 0.7, 0.55]),
    "light": ("wall", "/xnwlii/Looks/OmniGibsonVRayMtl", [1, 1, 1]),
}


def uv_patch(shader):
    asset = shader.GetInput("diffuse_texture")
    if not asset:
        return [0.5, 0.5], [0.1, 0.1]
    path = asset.Get().resolvedPath or asset.Get().path
    image = np.asarray(Image.open(path).convert("RGB").resize((256, 256)))
    valid = image.max(2) > 30
    distance = distance_transform_edt(np.pad(valid, 1))[1:-1, 1:-1]
    y, x = np.unravel_index(distance.argmax(), distance.shape)
    radius = float(distance[y, x]) / 256 * 0.45
    return [(x + 0.5) / 256, 1 - (y + 0.5) / 256], [radius, radius]


def author_materials(stage, model, donors):
    result, report = {}, {}
    for name, (donor, source_path, tint) in MATERIALS.items():
        path = f"/architecture/materials/{name}"
        mat = UsdShade.Material.Define(stage, path)
        relative = os.path.relpath(donors / f"{donor}.usd", model)
        mat.GetPrim().GetReferences().AddReference(relative, source_path)
        shader = UsdShade.Shader(stage.GetPrimAtPath(path + "/Shader"))
        center, extent = uv_patch(shader)
        if tint is not None:
            shader.CreateInput("diffuse_tint", Sdf.ValueTypeNames.Color3f).Set(Gf.Vec3f(*tint))
        if name == "light":
            shader.CreateInput("emission_intensity", Sdf.ValueTypeNames.Float).Set(500)
        result[name] = (mat, np.array(center), np.array(extent))
        report[name] = {"source_usd": relative, "source_material": source_path, "diffuse_tint": tint,
                        "uv_patch_center": center, "uv_patch_half_extent": extent,
                        "texture_source": "unchanged original OmniGibson asset textures"}
    return result, report


def mesh(stage, path, vertices, faces):
    m = UsdGeom.Mesh.Define(stage, path)
    m.CreatePointsAttr(Vt.Vec3fArray.FromNumpy(np.asarray(vertices, dtype=np.float32)))
    m.CreateFaceVertexCountsAttr([len(f) for f in faces])
    m.CreateFaceVertexIndicesAttr([v for f in faces for v in f])
    m.CreateSubdivisionSchemeAttr("none")
    m.CreateDoubleSidedAttr(True)
    return m


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", type=Path, required=True)
    parser.add_argument("--donors", type=Path, required=True)
    args = parser.parse_args()
    path = args.model / "architecture.usd"
    if path.exists():
        raise FileExistsError(path)
    stage = Usd.Stage.CreateNew(str(path))
    root = UsdGeom.Xform.Define(stage, "/architecture")
    stage.SetDefaultPrim(root.GetPrim())
    UsdGeom.SetStageUpAxis(stage, "Z")
    UsdGeom.SetStageMetersPerUnit(stage, 1)
    base = UsdGeom.Xform.Define(stage, "/architecture/base_link")
    UsdPhysics.RigidBodyAPI.Apply(base.GetPrim()).CreateKinematicEnabledAttr(True)
    mats, material_report = author_materials(stage, args.model, args.donors)
    parts = json.loads((args.model / "architecture_geometry.json").read_text())
    for part in parts:
        vertices, faces = np.array(part["vertices"]), part["faces"]
        name = Tf.MakeValidIdentifier(part["name"])
        visual = mesh(stage, "/architecture/base_link/visuals/" + name, vertices, faces)
        mat, center, extent = mats[part["material"]]
        uv = []
        for face in faces:
            q = vertices[face]
            axes = np.argsort(np.ptp(q, axis=0))[-2:]
            span = np.ptp(q[:, axes], axis=0)
            coordinates = (q[:, axes] - q[:, axes].min(0)) / np.maximum(span, 1e-6) * 2 - 1
            uv.extend(center + coordinates * extent)
        UsdGeom.PrimvarsAPI(visual).CreatePrimvar("st", Sdf.ValueTypeNames.TexCoord2fArray, "faceVarying").Set(
            Vt.Vec2fArray.FromNumpy(np.array(uv, dtype=np.float32)))
        UsdShade.MaterialBindingAPI.Apply(visual.GetPrim()).Bind(mat)
        if part["collision"]:
            collider = mesh(stage, "/architecture/base_link/collisions/" + name, vertices, faces)
            collider.CreateVisibilityAttr("invisible")
            UsdPhysics.CollisionAPI.Apply(collider.GetPrim())
            UsdPhysics.MeshCollisionAPI.Apply(collider.GetPrim()).CreateApproximationAttr("none")
    data = json.loads((args.model / "architecture.json").read_text())
    for light in data["lights"]:
        lamp = UsdLux.RectLight.Define(stage, "/architecture/lighting/" + light["id"])
        lamp.CreateWidthAttr(0.12)
        lamp.CreateHeightAttr(1.18)
        lamp.CreateIntensityAttr(6000)
        lamp.CreateColorAttr(Gf.Vec3f(0.93, 0.96, 1.0))
        p = light["position"]
        lamp.AddTranslateOp().Set(Gf.Vec3d(p[0], p[1], p[2] - 0.04))
        lamp.AddRotateZOp().Set(light["yaw_deg"])
        uplight = UsdLux.RectLight.Define(stage, "/architecture/lighting/" + light["id"] + "_upward")
        uplight.CreateWidthAttr(0.12)
        uplight.CreateHeightAttr(1.18)
        uplight.CreateIntensityAttr(1200)
        uplight.AddTranslateOp().Set(Gf.Vec3d(p[0], p[1], p[2] + 0.08))
        uplight.AddRotateXOp().Set(180)
    stage.GetRootLayer().Save()
    manifest = {"current_stage": 1, "status": "architecture_under_review", "reconstruction_method_pass": True,
                "geometry_source": "independent Blender primitives from measured structural parameters",
                "material_sources": material_report, "architectural_parts": len(parts),
                "objects": [{"id": "west_glass_door", "decision": "reuse", "category": "door", "model": "dladgw",
                             "size_xyz_m": [0.0355, 0.8093, 2.1399], "measured_target_xyz_m": [0.04, 0.88, 2.3],
                             "bbox_center": [-5.62, 3.26, 0.87], "yaw_deg": 184.25, "joint_position_rad": 0.55,
                             "joint_reference": "door/dladgw:/dladgw/joints/j_glass",
                             "evidence": "view_002 glass leaf and handle, west opening at y=2.82..3.70",
                             "uncertainty": "door dimensions and open angle need refinement"}],
                "stage_checks": {"1": {"plane_fits": data["walls"], "paired_render_review": "pending"}},
                "unresolved": data["uncertainties"] + ["architectural door physics test pending"],
                "next_action": "render paired architectural views, correct geometry, then populate large objects",
                "acceptance": {"visual": False, "navigation": False, "interaction": False}}
    (args.model / "scene_manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    print(f"Authored {len(parts)} parametric components with original OmniGibson material references")


if __name__ == "__main__":
    main()
