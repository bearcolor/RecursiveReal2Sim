#!/usr/bin/env python3
"""Index local BEHAVIOR metadata and find category/size-compatible assets (dimensions in meters)."""

import argparse
import json
import math
import os
from pathlib import Path
import sqlite3


DEFAULT_INDEX = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "reconstruct-ply-scene/assets.sqlite"


def connect(index):
    db = sqlite3.connect(Path(index).resolve().as_uri() + "?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    return db


def get_asset(index, category, model):
    with connect(index) as db:
        row = db.execute("SELECT * FROM assets WHERE category=? AND model=?", (category, model)).fetchone()
    if row is None:
        raise ValueError(f"Asset not indexed: {category}/{model}")
    result = dict(row)
    result["native_bbox_xyz_m"] = [result.pop(axis) for axis in ("x", "y", "z")]
    result["base_link_offset"] = json.loads(result["base_link_offset"])
    return result


def build(args):
    root = args.dataset.resolve()
    categories = sorted((root / "objects").iterdir())
    rows = []
    for category in categories:
        for model in sorted(category.iterdir()):
            metadata_path = model / "misc/metadata.json"
            metadata = json.loads(metadata_path.read_text())
            bbox = metadata["bbox_size"]
            if len(bbox) != 3 or any(not math.isfinite(v) or v < 0 for v in bbox):
                raise ValueError(f"Invalid bbox_size: {metadata_path}")
            usd_files = sorted((model / "usd").glob("*.usd"))
            if len(usd_files) != 1:
                raise ValueError(f"Expected one USD asset in {model / 'usd'}, found {len(usd_files)}")
            rows.append((category.name, model.name, *bbox, len(metadata["meta_links"]),
                         json.dumps(metadata["base_link_offset"]), str(usd_files[0]), str(metadata_path)))
    args.index.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(args.index) as db:
        db.execute("CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        db.execute("""CREATE TABLE IF NOT EXISTS assets (
            category TEXT, model TEXT, x REAL, y REAL, z REAL, link_count INTEGER,
            base_link_offset TEXT, usd_path TEXT, metadata_path TEXT, PRIMARY KEY(category, model))""")
        db.execute("DELETE FROM assets")
        db.execute("INSERT OR REPLACE INTO settings VALUES ('dataset', ?)", (str(root),))
        db.executemany("INSERT INTO assets VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", rows)
    return {"index": str(args.index), "dataset": str(root), "categories": len(categories), "models": len(rows),
            "zero_extent_models": sum(any(v == 0 for v in row[2:5]) for row in rows)}


def categories(args):
    with connect(args.index) as db:
        rows = db.execute("SELECT category, COUNT(*) AS models FROM assets GROUP BY category ORDER BY category").fetchall()
    return [dict(row) for row in rows if args.contains.lower() in row["category"].lower()]


def search(args):
    if any(not math.isfinite(v) or v <= 0 for v in args.size):
        raise ValueError("--size must contain three finite positive dimensions in meters")
    if not 0 <= args.tolerance < 1 or not 0 <= args.max_scale_change < 1 or args.limit < 1:
        raise ValueError("Tolerances must be in [0, 1), and --limit must be positive")
    placeholders = ",".join("?" for _ in args.category)
    with connect(args.index) as db:
        rows = db.execute(f"SELECT * FROM assets WHERE category IN ({placeholders})", args.category).fetchall()
    matches = []
    for row in rows:
        if row["link_count"] < args.min_links:
            continue
        native = [row[axis] for axis in ("x", "y", "z")]
        if min(native) == 0:
            continue  # Sheets and planar structural assets have no 3D size-fit contract.
        variants = [(0, native)]
        if not args.no_yaw_swap:
            variants.append((90, [native[1], native[0], native[2]]))
        fits = []
        for yaw, dimensions in variants:
            ratios = [a / b for a, b in zip(dimensions, args.size)]
            scale = min(1 + args.max_scale_change, max(1 - args.max_scale_change, 2 / (min(ratios) + max(ratios))))
            fitted = [v * scale for v in dimensions]
            errors = [abs(a - b) / b for a, b in zip(fitted, args.size)]
            fits.append((max(errors), sum(errors), yaw, scale, fitted, errors))
        error, _, yaw, scale, fitted, errors = min(fits)
        if error > args.tolerance and args.purpose == "reuse":
            continue
        matches.append({"category": row["category"], "model": row["model"], "native_bbox_xyz_m": native,
                        "yaw_offset_deg": yaw, "uniform_scale": scale, "fitted_bbox_xyz_m": fitted,
                        "relative_error_xyz": errors, "max_relative_error": error, "link_count": row["link_count"],
                        "size_compatible": error <= args.tolerance, "purpose": args.purpose,
                        "usd_path": row["usd_path"], "metadata_path": row["metadata_path"],
                        "dataset_object": {"type": "DatasetObject", "category": row["category"],
                                           "model": row["model"], "scale": scale}})
        if args.purpose == "design-reference":
            del matches[-1]["dataset_object"]
    matches.sort(key=lambda row: (row["max_relative_error"], row["category"], row["model"]))
    status = {"reuse": "needs_visual_review", "prototype": "prototype_only", "design-reference": "design_reference_only"}[args.purpose]
    return {"status": status if matches else "no_match", "target_size_xyz_m": args.size,
            "tolerance": args.tolerance, "max_scale_change": args.max_scale_change, "category_models": len(rows),
            "total_matches": len(matches), "candidates": matches[:args.limit]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--index", type=Path, default=DEFAULT_INDEX)
    commands = parser.add_subparsers(dest="command", required=True)
    build_parser = commands.add_parser("build", help="Build/rebuild this index from a behavior-1k-assets directory; no key needed")
    build_parser.add_argument("--dataset", required=True, type=Path)
    build_parser.set_defaults(run=build)
    list_parser = commands.add_parser("categories", help="List exact category identifiers; --contains is a substring filter")
    list_parser.add_argument("--contains", default="")
    list_parser.set_defaults(run=categories)
    search_parser = commands.add_parser("search", help="Search assets for size-compatible reuse, prototype placement, or design references")
    search_parser.add_argument("--category", action="append", required=True, help="Exact category; repeat for alternatives")
    search_parser.add_argument("--size", nargs=3, type=float, required=True, metavar=("X", "Y", "Z"))
    search_parser.add_argument("--tolerance", type=float, default=0.15, help="Maximum per-axis relative error (default: 0.15)")
    search_parser.add_argument("--max-scale-change", type=float, default=0, help="Optional uniform scaling allowance; default: none")
    search_parser.add_argument("--no-yaw-swap", action="store_true", help="Disable the additional 90-degree upright orientation")
    search_parser.add_argument("--limit", type=int, default=8)
    search_parser.add_argument("--purpose", choices=["reuse", "prototype", "design-reference"], default="reuse",
                               help="Reuse requires size fit; prototypes allow temporary mismatches; design references are structural only")
    search_parser.add_argument("--min-links", type=int, default=1, help="Metadata shortlist only; inspect USD to verify movable joints")
    search_parser.set_defaults(run=search)
    show_parser = commands.add_parser("show", help="Inspect one indexed asset's paths and dimensions")
    show_parser.add_argument("--category", required=True)
    show_parser.add_argument("--model", required=True)
    show_parser.set_defaults(run=lambda args: get_asset(args.index, args.category, args.model))
    args = parser.parse_args()
    print(json.dumps(args.run(args), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
