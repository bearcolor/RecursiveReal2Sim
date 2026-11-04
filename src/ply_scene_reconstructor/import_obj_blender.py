"""Import a sourced OBJ into a meter/Z-up editable Blender asset; physics and native material binding follow separately."""

import argparse
from pathlib import Path
import sys

import bpy


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--obj", type=Path, required=True)
    parser.add_argument("--units-m", type=float, required=True, help="Meters per source OBJ unit, from dimensions or source metadata")
    parser.add_argument("--up-axis", choices=["Y", "Z"], required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(sys.argv[sys.argv.index("--")+1:] if "--" in sys.argv else None)
    if args.units_m <= 0:
        raise ValueError("Source unit scale must be positive")
    args.output.mkdir(parents=True, exist_ok=False)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.context.scene.unit_settings.system = "METRIC"
    bpy.context.scene.unit_settings.scale_length = 1
    bpy.ops.wm.obj_import(filepath=str(args.obj.resolve()), global_scale=args.units_m,
                          forward_axis="Y" if args.up_axis == "Z" else "NEGATIVE_Z", up_axis=args.up_axis)
    if not any(obj.type == "MESH" for obj in bpy.context.scene.objects):
        raise ValueError("OBJ contains no mesh geometry")
    # Third-party photographic maps are not an alternative to the skill's native material selection.
    for obj in bpy.context.scene.objects:
        if obj.type == "MESH":
            obj.data.materials.clear()
    bpy.ops.wm.save_as_mainfile(filepath=str(args.output/"editable.blend"))
    bpy.ops.wm.usd_export(filepath=str(args.output/"geometry.usd"), export_materials=False)
    print(f"Imported geometry to {args.output}; bind native materials and run ply-scene simready before insertion")


if __name__ == "__main__":
    main()
