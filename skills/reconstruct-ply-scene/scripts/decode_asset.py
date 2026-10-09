# /// script
# requires-python = ">=3.10"
# dependencies = ["cryptography", "usd-core"]
# ///
"""Decode one indexed USD for local inspection; retain references to source materials."""

import argparse
import json
from pathlib import Path
import tempfile

from cryptography.fernet import Fernet
from pxr import Sdf, Usd, UsdUtils

from asset_index import DEFAULT_INDEX, get_asset
from inspect_articulation import inspect


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--index", type=Path, default=DEFAULT_INDEX)
    parser.add_argument("--category", required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--key", type=Path, required=True, help="Path to the local omnigibson.key; never the key's contents")
    parser.add_argument("--output", type=Path, required=True, help="A new .usd, .usdc, or .usda file; materials stay external")
    args = parser.parse_args()
    if args.output.exists():
        raise FileExistsError(args.output)
    asset = get_asset(args.index, args.category, args.model)
    source = Path(asset["usd_path"])
    content = source.read_bytes()
    if ".encrypted." in source.name:
        content = Fernet(args.key.read_bytes()).decrypt(content)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="ply-asset-") as directory:
        temporary = Path(directory) / "asset.usd"
        temporary.write_bytes(content)
        layer = Sdf.Layer.FindOrOpen(str(temporary))
        if layer is None:
            raise ValueError(f"Decoded file is not a USD layer: {source}")

        def resolve_asset(path):
            # Keep resolver-managed identifiers such as OmniPBR.mdl unchanged.
            local = (source.parent / path).resolve()
            if local.is_file():
                return str(local)
            if path.startswith(("./", "../", "/")):
                raise FileNotFoundError(local)
            return path

        UsdUtils.ModifyAssetPaths(layer, resolve_asset)
        if not layer.Export(str(args.output.resolve())):
            raise RuntimeError(f"USD export failed: {args.output}")
    stage = Usd.Stage.Open(str(args.output.resolve()))
    if not stage.GetDefaultPrim():
        raise ValueError("Decoded USD has no default prim")
    types = [prim.GetTypeName() for prim in stage.Traverse()]
    report = {"category": args.category, "model": args.model, "output": str(args.output.resolve()),
              "native_bbox_xyz_m": asset["native_bbox_xyz_m"], "mesh_count": types.count("Mesh"), **inspect(stage),
              "materials": "References local dataset files; this is not a standalone asset package."}
    args.output.with_suffix(".inspection.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
