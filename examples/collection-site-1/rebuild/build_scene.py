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
    objects = [{"type": "USDObject", "name": "architecture", "usd_path": str(model / "architecture.usd"),
                "fixed_base": True, "abilities": {}, "include_default_states": False},
               {"type": "PrimitiveObject", "name": "floor_contact_probe", "primitive_type": "Sphere",
                "radius": 0.03, "position": [1.5, 0.4, 0.15], "mass": 0.05, "visible": False}]
    for item in manifest["objects"]:
        objects.append({"type": "DatasetObject", "name": item["id"], "category": item["category"], "model": item["model"],
                        "fixed_base": True, "abilities": {}, "include_default_states": False,
                        "position": item["bbox_center"]})
    print("Loading independently modeled architecture with native OmniGibson materials", flush=True)
    env = og.Environment(configs={"scene": {"type": "Scene", "use_floor_plane": False, "use_skybox": True}, "objects": objects})
    from tune_materials import apply_omnigibson, inspect_materials  # pxr becomes available after Isaac Sim starts.
    env.scene.object_registry("name", "architecture").root_link.set_collision_approximation("none")
    for item in manifest["objects"]:
        obj = env.scene.object_registry("name", item["id"])
        angle = math.radians(item["yaw_deg"])
        obj.set_bbox_center_position_orientation(position=torch.tensor(item["bbox_center"]),
                                                 orientation=torch.tensor([0, 0, math.sin(angle / 2), math.cos(angle / 2)]))
        if "joint_position_rad" in item:
            obj.set_joint_positions(torch.tensor([item["joint_position_rad"]]))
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
    door_tests = []
    for item in manifest["objects"] if os.environ.get("COLLECTION_SITE_TEST_JOINTS") == "1" else []:
        if "joint_position_rad" not in item:
            continue
        obj = env.scene.object_registry("name", item["id"])
        joint = next(iter(obj.joints.values()))
        samples = []
        base = obj.root_link.get_position_orientation()[0].clone()
        for target in [0.0, 0.8, 2.0, 0.0, item["joint_position_rad"]]:
            with og.sim.render_on_step(False):
                for _ in range(360):
                    position, velocity, _ = joint.get_state()
                    joint.set_effort(torch.clamp(12 * (target - position) - 2 * velocity, -5, 5))
                    og.sim.step()
            angle = float(joint.get_state()[0][0])
            samples.append({"target_rad": target, "expected_rad": min(target, float(joint.upper_limit)), "actual_rad": angle})
        joint.set_effort(0.0)
        drift = float(torch.linalg.vector_norm(obj.root_link.get_position_orientation()[0] - base))
        passed = drift < 0.005 and all(abs(s["expected_rad"] - s["actual_rad"]) < 0.08 for s in samples)
        door_tests.append({"object": item["id"], "samples": samples, "base_drift_m": drift, "pass": passed})
    if door_tests:
        (model / "door_physics_check.json").write_text(json.dumps(door_tests, indent=2) + "\n")
    if any(not item["pass"] for item in door_tests):
        raise RuntimeError("A physical door test failed; see door_physics_check.json")
    og.sim.viewer_camera.set_position_orientation(position=torch.tensor([0.5, 7.5, 1.3]),
                                                 orientation=torch.tensor([0, 0.6941399, 0.7198401, 0]))
    poses = []
    for item in manifest["objects"]:
        obj = env.scene.object_registry("name", item["id"])
        low, high = obj.aabb
        poses.append({"id": item["id"], "aabb_min": low.tolist(), "aabb_max": high.tolist(), "joint_count": len(obj.joints)})
    (model / "runtime_objects.json").write_text(json.dumps(poses, indent=2) + "\n")
    print(f"Reconstruction ready: {len(manifest['objects'])} native assets; floor contact verified; full interaction pending", flush=True)
    return env


if __name__ == "__main__":
    build_scene()
    og.sim.enable_viewer_camera_teleoperation()
    while og.app.is_running():
        og.sim.step()
    og.shutdown()
