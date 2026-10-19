"""Persistent RSI review scheduling and evidence-backed decisions; no model or simulator calls."""

import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path
import tempfile

CHECKS = ("recurrence", "capability", "regressions", "transfer")
DECISIONS = ("continue", "reuse", "improve", "blocked_external")


def now():
    return datetime.now(timezone.utc).isoformat()


def text(value, name):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be a nonempty string")
    return value


def evidence(paths, workspace):
    if not isinstance(paths, list) or not paths:
        raise ValueError("At least one evidence file is required")
    result = []
    for name in paths:
        path = (workspace / text(name, "evidence path")).resolve()
        result.append({"path": str(path), "sha256": hashlib.sha256(path.read_bytes()).hexdigest()})
    if len({item["path"] for item in result}) != len(result):
        raise ValueError("Evidence paths must be distinct")
    return sorted(result, key=lambda item: item["path"])


def initial():
    return {"schema_version": 1, "interval": 10, "next_periodic_round": 10,
            "rounds": {}, "requests": {}, "reviews": {}, "history": []}


def write_atomic(path, value):
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, prefix=".reviews-", delete=False) as stream:
            temporary = Path(stream.name)
            json.dump(value, stream, ensure_ascii=False, indent=2, allow_nan=False)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        temporary.replace(path)
        fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


@contextmanager
def transaction(workspace):
    directory = workspace / "rsi"
    directory.mkdir(parents=True, exist_ok=True)
    with (directory / ".review.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        path = directory / "reviews.json"
        state = json.loads(path.read_text()) if path.exists() else initial()
        if state["schema_version"] != 1:
            raise ValueError("Unsupported RSI review schema")
        before = json.dumps(state, sort_keys=True)
        yield state
        if not path.exists() or json.dumps(state, sort_keys=True) != before:
            write_atomic(path, state)


def add_review(state, trigger, evidence_files, request=None):
    identifier = f"review_{len(state['reviews']) + 1:06d}"
    state["reviews"][identifier] = {
        "id": identifier, "created_at": now(), "trigger": trigger, "status": "pending_review",
        "round_count": len(state["rounds"]), "request": request, "evidence": evidence_files,
        "checks_required": list(CHECKS), "decision": None, "resolutions": [],
    }
    return identifier


def add_round(state, workspace, round_id, paths):
    text(round_id, "round_id")
    files = evidence(paths, workspace)
    if round_id in state["rounds"]:
        if state["rounds"][round_id]["evidence"] != files:
            raise ValueError("A recorded round ID cannot be reused with different evidence")
        return False
    state["rounds"][round_id] = {"recorded_at": now(), "evidence": files}
    if len(state["rounds"]) >= state["next_periodic_round"]:
        # Include the whole latest interval, not merely the last successful step.
        recent = list(state["rounds"].items())[-state["interval"]:]
        identifier = add_review(state, "periodic", [item for _, row in recent for item in row["evidence"]])
        state["reviews"][identifier]["round_ids"] = [key for key, _ in recent]
        state["next_periodic_round"] = len(state["rounds"]) + state["interval"]
    return True


def summary(state):
    return {"schema_version": 1, "interval": state["interval"], "round_count": len(state["rounds"]),
            "next_periodic_round": state["next_periodic_round"],
            "attention_required": any(r["status"] != "closed" for r in state["reviews"].values()),
            "reviews": list(state["reviews"].values()),
            "note": "Scheduling and evidence audit only. The agent supplies review judgments and runs validation; scene acceptance is separate."}


def recurring(state, review):
    request = review.get("request")
    if not request:
        return False
    key = request.get("failure_key")
    return request["reproducible"] or (key is not None and sum(
        r.get("failure_key") == key for r in state["requests"].values()) > 1)


def verify_frozen(files):
    for item in files:
        if hashlib.sha256(Path(item["path"]).read_bytes()).hexdigest() != item["sha256"]:
            raise ValueError(f"Review evidence changed: {item['path']}")


def apply_event(state, workspace, event):
    action = event["action"]
    if action == "configure":
        interval = event["interval"]
        if type(interval) is not int or interval < 1:
            raise ValueError("interval must be a positive integer")
        if interval == state["interval"]:
            return False
        state["interval"] = interval
        state["next_periodic_round"] = len(state["rounds"]) + interval
    elif action == "round":
        return add_round(state, workspace, event["round_id"], event["evidence"])
    elif action == "request":
        identifier = text(event["request_id"], "request_id")
        request = {"source": text(event["source"], "source"), "reason": text(event["reason"], "reason"),
                   "evidence": evidence(event["evidence"], workspace), "failure_key": event.get("failure_key"),
                   "reproducible": event.get("reproducible", False)}
        if type(request["reproducible"]) is not bool:
            raise ValueError("reproducible must be boolean")
        if request["failure_key"] is not None:
            text(request["failure_key"], "failure_key")
        if identifier in state["requests"]:
            if state["requests"][identifier] != request:
                raise ValueError("A request ID cannot be reused with different content")
            return False
        state["requests"][identifier] = request
        add_review(state, "tool_request", request["evidence"], request)
    elif action == "decide":
        review = state["reviews"][event["review_id"]]
        if review["status"] != "pending_review":
            raise ValueError("This review already has a decision; resolve it or request a new review")
        decision = event["decision"]
        choice = decision["decision"]
        if choice not in DECISIONS:
            raise ValueError("Unknown review decision")
        for key in ("reviewer", "rationale"):
            text(decision.get(key), key)
        for key in CHECKS:
            text(decision.get("checks", {}).get(key), f"checks.{key}")
        verify_frozen(review["evidence"])
        recorded = {**decision, "evidence": evidence(decision["evidence"], workspace), "recorded_at": now()}
        if choice == "continue" and recurring(state, review):
            raise ValueError("Recurring/reproducible difficulty requires improve, reuse, or blocked_external")
        if choice in ("reuse", "improve"):
            text(decision.get("plan"), "plan")
            text(decision.get("success_criterion"), "success_criterion")
            recorded["parent_capability"] = evidence(decision["capability_files"], workspace)
            review["status"] = "awaiting_validation"
        elif choice == "blocked_external":
            text(decision.get("resume_condition"), "resume_condition")
            review["status"] = "blocked_external"
        else:
            review["status"] = "closed"
        review["decision"] = recorded
    elif action == "reconsider":
        review = state["reviews"][event["review_id"]]
        if review["status"] not in ("awaiting_validation", "blocked_external"):
            raise ValueError("Only an unresolved remedy can be reconsidered")
        text(event.get("rationale"), "rationale")
        files = evidence(event["evidence"], workspace)
        review.setdefault("previous_decisions", []).append(review["decision"])
        review["decision"] = None
        review["status"] = "pending_review"
        review["evidence"] = files
    elif action == "resolve":
        review = state["reviews"][event["review_id"]]
        if review["status"] not in ("awaiting_validation", "blocked_external"):
            raise ValueError("Review has no unresolved remedy")
        resolution = event["resolution"]
        text(resolution.get("rationale"), "rationale")
        outcome = resolution["outcome"]
        if outcome not in ("adopted", "reused", "rejected", "unresolved", "dependency_restored"):
            raise ValueError("Unknown resolution outcome")
        recorded = {**resolution, "evidence": evidence(resolution["evidence"], workspace), "recorded_at": now()}
        if outcome not in ("rejected", "unresolved"):
            expected = {"improve": "adopted", "reuse": "reused", "blocked_external": "dependency_restored"}
            if outcome != expected[review["decision"]["decision"]]:
                raise ValueError("Resolution does not match the review decision")
            for key in ("evaluation_unchanged", "trigger_check_passed", "regression_checks_passed"):
                if resolution.get(key) is not True:
                    raise ValueError(f"A successful resolution requires {key}=true with supporting evidence")
            if outcome in ("adopted", "reused"):
                recorded["candidate_capability"] = evidence(resolution["capability_files"], workspace)
                same = recorded["candidate_capability"] == review["decision"]["parent_capability"]
                if (outcome == "adopted" and same) or (outcome == "reused" and not same):
                    raise ValueError("Adoption needs changed capability; reuse needs unchanged capability")
            review["status"] = "closed"
        review["resolutions"].append(recorded)
    else:
        raise ValueError(f"Unknown RSI event action: {action}")
    return True


def submit_event(workspace, event):
    """Tool-callable entry point. Persist a round, request, review decision, or validation result."""
    workspace = Path(workspace).resolve()
    with transaction(workspace) as state:
        if apply_event(state, workspace, event):
            state["history"].append({"at": now(), "event": event})
        return summary(state)


def status(workspace):
    with transaction(Path(workspace).resolve()) as state:
        return summary(state)


def sync_recording(workspace, records):
    """Reconcile committed live recorder steps; replay/import is not a new reconstruction round."""
    workspace = Path(workspace).resolve()
    with transaction(workspace) as state:
        for record in records:
            if record["origin"] == "historical_import":
                continue
            identifier = f"recorder:{record['id']}"
            paths = [str(workspace / "steps" / record["id"] / "step.json")]
            if add_round(state, workspace, identifier, paths):
                state["history"].append({"at": now(), "event": {"action": "round", "round_id": identifier,
                                                                "evidence": paths, "source": "scene-recorder"}})
        return summary(state)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, required=True, help="Use the scene-recorder log directory when recording")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("status", help="Show pending reviews, decisions and validation status")
    configure = commands.add_parser("configure", help="Set N; existing pending reviews are preserved")
    configure.add_argument("--interval", type=int, required=True)
    event = commands.add_parser("submit", help="Submit a JSON round/request/decide/resolve event")
    event.add_argument("--event", type=Path, required=True)
    args = parser.parse_args()
    try:
        if args.command == "status":
            result = status(args.workspace)
        else:
            value = ({"action": "configure", "interval": args.interval} if args.command == "configure"
                     else json.loads(args.event.read_text()))
            result = submit_event(args.workspace, value)
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.exit(2, f"RSI review error: {error}\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
