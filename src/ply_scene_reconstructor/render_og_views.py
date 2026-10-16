"""Render a shared camera batch inside OmniGibson; run with OMNIGIBSON_HEADLESS=1 for batch use."""

import argparse
import json
from pathlib import Path
import runpy
import shutil
import sys


def render_views(env, cameras_path, output, warmup=32, provenance=None):
    """Capture an already loaded scene without advancing physics or shutting down its application."""
    import time
    import numpy as np
    from PIL import Image
    import torch
    import omnigibson as og

    started = time.monotonic()
    cameras_path, output = Path(cameras_path), Path(output)
    if output.exists():
        raise FileExistsError(output)
    cameras = json.loads(cameras_path.read_text())
    if not cameras["views"] or warmup < 1:
        raise ValueError("Capture requires at least one view and one warmup frame")
    width, height = cameras["width"], cameras["height"]
    k = np.asarray(cameras["intrinsics"])
    if not np.isclose(k[0, 0], k[1, 1]) or not np.allclose(k[:2, 2], [width / 2, height / 2]):
        raise ValueError("This renderer expects square pixels and a centered principal point")
    camera = og.sim.viewer_camera
    # These setters recreate render products, even for identical sizes.
    if camera.image_width != width:
        camera.image_width = width
    if camera.image_height != height:
        camera.image_height = height
    camera.focal_length = 50.0
    camera.horizontal_aperture = width * 50.0 / float(k[0, 0])
    camera.set_attribute("verticalAperture", height * 50.0 / float(k[1, 1]))
    camera.clipping_range = [0.05, 100.0]
    output.mkdir(parents=True)
    shutil.copyfile(cameras_path, output / "cameras.json")
    actual_views = []
    for view in cameras["views"]:
        camera.set_position_orientation(position=torch.tensor(view["position"], dtype=torch.float32),
                                        orientation=torch.tensor(view["orientation_xyzw_opengl"], dtype=torch.float32))
        for _ in range(warmup):
            og.sim.render()
        actual_k = camera.intrinsic_matrix.cpu().numpy()
        if not np.allclose(actual_k, k, rtol=1e-4, atol=0.1):
            raise ValueError(f"Renderer intrinsics disagree with manifest: {actual_k.tolist()} vs {k.tolist()}")
        obs, _ = camera.get_obs()
        pixels = obs["rgb"][..., :3].cpu().numpy()
        if pixels.dtype != np.uint8 or pixels.shape != (height, width, 3):
            raise ValueError(f"Unexpected OmniGibson RGB output: {pixels.dtype} {pixels.shape}")
        position, orientation = camera.get_position_orientation()
        actual_position, actual_orientation = position.cpu().numpy(), orientation.cpu().numpy()
        expected_orientation = np.asarray(view["orientation_xyzw_opengl"])
        if not np.allclose(actual_position, view["position"], atol=1e-4) or not np.isclose(
                abs(np.dot(actual_orientation, expected_orientation)), 1.0, atol=1e-5):
            raise ValueError(f"Renderer pose disagrees with manifest for {view['id']}")
        actual_views.append({"id": view["id"], "position": actual_position.tolist(),
                             "orientation_xyzw_opengl": actual_orientation.tolist()})
        Image.fromarray(pixels).save(output / f"{view['id']}.png")
        print(f"Rendered {view['id']}", flush=True)
    info = {**(provenance or {}), "backend": "OmniGibson", "warmup_render_frames": warmup,
            "physics_stepped_during_capture": False, "actual_intrinsics": actual_k.tolist(),
            "actual_views": actual_views, "scene_objects": len(env.scene.objects), "render_seconds": time.monotonic() - started}
    (output / "render_info.json").write_text(json.dumps(info, indent=2) + "\n")
    return info


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--socket", type=Path, help="Use an existing resident worker; this client needs only Python's standard library")
    mode.add_argument("--scene-builder", type=Path, help="Explicit one-shot fallback; starts and shuts down OmniGibson")
    parser.add_argument("--cameras", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--warmup", type=int, default=32)
    parser.add_argument("--timeout", type=float, default=600)
    args = parser.parse_args()
    cameras = json.loads(args.cameras.read_text())
    if not cameras["views"] or args.warmup < 1:
        raise ValueError("Capture requires at least one view and one warmup frame")
    if args.output.exists():
        raise FileExistsError(args.output)
    if args.socket:
        from .og_scene_service import request
        result = request(args.socket, {"command": "render", "cameras": str(args.cameras.resolve()),
                                      "output": str(args.output.resolve()), "warmup": args.warmup}, args.timeout)
        print(json.dumps(result, indent=2))
        return
    import omnigibson as og
    from omnigibson.macros import gm

    gm.RENDER_VIEWER_CAMERA = True
    gm.DEFAULT_VIEWER_WIDTH, gm.DEFAULT_VIEWER_HEIGHT = cameras["width"], cameras["height"]
    sys.path.insert(0, str(args.scene_builder.resolve().parent))
    builder = runpy.run_path(str(args.scene_builder.resolve()))
    env = builder["build_scene"]()
    render_views(env, args.cameras, args.output, args.warmup, {"scene_builder": str(args.scene_builder.resolve())})
    og.shutdown()


if __name__ == "__main__":
    main()
