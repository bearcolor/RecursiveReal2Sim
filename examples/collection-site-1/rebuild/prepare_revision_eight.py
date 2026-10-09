"""Admit measured bed repairs, a floating drawer basin and an unchanged native mirror rotated to landscape."""

import argparse
import json
import os
from pathlib import Path
import shutil
import sys

from pxr import Usd, UsdGeom

sys.path.insert(0,str(Path(__file__).resolve().parents[3]/"skills/reconstruct-ply-scene/scripts"))
from admit_scene import preflight
from simready import convert
from prepare_revision_four import floor


def landscape_mirror(donor,output):
    stage = Usd.Stage.CreateNew(str(output))
    root = stage.DefinePrim("/mirror","Xform")
    root.GetReferences().AddReference(os.path.relpath(donor.resolve(),output.parent.resolve()),"/qqniad")
    # USDObject replaces the root pose during placement; rotate both geometry groups below the physical link.
    for group in ["visuals","collisions"]:
        prim = stage.GetPrimAtPath(f"/mirror/base_link/{group}")
        UsdGeom.Xformable(prim).AddRotateXOp(opSuffix="landscape").Set(90)
    stage.SetDefaultPrim(root)
    UsdGeom.SetStageMetersPerUnit(stage,1)
    UsdGeom.SetStageUpAxis(stage,"Z")
    stage.GetRootLayer().Save()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--previous",type=Path,required=True)
    parser.add_argument("--rebuild",type=Path,required=True)
    parser.add_argument("--output",type=Path,required=True)
    args = parser.parse_args()
    manifest = json.loads((args.previous/"scene_manifest.json").read_text())
    args.output.mkdir(parents=True,exist_ok=False)
    for entry in manifest["simready"].values():
        for key in entry:
            entry[key] = str((args.previous/entry[key]).resolve())

    template = json.loads(Path(manifest["simready"]["bed_north_blue"]["spec"]).read_text())

    def admit(item,source,mass,joints=None,native=False):
        folder = args.output/"assets"/item["id"]
        folder.mkdir(parents=True)
        spec = {**template,"id":item["id"],"category":item["category"],"mass_kg":mass,
                "strip_og_metadata":native,"required_movable_joints":len(joints or {}),
                "estimates":{"mass":f"{mass} kg estimated manufactured object","inertia":"Per-link box approximation",
                             "friction":"Dry indoor contact"}}
        spec.pop("link_mass_kg",None)
        if joints:
            spec["link_mass_kg"] = joints
            spec["required_movable_joints"] = len(joints)-1
        report = convert(source,folder/"ready.usd",spec)
        (folder/"spec.json").write_text(json.dumps(spec,indent=2)+"\n")
        (folder/"report.json").write_text(json.dumps(report,indent=2)+"\n")
        if not report["simready_pass"]:
            raise ValueError(f"{item['id']}: {report['issues']}")
        manifest["simready"][item["id"]] = {key:str((folder/name).relative_to(args.output)) for key,name in
                                           {"usd":"ready.usd","spec":"spec.json","report":"report.json"}.items()}
        item["usd_path"] = str(source.resolve())

    for i,old in enumerate(manifest["objects"]):
        asset_id = old["id"]
        if asset_id == "bed_south_pink":
            # Retain stable ID; the old name is wrong: this is the cream ornate bed, not the pink northern bed.
            item = {"id":asset_id,"category":"bed","position":[.76,-1.96,floor(.76,-1.96)],"yaw_deg":184.4,
                    "label":"Cream ornate king bed","decision":"Independent Blender geometry after native bed previews and failed in-scene wood bed",
                    "evidence":"6105 views 001/007 and 6106 view_003: aligned bed bounds approximately X[-.5,1.7],Y[-2.9,-1.1]",
                    "remaining":["Fine ornament, patterned bedding and exact tufting differ","Bedding rigid; cloth interaction absent"]}
            admit(item,args.rebuild/"custom_assets/cream_bed_v8/asset.usd",65)
        elif asset_id == "bed_north_blue":
            item = {**old,"position":[-.26,2.04,floor(-.26,2.04)],
                    "decision":"Rebuild frame at measured 1.24 m width and shift center; no native mesh stretching",
                    "evidence":"6104 view_006 bed mask and cross-view depth: visible aligned width about 1.2 m; old 1.04 m frame too narrow"}
            admit(item,args.rebuild/"custom_assets/blue_bed_v8/asset.usd",38)
        elif asset_id == "sink_northeast":
            item = {"id":asset_id,"category":"furniture_sink","position":[7.295,10.35,.14],"yaw_deg":274.4,
                    "joint_positions":{"drawer_slide_0":0,"drawer_slide_1":0},
                    "decision":"Measured independent floating drawer vanity replaces misplaced native marble basin",
                    "evidence":"6106 view_008 basin mask/depth: X~7.05..7.53, Y~9.87..10.81, rim Z~.66",
                    "joint_reference":"furniture_sink/xiybkb:j_drawer0,j_drawer1; inspected native linear frames and .277 m travel",
                    "remaining":["Basin rounding, drain, plumbing and faucet details approximate","Counter objects absent"]}
            admit(item,args.rebuild/"custom_assets/drawer_vanity_v8/asset.usd",27,
                  {"/furniture/base_link":21,"/furniture/drawer_0":3,"/furniture/drawer_1":3})
        else:
            continue
        manifest["objects"][i] = item

    source = args.output/"mirror_landscape.usd"
    donor = (args.rebuild/"mirror_qqniad_v8/mirror_qqniad.usd").resolve()
    landscape_mirror(donor,source)
    mirror = {"id":"mirror_northeast","category":"mirror","model":"qqniad","bbox_center":[7.542,10.40,1.226],
              "yaw_deg":184.4,"decision":"Reuse native portrait mirror, rotated 90 degrees about its normal; no scaling",
              "evidence":"6106 view_008 mirror mask intersected with measured east wall plane, not reflected scene depth",
              "measured_target_xyz_m":[.012,.975,.58],"native_landscape_size_xyz_m":[.0113,.9978,.5115],
              "remaining":["Native height is about 7 cm short; corner shape and reflectivity require in-scene review"]}
    admit(mirror,source,4,native=True)
    manifest["objects"].append(mirror)
    shutil.copyfile(args.previous/manifest["material_overrides"],args.output/"material_overrides.json")
    manifest["previous_evaluation"] = manifest.pop("latest_evaluation",None)
    manifest.update(revision="reconstruction_v8",fresh_random_seed=6107,current_stage=2,acceptance_pass=False,
                    next_action="Physically test new basin drawers; compare fresh seed 6107 and regression 6106 bed/bath views")
    path = args.output/"scene_manifest.json"
    path.write_text(json.dumps(manifest,indent=2)+"\n")
    print(f"Admitted {len(preflight(path))} assets; runtime and visual verification pending")


if __name__ == "__main__":
    main()
