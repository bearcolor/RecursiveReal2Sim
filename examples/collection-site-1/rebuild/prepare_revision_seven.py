"""Replace the east laundry placeholders, add the missing sink cabinet, and close the observed partition plenum."""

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
    args.output.mkdir(parents=True,exist_ok=False)
    for entry in manifest["simready"].values():
        for key in entry:
            entry[key] = str((args.previous/entry[key]).resolve())

    def admit(asset_id, source, spec):
        folder = args.output/"assets"/asset_id
        folder.mkdir(parents=True)
        report = convert(source,folder/"ready.usd",spec)
        (folder/"spec.json").write_text(json.dumps(spec,indent=2)+"\n")
        (folder/"report.json").write_text(json.dumps(report,indent=2)+"\n")
        if not report["simready_pass"]:
            raise ValueError(f"{asset_id}: {report['issues']}")
        manifest["simready"][asset_id] = {key:str((folder/name).relative_to(args.output)) for key,name in
                                        {"usd":"ready.usd","spec":"spec.json","report":"report.json"}.items()}

    architecture_spec = json.loads(Path(manifest["simready"]["architecture"]["spec"]).read_text())
    admit("architecture",args.rebuild/"architecture_v7/architecture.usd",architecture_spec)
    manifest["architecture_usd"] = manifest["simready"]["architecture"]["usd"]
    corrections = {"washer_east_under_sink":("mini_washer_v7",[7.45,7.70],18,{"base_link":16,"door":2},"door_hinge"),
                   "washer_east_topload":("top_washer_v7",[7.49,7.04],35,{"base_link":33.5,"lid":1.5},"lid_hinge")}
    template = json.loads(Path(manifest["simready"]["washer_east_under_sink"]["spec"]).read_text())
    for item in manifest["objects"]:
        if item["id"] not in corrections:
            continue
        recipe,xy,mass,link_masses,joint = corrections[item["id"]]
        source = args.rebuild/"custom_assets"/recipe/"asset.usd"
        for key in ["bbox_center","model","native_size_xyz","uniform_scale"]:
            item.pop(key,None)
        item.update(position=[*xy,floor(*xy)],yaw_deg=274.4,usd_path=str(source.resolve()),joint_positions={joint:0},
                    decision="Independent Blender geometry after eight native washers and in-scene replacements remained mismatched",
                    evidence="bathroom_diagnostics_v5/east_laundry_front depth and paired review; miniature washer under open counter bay",
                    remaining=["Fine control labels, interior mechanisms and material response remain incomplete"])
        spec = {**template,"id":item["id"],"mass_kg":mass,"strip_og_metadata":False,
                "link_mass_kg":{f"/furniture/{name}":value for name,value in link_masses.items()},
                "estimates":{"mass":f"{mass} kg estimated appliance mass","inertia":"Per-link box approximation",
                             "friction":"Dry indoor contact"}}
        admit(item["id"],source,spec)
    asset_id = "sink_laundry_east"
    source = args.rebuild/"custom_assets/laundry_sink_v7/asset.usd"
    manifest["objects"].append({"id":asset_id,"category":"metal_bottom_cabinet","position":[7.40,7.99,floor(7.40,7.99)],
        "yaw_deg":274.4,"usd_path":str(source.resolve()),"joint_positions":{"hinge_0":0,"hinge_1":0},
        "decision":"Independent measured sink cabinet with two lower doors and open miniature-washer bay",
        "evidence":"east_laundry_front depth: counter front x~7.10, y~7.39..8.55, top z~.71; rear edge x~7.66",
        "joint_reference":"metal_bottom_cabinet/bbjuqu vertical hinges; resized door frames",
        "remaining":["Drainboard grooves, basin rounding, faucet controls and plumbing details incomplete"]})
    spec = {**template,"id":asset_id,"category":"metal_bottom_cabinet","mass_kg":28,"strip_og_metadata":False,
            "required_movable_joints":2,"link_mass_kg":{"/furniture/base_link":24,"/furniture/door_0":2,"/furniture/door_1":2},
            "estimates":{"mass":"28 kg estimated steel cabinet with basin","inertia":"Per-link box approximation",
                         "collision":"Separate rim, basin and doors preserve sink opening and washer bay"}}
    admit(asset_id,source,spec)
    shutil.copyfile(args.previous/manifest["material_overrides"],args.output/"material_overrides.json")
    manifest.update(revision="reconstruction_v7",fresh_random_seed=6106,current_stage=2,acceptance_pass=False,
                    next_action="Test the two appliance lids and cabinet doors, render fresh seed 6106 and laundry close-up pairs")
    manifest["previous_evaluation"] = manifest.pop("latest_evaluation",None)
    manifest["architectural_revision"] = "Opaque upper partition infill closes unintended sky gaps; adjacent-room geometry still incomplete"
    path = args.output/"scene_manifest.json"
    path.write_text(json.dumps(manifest,indent=2)+"\n")
    admitted = preflight(path)
    print(f"Admitted {len(admitted)} assets; runtime and visual verification remain pending")


if __name__ == "__main__":
    main()
