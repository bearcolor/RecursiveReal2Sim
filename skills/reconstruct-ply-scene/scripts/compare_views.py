# /// script
# requires-python = ">=3.10"
# dependencies = ["numpy", "Pillow", "scikit-image", "torch", "torchvision", "lpips==0.1.4"]
# ///
"""Compare a full camera batch. Exit 0 if every view passes numerical gates, 1 otherwise."""

import argparse
import hashlib
import json
import math
from pathlib import Path

import lpips
import numpy as np
from PIL import Image, ImageDraw
from skimage.metrics import structural_similarity
import torch


DEFAULT_PROFILE = Path(__file__).resolve().parents[1] / "references/acceptance.json"


def psnr(reference, candidate):
    mse = float(np.mean((reference - candidate) ** 2))
    return 100.0 if mse == 0 else -10 * math.log10(mse)


def rgb(path, width, height):
    image = Image.open(path)
    if image.mode != "RGB" or image.size != (width, height):
        raise ValueError(f"Expected an RGB {width}x{height} render without resizing: {path}, got {image.mode} {image.size}")
    return np.asarray(image, dtype=np.float32) / 255


def compare(args):
    profile_bytes = args.profile.read_bytes()
    profile = json.loads(profile_bytes)
    cameras_bytes = args.cameras.read_bytes()
    cameras = json.loads(cameras_bytes)
    views = cameras["views"]
    if len(views) != profile["required_views"] or len({view["id"] for view in views}) != len(views):
        raise ValueError(f"Expected exactly {profile['required_views']} distinct camera IDs")
    for directory in (args.reference, args.candidate):
        if (directory / "cameras.json").read_bytes() != cameras_bytes:
            raise ValueError(f"Camera manifest differs from the requested batch: {directory}")
    if args.output.exists():
        raise FileExistsError(args.output)
    args.output.mkdir(parents=True)
    width, height = cameras["width"], cameras["height"]
    network = lpips.LPIPS(net="alex", verbose=False).to(args.device).eval()
    results = []
    thumbnails = []
    for view in views:
        name = view["id"]
        reference = rgb(args.reference / f"{name}.png", width, height)
        candidate = rgb(args.candidate / f"{name}.png", width, height)
        alpha = np.load(args.reference / f"{name}.alpha.npy").squeeze()
        if alpha.shape != (height, width) or not np.isfinite(alpha).all() or alpha.min() < 0 or alpha.max() > 1.00001:
            raise ValueError(f"Invalid reference coverage: {name}")
        coverage = float(np.mean(alpha >= 0.95))
        tensors = [torch.from_numpy(a).permute(2, 0, 1)[None].to(args.device) * 2 - 1 for a in (reference, candidate)]
        with torch.no_grad():
            perceptual = float(network(*tensors).item())
        grid = profile["tile_grid"]
        tiles = []
        for row in range(grid):
            for col in range(grid):
                area = (slice(row * height // grid, (row + 1) * height // grid),
                        slice(col * width // grid, (col + 1) * width // grid))
                a, b = reference[area], candidate[area]
                tiles.append({"row": row, "column": col, "psnr_db": psnr(a, b),
                              "ssim": float(structural_similarity(a, b, channel_axis=2, data_range=1.0))})
        metrics = {"reference_coverage": coverage, "psnr_db": psnr(reference, candidate),
                   "ssim": float(structural_similarity(reference, candidate, channel_axis=2, data_range=1.0)),
                   "lpips": perceptual, "rgb_error_p95": float(np.quantile(np.abs(reference - candidate), 0.95)),
                   "min_tile_psnr_db": min(t["psnr_db"] for t in tiles), "min_tile_ssim": min(t["ssim"] for t in tiles)}
        if not all(math.isfinite(value) for value in metrics.values()):
            raise ValueError(f"Non-finite comparison metric: {name}")
        checks = {"coverage": coverage >= profile["min_reference_coverage"],
                  "psnr": metrics["psnr_db"] >= profile["min_psnr_db"],
                  "ssim": metrics["ssim"] >= profile["min_ssim"], "lpips": perceptual <= profile["max_lpips"],
                  "rgb_error": metrics["rgb_error_p95"] <= profile["max_rgb_error_p95"],
                  "tile_psnr": metrics["min_tile_psnr_db"] >= profile["min_tile_psnr_db"],
                  "tile_ssim": metrics["min_tile_ssim"] >= profile["min_tile_ssim"]}
        results.append({"id": name, "passed": all(checks.values()), "checks": checks, "metrics": metrics, "tiles": tiles})
        delta = np.clip(np.abs(reference - candidate) * 5, 0, 1)
        panel = Image.new("RGB", (width * 3, height + 28), "white")
        for i, array in enumerate((reference, candidate, delta)):
            panel.paste(Image.fromarray((array * 255).round().astype(np.uint8)), (i * width, 28))
        draw = ImageDraw.Draw(panel)
        status = "PASS" if all(checks.values()) else "FAIL"
        draw.text((8, 7), f"{name}: PLY reference", fill="black")
        draw.text((width + 8, 7), f"Reconstruction | {status} | SSIM {metrics['ssim']:.4f} | LPIPS {perceptual:.4f}", fill="black")
        draw.text((width * 2 + 8, 7), "Absolute RGB difference x5", fill="black")
        panel.save(args.output / f"{name}_comparison.png")
        panel.thumbnail((1200, 500))
        thumbnails.append(panel)
        print(f"{name} {status}: PSNR={metrics['psnr_db']:.2f}, SSIM={metrics['ssim']:.4f}, LPIPS={perceptual:.4f}", flush=True)
    sheet = Image.new("RGB", (max(p.width for p in thumbnails), sum(p.height for p in thumbnails)), "white")
    y = 0
    for panel in thumbnails:
        sheet.paste(panel, (0, y))
        y += panel.height
    sheet.save(args.output / "contact_sheet.jpg", quality=95)
    passed = all(result["passed"] for result in results)
    report = {"metric_pass": passed, "acceptance": "requires_visual_review_and_fresh_batch" if passed else "not_accepted",
              "seed": cameras["seed"], "camera_sha256": hashlib.sha256(cameras_bytes).hexdigest(),
              "profile_sha256": hashlib.sha256(profile_bytes).hexdigest(), "profile": profile,
              "reference": str(args.reference.resolve()), "candidate": str(args.candidate.resolve()),
              "views": results, "passed_views": sum(result["passed"] for result in results),
              "note": "Numerical gates are not proof of perceptual indistinguishability or successful navigation."}
    (args.output / "report.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({"metric_pass": passed, "passed_views": report["passed_views"], "report": str(args.output / 'report.json')}))
    return 0 if passed else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cameras", type=Path, required=True)
    parser.add_argument("--reference", type=Path, required=True)
    parser.add_argument("--candidate", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True, help="New output directory for this iteration")
    parser.add_argument("--profile", type=Path, default=DEFAULT_PROFILE)
    parser.add_argument("--device", default="cpu")
    args = parser.parse_args()
    raise SystemExit(compare(args))


if __name__ == "__main__":
    main()
