"""Verify the complete bundled input snapshot without simulator dependencies."""
import argparse
import hashlib
import json
from pathlib import Path


def verify(root):
    root = Path(root).resolve()
    manifest = json.loads((root / "bundle_manifest.json").read_text())
    if manifest.get("schema_version") != 1:
        raise ValueError("Unsupported input manifest version")
    expected = {}
    for item in manifest["files"]:
        relative = Path(item["path"])
        if relative.is_absolute() or ".." in relative.parts or not relative.parts:
            raise ValueError(f"Unsafe manifest path: {relative}")
        name = relative.as_posix()
        if name in expected or name == "bundle_manifest.json":
            raise ValueError(f"Duplicate or reserved manifest path: {name}")
        expected[name] = item
    actual = {}
    for path in root.rglob("*"):
        if path.is_symlink():
            raise ValueError(f"Unexpected symlink: {path.relative_to(root)}")
        if path.is_file() and path != root / "bundle_manifest.json":
            actual[path.relative_to(root).as_posix()] = path
    if expected.keys() != actual.keys():
        raise ValueError(f"Input file inventory differs: missing={sorted(expected.keys() - actual.keys())}, "
                         f"extra={sorted(actual.keys() - expected.keys())}")
    for name, path in actual.items():
        if path.stat().st_size != expected[name]["bytes"]:
            raise ValueError(f"Size mismatch: {name}")
        with path.open("rb") as source:
            digest = hashlib.file_digest(source, "sha256").hexdigest()
        if digest != expected[name]["sha256"]:
            raise ValueError(f"SHA256 mismatch: {name}")
    return {"passed": True, "file_count": len(actual),
            "total_bytes": sum(item["bytes"] for item in expected.values()),
            "modules": manifest["modules"], "reference_ply": manifest["reference_ply"]}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", nargs="?", default="/opt/ply-inputs")
    print(json.dumps(verify(parser.parse_args().root), indent=2))
