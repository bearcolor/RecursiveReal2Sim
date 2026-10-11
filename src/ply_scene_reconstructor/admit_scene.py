"""Reject scene insertion unless every architecture/prop entry has a current passing SimReady report."""

import argparse
import json
from pathlib import Path

from .simready import require_ready


def preflight(manifest_path):
    manifest = json.loads(manifest_path.read_text())
    expected = {obj["id"] for obj in manifest["objects"]} | {"architecture"}
    entries = manifest["simready"]
    if set(entries) != expected or len(expected) != len(manifest["objects"])+1:
        raise ValueError("SimReady entries must exactly cover unique scene objects and architecture")
    results = {}
    for asset_id, entry in entries.items():
        paths = {key: (manifest_path.parent/entry[key]).resolve() for key in ["usd", "spec", "report"]}
        spec = json.loads(paths["spec"].read_text())
        if spec["id"] != asset_id:
            raise ValueError(f"SimReady spec belongs to {spec['id']}, not {asset_id}")
        report = require_ready(paths["usd"], paths["spec"], paths["report"])
        results[asset_id] = {"usd": str(paths["usd"]), "spec": spec, "report": report}
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True)
    args = parser.parse_args()
    results = preflight(args.manifest)
    print(json.dumps({"simready_pass": True, "admitted_assets": len(results), "runtime_physics_pass": False}))


if __name__ == "__main__":
    main()
