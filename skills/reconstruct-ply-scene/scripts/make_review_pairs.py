# /// script
# requires-python = ">=3.10"
# dependencies = ["Pillow"]
# ///
"""Make lossless PLY / simulation review panels for every view in a shared camera manifest."""

import argparse
import hashlib
import json
from pathlib import Path

from PIL import Image, ImageDraw


def make_pairs(args):
    camera_bytes = args.cameras.read_bytes()
    cameras = json.loads(camera_bytes)
    names = [view["id"] for view in cameras["views"]]
    if not names or len(set(names)) != len(names):
        raise ValueError("Review requires at least one view and distinct camera IDs")
    for directory in (args.reference, args.candidate):
        if (directory / "cameras.json").read_bytes() != camera_bytes:
            raise ValueError(f"Camera manifest differs from the requested review: {directory}")
    reference_info = json.loads((args.reference / "render_info.json").read_text())
    candidate_info = json.loads((args.candidate / "render_info.json").read_text())
    if Path(reference_info["source"]).suffix.lower() != ".ply":
        raise ValueError("The review reference must identify its original PLY source")
    backend = candidate_info["backend"]
    if backend not in {"OmniGibson", "Isaac Sim"}:
        raise ValueError("Review candidates must be rendered in OmniGibson or Isaac Sim")
    args.output.mkdir(parents=True, exist_ok=False)
    width, height = cameras["width"], cameras["height"]
    panels = []
    for name in names:
        panel = Image.new("RGB", (width * 2, height + 28), "white")
        draw = ImageDraw.Draw(panel)
        for column, (label, directory) in enumerate((("PLY", args.reference), (backend, args.candidate))):
            with Image.open(directory / f"{name}.png") as source:
                if source.mode != "RGB" or source.size != (width, height):
                    raise ValueError(f"Expected unchanged RGB {width}x{height} image: {directory / (name + '.png')}")
                panel.paste(source, (column * width, 28))
            batch = f"seed {cameras['seed']} | " if cameras.get("seed") is not None else "diagnostic | "
            draw.text((column * width + 8, 7), f"{batch}{name} | {label}", fill="black")
        filename = f"{name}_pair.png"
        panel.save(args.output / filename)
        panels.append({"id": name, "image": filename})
    (args.output / "cameras.json").write_bytes(camera_bytes)
    report = {"seed": cameras.get("seed"), "camera_sha256": hashlib.sha256(camera_bytes).hexdigest(), "layout": ["PLY", backend],
              "reference": str(args.reference.resolve()), "candidate": str(args.candidate.resolve()),
              "reference_render": reference_info, "candidate_render": candidate_info, "views": panels,
              "note": "Paired review images only; no visual, metric, navigation or interaction acceptance is implied."}
    (args.output / "review_manifest.json").write_text(json.dumps(report, indent=2) + "\n")
    print(f"Created {len(panels)} PLY / {backend} review pairs in {args.output}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cameras", type=Path, required=True)
    parser.add_argument("--reference", type=Path, required=True)
    parser.add_argument("--candidate", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    make_pairs(parser.parse_args())


if __name__ == "__main__":
    main()
