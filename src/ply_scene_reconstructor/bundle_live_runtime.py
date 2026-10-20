"""Bundle the checked live driver into a new standalone scene candidate."""
from pathlib import Path
import hashlib
import json
import shutil


def bundle_live_runtime(package, cameras):
    """Preserve the native loader; create a portable, autoplay entrypoint.

    Call this on a new candidate, never on a previously published version.
    Refuse to overwrite an earlier bundle so its evidence remains reproducible.
    """
    package, cameras = Path(package), Path(cameras)
    data = json.loads(cameras.read_text())
    if not data.get("views"):
        raise ValueError("At least one saved camera is required")
    if not (package / "scene.usdc").is_file():
        raise FileNotFoundError(package / "scene.usdc")
    destination = package / "runtime_live"
    launcher = package / "launch_scene.py"
    if destination.exists() or launcher.exists():
        raise FileExistsError("A live runtime bundle already exists")
    source = Path(__file__).parent
    module = destination / "ply_scene_reconstructor"
    module.mkdir(parents=True)
    (module / "__init__.py").write_text('"""Standalone live scene runtime."""\n')
    for name in ("live_physics_scene.py", "native_live_room.py", "native_support_snapshot.py",
                 "native_scene_state.py"):
        shutil.copy2(source / name, module / name)
    shutil.copytree(source / "data/live_physics", module / "data/live_physics",
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    (destination / "cameras.json").write_text(json.dumps(data, indent=2) + "\n")
    launcher.write_text('''"""Open this scene with gravity and live physics enabled by default."""
from pathlib import Path
from datetime import datetime, timezone
import hashlib
import json
import sys

package = Path(__file__).resolve().parent
sys.path.insert(0, str(package / "runtime_live"))
from ply_scene_reconstructor.live_physics_scene import main
stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S_%fZ")
options = sys.argv[1:]
diagnostic = "--diagnostic-unsettled" in options
options = [x for x in options if x != "--diagnostic-unsettled"]
state_options = []
if not diagnostic and not any(x in options for x in ["--help", "-h"]):
    state = package / "settled_state"
    approval = state / "acceptance.json"
    if not approval.is_file():
        raise RuntimeError("Final delivery requires a saved settled state and fresh-load acceptance. "
                           "Use --diagnostic-unsettled only for an explicitly unfinished diagnostic.")
    accepted = json.loads(approval.read_text())
    digest = lambda p: hashlib.sha256(p.read_bytes()).hexdigest()
    if (accepted.get("settled_delivery_pass") is not True
        or accepted.get("scene_sha256") != digest(package / "scene.usdc")
        or accepted.get("state_sha256") != digest(state / "state.npz")):
        raise RuntimeError("Settled delivery acceptance is missing, failed or stale")
    for name in ["support_report", "stability_report", "fresh_reload_report"]:
        evidence = accepted[name]
        if digest(state / evidence["file"]) != evidence["sha256"]:
            raise RuntimeError("Settled delivery evidence changed: " + name)
    if any(x.split("=", 1)[0] in ["--initial-state", "--package", "--helpers"] for x in options):
        raise ValueError("The official entrypoint uses its accepted package, state and runtime")
    state_options = ["--initial-state", str(state)]
main(["--package", str(package),
      "--cameras", str(package / "runtime_live/cameras.json"),
      "--output", str(package.parent / "live_runs" / stamp), *state_options, *options])
''')
    files = [launcher, *sorted(p for p in destination.rglob("*") if p.is_file())]
    manifest = {
        "entrypoint": "launch_scene.py",
        "autoplay": True,
        "settled_state_required_for_official_entry": True,
        "physics_required_for_video": True,
        "source_scene_sha256": hashlib.sha256((package / "scene.usdc").read_bytes()).hexdigest(),
        "original_loader_preserved": (package / "run_scene.py").exists(),
        "files": {str(p.relative_to(package)): hashlib.sha256(p.read_bytes()).hexdigest()
                  for p in files},
        "validation": "Bundle created; live reload and support validation still required.",
    }
    (package / "live_runtime_bundle.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest
