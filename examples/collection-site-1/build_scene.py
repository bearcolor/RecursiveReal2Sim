"""OmniGibson scene entry; set COLLECTION_SITE_MODEL_DIR to the generated model directory."""

import json
import math
import os
from pathlib import Path

import torch

import omnigibson as og
from omnigibson.macros import gm


def build_scene():
    model = Path(os.environ["COLLECTION_SITE_MODEL_DIR"])
    manifest = json.loads((model / "scene_manifest.json").read_text())
    gm.USE_GPU_DYNAMICS = True
    gm.RENDER_VIEWER_CAMERA = True
    gm.ENABLE_OBJECT_STATES = False
    gm.ENABLE_TRANSITION_RULES = False
    gm.ENABLE_FLATCACHE = True
    objects = [{"type": "USDObject", "name": "static_scan", "usd_path": str(model / "static_scan.usd"),
                "fixed_base": True, "abilities": {}, "include_default_states": False},
               {"type": "PrimitiveObject", "name": "navigation_floor", "primitive_type": "Cube", "size": 1.0,
                "scale": [18.0, 18.0, 0.06], "position": [1.5, 4.0, -0.22], "fixed_base": True, "visible": False}]
    for item in manifest["objects"][1:]:
        yaw = math.radians(item["yaw_deg"])
        objects.append({"type": "USDObject", "name": item["id"], "usd_path": str(model / item["asset"]), "category": item["category"],
                        "position": item["position_xyz_m"], "orientation": [0, 0, math.sin(yaw / 2), math.cos(yaw / 2)],
                        "fixed_base": True, "self_collisions": True, "abilities": {}, "include_default_states": False})
    print("Loading static scan background and two articulated appliances", flush=True)
    env = og.Environment(configs={"scene": {"type": "Scene", "use_floor_plane": False, "use_skybox": True}, "objects": objects})
    print("Environment initialized; checking collision approximation and physical warmup", flush=True)
    # Ensure navigation uses the measured concave surface, not an automatically substituted room-sized convex hull.
    env.scene.object_registry("name", "static_scan").root_link.set_collision_approximation("none")
    for _ in range(30):
        og.sim.step()
    og.sim.viewer_camera.set_position_orientation(position=torch.tensor([0.5, 7.5, 1.3]),
                                                 orientation=torch.tensor([0.0, 0.6941399, 0.7198401, 0.0]))
    if "COLLECTION_SITE_VERIFY_DIR" in os.environ:
        verify_joints(env, Path(os.environ["COLLECTION_SITE_VERIFY_DIR"]))
    print("CollectionSite scene ready", flush=True)
    return env


def verify_joints(env, output):
    from PIL import Image
    from omnigibson.utils import transform_utils as T

    output.mkdir(parents=True, exist_ok=False)
    report = {"test": "bounded external torque on passive doors with physical steps; no position teleport", "objects": [],
              "physics_steps_per_target": 240, "physics_steps_return_closed": 360, "maximum_applied_torque_nm": 4,
              "not_tested": ["Inside/Open predicates", "robot manipulation", "object placement in cavity", "collision-force limits"]}
    camera = og.sim.viewer_camera
    # Recreating the render product during physics invalidates this runtime's articulation view.
    # Keep its resolution for joint photos; the batch renderer sets final resolution after physics testing.
    camera.focal_length = 50.0
    vertical_aperture = 100 * math.tan(math.radians(65) / 2)
    camera.horizontal_aperture = camera.image_width / camera.image_height * vertical_aperture
    camera.set_attribute("verticalAperture", vertical_aperture)
    for name in ["washer_lower", "washer_upper"]:
        obj = env.scene.object_registry("name", name)
        joint = next(iter(obj.joints.values()))
        base_start = obj.root_link.get_position_orientation()[0].clone()
        item = {"name": name, "joint": joint.prim_path, "max_velocity_rad_s": float(joint.max_velocity), "samples": []}
        for label, target in [("closed", 0.0), ("middle", 0.65), ("open", 1.45), ("past_limit", 1.8), ("closed_again", 0.0)]:
            print(f"Applying torque to {name}: {label}", flush=True)
            trace = []
            for i in range(360 if label == "closed_again" else 240):
                position, velocity, _ = joint.get_state()
                effort = torch.clamp(12 * (target - position) - 2 * velocity, -4.0, 4.0)
                joint.set_effort(effort)
                og.sim.step()
                if i % 10 == 0:
                    trace.append(float(joint.get_state()[0][0]))
            actual = float(joint.get_state()[0][0])
            drift = float(torch.linalg.vector_norm(obj.root_link.get_position_orientation()[0] - base_start))
            base_pos, base_quat = obj.root_link.get_position_orientation()
            door_pos, door_quat = obj.links["door"].get_position_orientation()
            center_world = door_pos + T.quat2mat(door_quat) @ torch.tensor([-0.25, 0, 0])
            center_in_base = T.quat2mat(base_quat).T @ (center_world - base_pos)
            for _ in range(8):
                og.sim.render()
            obs, _ = camera.get_obs()
            Image.fromarray(obs["rgb"][..., :3].cpu().numpy()).save(output / f"{name}_{label}.png")
            item["samples"].append({"label": label, "target_rad": target, "actual_rad": actual,
                                    "expected_rad": min(target, float(joint.upper_limit)),
                                    "base_drift_m": drift, "door_center_in_base": center_in_base.tolist(), "trace_rad": trace})
        joint.set_effort(0.0)
        item["torque_motion_pass"] = all(abs(s["actual_rad"] - s["expected_rad"]) < 0.06 and s["base_drift_m"] < 0.005
                                        for s in item["samples"])
        report["objects"].append(item)
    report["torque_motion_pass"] = all(item["torque_motion_pass"] for item in report["objects"])
    (output / "joint_motion.json").write_text(json.dumps(report, indent=2) + "\n")
    if not report["torque_motion_pass"]:
        raise RuntimeError(f"Physical door motion failed; see {output / 'joint_motion.json'}")


if __name__ == "__main__":
    build_scene()
    while og.app.is_running():
        og.sim.step()
    og.shutdown()
