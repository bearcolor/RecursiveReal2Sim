"""Apply measured counter/desk corrections and admit individually modeled furniture for collection site revision four."""

import argparse
import copy
import json
from pathlib import Path
import shutil
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[3]/"skills/reconstruct-ply-scene/scripts"))
from admit_scene import preflight
from simready import convert


def floor(x, y):
    return .0037074823408252866*x-.000402485640066709*y-.20282369736096764


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--previous", type=Path, required=True)
    parser.add_argument("--assets", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    manifest = json.loads((args.previous/"scene_manifest.json").read_text())
    prior = copy.deepcopy(manifest)
    args.output.mkdir(parents=True, exist_ok=False)
    for entry in manifest["simready"].values():
        for key in entry:
            entry[key] = str((args.previous/entry[key]).resolve())
    corrections = {
        "cabinet_southeast_1": ("cabinet_southeast_1", "metal_counter_v4", "metal_bottom_cabinet", [8.29,-2.45], 94.4, 4, 28),
        "cabinet_southeast_2": ("cabinet_southeast_2", "sink_counter_v4", "metal_bottom_cabinet", [8.164,-.811], 94.4, 4, 32),
        "cabinet_kitchen_1": ("desk_reception_northwest", "reception_desk_v4", "desk", [.39,9.42], 4.4, 0, 25),
        "cabinet_kitchen_2": ("desk_return_northwest", "return_desk_v4", "desk", [-.24,10.16], 94.4, 0, 18),
    }
    removals = {"sink_southeast": "Replaced by the measured inset basin in cabinet_southeast_2; old raised vessel was wrong",
                "sink_kitchen": "Diagnostic kitchen_front/back show an office workstation here; no sink is present"}
    updated = []
    template = json.loads(Path(manifest["simready"]["cabinet_southeast_1"]["spec"]).read_text())

    def admit(item, asset, mass, joint_count):
        folder = args.output/"assets"/item["id"]
        folder.mkdir(parents=True)
        spec = {**template, "id": item["id"], "category": item["category"], "mass_kg": mass,
                "required_movable_joints": joint_count, "strip_og_metadata": False,
                "estimates": {"mass": f"{mass} kg estimated manufactured furniture, not measured weight",
                              "inertia": "per-link box approximation", "friction": "dry indoor contact"}}
        if joint_count:
            spec["link_mass_kg"] = {"/furniture/base_link": mass-8, **{f"/furniture/door_{i}": 2 for i in range(4)}}
        (folder/"spec.json").write_text(json.dumps(spec, indent=2)+"\n")
        report = convert(asset, folder/"ready.usd", spec)
        (folder/"report.json").write_text(json.dumps(report, indent=2)+"\n")
        if not report["simready_pass"]:
            raise ValueError(f"{item['id']} failed admission: {report['issues']}")
        manifest["simready"][item["id"]] = {key: str((folder/name).relative_to(args.output)) for key, name in
                                            {"usd": "ready.usd", "spec": "spec.json", "report": "report.json"}.items()}
        item["usd_path"] = str(asset.resolve())

    for item in manifest["objects"]:
        old_id = item["id"]
        if old_id in removals:
            del manifest["simready"][old_id]
            continue
        if old_id in corrections:
            asset_id, recipe, category, xy, yaw, joints, mass = corrections[old_id]
            del manifest["simready"][old_id]
            item = {"id": asset_id, "category": category, "position": [*xy,floor(*xy)], "yaw_deg": yaw,
                    "decision": "blender_rebuild_after_prototype_review", "replaces": old_id,
                    "geometry_source": "independent Blender components", "joint_reference": "metal_bottom_cabinet/bbjuqu" if joints else None,
                    "evidence": "cabinet_diagnostics_v4 and tabletop_views_v1: shared camera depth and multi-side inspection",
                    "remaining": ["fine dimensions and material response need paired evaluation", "no visual acceptance yet"]}
            admit(item, args.assets/recipe/"asset.usd", mass, joints)
        elif "usd_path" in item:
            item["usd_path"] = str((args.previous/item["usd_path"]).resolve())
        updated.append(item)
    for name, xy, yaw in [("southwest",[-1.99,-2.71],94.4), ("southeast",[5.05,-2.35],94.4),
                          ("southeast_inner",[5.5,-.85],4.4), ("northwest",[-2.55,5.16],94.4), ("northeast",[7.85,2.7],94.4)]:
        item = {"id": "clothes_rail_"+name, "category": "coatrack", "position": [*xy,floor(*xy)], "yaw_deg": yaw,
                "decision": "blender_rebuild_after_native_candidates_rejected", "geometry_source": "independent Blender tubes",
                "material_source": "coatrack/hmedjt", "remaining": ["clothes and hangers not yet populated", "placement refinement pending"]}
        admit(item, args.assets/"clothes_rail_v1/asset.usd", 6, 0)
        updated.append(item)
    manifest["objects"] = updated
    shutil.copyfile(args.previous/manifest["material_overrides"], args.output/"material_overrides.json")
    manifest["material_overrides"] = "material_overrides.json"
    manifest["architecture_usd"] = manifest["simready"]["architecture"]["usd"]
    manifest["revision"] = "reconstruction_v4"
    manifest["current_stage"] = 2
    manifest["fresh_random_seed"] = 6103
    manifest["retired_objects"] = [{"object": o, "reason": removals[o["id"]]} for o in prior["objects"] if o["id"] in removals]
    manifest["acceptance_pass"] = False
    manifest["next_action"] = "Physically test eight cabinet hinges; render new seed 6103 pairs and score RGB/SAM, then repair remaining differences"
    manifest.pop("simready_migration", None)
    path = args.output/"scene_manifest.json"
    path.write_text(json.dumps(manifest, indent=2)+"\n")
    reports = preflight(path)
    (args.output/"simready_summary.json").write_text(json.dumps({"all_assets_pass": True, "count": len(reports),
                                                               "runtime_verified": False}, indent=2)+"\n")
    print(f"Admitted {len(reports)} assets; runtime and visual verification still required")


if __name__ == "__main__":
    main()
