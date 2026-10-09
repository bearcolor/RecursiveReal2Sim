"""Decode a selected category for local Blender previews using unchanged native diffuse maps."""

import argparse
from pathlib import Path
import subprocess
import sys

from pxr import Gf, Sdf, Usd, UsdShade

SCRIPTS = Path(__file__).resolve().parents[3] / "skills/reconstruct-ply-scene/scripts"
sys.path.insert(0, str(SCRIPTS))
from asset_index import DEFAULT_INDEX, connect


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--category", required=True)
    parser.add_argument("--models", nargs="+")
    parser.add_argument("--key", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    with connect(DEFAULT_INDEX) as db:
        models = args.models or [r[0] for r in db.execute("SELECT model FROM assets WHERE category=? ORDER BY model", (args.category,))]
    for model in models:
        path = args.output / f"{args.category}_{model}.usd"
        subprocess.run([sys.executable, str(SCRIPTS / "decode_asset.py"), "--category", args.category, "--model", model,
                        "--key", str(args.key), "--output", str(path)], check=True, stdout=subprocess.DEVNULL)
        stage = Usd.Stage.Open(str(path))
        materials = [UsdShade.Material(p) for p in stage.Traverse() if p.IsA(UsdShade.Material)]
        for material in materials:
            shader = UsdShade.Shader(stage.GetPrimAtPath(str(material.GetPath()) + "/Shader"))
            diffuse = shader.GetInput("diffuse_texture")
            preview = UsdShade.Shader.Define(stage, str(material.GetPath()) + "/Preview")
            preview.CreateIdAttr("UsdPreviewSurface")
            preview.CreateInput("roughness", Sdf.ValueTypeNames.Float).Set(.65)
            preview.CreateInput("diffuseColor", Sdf.ValueTypeNames.Color3f).Set(Gf.Vec3f(.7))
            if diffuse and diffuse.Get():
                reader = UsdShade.Shader.Define(stage, str(material.GetPath()) + "/PreviewUV")
                reader.CreateIdAttr("UsdPrimvarReader_float2")
                reader.CreateInput("varname", Sdf.ValueTypeNames.Token).Set("st")
                reader.CreateOutput("result", Sdf.ValueTypeNames.Float2)
                texture = UsdShade.Shader.Define(stage, str(material.GetPath()) + "/PreviewTexture")
                texture.CreateIdAttr("UsdUVTexture")
                texture.CreateInput("file", Sdf.ValueTypeNames.Asset).Set(diffuse.Get())
                texture.CreateInput("sourceColorSpace", Sdf.ValueTypeNames.Token).Set("sRGB")
                texture.CreateInput("st", Sdf.ValueTypeNames.Float2).ConnectToSource(reader.ConnectableAPI(), "result")
                texture.CreateOutput("rgb", Sdf.ValueTypeNames.Float3)
                preview.GetInput("diffuseColor").ConnectToSource(texture.ConnectableAPI(), "rgb")
            preview.CreateOutput("surface", Sdf.ValueTypeNames.Token)
            material.CreateSurfaceOutput().ConnectToSource(preview.ConnectableAPI(), "surface")
        stage.GetRootLayer().Export(str(path.with_suffix(".preview.usd")))
        print(model, flush=True)


if __name__ == "__main__":
    main()
