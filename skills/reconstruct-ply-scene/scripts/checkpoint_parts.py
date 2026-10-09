"""Losslessly split or restore a checkpoint with per-part and whole-file SHA-256 verification."""

import argparse
import hashlib
import json
from pathlib import Path

BLOCK_BYTES = 8 * 1024 * 1024


def pack(source, output, part_bytes=1_000_000_000):
    if part_bytes < 1:
        raise ValueError("part_bytes must be positive")
    output.mkdir(parents=True, exist_ok=False)
    parts, total_hash = [], hashlib.sha256()
    with source.open("rb") as stream:
        remaining = source.stat().st_size
        while remaining:
            filename = f"{source.name}.part-{len(parts):03d}"
            size = min(part_bytes, remaining)
            part_hash, written = hashlib.sha256(), 0
            with (output / filename).open("xb") as target:
                while written < size:
                    data = stream.read(min(BLOCK_BYTES, size - written))
                    if not data:
                        raise ValueError("Checkpoint changed while splitting")
                    target.write(data)
                    part_hash.update(data)
                    total_hash.update(data)
                    written += len(data)
            parts.append({"file": filename, "size": size, "sha256": part_hash.hexdigest()})
            remaining -= size
    manifest = {"file": source.name, "size": sum(p["size"] for p in parts), "sha256": total_hash.hexdigest(), "parts": parts}
    (output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


def restore(manifest_path, output):
    manifest = json.loads(manifest_path.read_text())
    if output.exists():
        raise FileExistsError(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_name(output.name + ".partial")
    total_hash, size = hashlib.sha256(), 0
    with temporary.open("xb") as target:
        for part in manifest["parts"]:
            path = manifest_path.parent / part["file"]
            if path.stat().st_size != part["size"]:
                raise ValueError(f"Wrong part size; run git lfs pull before restoring: {path}")
            part_hash = hashlib.sha256()
            with path.open("rb") as source:
                while data := source.read(BLOCK_BYTES):
                    target.write(data)
                    part_hash.update(data)
                    total_hash.update(data)
                    size += len(data)
            if part_hash.hexdigest() != part["sha256"]:
                raise ValueError(f"Checkpoint part checksum mismatch: {path}")
    if size != manifest["size"] or total_hash.hexdigest() != manifest["sha256"]:
        raise ValueError("Restored checkpoint checksum mismatch")
    temporary.rename(output)
    return {"file": str(output), "size": size, "sha256": total_hash.hexdigest()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    split = commands.add_parser("pack")
    split.add_argument("--checkpoint", type=Path, required=True)
    split.add_argument("--output", type=Path, required=True)
    split.add_argument("--part-bytes", type=int, default=1_000_000_000)
    join = commands.add_parser("restore")
    join.add_argument("--manifest", type=Path, required=True)
    join.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = pack(args.checkpoint, args.output, args.part_bytes) if args.command == "pack" else restore(args.manifest, args.output)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
