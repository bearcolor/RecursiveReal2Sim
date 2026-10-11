"""Render a 3D Gaussian PLY against a shared camera manifest using the existing CUDA gsplat environment."""

import argparse
import json
from pathlib import Path
import shutil

import numpy as np
from PIL import Image
from plyfile import PlyData
import torch
from gsplat import rasterization


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ply", type=Path, required=True)
    parser.add_argument("--cameras", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        raise FileExistsError(args.output)
    cameras = json.loads(args.cameras.read_text())
    if cameras["up_axis"] != "Z" or cameras["units"] != "meters":
        raise ValueError("PLY must first be registered to the manifest's Z-up, meter world frame")
    data = PlyData.read(args.ply)["vertex"].data
    required = ["x", "y", "z", "opacity", "f_dc_0", "f_dc_1", "f_dc_2", "scale_0", "scale_1", "scale_2"]
    required += [f"rot_{i}" for i in range(4)]
    missing = set(required) - set(data.dtype.names)
    if missing:
        raise ValueError(f"This renderer requires a 3D Gaussian PLY. Missing fields: {sorted(missing)}")

    def tensor(fields):
        return torch.tensor(np.column_stack([data[name] for name in fields]), device="cuda", dtype=torch.float32)

    means = tensor(["x", "y", "z"])
    scales = tensor([f"scale_{i}" for i in range(3)]).exp()
    quats = tensor([f"rot_{i}" for i in range(4)])
    quats /= torch.linalg.vector_norm(quats, dim=1, keepdim=True)
    opacity = tensor(["opacity"]).sigmoid().squeeze(1)
    dc = tensor([f"f_dc_{i}" for i in range(3)])[:, None, :]
    rest_names = sorted((name for name in data.dtype.names if name.startswith("f_rest_")), key=lambda name: int(name[7:]))
    sh = dc
    if rest_names:
        rest = tensor(rest_names).reshape(len(data), 3, -1).transpose(1, 2)
        sh = torch.cat([dc, rest], dim=1).contiguous()
    degree = int(np.sqrt(sh.shape[1])) - 1
    if (degree + 1) ** 2 != sh.shape[1]:
        raise ValueError("Incomplete spherical harmonic coefficients")
    intrinsics = torch.tensor(cameras["intrinsics"], device="cuda", dtype=torch.float32)[None]
    args.output.mkdir(parents=True)
    shutil.copyfile(args.cameras, args.output / "cameras.json")
    for camera in cameras["views"]:
        pose = np.asarray(camera["camera_to_world_opencv"])
        view = torch.tensor(np.linalg.inv(pose), device="cuda", dtype=torch.float32)[None]
        with torch.no_grad():
            pixels, alpha, _ = rasterization(
                means, quats, scales, opacity, sh, view, intrinsics, cameras["width"], cameras["height"],
                sh_degree=degree, packed=True, near_plane=0.05, far_plane=100, render_mode="RGB+ED",
            )
        rgb = (pixels[0, :, :, :3] + 1 - alpha[0]).clamp(0, 1).cpu().numpy()
        Image.fromarray((rgb * 255).round().astype(np.uint8)).save(args.output / f"{camera['id']}.png")
        np.save(args.output / f"{camera['id']}.alpha.npy", alpha[0, :, :, 0].cpu().numpy())
        np.save(args.output / f"{camera['id']}.depth.npy", pixels[0, :, :, 3].cpu().numpy())
        print(f"Rendered {camera['id']}", flush=True)
    info = {"backend": "gsplat", "source": str(args.ply.resolve()), "point_count": len(data),
            "sh_degree": degree, "depth": "Expected camera-space Z, meters", "background": "white"}
    (args.output / "render_info.json").write_text(json.dumps(info, indent=2) + "\n")


if __name__ == "__main__":
    main()
