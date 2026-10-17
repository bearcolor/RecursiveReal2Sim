"""Audit version-bound whole-room evidence; this command does not run physics."""

import argparse
import hashlib
import json
from pathlib import Path
import sys


KINDS = {"architecture", "rigid", "articulated", "cloth", "soft_body"}
BASE_GATES = {"inventory_and_structure", "independent_load", "support_and_penetration",
              "gravity_and_stability", "navigation", "scan_fidelity"}


def digest(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def json_digest(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


def verify_artifact(artifact):
    files = artifact.get("files", [])
    if not files or artifact.get("closure_complete") is not True or artifact.get("unresolved"):
        raise ValueError("Missing or unresolved USD dependency closure")
    paths = [row["path"] for row in files]
    if len(paths) != len(set(paths)) or artifact["usd"] not in paths:
        raise ValueError("Invalid dependency inventory")
    for row in files:
        if digest(row["path"]) != row["sha256"]:
            raise ValueError(f"Stale input: {row['path']}")
    if json_digest({"files": files, "unresolved": artifact["unresolved"]}) != artifact["fingerprint"]:
        raise ValueError("Invalid artifact fingerprint")


def check_official_asset(row, base, validator_versions, allow_failure=False):
    """Verify the original NVIDIA report and the asset dependency fingerprint."""
    base = Path(base)
    target = row["official"]

    def read(path):
        return json.loads((base / path).read_text())

    def evidence_file(item):
        if digest(base / item["path"]) != item["sha256"]:
            raise ValueError("Missing or changed official evidence")

    report = read(target["report"])
    verify_artifact(report["artifact"])
    if any(report.get("versions", {}).get(key) != value for key, value in validator_versions.items()):
        raise ValueError("Official tool versions differ from the frozen contract")
    if Path(report["artifact"]["usd"]) != (base / row["usd"]).resolve():
        raise ValueError("Official report validates a different asset")
    expected_code = {"passed": 0, "failed": 1}.get(report.get("status"))
    if (expected_code is None or report.get("exit_code") != expected_code
            or report.get("scope") != "asset" or report.get("input_unchanged") is not True
            or type(report.get("official_profile_pass")) is not bool
            or type(report.get("required_features_pass")) is not bool):
        raise ValueError("Official validation is incomplete or invalid")
    if report.get("profile") != target["profile"] or report.get("profile_version") != target["version"]:
        raise ValueError("Official profile/version differs from the frozen contract")
    required = set(target["required_features"])
    if row["kind"] == "articulated" and not {"FET_004_STANDARD", "FET_004_PHYSX"}.intersection(required):
        raise ValueError("Articulated assets must require the applicable multibody feature")
    if not required.issubset(report.get("required_features", [])):
        raise ValueError("Requested official features were omitted")
    required_pass = all(report["features_summary"].get(key, {}).get("passed") is True for key in required)
    evidence_file(report["raw_report"])
    raw = read(report["raw_report"]["path"])[report["artifact"]["usd"]]
    if raw["features_summary"] != report["features_summary"] or raw["profile_id"] != report["profile"] or raw["profile_version"] != report["profile_version"]:
        raise ValueError("Adapter disagrees with the original NVIDIA report")
    passed = report["official_profile_pass"] and report["required_features_pass"] and required_pass
    if (report["status"] == "passed") != passed:
        raise ValueError("Official outcome disagrees with required features")
    if not passed and not allow_failure:
        raise ValueError("Official profile or scene-required features did not pass")
    outcome = {"status": "passed" if passed else "failed", "profile": target["profile"], "version": target["version"]}
    if not passed:
        outcome.update(reason="Official profile or scene-required features did not pass",
                       failed_required_features=sorted(k for k in required
                                                       if report["features_summary"].get(k, {}).get("passed") is not True))
    return outcome


def check(contract_path):
    contract_path = Path(contract_path).resolve()
    contract = json.loads(contract_path.read_text())
    base = contract_path.parent
    issues, official, gates = [], {}, {}

    def read(path):
        return json.loads((base / path).read_text())

    def evidence_file(row):
        path = base / row["path"]
        if digest(path) != row["sha256"]:
            raise ValueError(f"Missing or changed evidence: {path}")

    snapshot = read(contract["snapshot"])["artifact"]
    verify_artifact(snapshot)
    if not snapshot.get("manifest") or snapshot["manifest"] not in {r["path"] for r in snapshot["files"]}:
        raise ValueError("Snapshot must bind the scene manifest")
    manifest = json.loads(Path(snapshot["manifest"]).read_text())
    manifest_ids = [row["id"] for row in manifest["objects"]] + ["architecture"]
    rows = contract["objects"]
    ids = [row["id"] for row in rows]
    if len(set(manifest_ids)) != len(manifest_ids) or len(set(ids)) != len(ids) or set(ids) != set(manifest_ids):
        raise ValueError("Contract must exactly cover every manifest object and architecture")
    if any(row["kind"] not in KINDS for row in rows):
        raise ValueError("Every object needs an explicit physical representation")
    if next(row for row in rows if row["id"] == "architecture")["kind"] != "architecture":
        raise ValueError("Architecture cannot be classified as a movable prop")
    runtime = contract["delivery_runtime"]
    if not runtime.get("name") or not runtime.get("version"):
        raise ValueError("Pin the delivery runtime name and version")
    validator_versions = contract["validator_versions"]
    if not all(validator_versions.get(key) for key in ("simready-validate", "simready-foundation-tier-core")):
        raise ValueError("Pin the official validator and Foundation tier versions")

    for row in rows:
        asset_id = row["id"]
        try:
            target = row.get("official")
            if target is None:
                if row["kind"] not in {"architecture", "cloth", "soft_body"} or not row.get("official_not_applicable_reason"):
                    raise ValueError("Rigid/articulated assets require an official profile report")
                official[asset_id] = {"status": "not_applicable", "reason": row["official_not_applicable_reason"]}
                continue
            check_official_asset(row, base, validator_versions)
            official[asset_id] = {"status": "passed", "profile": target["profile"], "version": target["version"]}
        except (OSError, ValueError, KeyError, TypeError) as exc:
            official[asset_id] = {"status": "failed", "reason": str(exc)}
            issues.append({"gate": "official_assets", "object": asset_id, "reason": str(exc)})

    joints = {row["id"]: row.get("joints", []) for row in rows if row["kind"] == "articulated"}
    if any(not value or len(value) != len(set(value)) for value in joints.values()):
        raise ValueError("List each required articulated joint once before testing")
    deformables = {row["id"] for row in rows if row["kind"] in {"cloth", "soft_body"}}
    required_gates = BASE_GATES | ({"joint_motion"} if joints else set()) | ({"deformables"} if deformables else set())
    tasks = contract.get("tasks", [])
    if tasks:
        required_gates.add("task_execution")
    # Include declared extra gates; never silently ignore a requested test.
    required_gates |= set(contract.get("gates", {}))
    requirements_digest = json_digest({k: v for k, v in contract.items() if k != "reports"})
    for name in sorted(required_gates):
        try:
            spec = contract["gates"][name]
            if not spec.get("criteria"):
                raise ValueError("Declare measurable acceptance criteria before testing")
            minimum = 2 if name in {"gravity_and_stability", "deformables"} else 1
            repeats = spec["repeats"]
            if isinstance(repeats, bool) or not isinstance(repeats, int) or repeats < minimum:
                raise ValueError(f"Gate needs at least {minimum} completed trials")
            report = read(contract["reports"][name])
            if report.get("status") != "passed" or report.get("failures") != []:
                raise ValueError("Required gate has unresolved failures or is not complete")
            if report.get("scope") != "whole_scene" or report.get("scene_fingerprint") != snapshot["fingerprint"]:
                raise ValueError("Evidence must come from this complete frozen scene")
            if report.get("contract_sha256") != requirements_digest:
                raise ValueError("Evidence uses different requirements or thresholds")
            if report.get("runtime") != runtime:
                raise ValueError("Evidence was not captured in the pinned delivery runtime")
            covered = report.get("covered_ids", [])
            if len(covered) != len(set(covered)) or set(covered) != set(ids):
                raise ValueError("Evidence must retain and cover the complete object inventory")
            completed = report.get("completed_trials")
            if isinstance(completed, bool) or not isinstance(completed, int) or completed < repeats:
                raise ValueError("Insufficient completed trials")
            if not report.get("command") or not report.get("measurements") or not report.get("evidence"):
                raise ValueError("Gate needs a reproducible command, measurements, and evidence files")
            for item in report["evidence"]:
                evidence_file(item)
            if name == "joint_motion" and report.get("tested_joints") != joints:
                raise ValueError("Joint evidence does not cover the declared joints")
            if name == "deformables" and set(report.get("tested_deformables", [])) != deformables:
                raise ValueError("Deformable evidence does not cover all cloth/soft bodies")
            if name == "task_execution" and report.get("tested_tasks") != tasks:
                raise ValueError("Required tasks were not all tested")
            gates[name] = {"status": "passed"}
        except (OSError, ValueError, KeyError, TypeError) as exc:
            gates[name] = {"status": "pending_or_failed", "reason": str(exc)}
            issues.append({"gate": name, "reason": str(exc)})
    return {"schema_version": 1, "scope": "project_whole_scene", "contract_sha256": requirements_digest,
            "scene_fingerprint": snapshot["fingerprint"], "official_assets": official, "gates": gates,
            "full_scene_simready_pass": not issues, "issues": issues,
            "certification": "Project whole-scene evidence audit, not NVIDIA certification",
            "physics_executed_by_this_command": False, "visual_acceptance_evaluated": False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--contract", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Use a new output path to preserve prior reports")
    try:
        result = check(args.contract)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        result = {"full_scene_simready_pass": False, "issues": [{"gate": "contract", "reason": str(exc)}]}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps({"full_scene_simready_pass": result["full_scene_simready_pass"], "report": str(args.output)}))
    return 0 if result["full_scene_simready_pass"] else 1


if __name__ == "__main__":
    sys.exit(main())
