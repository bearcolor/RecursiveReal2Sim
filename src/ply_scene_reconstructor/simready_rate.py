"""Compute a project SimReady Rate from frozen, per-object scene evidence (JSON only).

This evidence auditor does not run physics or infer objects missing from the target
inventory. Existing simulation producers remain responsible for their measurements.
"""

import argparse
from collections import Counter
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import sys

from .simready_scene import KINDS, check_official_asset, digest, json_digest, verify_artifact


POLICY = "scene-simready-rate-v1"
DEFAULT_THRESHOLD = 0.8
SCENE_CHECKS = {"inventory_and_structure", "independent_load", "navigation"}
OBJECT_CHECKS = {"physical_structure", "support_and_penetration", "scan_fidelity"}
TERMINAL = {"passed", "failed"}
INCOMPLETE = {"not_tested", "skipped", "blocked", "error", "incomplete"}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def unique_strings(values, label, nonempty=True):
    require(isinstance(values, list) and (bool(values) or not nonempty), f"Invalid {label}")
    require(all(isinstance(v, str) and v.strip() for v in values), f"Invalid {label}")
    require(len(values) == len(set(values)), f"Duplicate {label}")
    return set(values)


def requirements_digest(contract):
    """Report locations may be filled after freezing; requirements may not change."""
    return json_digest({k: v for k, v in contract.items() if k != "reports"})


def required_checks(obj):
    checks = OBJECT_CHECKS | set(obj.get("extra_checks", []))
    if obj["kind"] != "architecture":
        checks |= {"gravity_and_stability"}
    if obj["kind"] == "articulated":
        checks |= {"joint_motion"}
    if obj["kind"] in {"cloth", "soft_body"}:
        checks |= {"deformables"}
    return checks


def summarize(rows):
    total = len(rows)
    passed = sum(r["status"] == "passed" for r in rows)
    evaluated = sum(r["fully_tested"] for r in rows)
    return {"target_count": total, "passed_count": passed,
            "status_counts": dict(Counter(r["status"] for r in rows)),
            "simready_rate": passed / total if total else None,
            "simready_rate_percent": 100 * passed / total if total else None,
            "fully_tested_count": evaluated,
            "test_coverage": evaluated / total if total else None}


def reject_constant(value):
    raise ValueError(f"Non-finite JSON number: {value}")


def finite_float(value):
    number = float(value)
    require(math.isfinite(number), f"Non-finite JSON number: {value}")
    return number


def assess(contract_path):
    contract_path = Path(contract_path).resolve()
    base = contract_path.parent

    def read(path):
        # Python normally accepts NaN/Infinity; acceptance contracts must not.
        return json.loads((base / path).read_text(), parse_constant=reject_constant, parse_float=finite_float)

    def verify_files(files):
        require(isinstance(files, list) and bool(files), "No supporting evidence files")
        for f in files:
            require(digest(base / f["path"]) == f["sha256"], f"Changed evidence: {f['path']}")

    c = read(contract_path)
    require(c.get("schema_version") == 1 and c.get("policy") == POLICY, "Unsupported rate policy/schema")
    require(all(isinstance(c.get(k), str) and c[k] for k in ("scene_id", "scene_version")), "Missing scene identity")
    threshold = c.get("release_threshold", DEFAULT_THRESHOLD)
    require(type(threshold) in (int, float) and math.isfinite(threshold) and 0 < threshold <= 1,
            "release_threshold must be finite and in (0, 1]")
    runtime = c["delivery_runtime"]
    require(runtime.get("name") and runtime.get("version"), "Pin the delivery runtime")
    versions = c["validator_versions"]
    require(all(versions.get(k) for k in ("simready-validate", "simready-foundation-tier-core")),
            "Pin official validator and Foundation versions")
    snapshot = read(c["snapshot"])["artifact"]
    verify_artifact(snapshot)
    require(snapshot.get("manifest") in {x["path"] for x in snapshot["files"]}, "Snapshot must bind the manifest")
    manifest = read(snapshot["manifest"])
    require(manifest.get("scene_id") == c["scene_id"] and manifest.get("version") == c["scene_version"],
            "Manifest scene/version differs from contract")
    inventory_ref = c["target_inventory"]
    verify_files([inventory_ref])
    inventory = read(inventory_ref["path"])
    require(inventory.get("scene_id") == c["scene_id"], "Target inventory belongs to another scene")
    objects = inventory["objects"]
    require(isinstance(objects, list) and bool(objects), "Empty target denominator")
    ids = unique_strings([o["id"] for o in objects], "target IDs")
    deferred = inventory.get("scope_deferrals", [])
    excluded = unique_strings([o["id"] for o in deferred], "deferred IDs", nonempty=False)
    require(not ids.intersection(excluded), "Deferred objects cannot also be targets")
    require(all(o.get("reason") and o.get("authorization") for o in deferred), "Deferrals need reason and authorization")
    require(any(o["kind"] == "architecture" for o in objects), "Inventory must include critical architecture")
    for o in objects:
        require(o["kind"] in KINDS and type(o.get("present")) is bool and type(o.get("critical")) is bool,
                f"Invalid representation/presence/critical flag: {o['id']}")
        require(o["kind"] != "architecture" or o["critical"], "Architecture must be critical")
        unique_strings(o.get("extra_checks", []), "extra checks", nonempty=False)
        if o["kind"] == "articulated":
            unique_strings(o.get("joints"), f"required joints for {o['id']}")
    present_ids = {o["id"] for o in objects if o["present"]}
    manifest_rows = manifest.get("objects", manifest.get("visual_prototypes", []))
    loaded_ids = unique_strings([o["id"] for o in manifest_rows], "manifest IDs", nonempty=False)
    require(loaded_ids == present_ids, "Inventory presence must exactly match manifest IDs; missing targets stay in denominator")
    checks = c["checks"]
    object_checks = set().union(*(required_checks(o) for o in objects))
    scene_checks = SCENE_CHECKS | unique_strings(c.get("extra_scene_checks", []), "extra scene checks", nonempty=False)
    require(not object_checks.intersection(scene_checks), "Object and scene checks must be distinct")
    require(set(checks) == object_checks | scene_checks, "Declare exactly the required and explicitly added checks")
    for name, spec in checks.items():
        require(isinstance(spec.get("criteria"), dict) and bool(spec["criteria"]), f"No criteria for {name}")
        count = spec.get("repeats")
        minimum = 2 if name in {"gravity_and_stability", "deformables"} else 1
        require(type(count) is int and count >= minimum, f"{name} requires at least {minimum} trials")
    contract_hash = requirements_digest(c)
    errors = {}
    reports = {}
    report_hashes = {}
    report_paths = c.get("reports", {})
    require(set(report_paths).issubset(checks), "Unknown report check")

    # One report can contain passes and failures; unrelated failures do not erase
    # valid object results, but an isolated-asset trial cannot certify room behavior.
    for name in checks:
        if name not in report_paths:
            continue
        try:
            report_hashes[name] = digest(base / report_paths[name])
            report = read(report_paths[name])
            require(report.get("check") == name and report.get("scope") == "whole_scene", "Wrong check/scope")
            require(report.get("scene_fingerprint") == snapshot["fingerprint"], "Stale scene evidence")
            require(report.get("contract_sha256") == contract_hash, "Stale requirements")
            require(report.get("runtime") == runtime, "Runtime mismatch")
            require(unique_strings(report.get("present_ids"), "runtime inventory", nonempty=False) == present_ids,
                    "Test did not retain the complete present room")
            require(isinstance(report.get("command"), list) and bool(report["command"])
                    and all(isinstance(v, str) for v in report["command"]), "Missing reproducible command")
            verify_files(report["evidence"])
            if name in object_checks:
                require(isinstance(report.get("objects"), dict) and set(report["objects"]).issubset(ids), "Unknown object results")
            else:
                require(isinstance(report.get("result"), dict), "Missing scene result")
            require(digest(base / report_paths[name]) == report_hashes[name], "Report changed during audit")
            reports[name] = report
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
            errors[name] = str(exc)

    def result(name, obj=None):
        if name in errors:
            return {"status": "invalid", "reason": errors[name]}
        if name not in reports:
            return {"status": "not_tested", "reason": "No report"}
        report = reports[name]
        row = report.get("objects", {}).get(obj["id"]) if obj else report["result"]
        if row is None:
            return {"status": "not_tested", "reason": "Object not covered"}
        try:
            status = row["status"]
            require(status in TERMINAL | INCOMPLETE, "Unsupported result status")
            if status in INCOMPLETE:
                return {"status": "not_tested", "reported_status": status, "reason": row.get("reason", status)}
            require(isinstance(row.get("measurements"), dict) and bool(row["measurements"]), "Missing measurements")
            count = row.get("completed_trials")
            require(type(count) is int and count >= checks[name]["repeats"], "Insufficient completed trials")
            require(isinstance(row.get("failures"), list), "Missing failure list")
            require((status == "passed") == (row["failures"] == []), "Status disagrees with failures")
            if name == "joint_motion":
                require(unique_strings(row.get("tested_joints"), "tested joints") == set(obj["joints"]), "Incomplete joint coverage")
            if name == "deformables":
                require(row.get("representation") == obj["kind"], "Deformable representation mismatch")
            if name == "inventory_and_structure":
                require(unique_strings(row.get("target_ids"), "audited targets") == ids, "Incomplete target audit")
            return {**row, "report": str((base / report_paths[name]).resolve()),
                    "report_sha256": report_hashes[name], "evidence": report["evidence"]}
        except (ValueError, KeyError, TypeError, AttributeError) as exc:
            return {"status": "invalid", "reason": str(exc)}

    rows = []
    for obj in objects:
        outcomes = {n: result(n, obj) for n in sorted(required_checks(obj))}
        if obj["kind"] in {"rigid", "articulated"}:
            try:
                target = obj.get("official")
                if not target or not target.get("report"):
                    outcomes["official_assets"] = {"status": "not_tested", "reason": "Missing NVIDIA asset report"}
                else:
                    # This is static conformance. Whole-scene runtime rows above
                    # still need the applicable behavioral measurements.
                    outcomes["official_assets"] = check_official_asset(obj, base, versions, allow_failure=True)
                    outcomes["official_assets"]["report"] = str((base / target["report"]).resolve())
                    outcomes["official_assets"]["report_sha256"] = digest(base / target["report"])
            except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
                outcomes["official_assets"] = {"status": "invalid", "reason": str(exc)}
        else:
            require(obj.get("official_not_applicable_reason"), f"Explain official profile applicability for {obj['id']}")
            outcomes["official_assets"] = {"status": "not_applicable", "reason": obj["official_not_applicable_reason"]}
        statuses = [v["status"] for v in outcomes.values() if v["status"] != "not_applicable"]
        fully_tested = obj["present"] and all(v in TERMINAL for v in statuses)
        status = ("missing" if not obj["present"] else "failed" if "failed" in statuses
                  else "invalid" if "invalid" in statuses else "not_tested" if not fully_tested else "passed")
        rows.append({"id": obj["id"], "kind": obj["kind"], "critical": obj["critical"],
                     "present": obj["present"], "status": status, "fully_tested": fully_tested, "checks": outcomes})
    gates = {n: result(n) for n in sorted(scene_checks)}
    summary = summarize(rows)
    critical_ids = [r["id"] for r in rows if r["critical"] and r["status"] != "passed"]
    critical_pass = not critical_ids and all(v["status"] == "passed" for v in gates.values())
    # Verify inputs again in case another task changed the room during the audit.
    verify_artifact(snapshot)
    verify_files([inventory_ref])
    for name, report in reports.items():
        require(digest(base / report_paths[name]) == report_hashes[name], "Report changed during assessment")
        verify_files(report["evidence"])
    require(requirements_digest(read(contract_path)) == contract_hash, "Contract changed during assessment")
    return {"schema_version": 1, "policy": POLICY, "scene_id": c["scene_id"], "scene_version": c["scene_version"],
            "generated_at_utc": datetime.now(timezone.utc).isoformat(), "scene_fingerprint": snapshot["fingerprint"],
            "contract_sha256": contract_hash, "target_inventory": inventory_ref, "delivery_runtime": runtime,
            "validator_versions": versions, "summary": summary, "by_kind": {k: summarize([r for r in rows if r["kind"] == k])
                                                                          for k in sorted({r["kind"] for r in rows})},
            "objects": rows, "scene_checks": gates, "scope_deferrals": deferred,
            "release": {"threshold": threshold, "rate_pass": summary["simready_rate"] >= threshold,
                        "critical_conditions_pass": critical_pass, "blocking_critical_ids": critical_ids,
                        "staged_release_pass": critical_pass and summary["simready_rate"] >= threshold},
            "all_targets_ready_under_rate_contract": critical_pass and summary["passed_count"] == len(rows),
            "full_scene_acceptance": "Evaluate separately with simready-scene; staged release is not full acceptance",
            "physics_executed_by_this_command": False, "visual_acceptance_evaluated": False,
            "certification": "Project-defined metric and provisional release policy; not NVIDIA certification"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--contract", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True, help="New JSON file; never overwrite prior evidence")
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Use a new output path")
    try:
        output = assess(args.contract)
        code = 0 if output["release"]["staged_release_pass"] else 1
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        output = {"schema_version": 1, "policy": POLICY, "status": "invalid_contract", "error": str(exc),
                  "summary": {"simready_rate": None}, "release": {"staged_release_pass": False},
                  "physics_executed_by_this_command": False}
        code = 2
    args.output.parent.mkdir(parents=True, exist_ok=True)
    # Exclusive creation preserves previous reports even with simultaneous callers.
    with args.output.open("x") as stream:
        json.dump(output, stream, indent=2, allow_nan=False)
        stream.write("\n")
        stream.flush()
        os.fsync(stream.fileno())
    print(json.dumps({"report": str(args.output.resolve()), "staged_release_pass": output["release"]["staged_release_pass"]}))
    return code


if __name__ == "__main__":
    sys.exit(main())
