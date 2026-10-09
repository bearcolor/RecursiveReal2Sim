"""Stage a new reconstruction checkpoint with explicit physical contracts and per-asset admission reports."""

import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys

SCRIPTS = Path(__file__).resolve().parents[3]/"skills/reconstruct-ply-scene/scripts"
sys.path.insert(0, str(SCRIPTS))
from simready import check, convert


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--contracts", type=Path, required=True, help="JSON with defaults and explicit objects[id] physical contracts")
    parser.add_argument("--key", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    manifest = json.loads(args.manifest.read_text())
    contracts = json.loads(args.contracts.read_text())
    all_objects = [{"id": "architecture", "category": "architecture", "usd_path": manifest.get("architecture_usd", "architecture.usd")},
                   *manifest["objects"]]
    if set(contracts["objects"]) != {obj["id"] for obj in all_objects}:
        raise ValueError("Physical contracts must cover every object and architecture, without extra entries")
    args.output.mkdir(parents=True, exist_ok=False)
    sources = args.output/"sources"
    sources.mkdir()
    manifest["simready"] = {}
    results = []
    for item in all_objects:
        asset_id = item["id"]
        folder = args.output/"assets"/asset_id
        folder.mkdir(parents=True)
        spec = {**contracts["defaults"], **contracts["objects"][asset_id], "id": asset_id, "category": item["category"]}
        (folder/"spec.json").write_text(json.dumps(spec, indent=2)+"\n")
        if "usd_path" in item:
            source = (args.manifest.parent/item["usd_path"]).resolve()
            item["usd_path"] = str(source)
        else:
            source = sources/f"{item['category']}_{item['model']}.usd"
            if not source.exists():
                with (source.with_suffix(".decode.log")).open("w") as log:
                    subprocess.run([sys.executable, str(SCRIPTS/"decode_asset.py"), "--category", item["category"],
                                    "--model", item["model"], "--key", str(args.key), "--output", str(source)],
                                   stdout=log, stderr=subprocess.STDOUT, check=True)
        before = check(source, spec)
        (folder/"before.json").write_text(json.dumps(before, indent=2)+"\n")
        report = convert(source, folder/"ready.usd", spec)
        (folder/"report.json").write_text(json.dumps(report, indent=2)+"\n")
        manifest["simready"][asset_id] = {key: str((folder/name).relative_to(args.output))
                                          for key, name in {"usd": "ready.usd", "spec": "spec.json", "report": "report.json"}.items()}
        results.append({"id": asset_id, "simready_pass": report["simready_pass"], "issues": report["issues"]})
        print(f"{asset_id}: {'pass' if report['simready_pass'] else 'REJECTED'} ({len(report['issues'])} issues)", flush=True)
    if "material_overrides" in manifest:
        shutil.copy2(args.manifest.parent/manifest["material_overrides"], args.output/"material_overrides.json")
        manifest["material_overrides"] = "material_overrides.json"
    manifest["architecture_usd"] = all_objects[0]["usd_path"]
    manifest["simready_migration"] = {"parent": str(args.manifest.resolve()), "all_assets_pass": all(r["simready_pass"] for r in results),
                                      "runtime_verified": False, "results": results}
    (args.output/"scene_manifest.json").write_text(json.dumps(manifest, indent=2)+"\n")
    (args.output/"simready_summary.json").write_text(json.dumps(manifest["simready_migration"], indent=2)+"\n")
    return 0 if manifest["simready_migration"]["all_assets_pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
