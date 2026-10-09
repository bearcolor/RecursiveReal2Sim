"""Admit measured bed, floor markings, shower corrections and the laundry wire rack into a new checkpoint."""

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
    parser.add_argument("--assets", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    manifest = json.loads((args.previous/"scene_manifest.json").read_text())
    args.output.mkdir(parents=True,exist_ok=False)
    for entry in manifest["simready"].values():
        for key in entry:
            entry[key] = str((args.previous/entry[key]).resolve())
    for index,item in enumerate(manifest["objects"]):
        if item["id"] == "bed_north_blue":
            x,y = item["bbox_center"][:2]
            manifest["objects"][index] = {"id": item["id"], "category": "bed", "position": [x,y,floor(x,y)],
                "yaw_deg": item["yaw_deg"], "usd_path": str((args.assets/"blue_bed_v6/asset.usd").resolve()),
                "decision": "independent Blender model after twelve native bed candidates failed curved-headboard silhouette",
                "geometry_source": "Padded frame and geometric blanket folds, no scan surface",
                "evidence": "seed 6103 view_003/view_006 paired inspection and measured narrow bed footprint",
                "remaining": ["Bedding is a rigid stage 2 approximation; cloth manipulation absent", "Head outline/material details need paired review"]}
        elif item["id"] in {"shower_east", "shower_north", "shelf_laundry"}:
            asset_id = item["id"]
            spec = json.loads(Path(manifest["simready"][asset_id]["spec"]).read_text())
            if asset_id == "shower_east":
                recipe = "shower_cabin_v6"
                item["remaining"] = ["Rounded tray profile, controls and hose details still differ"]
                item["decision"] = "Correct inverted glass normals and replace transparent rear walls with observed pale opaque panels"
            elif asset_id == "shower_north":
                recipe = "rectangular_shower_v6"
                item.update(position=[6.43,11.94,floor(6.43,11.94)],yaw_deg=4.4,joint_positions={"door_slide":0},
                            decision="Seed 6104 views 000/009 disprove shared round-shower geometry; measured rectangular enclosure",
                            joint_reference="sliding_door/tprpvb: inspected prismatic API; inferred track mechanism, not yet exact hardware verification",
                            remaining=["Sliding mechanism inferred from overlapping panels; exact mechanism needs additional evidence",
                                       "Frosting, controls and tray details need paired review"])
                spec.update(required_movable_joints=1,mass_kg=45,
                            link_mass_kg={"/furniture/base_link":37,"/furniture/sliding_leaf":8})
            else:
                recipe = "wire_shelf_v7"
                item.pop("bbox_center")
                item.pop("model")
                item.update(position=[-.518,7.131,floor(-.518,7.131)],yaw_deg=94.4,
                            decision="Replace wooden divider after native shelf, snack-rack, shoe-rack and dish-cart candidates rejected",
                            evidence="6103 view_005 dark rail depth: aligned depth .30 m, width .88 m, top approximately 1.4 m world Z",
                            remaining=["Bottles, iron and other shelf contents missing; verify frame dimensions in new views"])
                spec.update(mass_kg=8,required_movable_joints=0)
            source = args.assets/recipe/"asset.usd"
            item["usd_path"] = str(source.resolve())
            spec.update(strip_og_metadata=False,estimates={"mass":f"{spec['mass_kg']} kg estimated manufactured object",
                                                          "inertia":"Per-link box approximation","friction":"Dry indoor contact"})
            folder = args.output/"assets"/asset_id
            folder.mkdir(parents=True)
            report = convert(source,folder/"ready.usd",spec)
            (folder/"spec.json").write_text(json.dumps(spec,indent=2)+"\n")
            (folder/"report.json").write_text(json.dumps(report,indent=2)+"\n")
            if not report["simready_pass"]:
                raise ValueError(f"{asset_id}: {report['issues']}")
            manifest["simready"][asset_id] = {key:str((folder/name).relative_to(args.output)) for key,name in
                                            {"usd":"ready.usd","spec":"spec.json","report":"report.json"}.items()}
    manifest["objects"].append({"id": "floor_safety_tape", "category": "floor_marking", "position": [0,0,0], "yaw_deg": 0,
        "usd_path": str((args.assets/"floor_tape_v6_corrected/asset.usd").resolve()), "decision": "independent measured architectural detail",
        "geometry_source": "Analytic rectangular strips and diagonal polygons; no scan mesh or baked texture",
        "evidence": "Floor yellow-point line measurements; positions from lines, material colors are native uniform parameters",
        "remaining": ["Occluded endpoints, missing segments and stripe phase require paired review"]})
    for asset_id,name in [("bed_north_blue","blue_bed_v6"),("floor_safety_tape","floor_tape_v6_corrected")]:
        folder = args.assets/name
        manifest["simready"][asset_id] = {key: str((folder/file).resolve()) for key,file in
                                         {"usd":"ready.usd","spec":"spec.json","report":"report.json"}.items()}
    shutil.copyfile(args.previous/manifest["material_overrides"],args.output/"material_overrides.json")
    manifest.update(revision="reconstruction_v6",fresh_random_seed=6105,acceptance_pass=False,
                    next_action="Render and review new seed 6105 and regression 6104; score RGB and SAM before further repairs")
    path = args.output/"scene_manifest.json"
    path.write_text(json.dumps(manifest,indent=2)+"\n")
    admitted = preflight(path)
    print(f"Admitted {len(admitted)} assets; visual acceptance remains false")


if __name__ == "__main__":
    main()
