"""Render a shared camera batch inside OmniGibson; run with OMNIGIBSON_HEADLESS=1 for batch use."""

import argparse
import json
from pathlib import Path
import runpy
import shutil
import sys

import numpy as np
from PIL import Image
import torch


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scene-builder", type=Path, required=True, help="Python file exposing build_scene(), which returns an OG Environment")
    parser.add_argument("--cameras", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--warmup", type=int, default=32, help="Render-only frames after each camera move")
    args = parser.parse_args()
    if args.output.exists():
        raise FileExistsError(args.output)
    cameras = json.loads(args.cameras.read_text())
    width, height = cameras["width"], cameras["height"]
    k = np.asarray(cameras["intrinsics"])
    if not np.isclose(k[0, 0], k[1, 1]) or not np.allclose(k[:2, 2], [width / 2, height / 2]):
        raise ValueError("This renderer expects square pixels and a centered principal point")
    import omnigibson as og
    from omnigibson.macros import gm

    gm.RENDER_VIEWER_CAMERA = True
    gm.DEFAULT_VIEWER_WIDTH, gm.DEFAULT_VIEWER_HEIGHT = width, height
    sys.path.insert(0, str(args.scene_builder.resolve().parent))
    builder = runpy.run_path(str(args.scene_builder.resolve()))
    env = builder["build_scene"]()
    camera = og.sim.viewer_camera
    camera.image_width, camera.image_height = width, height
    camera.focal_length = 50.0
    camera.horizontal_aperture = width * 50.0 / float(k[0, 0])
    camera.set_attribute("verticalAperture", height * 50.0 / float(k[1, 1]))
    camera.clipping_range = [0.05, 100.0]
    args.output.mkdir(parents=True)
    shutil.copyfile(args.cameras, args.output / "cameras.json")
    for view in cameras["views"]:
        camera.set_position_orientation(position=torch.tensor(view["position"], dtype=torch.float32),
                                        orientation=torch.tensor(view["orientation_xyzw_opengl"], dtype=torch.float32))
        for _ in range(args.warmup):
            og.sim.render()
        actual_k = camera.intrinsic_matrix.cpu().numpy()
        if not np.allclose(actual_k, k, rtol=1e-4, atol=0.1):
            raise ValueError(f"Renderer intrinsics disagree with manifest: {actual_k.tolist()} vs {k.tolist()}")
        obs, _ = camera.get_obs()
        pixels = obs["rgb"][..., :3].cpu().numpy()
        if pixels.dtype != np.uint8 or pixels.shape != (height, width, 3):
            raise ValueError(f"Unexpected OmniGibson RGB output: {pixels.dtype} {pixels.shape}")
        Image.fromarray(pixels).save(args.output / f"{view['id']}.png")
        print(f"Rendered {view['id']}", flush=True)
    info = {"backend": "OmniGibson", "scene_builder": str(args.scene_builder.resolve()),
            "warmup_render_frames": args.warmup, "physics_stepped_during_capture": False,
            "actual_intrinsics": actual_k.tolist(), "scene_objects": len(env.scene.objects)}
    (args.output / "render_info.json").write_text(json.dumps(info, indent=2) + "\n")
    og.shutdown()


if __name__ == "__main__":
    main()
