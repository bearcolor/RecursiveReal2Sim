"""Record meaningful scene-building steps and export a fixed-camera paired timelapse."""

import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
import fcntl
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
from types import SimpleNamespace
import uuid

from PIL import Image, ImageDraw

from .make_review_pairs import make_pairs
from .og_scene_service import request


def read_json(path):
    return json.loads(path.read_text())


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n")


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
    entries = manifest.get("objects", []) + manifest.get("visual_prototypes", [])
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
                          if key not in {"objects", "visual_prototypes"}
                          and (key not in before or key not in after or before[key] != after[key]))
    result = {"added": sorted(new.keys() - old.keys()), "removed": sorted(old.keys() - new.keys()),
              "changed": changed, "scene_fields": scene_fields}
    if detail == "fine":
        result["values"] = {key: {field: {"before": old[key].get(field), "after": new[key].get(field)} for field in fields}
                            for key, fields in changed.items()}
    return result


def worker_identity(info):
    return {key: info[key] for key in ("session_id", "revision", "manifest_sha256")}


def complete_step(root, pending, records, manifest_path, title, note, detail, origin, occurred_at, source, artifacts):
    if not title.strip():
        raise ValueError("A recording step needs a meaningful title")
    manifest_bytes = manifest_path.read_bytes()
    manifest_hash = hashlib.sha256(manifest_bytes).hexdigest()
    info = read_json(pending / "candidate/render_info.json")
    if info["manifest_sha256"] != manifest_hash:
        raise ValueError("Capture does not match the supplied manifest hash; do not record an unrendered version")
    manifest = json.loads(manifest_bytes)
    objects(manifest)
    (pending / "scene_manifest.json").write_bytes(manifest_bytes)
    snapshots = []
    (pending / "artifacts").mkdir()
    for i, path in enumerate(artifacts):
        filename = f"{i:03d}_{path.name}"
        shutil.copyfile(path, pending / "artifacts" / filename)
        snapshots.append({"source": str(path.resolve()), "snapshot": f"artifacts/{filename}"})
    previous = read_json(root / "steps" / records[-1]["id"] / "scene_manifest.json") if records else {}
    step_id = f"{len(records)+1:06d}"
    target = root / "steps" / step_id
    make_pairs(SimpleNamespace(cameras=root / "cameras.json", reference=root / "reference", candidate=pending / "candidate",
                               output=pending / "review"))
    review_path = pending / "review/review_manifest.json"
    review = read_json(review_path)
    review["candidate"] = str(target / "candidate")
    write_json(review_path, review)
    record = {"schema_version": 1, "id": step_id, "title": title, "note": note, "detail": detail, "origin": origin,
              "recorded_at": now(), "occurred_at": occurred_at, "version": manifest.get("version"),
              "stage": manifest.get("current_stage"), "manifest_sha256": manifest_hash,
              "changes": manifest_changes(previous, manifest, detail), "source": source, "artifacts": snapshots,
              "capture": info, "checkpoint": "checkpoint/scene.usd" if (pending / "checkpoint/scene.usd").exists() else None,
              "recording_sha256": digest(root / "recording.json"),
              "previous_step_sha256": digest(root / "steps" / records[-1]["id"] / "step.json") if records else None,
              "files": file_hashes(pending), "acceptance": "not_evaluated",
              "reproduction": "Manifest and explicit artifacts are snapshots; referenced asset dependencies are not automatically archived."}
    write_json(pending / "step.json", record)
    pending.rename(target)
    return {"step": step_id, "directory": str(target), "changes": record["changes"], "checkpoint": record["checkpoint"]}


def record_live(root, socket_path, title, note="", detail="step", scene_dir=None, checkpoint=False, artifacts=(), timeout=600):
    if not title.strip():
        raise ValueError("A recording step needs a meaningful title")
    with recording_lock(root):
        _, records = load_steps(root)
        pending = root / "pending" / uuid.uuid4().hex
        pending.mkdir()
        write_json(pending / "intent.json", {"title": title, "requested_at": now(), "scene_dir": str(scene_dir) if scene_dir else None,
                   "note": "An incomplete transaction may already have updated the scene. Inspect worker status; never blindly repeat it."})
        # Keep receipts even if capture fails after a successful update.
        before = request(socket_path, {"command": "status"}, timeout)
        write_json(pending / "before.json", before)
        if scene_dir is not None:
            updated = request(socket_path, {"command": "update", "scene_dir": str(scene_dir.resolve())}, timeout)
            write_json(pending / "update.json", updated)
        status = request(socket_path, {"command": "status"}, timeout)
        manifest = Path(status["manifest_path"])
        if digest(manifest) != status["manifest_sha256"]:
            raise ValueError("Disk manifest differs from the loaded scene")
        # This is the builder file on disk at record time, not proof of the worker's already imported source bytes.
        builder_path = Path(status["scene_builder"])
        captured_at = now()
        shutil.copyfile(manifest, pending / "loaded_manifest.json")
        info = request(socket_path, {"command": "render", "cameras": str(root / "cameras.json"),
                                    "output": str(pending / "candidate")}, timeout)
        if worker_identity(info) != worker_identity(status):
            raise ValueError("Scene changed between status and capture; step remains pending")
        if checkpoint:
            exported = request(socket_path, {"command": "export", "output": str(pending / "checkpoint")}, timeout)
            write_json(pending / "export.json", exported)
            if worker_identity(exported) != worker_identity(status):
                raise ValueError("Scene changed between capture and checkpoint export")
        if worker_identity(request(socket_path, {"command": "status"}, timeout)) != worker_identity(status):
            raise ValueError("Scene changed during recording; step remains pending")
        return complete_step(root, pending, records, pending / "loaded_manifest.json", title, note, detail, "live", captured_at,
                             {"manifest": str(manifest), "worker": worker_identity(status),
                              "builder_snapshot": "Source file at record time; already imported worker code is not independently hashed."},
                             [builder_path, *artifacts])


def import_capture(root, manifest, candidate, title, note="", detail="step", artifacts=()):
    with recording_lock(root):
        _, records = load_steps(root)
        pending = root / "pending" / uuid.uuid4().hex
        pending.mkdir()
        copy_capture(candidate, pending / "candidate", root / "cameras.json")
        return complete_step(root, pending, records, manifest, title, note, detail, "historical_import", None,
                             {"manifest": str(manifest.resolve()), "candidate": str(candidate.resolve()),
                              "time_note": "Original wall-clock step time is unknown; import order is not a measured duration."}, artifacts)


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
                    "source_recording": str(root), "pending_transactions": sorted(p.name for p in (root / "pending").iterdir()),
                    "note": "Actual fixed-camera step captures, not continuous motion or an acceptance result. Left PLY / right simulation."}
        for i, record in enumerate(records, 1):
            source = root / "steps" / record["id"]
            destination = output / "steps" / record["id"]
            destination.mkdir(parents=True)
            for name in ["scene_manifest.json", "step.json"]:
                shutil.copyfile(source / name, destination / name)
            for key in config["views"]:
                shutil.copyfile(source / "review" / f"{key}_pair.png", destination / f"{key}_pair.png")
            timeline["steps"].append({key: record[key] for key in ("id", "title", "note", "stage", "version", "detail", "origin",
                                                                  "recorded_at", "occurred_at", "changes", "checkpoint")})
            with Image.open(destination / f"{view}_pair.png") as pair:
                frame = Image.new("RGB", (pair.width, pair.height + 24), "white")
                frame.paste(pair, (0, 0))
                label = f"Step {i}/{len(records)} | Stage {record['stage']} | {record['origin']} | fixed camera | not acceptance"
                ImageDraw.Draw(frame).text((8, pair.height+5), label, fill="black")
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
                "pending_transactions": timeline["pending_transactions"]}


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
    export = commands.add_parser("export", help="Export an offline HTML timeline and a paired timelapse")
    export.add_argument("--output", type=Path, required=True)
    export.add_argument("--view", help="Fixed camera for the movie; HTML can switch among every recorded camera")
    export.add_argument("--seconds-per-step", type=float, default=1)
    export.add_argument("--format", choices=["webp", "mp4"], default="webp")
    export.add_argument("--ffmpeg", default="ffmpeg")
    for command in (init, live, historical, export):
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
    else:
        result = export_timeline(root, args.output.resolve(), args.view, args.seconds_per_step, args.format, args.ffmpeg)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
