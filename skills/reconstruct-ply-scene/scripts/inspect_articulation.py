# /// script
# requires-python = ">=3.10"
# dependencies = ["usd-core"]
# ///
"""Extract USD joint frames, axes, limits, drives, and link transforms for design and review."""

import argparse
import json
import math
from pathlib import Path

from pxr import Usd, UsdGeom, UsdPhysics


def scalar_or_vector(value):
    if isinstance(value, float) and not math.isfinite(value):
        return str(value)
    if value is None or isinstance(value, (str, bool, int, float)):
        return value
    if hasattr(value, "GetReal"):
        value = [float(value.GetReal()), *map(float, value.GetImaginary())]
    return [scalar_or_vector(item) for item in value]


def joint_details(stage):
    joints = []
    cache = UsdGeom.XformCache()
    for prim in stage.Traverse():
        if not prim.IsA(UsdPhysics.Joint):
            continue
        attributes = {a.GetName(): scalar_or_vector(a.Get()) for a in prim.GetAttributes()
                      if a.GetName().startswith(("physics:", "drive:", "physxJoint:")) and a.HasAuthoredValueOpinion()}
        bodies = {r.GetName(): list(map(str, r.GetTargets())) for r in prim.GetRelationships()
                  if r.GetName() in ("physics:body0", "physics:body1")}
        transforms = {}
        for paths in bodies.values():
            for path in paths:
                link = stage.GetPrimAtPath(path)
                if not link:
                    raise ValueError(f"Joint {prim.GetPath()} references missing link {path}")
                transforms[path] = [list(row) for row in cache.GetLocalToWorldTransform(link)]
        joints.append({"path": str(prim.GetPath()), "type": prim.GetTypeName(), "bodies": bodies,
                       "attributes": attributes, "link_world_transforms_usd_row_vectors": transforms})
    return joints


def inspect(stage):
    joints = joint_details(stage)
    return {"up_axis": UsdGeom.GetStageUpAxis(stage), "meters_per_unit": UsdGeom.GetStageMetersPerUnit(stage),
            "joint_units": "USD revolute limits: degrees; prismatic limits: stage units; quaternions: wxyz",
            "joint_count": len(joints),
            "movable_joint_count": sum(j["type"] in ("PhysicsRevoluteJoint", "PhysicsPrismaticJoint") for j in joints),
            "joints": joints, "validation": "Structural inspection only; physical articulation must be tested in OmniGibson."}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--usd", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        raise FileExistsError(args.output)
    report = inspect(Usd.Stage.Open(str(args.usd.resolve())))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
