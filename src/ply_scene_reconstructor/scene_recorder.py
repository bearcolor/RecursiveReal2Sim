"""Record meaningful scene-building steps and export a fixed-camera paired timelapse."""

import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
from types import SimpleNamespace
import uuid

from PIL import Image, ImageDraw

from .make_review_pairs import make_pairs
from .og_scene_service import request
from . import rsi_review


def read_json(path):
    return json.loads(path.read_text())


def sync_directory(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def write_json(path, value):
    temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    with temporary.open("x") as stream:
        stream.write(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n")
        stream.flush()
        os.fsync(stream.fileno())
    temporary.replace(path)
    sync_directory(path.parent)


def digest(path):
    result = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            result.update(chunk)
    return result.hexdigest()


def now():
    return datetime.now(timezone.utc).isoformat()


@contextmanager
def recording_lock(root):
    # A recorder transaction spans update + capture. Fail immediately on a second writer; never replay an update.
    with (root / ".lock").open("a") as stream:
        fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def camera_ids(cameras):
    names = [view["id"] for view in cameras["views"]]
    if not names or len(set(names)) != len(names) or any(not re.fullmatch(r"[A-Za-z0-9_-]+", name) for name in names):
        raise ValueError("Recording requires distinct, filename-safe camera IDs")
    return names


def copy_capture(source, target, camera_path):
    cameras = read_json(camera_path)
    if (source / "cameras.json").read_bytes() != camera_path.read_bytes():
        raise ValueError(f"Recording camera manifest differs: {source}")
    target.mkdir()
    for name in ["cameras.json", "render_info.json", *(f"{key}.png" for key in camera_ids(cameras))]:
        shutil.copyfile(source / name, target / name)
    for key in camera_ids(cameras):
        with Image.open(target / f"{key}.png") as image:
            if image.mode != "RGB" or image.size != (cameras["width"], cameras["height"]):
                raise ValueError(f"Expected original-resolution RGB capture: {key}")


def file_hashes(root):
    return {str(path.relative_to(root)): digest(path) for path in sorted(root.rglob("*")) if path.is_file()}


def initialize(root, cameras, reference, title):
    names = camera_ids(read_json(cameras))
    if Path(read_json(reference / "render_info.json")["source"]).suffix.lower() != ".ply":
        raise ValueError("Recording reference must identify its original PLY source")
    root.mkdir(parents=True, exist_ok=False)
    shutil.copyfile(cameras, root / "cameras.json")
    copy_capture(reference, root / "reference", root / "cameras.json")
    (root / "steps").mkdir()
    (root / "pending").mkdir()
    write_json(root / "recording.json", {"schema_version": 1, "title": title, "created_at": now(), "views": names,
               "camera_sha256": digest(root / "cameras.json"), "reference_files": file_hashes(root / "reference"),
               "reference_source": str(reference.resolve()), "default_detail": "step",
               "note": "Fixed diagnostic cameras. This recording does not replace fresh random batches or acceptance checks."})


def verify_files(root, hashes):
    for name, expected in hashes.items():
        if digest(root / name) != expected:
            raise ValueError(f"Recorded file changed: {root / name}")


def load_steps(root):
    config = read_json(root / "recording.json")
    if config["schema_version"] != 1 or digest(root / "cameras.json") != config["camera_sha256"]:
        raise ValueError("Recording schema or camera hash differs")
    verify_files(root / "reference", config["reference_files"])
    records, previous = [], None
    for i, directory in enumerate(sorted((root / "steps").iterdir()), 1):
        record = read_json(directory / "step.json")
        if directory.name != f"{i:06d}" or record["previous_step_sha256"] != previous:
            raise ValueError("Recording step sequence or hash chain differs")
        if record["recording_sha256"] != digest(root / "recording.json"):
            raise ValueError("Recording configuration changed after a step was recorded")
        verify_files(directory, record["files"])
        previous = digest(directory / "step.json")
        records.append(record)
    return config, records


def objects(manifest):
    entries = manifest.get("reconstruction_targets", manifest.get("objects", []) + manifest.get("visual_prototypes", []))
    result = {item["id"]: item for item in entries}
    if len(entries) != len(result):
        raise ValueError("Manifest object IDs must be unique")
    return result


def manifest_changes(before, after, detail):
    old, new = objects(before), objects(after)
    changed = {key: sorted(field for field in old[key].keys() | new[key].keys()
                           if field not in old[key] or field not in new[key] or old[key][field] != new[key][field])
               for key in sorted(old.keys() & new.keys()) if old[key] != new[key]}
    scene_fields = sorted(key for key in before.keys() | after.keys()
                          if key not in {"objects", "visual_prototypes", "reconstruction_targets"}
                          and (key not in before or key not in after or before[key] != after[key]))
    result = {"added": sorted(new.keys() - old.keys()), "removed": sorted(old.keys() - new.keys()),
              "changed": changed, "scene_fields": scene_fields}
    if detail == "fine":
        result["values"] = {key: {field: {"before": old[key].get(field), "after": new[key].get(field)} for field in fields}
                            for key, fields in changed.items()}
    return result


def worker_identity(info):
    return {key: info[key] for key in ("session_id", "revision", "manifest_sha256")}


def pending_directories(root):
    return sorted(path for path in (root / "pending").iterdir() if path.is_dir() and not path.name.startswith("."))


def previous_hash(root, records):
    return digest(root / "steps" / records[-1]["id"] / "step.json") if records else None


def require_resolved(root):
    if pending_directories(root):
        raise ValueError("Unfinished recording: run scene-recorder resume before recording another change, or mark-gap with a reason")


def prepare_step(root, records, manifest, title, note, detail, origin, artifacts, before=None, scene_dir=None, checkpoint=False, candidate=None):
    transaction = uuid.uuid4().hex
    preparing = root / "pending" / f".preparing-{transaction}"
    preparing.mkdir()
    shutil.copyfile(manifest, preparing / "scene_manifest.json")
    objects(read_json(preparing / "scene_manifest.json"))
    (preparing / "artifacts").mkdir()
    snapshots = []
    for i, path in enumerate(artifacts):
        path = Path(path)
        filename = f"artifacts/{i:03d}_{path.name}"
        shutil.copyfile(path, preparing / filename)
        snapshots.append({"source": str(path.resolve()), "snapshot": filename})
    if before is not None:
        write_json(preparing / "before.json", before)
    if candidate is not None:
        copy_capture(candidate, preparing / "candidate", root / "cameras.json")
        write_json(preparing / "candidate.json", {"attempt": {"requested_at": None},
                   "files": file_hashes(preparing / "candidate")})
    intent = {"schema_version": 2, "transaction_id": transaction, "title": title, "note": note, "detail": detail,
              "origin": origin, "requested_at": now(), "checkpoint": checkpoint,
              "manifest_source": str(manifest.resolve()), "manifest_sha256": digest(preparing / "scene_manifest.json"),
              "candidate_source": str(candidate.resolve()) if candidate is not None else None,
              "scene_dir": str(scene_dir.resolve()) if scene_dir is not None else None, "artifacts": snapshots,
              "previous_step_sha256": previous_hash(root, records), "snapshot_files": file_hashes(preparing)}
    write_json(preparing / "intent.json", intent)
    sync_tree(preparing)
    pending = root / "pending" / transaction
    preparing.rename(pending)
    sync_directory(root / "pending")
    return pending, intent


def sync_tree(directory):
    for path in directory.rglob("*"):
        if path.is_file():
            with path.open("rb") as stream:
                os.fsync(stream.fileno())
    for path in sorted((p for p in directory.rglob("*") if p.is_dir()), reverse=True):
        sync_directory(path)
    sync_directory(directory)


def completion_marker(path):
    if not path.exists():
        return None
    try:
        return read_json(path)
    except json.JSONDecodeError:
        # Worker completion markers are not atomic. An interrupted marker is an unfinished attempt, retained for inspection.
        return None


def validate_capture(directory, cameras, manifest_hash):
    info = read_json(directory / "render_info.json")
    if info["manifest_sha256"] != manifest_hash:
        raise ValueError("Capture does not match the supplied manifest hash; do not record an unrendered version")
    if info["backend"] not in {"OmniGibson", "Isaac Sim"}:
        raise ValueError("Recording candidates must be rendered in OmniGibson or Isaac Sim")
    if (directory / "cameras.json").read_bytes() != cameras.read_bytes():
        raise ValueError("Recording camera manifest differs")
    config = read_json(cameras)
    for name in camera_ids(config):
        with Image.open(directory / f"{name}.png") as image:
            if image.mode != "RGB" or image.size != (config["width"], config["height"]):
                raise ValueError(f"Expected original-resolution RGB capture: {name}")
            image.load()
    return info


def run_attempt(pending, socket_path, command, status, timeout, cameras=None, recovered=False):
    attempts = pending / "attempts"
    attempts.mkdir(exist_ok=True)
    sync_directory(pending)
    key = uuid.uuid4().hex
    attempt = {"id": key, "command": command, "requested_at": now(), "worker": worker_identity(status), "recovered": recovered}
    write_json(attempts / f"{key}.json", attempt)
    payload = {"command": command, "output": str(attempts / key)}
    if cameras is not None:
        payload["cameras"] = str(cameras)
    result = request(socket_path, payload, timeout)
    write_json(attempts / f"{key}.result.json", {"info": result, "files": file_hashes(attempts / key)})
    if worker_identity(result) != attempt["worker"]:
        raise ValueError("Scene changed between status and capture/checkpoint; step remains pending")
    return attempt


def completed_attempts(root, pending, intent):
    attempts = []
    for path in (pending / "attempts").glob("*.json"):
        if path.name.endswith(".result.json") or path.name.startswith("."):
            continue
        attempt = read_json(path)
        directory = path.parent / attempt["id"]
        marker = directory / ("render_info.json" if attempt["command"] == "render" else "delivery_status.json")
        info = completion_marker(marker)
        receipt_path = path.with_name(f"{attempt['id']}.result.json")
        if receipt_path.exists():
            receipt = read_json(receipt_path)
            verify_files(directory, receipt["files"])
            if worker_identity(receipt["info"]) != attempt["worker"]:
                raise ValueError("Worker receipt differs from its requested state")
            if attempt["command"] == "export":
                info = receipt["info"]
        if attempt["command"] == "export":
            if not (directory / "scene.usd").is_file():
                continue
        if info is None:
            continue
        if worker_identity(info) != attempt["worker"] or info["manifest_sha256"] != intent["manifest_sha256"]:
            raise ValueError(f"Capture/checkpoint provenance differs from its requested state: {directory}")
        if attempt["command"] == "render":
            names = ["cameras.json", *(f"{name}.png" for name in camera_ids(read_json(root / "cameras.json")))]
            if not all((directory / name).is_file() for name in names):
                continue
            validate_capture(directory, root / "cameras.json", intent["manifest_sha256"])
        attempts.append(attempt)
    return sorted(attempts, key=lambda item: (item["requested_at"], item["id"]))


def adopt_attempt(pending, attempt, name):
    directory = pending / "attempts" / attempt["id"]
    target = pending / name
    hashes = file_hashes(directory)
    receipt = pending / f"{name}.json"
    if receipt.exists() and read_json(receipt)["attempt"]["id"] == attempt["id"]:
        verify_files(target, read_json(receipt)["files"])
        return
    # Only derived copies are replaced. All original render/export attempts remain available.
    if target.exists():
        shutil.rmtree(target)
    shutil.copytree(directory, target)
    sync_tree(target)
    write_json(receipt, {"attempt": attempt, "files": hashes})


def collect_attempts(root, pending, intent):
    attempts = completed_attempts(root, pending, intent)
    captures = [item for item in attempts if item["command"] == "render"]
    if not captures:
        return None, False
    capture = captures[-1]
    exports = [item for item in attempts if item["command"] == "export" and item["worker"] == capture["worker"]]
    adopt_attempt(pending, capture, "candidate")
    if intent["checkpoint"] and exports:
        adopt_attempt(pending, exports[-1], "checkpoint")
    return capture, not intent["checkpoint"] or bool(exports)


def rsi_status(root, records):
    try:
        return rsi_review.sync_recording(root, records)
    except (OSError, ValueError, KeyError, TypeError) as error:
        # The scene step is already durable; a review failure must never replay that mutation.
        return {"attention_required": True, "error": str(error),
                "next_action": "Repair RSI review state, then run scene-recorder status to reconcile committed steps."}


def commit_step(root, pending, records):
    record = read_json(pending / "step.json")
    if record["id"] != f"{len(records)+1:06d}" or record["previous_step_sha256"] != previous_hash(root, records):
        raise ValueError("Pending step belongs to a different history position; do not reorder recorded steps")
    if record["recording_sha256"] != digest(root / "recording.json"):
        raise ValueError("Pending recording configuration changed")
    verify_files(pending, record["files"])
    sync_tree(pending)
    target = root / "steps" / record["id"]
    pending.rename(target)
    sync_directory(root / "steps")
    sync_directory(root / "pending")
    return {"step": record["id"], "directory": str(target), "changes": record["changes"], "checkpoint": record["checkpoint"],
            "rsi_review": rsi_status(root, [*records, record])}


def complete_step(root, pending, records):
    if (pending / "step.json").exists():
        return commit_step(root, pending, records)
    intent = read_json(pending / "intent.json")
    verify_files(pending, intent["snapshot_files"])
    if intent["previous_step_sha256"] != previous_hash(root, records):
        raise ValueError("Pending transaction belongs to a different history position")
    info = validate_capture(pending / "candidate", root / "cameras.json", intent["manifest_sha256"])
    capture = read_json(pending / "candidate.json")
    verify_files(pending / "candidate", capture["files"])
    if intent["checkpoint"]:
        checkpoint = read_json(pending / "checkpoint.json")
        if checkpoint["attempt"]["worker"] != capture["attempt"]["worker"]:
            raise ValueError("Checkpoint and capture belong to different runtime states")
        verify_files(pending / "checkpoint", checkpoint["files"])
    manifest = read_json(pending / "scene_manifest.json")
    previous = read_json(root / "steps" / records[-1]["id"] / "scene_manifest.json") if records else {}
    step_id = f"{len(records)+1:06d}"
    target = root / "steps" / step_id
    if (pending / "review").exists():
        shutil.rmtree(pending / "review")  # Regenerate only derived pairs after an interrupted assembly.
    make_pairs(SimpleNamespace(cameras=root / "cameras.json", reference=root / "reference", candidate=pending / "candidate",
                               output=pending / "review"))
    review_path = pending / "review/review_manifest.json"
    review = read_json(review_path)
    review["candidate"] = str(target / "candidate")
    write_json(review_path, review)
    attempt = capture["attempt"]
    origin = "recovered_capture" if attempt.get("recovered") else intent["origin"]
    record = {"schema_version": 1, "id": step_id, "transaction_id": intent["transaction_id"], "title": intent["title"],
              "note": intent["note"], "detail": intent["detail"], "origin": origin, "recorded_at": now(),
              "occurred_at": None if origin == "historical_import" else attempt["requested_at"],
              "version": manifest.get("version"), "stage": manifest.get("current_stage"),
              "manifest_sha256": intent["manifest_sha256"], "changes": manifest_changes(previous, manifest, intent["detail"]),
              "source": {"manifest": intent["manifest_source"], "original_requested_at": intent["requested_at"],
                         "worker": worker_identity(info) if origin != "historical_import" else None,
                         "candidate": intent.get("candidate_source"),
                         "builder_snapshot": "Source on disk before the update; not proof of worker-imported bytes."},
              "artifacts": intent["artifacts"], "capture": info,
              "checkpoint": "checkpoint/scene.usd" if intent["checkpoint"] else None,
              "recovery": read_json(pending / "recovery.json") if (pending / "recovery.json").exists() else None,
              "recording_sha256": digest(root / "recording.json"), "previous_step_sha256": previous_hash(root, records),
              "files": file_hashes(pending), "acceptance": "not_evaluated",
              "reproduction": "Manifest and explicit artifacts are snapshots; external assets and unrecorded motion are not archived."}
    write_json(pending / "step.json", record)
    return commit_step(root, pending, records)


def checked_status(pending, socket_path, timeout):
    status = request(socket_path, {"command": "status"}, timeout)
    intent = read_json(pending / "intent.json")
    if status["manifest_sha256"] != intent["manifest_sha256"]:
        raise ValueError("Worker has a different manifest; restore the saved version before resuming, or mark-gap with a reason")
    if digest(Path(status["manifest_path"])) != status["manifest_sha256"]:
        raise ValueError("Disk manifest differs from the loaded scene")
    return status


def capture_live(root, pending, intent, socket_path, status, timeout, recovered=False, capture=None):
    if capture is None or capture["worker"] != worker_identity(status):
        run_attempt(pending, socket_path, "render", status, timeout, root / "cameras.json", recovered)
    if intent["checkpoint"]:
        run_attempt(pending, socket_path, "export", status, timeout)
    if worker_identity(request(socket_path, {"command": "status"}, timeout)) != worker_identity(status):
        raise ValueError("Scene changed during recording; step remains pending")
    _, ready = collect_attempts(root, pending, intent)
    if not ready:
        raise ValueError("Worker returned without a complete capture/checkpoint; step remains pending")


def record_live(root, socket_path, title, note="", detail="step", scene_dir=None, checkpoint=False, artifacts=(), timeout=600):
    if not title.strip():
        raise ValueError("A recording step needs a meaningful title")
    with recording_lock(root):
        _, records = load_steps(root)
        require_resolved(root)
        before = request(socket_path, {"command": "status"}, timeout)
        manifest = scene_dir / "scene_manifest.json" if scene_dir is not None else Path(before["manifest_path"])
        if scene_dir is None and digest(manifest) != before["manifest_sha256"]:
            raise ValueError("Disk manifest differs from the loaded scene")
        pending, intent = prepare_step(root, records, manifest, title, note, detail, "live",
                                       [Path(before["scene_builder"]), *artifacts], before, scene_dir, checkpoint)
        if scene_dir is not None:
            write_json(pending / "update_sent.json", {"requested_at": now()})
            result = request(socket_path, {"command": "update", "scene_dir": str(scene_dir.resolve())}, timeout)
            write_json(pending / "update.json", result)
        status = checked_status(pending, socket_path, timeout)
        capture_live(root, pending, intent, socket_path, status, timeout)
        return complete_step(root, pending, records)


def import_capture(root, manifest, candidate, title, note="", detail="step", artifacts=()):
    if not title.strip():
        raise ValueError("A recording step needs a meaningful title")
    with recording_lock(root):
        _, records = load_steps(root)
        require_resolved(root)
        validate_capture(candidate, root / "cameras.json", digest(manifest))
        pending, _ = prepare_step(root, records, manifest, title, note, detail, "historical_import", artifacts, candidate=candidate)
        return complete_step(root, pending, records)


def recording_status(root):
    with recording_lock(root):
        _, records = load_steps(root)
        pending = []
        for path in pending_directories(root):
            intent = read_json(path / "intent.json") if (path / "intent.json").exists() else {}
            state = "ready_to_commit" if (path / "step.json").exists() else "interrupted"
            if intent.get("schema_version") != 2 and state != "ready_to_commit":
                state = "legacy_requires_explicit_import"
            pending.append({"transaction_id": path.name, "title": intent.get("title"), "state": state,
                            "manifest_snapshot": str(path / "scene_manifest.json"), "scene_dir": intent.get("scene_dir"),
                            "manifest_sha256": intent.get("manifest_sha256"), "requested_at": intent.get("requested_at")})
        return {"steps": len(records), "last_step": records[-1]["id"] if records else None, "pending": pending,
                "rsi_review": rsi_status(root, records),
                "gaps": read_gaps(root), "unstarted_preparations": sorted(p.name for p in (root / "pending").glob(".preparing-*"))}


def read_gaps(root):
    gaps = []
    for path in (root / "gaps").glob("*/gap.json"):
        gap = read_json(path)
        verify_files(path.parent, gap["files"])
        gaps.append(gap)
    return sorted(gaps, key=lambda item: (item["recorded_at"], item["transaction_id"]))


def select_pending(root, transaction):
    if transaction is not None:
        if not re.fullmatch(r"[A-Za-z0-9_-]+", transaction):
            raise ValueError("Invalid transaction ID")
        path = root / "pending" / transaction
        if not path.is_dir():
            raise FileNotFoundError(path)
        return path
    paths = pending_directories(root)
    if len(paths) != 1:
        raise ValueError("Select one pending transaction with --transaction; inspect scene-recorder status")
    return paths[0]


def mark_gap(root, transaction, reason):
    if not reason.strip():
        raise ValueError("A history gap needs an explicit reason")
    with recording_lock(root):
        _, records = load_steps(root)
        for gap in read_gaps(root):
            if gap["transaction_id"] == transaction:
                return {"status": "gap_recorded", "gap": gap}
        pending = select_pending(root, transaction)
        if (pending / "gap.json").exists():
            return archive_gap(root, pending)
        intent = read_json(pending / "intent.json") if (pending / "intent.json").exists() else {}
        write_json(pending / "gap.json", {"transaction_id": transaction, "reason": reason, "title": intent.get("title"),
                   "recorded_at": now(), "requested_at": intent.get("requested_at"),
                   "after_step": records[-1]["id"] if records else None, "manifest_sha256": intent.get("manifest_sha256"),
                   "files": file_hashes(pending)})
        return archive_gap(root, pending)


def archive_gap(root, pending):
    (root / "gaps").mkdir(exist_ok=True)
    sync_directory(root)
    sync_tree(pending)
    gap = read_json(pending / "gap.json")
    verify_files(pending, gap["files"])
    pending.rename(root / "gaps" / pending.name)
    sync_directory(root / "gaps")
    sync_directory(root / "pending")
    return {"status": "gap_recorded", "gap": gap}


def resume(root, socket_path=None, transaction=None, timeout=600):
    with recording_lock(root):
        _, records = load_steps(root)
        if transaction is not None:
            for record in records:
                if record.get("transaction_id") == transaction:
                    return {"status": "already_completed", "step": record["id"], "rsi_review": rsi_status(root, records)}
            for gap in read_gaps(root):
                if gap["transaction_id"] == transaction:
                    return {"status": "gap_recorded", "gap": gap}
        if transaction is None and not pending_directories(root):
            return {"status": "no_pending", "last_step": records[-1]["id"] if records else None,
                    "rsi_review": rsi_status(root, records)}
        pending = select_pending(root, transaction)
        if (pending / "gap.json").exists():
            return archive_gap(root, pending)
        if (pending / "step.json").exists():
            return commit_step(root, pending, records)
        intent = read_json(pending / "intent.json") if (pending / "intent.json").exists() else {}
        if intent.get("schema_version") != 2:
            raise ValueError("Legacy pending record lacks recovery metadata. Preserve it with mark-gap, then import verified captures explicitly")
        verify_files(pending, intent["snapshot_files"])
        if intent["previous_step_sha256"] != previous_hash(root, records):
            raise ValueError("Pending transaction belongs to a different history position")
        write_json(pending / "recovery.json", {"resumed_at": now(), "original_requested_at": intent["requested_at"],
                   "note": "Reuse completed captures; any new capture is labeled recovered_capture with its actual new time."})
        if intent["origin"] == "historical_import":
            return complete_step(root, pending, records)
        capture, ready = collect_attempts(root, pending, intent)
        if ready:
            return complete_step(root, pending, records)
        if socket_path is None:
            raise ValueError("A live worker is needed to finish this transaction; resume with --socket after restoring the saved version")
        status = request(socket_path, {"command": "status"}, timeout)
        # The serial worker has now drained an in-flight request. Its finished files may exist even if its reply was lost.
        capture, ready = collect_attempts(root, pending, intent)
        if ready:
            return complete_step(root, pending, records)
        if status["manifest_sha256"] != intent["manifest_sha256"]:
            before = read_json(pending / "before.json")
            if intent["scene_dir"] and not (pending / "update.json").exists() and worker_identity(status) == worker_identity(before):
                if digest(Path(intent["manifest_source"])) != intent["manifest_sha256"]:
                    raise ValueError("Requested manifest changed on disk; restore its frozen snapshot before resuming")
                write_json(pending / "update_sent.json", {"requested_at": now(), "recovery": "Original worker is still at its exact pre-update revision"})
                result = request(socket_path, {"command": "update", "scene_dir": intent["scene_dir"]}, timeout)
                write_json(pending / "update.json", result)
        status = checked_status(pending, socket_path, timeout)
        capture_live(root, pending, intent, socket_path, status, timeout, recovered=True, capture=capture)
        return complete_step(root, pending, records)


def export_timeline(root, output, view, seconds, movie_format, ffmpeg="ffmpeg"):
    if not 0.05 <= seconds <= 60:
        raise ValueError("seconds-per-step must be between 0.05 and 60")
    with recording_lock(root):
        config, records = load_steps(root)
        if not records:
            raise ValueError("Cannot export an empty recording")
        view = view or config["views"][0]
        if view not in config["views"]:
            raise ValueError(f"Unknown recording camera: {view}")
        output.mkdir(parents=True, exist_ok=False)
        (output / "movie_frames").mkdir()
        timeline = {"title": config["title"], "views": config["views"], "seconds_per_step": seconds, "steps": [],
                    "source_recording": str(root), "pending_transactions": [p.name for p in pending_directories(root)],
                    "gaps": read_gaps(root),
                    "note": "Actual fixed-camera step captures, not continuous motion or an acceptance result. Left PLY / right simulation."}
        for i, record in enumerate(records, 1):
            source = root / "steps" / record["id"]
            destination = output / "steps" / record["id"]
            destination.mkdir(parents=True)
            for name in ["scene_manifest.json", "step.json"]:
                shutil.copyfile(source / name, destination / name)
            for key in config["views"]:
                shutil.copyfile(source / "review" / f"{key}_pair.png", destination / f"{key}_pair.png")
            timeline["steps"].append({key: record.get(key) for key in ("id", "title", "note", "stage", "version", "detail", "origin",
                                                                  "recorded_at", "occurred_at", "changes", "checkpoint", "recovery")})
            with Image.open(destination / f"{view}_pair.png") as pair:
                frame = Image.new("RGB", (pair.width, pair.height + (48 if timeline["gaps"] else 24)), "white")
                frame.paste(pair, (0, 0))
                label = f"Step {i}/{len(records)} | Stage {record['stage']} | {record['origin']} | fixed camera | not acceptance"
                draw = ImageDraw.Draw(frame)
                draw.text((8, pair.height+5), label, fill="black")
                if timeline["gaps"]:
                    draw.text((8, pair.height+29), f"History gaps: {len(timeline['gaps'])}. See timeline for reasons.", fill="#8a3000")
                frame.save(output / "movie_frames" / f"frame_{i:06d}.png")
        movie_path = output / f"timelapse.{movie_format}"
        if movie_format == "webp":
            frames = []
            for path in sorted((output / "movie_frames").glob("*.png")):
                with Image.open(path) as image:
                    frames.append(image.copy())
            frames[0].save(movie_path, save_all=True, append_images=frames[1:], duration=round(seconds*1000), loop=0, lossless=True)
            for frame in frames:
                frame.close()
        else:
            subprocess.run([ffmpeg, "-nostdin", "-v", "error", "-n", "-framerate", str(1/seconds), "-i",
                            str(output / "movie_frames/frame_%06d.png"), "-vf", "fps=30,pad=ceil(iw/2)*2:ceil(ih/2)*2",
                            "-c:v", "libx264", "-crf", "18", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(movie_path)], check=True)
        timeline["movie"] = {"file": movie_path.name, "view": view, "sha256": digest(movie_path), "format": movie_format}
        write_json(output / "timeline.json", timeline)
        template = (Path(__file__).resolve().parent / "data/scene_timeline.html").read_text()
        data = json.dumps(timeline, ensure_ascii=False).replace("<", "\\u003c")
        (output / "index.html").write_text(template.replace("__TIMELINE_DATA__", data))
        return {"timeline": str(output / "index.html"), "movie": str(movie_path), "steps": len(records),
                "pending_transactions": timeline["pending_transactions"], "history_gaps": timeline["gaps"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    init = commands.add_parser("init", help="Freeze fixed diagnostic cameras and original PLY renders")
    init.add_argument("--cameras", type=Path, required=True)
    init.add_argument("--reference", type=Path, required=True)
    init.add_argument("--title", required=True)
    live = commands.add_parser("record", help="Record the loaded state; optionally update once first")
    live.add_argument("--socket", type=Path, required=True)
    live.add_argument("--scene-dir", type=Path, help="Update this version once, then record; no automatic retry")
    live.add_argument("--checkpoint", action="store_true", help="Also export a full USD package; costs disk and time")
    live.add_argument("--timeout", type=float, default=600)
    historical = commands.add_parser("import", help="Append an existing same-camera capture, explicitly labeled historical")
    historical.add_argument("--manifest", type=Path, required=True)
    historical.add_argument("--candidate", type=Path, required=True)
    for command in (live, historical):
        command.add_argument("--title", required=True)
        command.add_argument("--note", default="")
        command.add_argument("--detail", choices=["step", "fine"], default="step")
        command.add_argument("--artifact", type=Path, action="append", default=[], help="Snapshot an explicit builder/config/evidence file")
    status = commands.add_parser("status", help="Verify saved history and list interrupted recordings and explicit gaps")
    recover = commands.add_parser("resume", help="Finish an interrupted transaction without blindly replaying scene updates")
    recover.add_argument("--socket", type=Path, help="Only needed for incomplete captures or checkpoints")
    recover.add_argument("--transaction", help="Pending transaction ID; completed IDs are safe to repeat")
    recover.add_argument("--timeout", type=float, default=600)
    gap = commands.add_parser("mark-gap", help="Preserve an unrecoverable transaction and label its missing history explicitly")
    gap.add_argument("--transaction", required=True)
    gap.add_argument("--reason", required=True)
    export = commands.add_parser("export", help="Export an offline HTML timeline and a paired timelapse")
    export.add_argument("--output", type=Path, required=True)
    export.add_argument("--view", help="Fixed camera for the movie; HTML can switch among every recorded camera")
    export.add_argument("--seconds-per-step", type=float, default=1)
    export.add_argument("--format", choices=["webp", "mp4"], default="webp")
    export.add_argument("--ffmpeg", default="ffmpeg")
    for command in (init, live, historical, export, status, recover, gap):
        command.add_argument("--log", type=Path, required=True)
    args = parser.parse_args()
    root = args.log.resolve()
    if args.command == "init":
        initialize(root, args.cameras, args.reference, args.title)
        result = {"recording": str(root)}
    elif args.command == "record":
        result = record_live(root, args.socket, args.title, args.note, args.detail, args.scene_dir, args.checkpoint, args.artifact, args.timeout)
    elif args.command == "import":
        result = import_capture(root, args.manifest, args.candidate, args.title, args.note, args.detail, args.artifact)
    elif args.command == "status":
        result = recording_status(root)
    elif args.command == "resume":
        result = resume(root, args.socket, args.transaction, args.timeout)
    elif args.command == "mark-gap":
        result = mark_gap(root, args.transaction, args.reason)
    else:
        result = export_timeline(root, args.output.resolve(), args.view, args.seconds_per_step, args.format, args.ffmpeg)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
