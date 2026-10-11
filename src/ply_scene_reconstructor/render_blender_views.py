"""Render shared cameras in Blender; launch via the package's blender_entry.py resource."""

import argparse
import json
from pathlib import Path
import shutil
import sys

import bpy
from mathutils import Matrix


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cameras", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--samples", type=int, default=64)
    args = parser.parse_args(sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else None)
    if args.output.exists():
        raise FileExistsError(args.output)
    cameras = json.loads(args.cameras.read_text())
    width, height = cameras["width"], cameras["height"]
    k = cameras["intrinsics"]
    if k[0][0] != k[1][1] or k[0][2] != width / 2 or k[1][2] != height / 2:
        raise ValueError("This renderer expects square pixels and a centered principal point")
    scene = bpy.context.scene
    scene.render.engine = "CYCLES"
    scene.cycles.samples = args.samples
    scene.render.resolution_x, scene.render.resolution_y = width, height
    scene.render.resolution_percentage = 100
    scene.render.pixel_aspect_x = scene.render.pixel_aspect_y = 1
    scene.render.film_transparent = False
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGB"
    scene.render.image_settings.color_depth = "8"
    camera = bpy.data.objects.new("reconstruction_evaluation_camera", bpy.data.cameras.new("reconstruction_evaluation_camera"))
    scene.collection.objects.link(camera)
    scene.camera = camera
    camera.data.type = "PERSP"
    camera.data.lens = 50
    camera.data.sensor_fit = "HORIZONTAL"
    camera.data.sensor_width = width * camera.data.lens / k[0][0]
    camera.data.clip_start, camera.data.clip_end = 0.05, 100
    conversion = Matrix.Diagonal((1, -1, -1, 1))
    args.output.mkdir(parents=True)
    shutil.copyfile(args.cameras, args.output / "cameras.json")
    for view in cameras["views"]:
        camera.matrix_world = Matrix(view["camera_to_world_opencv"]) @ conversion
        scene.render.filepath = str((args.output / f"{view['id']}.png").resolve())
        bpy.ops.render.render(write_still=True)
    info = {"backend": "Blender Cycles", "source": bpy.data.filepath, "samples": args.samples,
            "view_transform": scene.view_settings.view_transform, "exposure": scene.view_settings.exposure,
            "purpose": "Modeling preview; final acceptance must render the imported OmniGibson scene."}
    (args.output / "render_info.json").write_text(json.dumps(info, indent=2) + "\n")


if __name__ == "__main__":
    main()
