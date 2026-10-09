# /// script
# requires-python = ">=3.10"
# dependencies = ["numpy", "scipy", "Pillow"]
# ///
"""Sample reproducible indoor cameras from a measured free-space map (white=free, row 0=maximum Y)."""

import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
from PIL import Image
from scipy.ndimage import distance_transform_edt
from scipy.spatial.transform import Rotation


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--free-space", type=Path, required=True, help="Grayscale PNG: white=free, black=occupied/unknown")
    parser.add_argument("--origin", nargs=2, type=float, required=True, metavar=("X_MIN", "Y_MIN"))
    parser.add_argument("--resolution", type=float, required=True, help="Map meters per pixel")
    parser.add_argument("--floor-z", type=float, required=True)
    parser.add_argument("--height", nargs=2, type=float, default=[1.2, 1.6], metavar=("MIN", "MAX"))
    parser.add_argument("--clearance", type=float, default=0.35)
    parser.add_argument("--count", type=int, default=10)
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--width", type=int, default=960)
    parser.add_argument("--image-height", type=int, default=640)
    parser.add_argument("--vertical-fov", type=float, default=65)
    parser.add_argument("--pitch", nargs=2, type=float, default=[-15, 10], metavar=("MIN_DEG", "MAX_DEG"))
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        raise FileExistsError(args.output)
    if args.resolution <= 0 or args.clearance < 0 or not 0 < args.vertical_fov < 180 or args.count < 1:
        raise ValueError("Invalid map resolution, clearance, field of view, or camera count")
    free = np.asarray(Image.open(args.free_space).convert("L")) == 255
    # An occupied border prevents sampling too close to an unknown map boundary.
    distances = distance_transform_edt(np.pad(free, 1, constant_values=False))[1:-1, 1:-1] * args.resolution
    pixels = np.argwhere(free & (distances > args.clearance))
    rng = np.random.default_rng(args.seed)
    chosen = rng.choice(len(pixels), args.count, replace=False)
    focal = args.image_height / (2 * np.tan(np.deg2rad(args.vertical_fov) / 2))
    views = []
    for i, (row, col) in enumerate(pixels[chosen]):
        position = np.array([args.origin[0] + (col + 0.5) * args.resolution,
                             args.origin[1] + (free.shape[0] - row - 0.5) * args.resolution,
                             args.floor_z + rng.uniform(*args.height)])
        yaw = rng.uniform(-np.pi, np.pi)
        pitch = np.deg2rad(rng.uniform(*args.pitch))
        forward = np.array([np.cos(pitch) * np.cos(yaw), np.cos(pitch) * np.sin(yaw), np.sin(pitch)])
        right = np.cross(forward, [0, 0, 1])
        right /= np.linalg.norm(right)
        rotation = np.column_stack([right, np.cross(forward, right), forward])
        pose = np.eye(4)
        pose[:3, :3], pose[:3, 3] = rotation, position
        quat = Rotation.from_matrix(rotation @ np.diag([1, -1, -1])).as_quat()
        views.append({"id": f"view_{i:03d}", "camera_to_world_opencv": pose.tolist(),
                      "position": position.tolist(), "orientation_xyzw_opengl": quat.tolist()})
    manifest = {"schema_version": 1, "seed": args.seed, "units": "meters", "up_axis": "Z",
                "width": args.width, "height": args.image_height, "vertical_fov_deg": args.vertical_fov,
                "intrinsics": [[focal, 0, args.width / 2], [0, focal, args.image_height / 2], [0, 0, 1]],
                "sampling": {"free_space_map": str(args.free_space.resolve()),
                             "map_sha256": hashlib.sha256(args.free_space.read_bytes()).hexdigest(),
                             "map_origin_xy": args.origin, "map_resolution": args.resolution,
                             "floor_z": args.floor_z, "height_range": args.height, "clearance": args.clearance,
                             "pitch_range_deg": args.pitch}, "views": views}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(manifest, indent=2) + "\n")
    print(json.dumps({"output": str(args.output), "seed": args.seed, "views": len(views)}))


if __name__ == "__main__":
    main()
