"""Isolated NVIDIA adapter. Run with the dedicated validator Python, never Kit Python."""

import hashlib
from importlib import metadata
import json
from pathlib import Path
import subprocess
import sys


def sha256(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def snapshot(usd, manifest=None):
    from pxr import UsdUtils

    usd = Path(usd).resolve(strict=True)
    layers, assets, unresolved = UsdUtils.ComputeAllDependencies(str(usd))
    files = {usd}
    for layer in layers:
        if layer.realPath:
            files.add(Path(layer.realPath).resolve())
    files.update(Path(asset).resolve() for asset in assets)
    # Official validators also consume provenance/validation sidecars.
    for path in list(files):
        sidecar = path.parent / ".simready"
        if sidecar.is_dir():
            files.update(p.resolve() for p in sidecar.rglob("*") if p.is_file())
    if manifest:
        files.add(Path(manifest).resolve(strict=True))
    missing = sorted(set(map(str, unresolved)) | {str(p) for p in files if not p.is_file()})
    records = [{"path": str(p), "sha256": sha256(p)} for p in sorted(files) if p.is_file()]
    identity = {"files": records, "unresolved": missing}
    fingerprint = hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()
    return {"usd": str(usd), "manifest": str(Path(manifest).resolve()) if manifest else None,
            **identity, "fingerprint": fingerprint, "closure_complete": not missing}


def versions():
    names = ["simready-validate", "simready-foundation-tier-core", "usd-validation-nvidia",
             "usd-profiles-nvidia", "usd-core", "physx-usd-schemas", "MaterialX", "pillow", "numpy",
             "simready-benchmark", "simready-benchmark-engine-kit"]
    result = {}
    for name in names:
        try:
            result[name] = metadata.version(name)
        except metadata.PackageNotFoundError:
            result[name] = None
    return result


def execute(request, output):
    mode = request["mode"]
    if mode == "snapshot":
        return {"status": "recorded", "artifact": snapshot(request["usd"], request.get("manifest"))}

    import simready.validate as sv
    sv.initialize(rules_and_requirements_paths=[], features_paths=[], profiles_paths=[])
    try:
        if mode == "doctor":
            cli = Path(sys.executable).parent / "simready-benchmark"
            discovery = subprocess.run([str(cli), "--list-tests"], capture_output=True, text=True, timeout=60)
            configuration = subprocess.run([str(cli), "--show-config"], capture_output=True, text=True, timeout=60)
            return {"status": "ready" if discovery.returncode == 0 else "error",
                    "versions": versions(), "profiles": sv.get_available_profiles(),
                    "benchmark_discovery": {"exit_code": discovery.returncode,
                                            "stdout": discovery.stdout, "stderr": discovery.stderr},
                    "benchmark_configuration": {"exit_code": configuration.returncode,
                                                "stdout": configuration.stdout, "stderr": configuration.stderr},
                    "benchmark_runtime_readiness": "not_validated",
                    "runtime_tests_executed": False}

        before = snapshot(request["usd"])
        config = sv.AssetValidationConfig(asset_path=before["usd"], profile_id=request["profile"],
                                         profile_version=request["profile_version"])
        raw = output / "nvidia.json"
        result = sv.validate_asset_list([config], report_file_path=str(raw))[0]
        if result is None:
            raise RuntimeError("NVIDIA returned no validation result; inspect worker.log and the registered profiles")
        features = result.features_summary
        # Delegate optional/mandatory semantics to NVIDIA, not a local imitation.
        profile_pass = sv.features_summary_passed(features)
        required = request.get("require_features", [])
        required_pass = all(features.get(key, {}).get("passed") is True for key in required)
        after = snapshot(request["usd"])
        unchanged = before == after
        passed = profile_pass and required_pass and before["closure_complete"] and unchanged
        return {"status": "passed" if passed else "failed", "scope": "asset",
                "versions": versions(), "artifact": before, "input_unchanged": unchanged,
                "profile": result.profile_id, "profile_version": result.profile_version,
                "official_profile_pass": profile_pass, "required_features": required,
                "required_features_pass": required_pass, "features_summary": features,
                "raw_report": {"path": str(raw), "sha256": sha256(raw)},
                "full_scene_simready_pass": False, "runtime_tests_executed": False}
    finally:
        sv.destroy()


if __name__ == "__main__":
    request_path, response_path = map(Path, sys.argv[1:])
    try:
        result = execute(json.loads(request_path.read_text()), response_path.parent)
    except Exception as exc:
        import traceback
        traceback.print_exc()
        result = {"status": "error", "error": f"{type(exc).__name__}: {exc}"}
    response_path.write_text(json.dumps(result, indent=2, default=str) + "\n")
    sys.exit(0 if result["status"] in {"ready", "recorded", "passed"} else 1)
