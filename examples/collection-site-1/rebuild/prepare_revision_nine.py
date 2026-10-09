"""Admit western architectural repairs and correct native mirror rotation below the object placement root."""

import argparse
import json
from pathlib import Path
import shutil
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[3]/"skills/reconstruct-ply-scene/scripts"))
from admit_scene import preflight
from simready import convert
from prepare_revision_eight import landscape_mirror


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--previous",type=Path,required=True)
    parser.add_argument("--architecture",type=Path,required=True)
    parser.add_argument("--mirror-donor",type=Path,required=True)
    parser.add_argument("--seed",type=int,required=True)
    parser.add_argument("--output",type=Path,required=True)
    args = parser.parse_args()
    manifest = json.loads((args.previous/"scene_manifest.json").read_text())
    args.output.mkdir(parents=True,exist_ok=False)
    for entry in manifest["simready"].values():
        for key in entry:
            entry[key] = str((args.previous/entry[key]).resolve())
    spec = json.loads(Path(manifest["simready"]["architecture"]["spec"]).read_text())
    folder = args.output/"assets/architecture"
    folder.mkdir(parents=True)
    report = convert(args.architecture/"architecture.usd",folder/"ready.usd",spec)
    (folder/"spec.json").write_text(json.dumps(spec,indent=2)+"\n")
    (folder/"report.json").write_text(json.dumps(report,indent=2)+"\n")
    if not report["simready_pass"]:
        raise ValueError(report["issues"])
    manifest["simready"]["architecture"] = {key:str((folder/name).relative_to(args.output)) for key,name in
                                            {"usd":"ready.usd","spec":"spec.json","report":"report.json"}.items()}
    manifest["architecture_usd"] = manifest["simready"]["architecture"]["usd"]
    manifest["architectural_measurements"] = str((args.architecture/"architecture.json").resolve())
    manifest["previous_architectural_revision"] = manifest.pop("architectural_revision",None)
    manifest["architectural_revision"] = args.architecture.name
    folder = args.output/"assets/mirror_northeast"
    folder.mkdir(parents=True)
    source = folder/"landscape.usd"
    landscape_mirror(args.mirror_donor,source)
    spec = json.loads(Path(manifest["simready"]["mirror_northeast"]["spec"]).read_text())
    report = convert(source,folder/"ready.usd",spec)
    (folder/"spec.json").write_text(json.dumps(spec,indent=2)+"\n")
    (folder/"report.json").write_text(json.dumps(report,indent=2)+"\n")
    if not report["simready_pass"]:
        raise ValueError(report["issues"])
    manifest["simready"]["mirror_northeast"] = {key:str((folder/name).relative_to(args.output)) for key,name in
                                                {"usd":"ready.usd","spec":"spec.json","report":"report.json"}.items()}
    mirror = next(item for item in manifest["objects"] if item["id"]=="mirror_northeast")
    mirror.update(usd_path=str(source.resolve()),
                  rotation_repair="Rotate native visuals and collision groups; root rotation was lost during USDObject placement")
    door = next(item for item in manifest["objects"] if item["id"]=="west_glass_door")
    door["joint_positions"] = {"j_glass":door.pop("joint_position_rad")}
    door["architecture_repair"] = "Partition bottom rail now stops at both sides of the doorway; previous continuous rail blocked the leaf"
    shutil.copyfile(args.previous/manifest["material_overrides"],args.output/"material_overrides.json")
    manifest["previous_evaluation"] = manifest.pop("latest_evaluation",None)
    manifest.update(revision=args.output.name,fresh_random_seed=args.seed,acceptance_pass=False,
                    next_action="Load measured architecture, compare fresh random views and western regression cameras")
    path = args.output/"scene_manifest.json"
    path.write_text(json.dumps(manifest,indent=2)+"\n")
    print(f"Admitted {len(preflight(path))} assets; runtime and visual verification pending")


if __name__ == "__main__":
    main()
