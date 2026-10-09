"""Repair native atlas sampling and initial doors; replace opaque shower booths and mismatched laundry models."""

import argparse
import json
from pathlib import Path
import shutil
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[3]/"skills/reconstruct-ply-scene/scripts"))
from admit_scene import preflight
from simready import convert
from prepare_revision_four import floor


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--previous", type=Path, required=True)
    parser.add_argument("--rebuild", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    manifest = json.loads((args.previous/"scene_manifest.json").read_text())
    args.output.mkdir(parents=True, exist_ok=False)
    for entry in manifest["simready"].values():
        for key in entry:
            entry[key] = str((args.previous/entry[key]).resolve())
    recipes = {"cabinet_southeast_1": "metal_counter", "cabinet_southeast_2": "sink_counter",
               "desk_reception_northwest": "reception_desk", "desk_return_northwest": "return_desk"}
    washers = {"washer_laundry": ("ynwamu", [2.05,5.02], 4.4),
               "washer_east_under_sink": ("ynwamu", [7.35,7.71], 184.4),
               "washer_east_topload": ("zgzvcv", [7.45,6.99], 184.4),
               "washer_east_front_1": ("ynwamu", [6.51,6.30], 94.4),
               "washer_east_front_2": ("ynwamu", [5.85,6.27], 94.4)}
    showers = {"shower_east": ([7.48,5.40],184.4), "shower_north": ([6.40,11.84],274.4)}
    for item in manifest["objects"]:
        asset_id = item["id"]
        if asset_id not in recipes and asset_id not in washers and asset_id not in showers and asset_id != "sink_east":
            continue
        spec = json.loads(Path(manifest["simready"][asset_id]["spec"]).read_text())
        if asset_id in recipes:
            source = args.rebuild/"custom_assets"/(recipes[asset_id]+"_v5")/"asset.usd"
            item["material_revision"] = "Use valid native wood atlas patch instead of crossing unused/transparent regions"
            if asset_id.startswith("cabinet_"):
                item["joint_positions"] = {f"hinge_{index}": 0 for index in range(4)}
        elif asset_id in washers:
            model, xy, yaw = washers[asset_id]
            source = args.rebuild/"washer_candidates_v5"/f"washer_{model}.usd"
            inspection = json.loads(source.with_suffix(".inspection.json").read_text())
            size = inspection["native_bbox_xyz_m"]
            item.update(model=model, native_size_xyz=size, bbox_center=[*xy,floor(*xy)+size[2]/2], yaw_deg=yaw,
                        decision="native_reselection_after_paired_review", uniform_scale=1.0,
                        remaining=["Control panel and glass-door proportions differ; replacement remains provisional"])
            item["joint_positions"] = {joint["path"].split("/")[-1]: 0 for joint in inspection["joints"]
                                       if joint["type"] in {"PhysicsRevoluteJoint", "PhysicsPrismaticJoint"}}
            spec.update(required_movable_joints=1, mass_kg=60, strip_og_metadata=True)
        elif asset_id in showers:
            xy,yaw = showers[asset_id]
            source = args.rebuild/"custom_assets/shower_cabin_v5/asset.usd"
            item.pop("bbox_center")
            item.pop("model")
            item.update(position=[*xy,floor(*xy)], yaw_deg=yaw, decision="blender_rebuild_after_all_ten_native_booths_reviewed",
                        geometry_source="Independent quarter-round tray, tracks, glass segments and hardware",
                        joint_positions={"sliding_left_track": 0, "sliding_right_track": 0},
                        joint_reference="shower_stall/gqxmqf; vertical revolute API, frames redesigned for curved-track equivalent",
                        remaining=["Curved-track equivalent requires runtime verification", "Shower controls, hose and exact trim pending"])
            spec.update(required_movable_joints=2, mass_kg=65, strip_og_metadata=False,
                        link_mass_kg={"/furniture/base_link": 49, "/furniture/sliding_left": 8, "/furniture/sliding_right": 8})
        else:
            source = args.rebuild/"custom_assets/floating_vanity_v5/asset.usd"
            item.pop("bbox_center")
            item.pop("model")
            item.update(position=[7.33,4.36,.25],yaw_deg=274.4,joint_positions={"hinge_0":0,"hinge_1":0},
                        decision="Independent measured vanity after oversized native cabinet obstructed curved shower door",
                        evidence="bathroom_diagnostics_v5: front x~7.11, basin top z~.65, floating base z~.25",
                        remaining=["Basin rounding, mirror and faucet controls incomplete"])
            spec.update(required_movable_joints=2,mass_kg=22,strip_og_metadata=False,
                        link_mass_kg={"/furniture/base_link":18,"/furniture/door_0":2,"/furniture/door_1":2})
        item["usd_path"] = str(source.resolve())
        spec["estimates"] = {"mass": f"{spec['mass_kg']} kg estimated furniture/appliance mass",
                             "inertia": "Preserve valid native inertia; new links use box approximation",
                             "friction": "Dry indoor contact"}
        folder = args.output/"assets"/asset_id
        folder.mkdir(parents=True)
        report = convert(source, folder/"ready.usd", spec)
        (folder/"spec.json").write_text(json.dumps(spec, indent=2)+"\n")
        (folder/"report.json").write_text(json.dumps(report, indent=2)+"\n")
        if not report["simready_pass"]:
            raise ValueError(f"{asset_id}: {report['issues']}")
        manifest["simready"][asset_id] = {key: str((folder/name).relative_to(args.output)) for key,name in
                                         {"usd": "ready.usd", "spec": "spec.json", "report": "report.json"}.items()}
    shutil.copyfile(args.previous/manifest["material_overrides"], args.output/"material_overrides.json")
    manifest.update(revision="reconstruction_v5", fresh_random_seed=6104, acceptance_pass=False,
                    next_action="Verify declared closed poses and curved doors in physics; compare random seed 6104 and counter/desk diagnostics")
    path = args.output/"scene_manifest.json"
    path.write_text(json.dumps(manifest, indent=2)+"\n")
    reports = preflight(path)
    (args.output/"simready_summary.json").write_text(json.dumps({"all_assets_pass": True, "count": len(reports),
                                                               "runtime_verified": False}, indent=2)+"\n")
    print(f"Admitted {len(reports)} assets; runtime and visual verification required")


if __name__ == "__main__":
    main()
