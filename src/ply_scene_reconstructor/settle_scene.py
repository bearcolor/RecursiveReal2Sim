"""Preview bounded gravity settling, restore the whole scene, and save proposed poses for explicit manifest updates."""

import argparse
from copy import deepcopy
import hashlib
import json
from pathlib import Path

import numpy as np

from .check_scene_placement import capture_collision_snapshot, check_snapshot


DEFAULTS = {"max_seconds": 3., "stable_seconds": .4, "min_seconds": .5, "linear_speed_m_s": .01,
            "angular_speed_rad_s": .02, "penetration_tolerance_m": .003}


def validate_query(query):
    if query["schema_version"] != 1 or not query["objects"]:
        raise ValueError("Expected schema 1 and a nonempty list of selected objects")
    settings = dict(DEFAULTS, **query.get("settings", {}))
    if set(settings) != set(DEFAULTS) or not all(np.isfinite(v) and v > 0 for v in settings.values()):
        raise ValueError("Unknown setting or nonpositive/nonfinite settling limit")
    if not settings["stable_seconds"] <= settings["max_seconds"] <= 30 or settings["min_seconds"] > settings["max_seconds"]:
        raise ValueError("Require stable/min duration <= maximum duration <= 30 seconds")
    ids = [entry["id"] for entry in query["objects"]]
    if len(set(ids)) != len(ids):
        raise ValueError("Selected object IDs must be unique")
    for entry in query["objects"]:
        if entry["support_id"] == entry["id"]:
            raise ValueError("An object cannot support itself")
        for key in ("max_drop_m", "max_horizontal_m", "max_rotation_deg"):
            if not np.isfinite(entry[key]) or entry[key] <= 0:
                raise ValueError(f"Specify a positive {key} for {entry['id']}")
    return settings


def pose_change(before, after):
    delta = np.asarray(after["position"]) - before["position"]
    a, b = np.asarray(before["orientation_xyzw"]), np.asarray(after["orientation_xyzw"])
    cosine = min(1., abs(float(np.dot(a, b) / (np.linalg.norm(a) * np.linalg.norm(b)))))
    return {"translation_world_m": delta.tolist(), "drop_m": float(-delta[2]),
            "horizontal_m": float(np.linalg.norm(delta[:2])), "rotation_deg": float(np.degrees(2 * np.arccos(cosine)))}


def within_limits(change, spec):
    return abs(change["drop_m"]) <= spec["max_drop_m"] and change["horizontal_m"] <= spec["max_horizontal_m"] and \
        change["rotation_deg"] <= spec["max_rotation_deg"]


def supported(report, object_id, support_id):
    for pair in report["pairs"]:
        if set(pair["objects"]) == {object_id, support_id} and pair["status"] == "within_tolerance":
            sign = 1 if pair["objects"][0] == object_id else -1
            if any(sign * contact["move_first_out_direction"][2] >= .5 for contact in pair["contacts"]):
                return True
    return False


def state_of(obj):
    position, orientation = obj.get_position_orientation()
    return {"position": position.tolist(), "orientation_xyzw": orientation.tolist(),
            "joints": {name: float(joint.get_state()[0][0]) for name, joint in obj.joints.items()}}


def settle(env, query, output, source):
    import omnigibson as og
    from omnigibson.prims.rigid_dynamic_prim import RigidDynamicPrim
    from pxr import PhysxSchema, UsdPhysics

    settings = validate_query(query)
    lookup = {obj.name: obj for obj in env.scene.objects}
    selected = [lookup[entry["id"]] for entry in query["objects"]]
    selected_ids = {obj.name for obj in selected}
    for entry, obj in zip(query["objects"], selected):
        support = lookup[entry["support_id"]]
        if obj.fixed_base or obj.kinematic_only or obj.n_dof:
            raise ValueError(f"{obj.name}: settling requires an unanchored, non-articulated dynamic rigid prop")
        if support.name not in selected_ids and not (support.fixed_base or support.kinematic_only):
            raise ValueError(f"{support.name}: a dynamic support must also be included in the proposed pose update")
        for link in obj.links.values():
            if not isinstance(link, RigidDynamicPrim) or not UsdPhysics.RigidBodyAPI(link.prim).GetRigidBodyEnabledAttr().Get():
                raise ValueError(f"{link.prim_path}: expected enabled dynamic rigid body")
            if PhysxSchema.PhysxRigidBodyAPI(link.prim).GetDisableGravityAttr().Get():
                raise ValueError(f"{link.prim_path}: gravity is disabled")
    scenes = [UsdPhysics.Scene(p) for p in og.sim.stage.Traverse() if p.IsA(UsdPhysics.Scene)]
    if not scenes or any(s.GetGravityDirectionAttr().Get()[2] >= 0 or s.GetGravityMagnitudeAttr().Get() <= 0 for s in scenes):
        raise ValueError("Settling requires downward gravity")
    output = Path(output)
    output.mkdir(parents=True, exist_ok=False)
    (output / "query.json").write_text(json.dumps(query, indent=2) + "\n")
    before_geometry = capture_collision_snapshot(env, source)
    before_check = check_snapshot(before_geometry, settings["penetration_tolerance_m"], query.get("exclusions", []))
    before = {obj.name: state_of(obj) for obj in env.scene.objects}
    (output / "before_geometry.json").write_text(json.dumps(before_geometry, indent=2) + "\n")
    (output / "before_check.json").write_text(json.dumps(before_check, indent=2) + "\n")
    report = {"schema_version": 1, "source": source, "settings": settings, "before": before, "physics_stepped": False,
              "scene_restored": True, "settling_pass": False, "full_scene_physics_pass": False,
              "simready_admission": "not_inferred_from_settling", "trace": [],
              "limitations": ["All dynamic bodies advance during preview; the whole scene is restored afterward.",
                              "Support is a geometric collision-proxy contact check, not a measured load/contact-force test.",
                              "Passing only covers selected rigid props under the supplied limits; review paired images before adopting poses."]}
    if not before_check["collision_proxy_check_pass"]:
        report["reason"] = "initial_penetration_or_incomplete_collision_coverage"
    else:
        state = deepcopy(og.sim.dump_state(serialized=False))
        dt = og.sim.get_physics_dt()
        report["physics_dt_s"] = dt
        stable_time = 0.
        # Preview is a transaction: restoration is required even when physics or evidence capture raises.
        try:
            for step in range(int(np.ceil(settings["max_seconds"] / dt))):
                og.sim.step_physics()
                quiet, valid = True, True
                changes = {}
                for spec, obj in zip(query["objects"], selected):
                    changes[obj.name] = pose_change(before[obj.name], state_of(obj))
                    valid &= within_limits(changes[obj.name], spec)
                    linear = max(float(link.get_linear_velocity().norm()) for link in obj.links.values())
                    angular = max(float(link.get_angular_velocity().norm()) for link in obj.links.values())
                    changes[obj.name].update(max_linear_speed_m_s=linear, max_angular_speed_rad_s=angular)
                    quiet &= linear <= settings["linear_speed_m_s"] and angular <= settings["angular_speed_rad_s"]
                stable_time = stable_time + dt if quiet else 0.
                elapsed = (step + 1) * dt
                report["trace"].append({"time_s": elapsed, "quiet": quiet, "within_limits": bool(valid), "changes": changes})
                if not valid or (elapsed >= settings["min_seconds"] and stable_time >= settings["stable_seconds"]):
                    break
            report.update(physics_stepped=True, elapsed_simulation_s=elapsed, final_stable_seconds=stable_time,
                          after={obj.name: state_of(obj) for obj in env.scene.objects})
            final_geometry = capture_collision_snapshot(env, source)
            final_check = check_snapshot(final_geometry, settings["penetration_tolerance_m"], query.get("exclusions", []))
            checks = {spec["id"]: {"within_limits": within_limits(pose_change(before[spec["id"]], report["after"][spec["id"]]), spec),
                                    "expected_support_contact": supported(final_check, spec["id"], spec["support_id"])}
                      for spec in query["objects"]}
            unselected_motion = {}
            for name in before.keys() - selected_ids:
                change = pose_change(before[name], report["after"][name])
                if np.linalg.norm(change["translation_world_m"]) > .003 or change["rotation_deg"] > .1 or any(
                        abs(v - report["after"][name]["joints"][key]) > 1e-5 for key, v in before[name]["joints"].items()):
                    unselected_motion[name] = change
            report["unselected_motion"] = unselected_motion
            report.update(objects=checks, settling_pass=bool(valid and stable_time >= settings["stable_seconds"] and
                          elapsed >= settings["min_seconds"] and final_check["collision_proxy_check_pass"] and
                          not unselected_motion and all(all(check.values()) for check in checks.values())))
            (output / "after_geometry.json").write_text(json.dumps(final_geometry, indent=2) + "\n")
            (output / "after_check.json").write_text(json.dumps(final_check, indent=2) + "\n")
            (output / "proposed_poses.json").write_text(json.dumps({"adopted": False, "settling_pass": report["settling_pass"],
                "pose_convention": "object root world position, xyzw quaternion; not bbox center", "objects": {
                    obj.name: report["after"][obj.name] for obj in selected}}, indent=2) + "\n")
        finally:
            og.sim.load_state(state, serialized=False)
        restored = {obj.name: state_of(obj) for obj in env.scene.objects}
        if any(np.linalg.norm(pose_change(before[name], restored[name])["translation_world_m"]) > 1e-5 or
               pose_change(before[name], restored[name])["rotation_deg"] > .1 or
               any(abs(v - restored[name]["joints"][key]) > 1e-5 for key, v in before[name]["joints"].items()) for name in before):
            raise RuntimeError("Settling preview failed to restore scene poses/joints; stop using this worker")
    report["tool_sha256"] = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    report["collision_tool_sha256"] = hashlib.sha256(Path(__file__).with_name("check_scene_placement.py").read_bytes()).hexdigest()
    report["query_sha256"] = hashlib.sha256((output / "query.json").read_bytes()).hexdigest()
    report["evidence_sha256"] = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in output.glob("*.json")}
    (output / "report.json").write_text(json.dumps(report, indent=2) + "\n")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--socket", type=Path, required=True)
    parser.add_argument("--query", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    query = json.loads(args.query.read_text())
    validate_query(query)
    from .og_scene_service import request
    result = request(args.socket, {"command": "settle_preview", "query": query, "output": str(args.output.resolve())})
    print(json.dumps({"settling_pass": result["settling_pass"], "scene_restored": result["scene_restored"],
                      "report": str(args.output / "report.json")}))
    raise SystemExit(0 if result["settling_pass"] else 1)


if __name__ == "__main__":
    main()
