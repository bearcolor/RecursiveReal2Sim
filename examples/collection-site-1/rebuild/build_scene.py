"""Load the independent reconstruction; COLLECTION_SITE_REBUILD_DIR selects a generated version."""

import json
import math
import os
from pathlib import Path
import sys

import torch
import omnigibson as og
from omnigibson.macros import gm

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "skills/reconstruct-ply-scene/scripts"))


def build_scene():
    model = Path(os.environ["COLLECTION_SITE_REBUILD_DIR"])
    manifest = json.loads((model / "scene_manifest.json").read_text())
    gm.USE_GPU_DYNAMICS = True
    gm.RENDER_VIEWER_CAMERA = True
    gm.ENABLE_OBJECT_STATES = False
    gm.ENABLE_TRANSITION_RULES = False
    gm.ENABLE_FLATCACHE = True
    if og.app is None:
        og.launch()
    from admit_scene import preflight
    admitted = preflight(model / "scene_manifest.json")
    objects = [{"type": "USDObject", "name": "architecture", "usd_path": admitted["architecture"]["usd"],
                "fixed_base": True, "abilities": {}, "include_default_states": False},
               {"type": "PrimitiveObject", "name": "floor_contact_probe", "primitive_type": "Sphere",
                "radius": 0.03, "position": [1.5, 0.4, 0.15], "mass": 0.05, "visible": False}]
    placements = {}
    for item in manifest["objects"]:
        asset = admitted[item["id"]]
        angle = math.radians(item["yaw_deg"])
        orientation = [0, 0, math.sin(angle/2), math.cos(angle/2)]
        if "position" in item:
            position = item["position"]
        else:
            center = asset["report"]["bbox_center_local"]
            c, s = math.cos(angle), math.sin(angle)
            offset = [c*center[0]-s*center[1], s*center[0]+c*center[1], center[2]]
            position = [value-delta for value,delta in zip(item["bbox_center"], offset)]
        placements[item["id"]] = position, orientation
        config = {"name": item["id"], "category": item["category"], "fixed_base": asset["spec"]["role"] != "dynamic",
                  "abilities": {}, "include_default_states": False}
        config.update(type="USDObject", usd_path=asset["usd"], position=position, orientation=orientation)
        objects.append(config)
    print("Loading independently modeled architecture with native OmniGibson materials", flush=True)
    env = og.Environment(configs={"scene": {"type": "Scene", "use_floor_plane": False, "use_skybox": True}, "objects": objects,
                                  "render": {"viewer_width": og.sim.viewer_width, "viewer_height": og.sim.viewer_height}})
    from tune_materials import apply_omnigibson, inspect_materials  # pxr becomes available after Isaac Sim starts.
    for item in manifest["objects"]:
        obj = env.scene.object_registry("name", item["id"])
        position, orientation = placements[item["id"]]
        obj.set_position_orientation(position=torch.tensor(position), orientation=torch.tensor(orientation))
        if "joint_position_rad" in item:
            obj.set_joint_positions(torch.tensor([item["joint_position_rad"]], dtype=torch.float32))
        if "joint_positions" in item:
            obj.set_joint_positions(torch.tensor([item["joint_positions"][name] for name in obj.joints], dtype=torch.float32))
            obj.set_joint_velocities(torch.zeros(obj.n_dof))
    material_objects = {obj.name: obj.prim_path for obj in env.scene.objects}
    material_catalog = inspect_materials(og.sim.stage, material_objects)
    (model / "material_catalog.json").write_text(json.dumps(material_catalog, indent=2) + "\n")
    if "material_overrides" in manifest:
        config = json.loads((model / manifest["material_overrides"]).read_text())
        report = apply_omnigibson(env, config)
        (model / "material_changes.json").write_text(json.dumps(report, indent=2) + "\n")
    with og.sim.render_on_step(False):
        for _ in range(45):
            og.sim.step()
    probe = env.scene.object_registry("name", "floor_contact_probe")
    z = float(probe.get_position_orientation()[0][2])
    if not -0.23 < z < -0.12:
        raise RuntimeError(f"Physical floor contact probe did not settle on the measured floor: z={z}")
    (model / "floor_contact_check.json").write_text(json.dumps({"probe_center_z": z, "pass": True}, indent=2) + "\n")
    initial_checks = []
    for item in manifest["objects"]:
        obj = env.scene.object_registry("name", item["id"])
        for name, expected in item.get("joint_positions", {}).items():
            joint = obj.joints[name]
            actual = float(joint.get_state()[0][0])
            tolerance = .02*float(joint.upper_limit-joint.lower_limit)
            initial_checks.append({"object": item["id"], "joint": name, "expected": expected, "actual": actual,
                                   "tolerance": tolerance, "pass": abs(actual-expected) < tolerance})
    (model / "initial_joint_check.json").write_text(json.dumps(initial_checks, indent=2)+"\n")
    if any(not check["pass"] for check in initial_checks):
        raise RuntimeError("A declared initial joint pose moved during settling; inspect initial_joint_check.json")
    joint_tests = []
    selection = os.environ.get("COLLECTION_SITE_TEST_JOINTS", "0")
    test_ids = {item["id"] for item in manifest["objects"]} if selection == "1" else set(selection.split(",")) - {"0"}
    if test_ids - {item["id"] for item in manifest["objects"]}:
        raise ValueError(f"Unknown joint test objects: {test_ids}")
    for item in [item for item in manifest["objects"] if item["id"] in test_ids]:
        obj = env.scene.object_registry("name", item["id"])
        for name, joint in obj.joints.items():
            initial = float(joint.get_state()[0][0])
            low, high = float(joint.lower_limit), float(joint.upper_limit)
            span = high-low
            samples = []
            base = obj.root_link.get_position_orientation()[0].clone()
            dof = int(joint.dof_indices[0])
            inertia = float(obj.get_mass_matrix()[dof,dof])
            kp = max(12.0,16*inertia)
            kd = 2*math.sqrt(kp*inertia)
            for target in [low+.25*span, low+.7*span, low+.05*span, initial]:
                with og.sim.render_on_step(False):
                    for _ in range(360):
                        position, velocity, _ = joint.get_state()
                        error = target-position
                        gravity = obj.get_generalized_gravity_forces()[dof]
                        coriolis = obj.get_coriolis_and_centrifugal_forces()[dof]
                        joint.set_effort(torch.clamp(kp*error-kd*velocity+gravity+coriolis, -5, 5))
                        og.sim.step()
                actual = float(joint.get_state()[0][0])
                sample = {"target": target, "actual": actual}
                if abs(actual-target) >= .02*span:
                    from omnigibson.utils.usd_utils import RigidContactAPI
                    sample["contact_pairs"] = sorted(RigidContactAPI.get_contact_pairs(0, {obj}, None, current_only=True))
                samples.append(sample)
            joint.set_effort(0.0)
            drift = float(torch.linalg.vector_norm(obj.root_link.get_position_orientation()[0]-base))
            tolerance = .02*span
            passed = drift < .005 and all(abs(s["target"]-s["actual"]) < tolerance for s in samples)
            joint_tests.append({"object": item["id"], "joint": name, "samples": samples, "base_drift_m": drift,
                                "units": "radians for revolute; meters for prismatic", "tolerance": tolerance, "pass": passed,
                                "controller": {"kp": kp, "kd": kd, "inertia": inertia, "gravity_compensation": True,
                                               "max_effort": 5, "steps_per_target": 360}})
            (model / "joint_physics_check.json").write_text(json.dumps(joint_tests, indent=2)+"\n")
            print(f"Physical joint check: {item['id']}/{name}: {'pass' if passed else 'FAIL'}", flush=True)
    if joint_tests:
        (model / "joint_physics_check.json").write_text(json.dumps(joint_tests, indent=2) + "\n")
    if any(not item["pass"] for item in joint_tests):
        raise RuntimeError("A physical joint test failed; see joint_physics_check.json")
    og.sim.viewer_camera.set_position_orientation(position=torch.tensor([0.5, 7.5, 1.3]),
                                                 orientation=torch.tensor([0, 0.6941399, 0.7198401, 0]))
    poses = []
    for item in manifest["objects"]:
        obj = env.scene.object_registry("name", item["id"])
        low, high = obj.aabb
        poses.append({"id": item["id"], "aabb_min": low.tolist(), "aabb_max": high.tolist(), "joint_count": len(obj.joints)})
    (model / "runtime_objects.json").write_text(json.dumps(poses, indent=2) + "\n")
    if os.environ.get("COLLECTION_SITE_EXPORT") == "1":
        from export_isaac_scene import export_scene
        export_scene(env, model / "isaac_scene")
    print(f"Reconstruction ready: {len(manifest['objects'])} furniture assets; floor contact verified; full interaction pending", flush=True)
    return env


if __name__ == "__main__":
    build_scene()
    og.sim.enable_viewer_camera_teleoperation()
    while og.app.is_running():
        og.sim.step()
    og.shutdown()
