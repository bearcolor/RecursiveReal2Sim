"""Place native assets at approximate measured locations before deciding what needs custom modeling."""

import argparse
import json
from pathlib import Path
import shutil
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "skills/reconstruct-ply-scene/scripts"))
from asset_index import DEFAULT_INDEX, get_asset


# Native assets face +X; bed headboards are at -X. Positions are approximate meters in the PLY frame.
# Dimensions are target depth/width/height in the native asset frame, not the rotated world AABB.
OBJECTS = [
    ("bed_southwest", "bed", "wyxtqf", -3.45, -3.20, 94.4, [2.05, 1.5, 1.05]),
    ("bed_south_pink", "bed", "smmmaf", 0.65, -2.12, 184.4, [2.10, 1.8, 1.05]),
    ("bed_south_blue", "bed", "zrumze", 3.55, -2.75, 94.4, [2.10, 1.55, 0.95]),
    ("bed_southeast", "bed", "guguqb", 6.65, -2.50, 94.4, [2.1, 1.6, 1.1]),
    ("bed_north_white", "bed", "wyxtqf", -2.55, 1.95, 274.4, [2.0, 1.2, 1.05]),
    ("bed_north_blue", "bed", "hojitx", -0.40, 2.05, 274.4, [2.0, 1.2, 1.1]),
    ("bed_north_bunk", "bunk_bed", "hkmwyc", 3.45, 2.00, 274.4, [2.05, 1.25, 1.65]),
    ("bed_north_pink", "bed", "zrumze", 5.75, 2.15, 274.4, [2.0, 1.3, 1.0]),
    ("wardrobe_southwest", "wardrobe", "brimns", -1.65, -3.80, 94.4, [.55, .9, 1.9]),
    ("wardrobe_south_center", "wardrobe", "brimns", -0.70, -3.73, 94.4, [.55, .9, 1.9]),
    ("wardrobe_south_blue", "wardrobe", "brimns", 2.0, -3.55, 94.4, [.55, .85, 1.8]),
    ("wardrobe_south_east", "wardrobe", "brimns", 5.1, -3.34, 94.4, [.55, .85, 1.8]),
    ("wardrobe_north_blue", "wardrobe", "brimns", -1.55, 3.55, 94.4, [.55, 1.0, 1.8]),
    ("wardrobe_north_center", "wardrobe", "brimns", 1.6, 3.62, 274.4, [.5, .85, 1.6]),
    ("wardrobe_north_pink", "wardrobe", "brimns", 7.22, 3.30, 274.4, [.55, .85, 1.8]),
    ("desk_southwest", "desk", "ntezkg", -4.10, -0.65, 4.4, [.55, 1.1, .75]),
    ("desk_southeast", "breakfast_table", "yaanqr", 6.68, -0.48, 274.4, [.65, 1.2, .75]),
    ("desk_north_beds", "desk", "ntezkg", .92, 2.75, 274.4, [.5, .9, .7]),
    ("desk_east_beds", "desk", "ntezkg", 7.90, 1.90, 184.4, [.6, 1.1, .75]),
    ("cabinet_southeast_1", "metal_bottom_cabinet", "jqyhjy", 8.13, -2.45, 184.4, [.6, 1.25, .85]),
    ("cabinet_southeast_2", "metal_bottom_cabinet", "jqyhjy", 8.04, -1.08, 184.4, [.6, 1.25, .85]),
    ("sink_southeast", "tabletop_sink", "kqnonf", 8.00, -.85, 184.4, [.4, .5, .3]),
    ("wardrobe_laundry", "wardrobe", "brimns", -1.4, 6.72, 4.4, [.55, 1.1, 1.8]),
    ("wardrobe_laundry_2", "wardrobe", "brimns", -1.46, 7.56, 4.4, [.55, .85, 1.8]),
    ("shelf_laundry", "shelf", "yursyw", -.65, 6.87, 184.4, [.5, 1.0, 1.7]),
    ("cabinet_laundry_west", "bottom_cabinet", "songes", -2.85, 5.72, 4.4, [.5, .8, .8]),
    ("table_laundry", "breakfast_table", "yaanqr", 1.15, 5.92, 94.4, [.6, 1.1, .75]),
    ("washer_laundry", "washer", "mrgspe", 2.05, 5.02, 4.4, [.60, .60, .85]),
    ("dryer_laundry", "clothes_dryer", "xsuyua", 2.00, 5.78, 4.4, [.60, .60, .85]),
    ("cabinet_laundry_center", "bottom_cabinet", "songes", 1.45, 7.03, 4.4, [.55, .9, .8]),
    ("washer_center", "washer", "ynwamu", 2.22, 6.68, 4.4, [.60, .65, .88]),
    ("sink_center", "tabletop_sink", "kqnonf", 3.42, 6.74, 274.4, [.4, .5, .3]),
    ("washer_east_under_sink", "washer", "mrgspe", 6.61, 7.70, 184.4, [.6, .6, .85]),
    ("washer_east_topload", "washer", "ynwamu", 6.65, 6.84, 184.4, [.6, .6, .9]),
    ("washer_east_front_1", "washer", "mrgspe", 5.30, 6.70, 184.4, [.6, .6, .85]),
    ("washer_east_front_2", "washer", "mrgspe", 5.30, 7.45, 184.4, [.6, .6, .85]),
    ("shower_east", "shower_stall", "vcwkma", 7.02, 5.78, 184.4, [.9, .9, 2.05]),
    ("sink_east", "furniture_sink", "xiybkb", 7.06, 4.93, 184.4, [.45, 1.0, 1.0]),
    ("toilet_east", "toilet", "udiezm", 5.85, 4.70, 94.4, [.55, .38, .8]),
    ("shelf_east_bath", "bookcase", "ckjxoo", 6.25, 4.64, 94.4, [.35, .55, 1.8]),
    ("cabinet_kitchen_1", "metal_bottom_cabinet", "jqyhjy", .25, 9.22, 274.4, [.60, 1.3, .85]),
    ("cabinet_kitchen_2", "metal_bottom_cabinet", "jqyhjy", -.40, 10.30, 4.4, [.60, 1.3, .85]),
    ("sink_kitchen", "tabletop_sink", "kqnonf", -.36, 10.28, 4.4, [.4, .5, .3]),
    ("stove_kitchen", "stove", "dwhqap", -1.02, 9.15, 274.4, [.6, .6, .85]),
    ("fridge_north", "fridge", "xyejdx", -.80, 11.48, 274.4, [.65, .65, 1.75]),
    ("bookcase_north_center", "bookcase", "uriudf", .48, 11.49, 274.4, [.45, 1.2, 1.9]),
    ("bookcase_north_east", "bookcase", "jaysra", 1.83, 11.60, 274.4, [.40, 1.0, 1.85]),
    ("toilet_north", "toilet", "udiezm", 2.75, 11.35, 274.4, [.6, .4, .8]),
    ("sink_north", "furniture_sink", "xiybkb", 3.60, 11.74, 274.4, [.45, 1.0, 1.0]),
    ("shower_north", "shower_stall", "vcwkma", 6.12, 11.61, 274.4, [.9, .9, 2.05]),
    ("sink_northeast", "furniture_sink", "xiybkb", 6.56, 10.00, 184.4, [.45, 1.0, 1.0]),
    ("island_north", "bottom_cabinet", "songes", 3.55, 9.55, 274.4, [.50, .9, .8]),
    ("shelf_northeast", "shelf", "yursyw", 5.22, 10.06, 184.4, [.50, 1.0, 1.5]),
    ("bookcase_northwest_1", "bookcase", "jaysra", -4.32, 11.06, 274.4, [.35, 1.2, 1.8]),
    ("bookcase_northwest_2", "bookcase", "ckjxoo", -5.25, 10.99, 274.4, [.35, .6, 1.9]),
    ("desk_northwest", "desk", "ntezkg", -5.11, 9.51, 4.4, [.6, 1.2, .75]),
    ("table_northwest", "breakfast_table", "yaanqr", -2.45, 11.15, 274.4, [.6, 1.2, .75]),
    ("chair_northwest", "swivel_chair", "ucawqa", -4.48, 9.42, 184.4, [.55, .55, .9]),
    ("chair_north_table", "straight_chair", "hwpixe", -2.35, 10.46, 94.4, [.5, .5, .8]),
    ("chair_laundry", "swivel_chair", "ucawqa", 1.02, 6.64, 274.4, [.55, .55, .9]),
    ("chair_beds", "swivel_chair", "ucawqa", .95, 2.07, 94.4, [.55, .55, .9]),
    ("chair_east", "straight_chair", "hwpixe", 7.22, 1.92, 4.4, [.5, .5, .8]),
]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--architecture", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--index", type=Path, default=DEFAULT_INDEX)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    shutil.copyfile(args.architecture / "architecture.usd", args.output / "architecture.usd")
    manifest = json.loads((args.architecture / "scene_manifest.json").read_text())
    floor = json.loads((args.architecture / "architecture.json").read_text())["floor"]["z_equals_ax_by_c"]
    manifest["objects"][0]["decision"] = "prototype_placeholder"
    manifest["objects"][0]["unresolved"] = ["prior torque test failed; physical articulation needs diagnosis"]
    for name, category, model, x, y, yaw, target in OBJECTS:
        asset = get_asset(args.index, category, model)
        size = asset["native_bbox_xyz_m"]
        bottom = floor[0] * x + floor[1] * y + floor[2] + .015
        if category == "tabletop_sink":
            bottom += .95 if name != "sink_center" else .55
        errors = [abs(a - b) / b for a, b in zip(size, target)]
        manifest["objects"].append({
            "id": name, "decision": "prototype_placeholder", "category": category, "model": model,
            "size_xyz_m": size, "measured_target_xyz_m": target, "relative_error_xyz": errors,
            "size_compatible": max(errors) <= .15, "bbox_center": [x, y, bottom + size[2] / 2], "yaw_deg": yaw,
            "uniform_scale": 1.0, "geometry_source": "native OmniGibson asset", "material_source": "unchanged native asset",
            "evidence": "CollectionSite_1 interior reference renders and clipped top views; approximate manual measurement",
            "measurement_confidence": "approximate; verify against paired interior views",
            "unresolved": ["verify exact placement, silhouette, material and articulation after opening prototype"],
            "next_action": "compare native asset in the running scene before deciding whether to remodel",
        })
    manifest.update({"current_stage": 1, "status": "native_asset_prototype_pending_open", "prototype_opened": False,
                     "architecture_checkpoint": args.architecture.name,
                     "next_action": "open native-asset prototype in OmniGibson, inspect layout, then compare ten paired views"})
    manifest["unresolved"] += ["cloth rails, bedside tables, signs and countertop objects still missing",
                               "native models are approximate placeholders, not visually accepted replacements"]
    (args.output / "scene_manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    print(f"Prepared {len(manifest['objects'])} native assets without custom furniture modeling")


if __name__ == "__main__":
    main()
