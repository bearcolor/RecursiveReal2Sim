"""Run NVIDIA SimReady validation in a separate, explicitly selected environment."""

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
import sys


def run(request, python, output, timeout=600):
    output = Path(output).resolve()
    output.mkdir(parents=True, exist_ok=False)  # Official JSON appends: never reuse a report directory.
    request_path = output / "request.json"
    request_path.write_text(json.dumps(request, indent=2) + "\n")
    response_path = output / "result.json"
    worker = Path(__file__).with_name("_simready_official_worker.py")
    command = [str(python), "-I", str(worker), str(request_path), str(response_path)]
    env = os.environ.copy()
    for key in ("PYTHONPATH", "PYTHONHOME"):
        env.pop(key, None)
    started = datetime.now(timezone.utc).isoformat()
    with (output / "worker.log").open("w") as log:
        try:
            proc = subprocess.run(command, env=env, stdout=log, stderr=subprocess.STDOUT, timeout=timeout)
            code = proc.returncode
            result = json.loads(response_path.read_text()) if response_path.exists() else {
                "status": "error", "error": "Worker exited without a result"}
        except (OSError, subprocess.TimeoutExpired, ValueError) as exc:
            code = -1
            result = {"status": "error", "error": str(exc)}
    if code != 0 and result.get("status") in {"passed", "ready", "recorded"}:
        result.update(status="error", error="Worker did not complete successfully")
    result.update(schema_version=1, command=command, exit_code=code, started_utc=started,
                  completed_utc=datetime.now(timezone.utc).isoformat())
    response_path.write_text(json.dumps(result, indent=2) + "\n")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["doctor", "validate", "snapshot"])
    parser.add_argument("--python", default=os.environ.get("PLY_SCENE_SIMREADY_PYTHON"),
                        help="Dedicated validator Python (or PLY_SCENE_SIMREADY_PYTHON)")
    parser.add_argument("--output", type=Path, required=True, help="New, immutable report directory")
    parser.add_argument("--usd", type=Path)
    parser.add_argument("--manifest", type=Path, help="Bind scene manifest in snapshot mode")
    parser.add_argument("--profile")
    parser.add_argument("--profile-version")
    parser.add_argument("--require-feature", action="append", default=[])
    parser.add_argument("--timeout", type=float, default=600)
    args = parser.parse_args()
    if not args.python:
        parser.error("Set --python or PLY_SCENE_SIMREADY_PYTHON to the isolated environment")
    if args.mode != "doctor" and not args.usd:
        parser.error("--usd is required")
    if args.mode == "validate" and (not args.profile or not args.profile_version):
        parser.error("Validation requires an explicit --profile and --profile-version")
    request = {"mode": args.mode, "profile": args.profile, "profile_version": args.profile_version,
               "require_features": args.require_feature}
    for key in ("usd", "manifest"):
        value = getattr(args, key)
        if value:
            request[key] = str(value.resolve())
    result = run(request, args.python, args.output, args.timeout)
    print(json.dumps({"status": result["status"], "report": str(args.output.resolve() / "result.json")}))
    return 0 if result["status"] in {"ready", "recorded", "passed"} else 1


if __name__ == "__main__":
    sys.exit(main())
