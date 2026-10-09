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
    for item in manifest["objects"]:
        asset = admitted[item["id"]]
        config = {"name": item["id"], "category": item["category"], "fixed_base": asset["spec"]["role"] != "dynamic",
                  "abilities": {}, "include_default_states": False}
        config.update(type="USDObject", usd_path=asset["usd"], position=item.get("position", item.get("bbox_center")))
        objects.append(config)
    print("Loading independently modeled architecture with native OmniGibson materials", flush=True)
    env = og.Environment(configs={"scene": {"type": "Scene", "use_floor_plane": False, "use_skybox": True}, "objects": objects,
                                  "render": {"viewer_width": og.sim.viewer_width, "viewer_height": og.sim.viewer_height}})
    from tune_materials import apply_omnigibson, inspect_materials  # pxr becomes available after Isaac Sim starts.
    for item in manifest["objects"]:
        obj = env.scene.object_registry("name", item["id"])
        angle = math.radians(item["yaw_deg"])
        orientation = torch.tensor([0, 0, math.sin(angle / 2), math.cos(angle / 2)])
        if "position" in item:
            position = torch.tensor(item["position"])
        else:
            center = admitted[item["id"]]["report"]["bbox_center_local"]
            c, s = math.cos(angle), math.sin(angle)
            offset = torch.tensor([c*center[0]-s*center[1], s*center[0]+c*center[1], center[2]])
            position = torch.tensor(item["bbox_center"])-offset
        obj.set_position_orientation(position=position, orientation=orientation)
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
    joint_tests = []
    for item in manifest["objects"] if os.environ.get("COLLECTION_SITE_TEST_JOINTS") == "1" else []:
        obj = env.scene.object_registry("name", item["id"])
        for name, joint in obj.joints.items():
            initial = float(joint.get_state()[0][0])
            low, high = float(joint.lower_limit), float(joint.upper_limit)
            span = high-low
            samples = []
            base = obj.root_link.get_position_orientation()[0].clone()
            for target in [low+.25*span, low+.7*span, low+.05*span, initial]:
                with og.sim.render_on_step(False):
                    for _ in range(360):
                        position, velocity, _ = joint.get_state()
                        joint.set_effort(torch.clamp(12 * (target-position)-2*velocity, -5, 5))
                        og.sim.step()
                samples.append({"target": target, "actual": float(joint.get_state()[0][0])})
            joint.set_effort(0.0)
            drift = float(torch.linalg.vector_norm(obj.root_link.get_position_orientation()[0]-base))
            tolerance = .02*span
            passed = drift < .005 and all(abs(s["target"]-s["actual"]) < tolerance for s in samples)
            joint_tests.append({"object": item["id"], "joint": name, "samples": samples, "base_drift_m": drift,
                                "units": "radians for revolute; meters for prismatic", "tolerance": tolerance, "pass": passed})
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
