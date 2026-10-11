"""Track reviewed scene-object associations and persistent SAM diagnostics without changing a scene."""

import argparse
import hashlib
import json
from pathlib import Path


def fingerprint(path):
    return {"path": str(path), "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}


def read_json(path):
    return json.loads(path.read_text())


def reference_key(item):
    if item["side"] not in ("reference", "candidate") or type(item["index"]) is not int or item["index"] < 0:
        raise ValueError("An observation requires reference/candidate side and a nonnegative integer local index")
    return tuple(item[key] for key in ("evaluation_sha256", "view_id", "category", "side", "index"))


def observation(evaluation, view, category, side, index):
    return {"evaluation_sha256": evaluation, "view_id": view, "category": category, "side": side, "index": index}


def evidence_id(item):
    identity = [item["evaluation_sha256"], item["repair"]["kind"], item["observations"]]
    return hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()


def load_evaluations(paths, root):
    reports, observations, sources = {}, {}, []
    for filename in paths:
        path = (root / filename).resolve()
        report = read_json(path)
        evaluation = report["evaluation_sha256"]
        if evaluation in reports:
            raise ValueError("Load only one report per evaluation_sha256, choosing the reviewed version when available")
        reports[evaluation] = report
        sources.append({**fingerprint(path), "evaluation_sha256": evaluation, "scope": report["provenance"]["scope"]})
        for view in report["views"]:
            for category, result in view["categories"].items():
                for side in ("reference", "candidate"):
                    for index, instance in enumerate(result[f"{side}_instances"]):
                        ref = observation(evaluation, view["id"], category, side, index)
                        key = reference_key(ref)
                        if key in observations:
                            raise ValueError("Duplicate view/category/local-index observation")
                        pair = next((pair for pair in result["matches"] if pair[f"{side}_index"] == index), None)
                        observations[key] = {"instance": instance, "result": result, "pair": pair}
    return reports, observations, sources


def track(query_path):
    query_path = Path(query_path).resolve()
    root, query = query_path.parent, read_json(query_path)
    if query["schema_version"] != 1 or not query["evaluations"]:
        raise ValueError("Expected schema_version 1 and at least one SAM evaluation report")
    round_id = query["round_id"]
    if not isinstance(round_id, str) or not round_id:
        raise ValueError("round_id must be a nonempty string")
    manifest_path = (root / query["manifest"]).resolve()
    manifest = read_json(manifest_path)
    items = manifest.get("objects", []) + manifest.get("visual_prototypes", [])
    manifest_ids = {item["id"] for item in items}
    if len(manifest_ids) != len(items):
        raise ValueError("Manifest object IDs must be unique")
    previous_path = (root / query["previous"]).resolve() if "previous" in query else None
    previous = read_json(previous_path) if previous_path else {"schema_version": 1, "objects": {}, "issues": {}, "unresolved": {}}
    if previous["schema_version"] != 1 or previous.get("round_id") == round_id:
        raise ValueError("Previous ledger must use schema_version 1 and a different round_id")
    objects, issues, unresolved = previous["objects"], previous["issues"], previous["unresolved"]
    for identifier in manifest_ids:
        objects.setdefault(identifier, {"retention": "unreviewed", "stage_reviews": []})
    for identifier, item in objects.items():
        item["manifest_present"] = identifier in manifest_ids
    for issue in issues.values():
        issue["status"] = "resolved" if issue["status"] == "resolved" else "continuing"
        issue["observed_this_round"] = False
    reports, observations, report_sources = load_evaluations(query["evaluations"], root)
    mappings = {}
    for mapping in query.get("mappings", []):
        key = reference_key(mapping)
        if key not in observations or key in mappings:
            raise ValueError("Mapping must uniquely reference an observation in the loaded evaluation reports")
        if mapping["confirmed"] is True and (mapping["scene_object_id"] not in objects or not mapping["review_note"].strip()):
            raise ValueError("Confirmed mappings require a known stable scene_object_id and a review_note")
        mappings[key] = mapping
    current_failures = set()
    for evaluation, report in reports.items():
        for repair in report["repair_queue"]:
            kind = repair["kind"]
            if kind == "instance_mismatch":
                refs = [observation(evaluation, repair["view_id"], repair["category"], side, repair[f"{side}_index"])
                        for side in ("reference", "candidate")]
                pair = observations[reference_key(refs[0])]["pair"]
                if pair is None or pair["candidate_index"] != repair["candidate_index"] or pair["passed"] is not False:
                    raise ValueError("Mismatch repair does not reference a failing matched pair")
            elif kind in ("unmatched_reference", "unmatched_candidate"):
                side = kind.removeprefix("unmatched_")
                refs = [observation(evaluation, repair["view_id"], repair["category"], side, repair["index"])]
                if repair["index"] not in observations[reference_key(refs[0])]["result"][kind]:
                    raise ValueError("Unmatched repair does not reference an unmatched observation")
            else:
                raise ValueError(f"Unknown SAM repair kind: {kind}")
            evidence = {"evaluation_sha256": evaluation, "repair": repair, "observations": refs}
            identifier = evidence_id(evidence)
            confirmed = [mappings[reference_key(ref)] for ref in refs
                         if reference_key(ref) in mappings and mappings[reference_key(ref)]["confirmed"] is True]
            object_ids = {mapping["scene_object_id"] for mapping in confirmed}
            if len(object_ids) != 1:
                proposed = [mappings[reference_key(ref)] for ref in refs if reference_key(ref) in mappings]
                unresolved.setdefault(identifier, {"first_seen_round": round_id, "status": "unresolved"})
                unresolved[identifier].update(evidence=evidence, last_seen_round=round_id,
                                              reason="conflicting_confirmed_identities" if object_ids else "identity_not_confirmed",
                                              proposed_mappings=proposed)
                continue
            unresolved.pop(identifier, None)
            object_id = next(iter(object_ids))
            issue_id = f"{object_id}:{kind}"
            current_failures.add(issue_id)
            if issue_id not in issues:
                issues[issue_id] = {"scene_object_id": object_id, "kind": kind, "status": "new", "first_seen_round": round_id,
                                    "evidence": {}, "history": []}
            issue = issues[issue_id]
            if identifier not in issue["evidence"]:
                if issue["status"] == "resolved":
                    issue["status"] = "reappeared"
                issue["evidence"][identifier] = {**evidence, "round_id": round_id, "confirmed_mappings": confirmed}
                issue["last_observed_round"] = round_id
            issue["observed_this_round"] = True
    resolved_ids = set()
    for resolution in query.get("resolutions", []):
        issue_id = resolution["issue_id"]
        issue = issues[issue_id]
        if issue_id in resolved_ids or issue_id in current_failures:
            raise ValueError("Cannot resolve a duplicate issue or an issue with a current confirmed failure")
        if resolution["confirmed"] is not True or resolution["masks_reviewed"] is not True or not resolution["review_note"].strip():
            raise ValueError("Resolution requires explicit confirmation, reviewed masks and a review_note")
        if not resolution["observations"]:
            raise ValueError("Resolution needs currently observed, identity-confirmed passing pairs; absence is insufficient")
        for ref in resolution["observations"]:
            key = reference_key(ref)
            mapping, pair = mappings[key], observations[key]["pair"]
            if mapping["confirmed"] is not True or mapping["scene_object_id"] != issue["scene_object_id"]:
                raise ValueError("Resolution observation is not confirmed as the issue's scene object")
            if pair is None or pair["passed"] is not True:
                raise ValueError("Resolution evidence must reference a passing matched instance")
            if any(ref["evaluation_sha256"] == item["evaluation_sha256"] for item in issue["evidence"].values()):
                raise ValueError("Resolution must use a new evaluation, not another observation from the old failing evaluation")
        issue["status"] = "resolved"
        issue["resolution"] = {**resolution, "round_id": round_id}
        resolved_ids.add(issue_id)
    for issue in issues.values():
        issue["review_required"] = issue["status"] != "resolved"
        issue["history"].append({"round_id": round_id, "status": issue["status"], "observed": issue["observed_this_round"]})
    for review in query.get("object_reviews", []):
        if review["confirmed"] is not True or review["stage"] not in (1, 2, 3, 4) or review["retention"] not in ("keep", "defer"):
            raise ValueError("Object review requires confirmation, stage 1–4 and keep/defer retention")
        if not review["review_note"].strip() or not review["evidence_files"]:
            raise ValueError("Object retention review requires a note and saved review evidence")
        item = objects[review["scene_object_id"]]
        evidence = [fingerprint((root / path).resolve()) for path in review["evidence_files"]]
        item["retention"] = review["retention"]
        item["stage_reviews"].append({**review, "round_id": round_id, "evidence_files": evidence})
    geometry_sources, geometry_candidates = [], []
    for filename in query.get("geometry_reports", []):
        path = (root / filename).resolve()
        geometry, source = read_json(path), fingerprint(path)
        geometry_sources.append(source)
        for group_id, group in geometry["groups"].items():
            geometry_candidates.append({"geometry_sha256": source["sha256"], "group_id": group_id, "association": "candidate_only",
                                        "candidate_comparison": group.get("candidate_comparison"),
                                        "runtime_aabb_neighbors": group.get("runtime_aabb_neighbors", [])})
    return {"schema_version": 1, "round_id": round_id, "mode": "read_only_object_issue_ledger",
            "objects": objects, "issues": issues, "unresolved": unresolved, "geometry_candidates": geometry_candidates,
            "provenance": {"query": fingerprint(query_path), "tool": fingerprint(Path(__file__).resolve()),
                           "manifest": fingerprint(manifest_path), "previous": fingerprint(previous_path) if previous_path else None,
                           "evaluations": report_sources, "geometry_reports": geometry_sources},
            "limitations": ["SAM repair kinds are diagnostics, not confirmed physical absence or extra objects.",
                            "Identity and retention reviews are caller assertions; geometry never merges identities.",
                            "Unseen or unmapped issues remain open; resolutions require explicit new passing-instance review.",
                            "Resolved SAM diagnostics do not establish full-scene, RGB, material or SimReady acceptance."]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--query", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = track(args.query)
    with args.output.open("x") as stream:
        stream.write(json.dumps(result, indent=2, allow_nan=False) + "\n")
    print(json.dumps({"output": str(args.output), "issues": len(result["issues"]), "unresolved": len(result["unresolved"])}))


if __name__ == "__main__":
    main()
