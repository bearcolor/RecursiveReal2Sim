"""Require a fresh successful report: Kit can exit zero while closing on an error."""
import argparse
import json
from pathlib import Path
import subprocess
import sys


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("backend", choices=["isaac", "og"])
    parser.add_argument("--output", type=Path, default=Path("/workspace/container-smoke"))
    args, _ = parser.parse_known_args(argv)
    report = args.output / f"{args.backend}.json"
    report.unlink(missing_ok=True)
    proc = subprocess.run(["/isaac-sim/python.sh", str(Path(__file__).with_name("smoke.py")),
                           *(sys.argv[1:] if argv is None else argv)])
    if proc.returncode:
        return proc.returncode
    if not report.exists() or json.loads(report.read_text()).get("passed") is not True:
        print(f"Smoke test failed: no fresh successful report at {report}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
