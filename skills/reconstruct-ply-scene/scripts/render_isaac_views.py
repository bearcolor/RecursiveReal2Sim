"""Load an exported USD scene and render shared cameras in Isaac Sim, without importing OmniGibson."""

import argparse
import json
import os
from pathlib import Path
import sys

import numpy as np
from PIL import Image


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scene-dir", type=Path, required=True)
    parser.add_argument("--cameras", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--warmup", type=int, default=32)
    args = parser.parse_args()
    if args.output.exists():
        raise FileExistsError(args.output)
    package = json.loads((args.scene_dir / "scene_package.json").read_text())
    if package["format"] != "standalone-isaac-scene-v2":
        raise ValueError("Re-export this scene with joint initial states before standalone validation")
    cameras = json.loads(args.cameras.read_text())
    os.environ["MDL_USER_PATH"] = str((args.scene_dir / package["mdl_search_path"]).resolve())
    from isaacsim import SimulationApp

    sys.argv = [sys.argv[0]]
    app = SimulationApp({"headless": True, "multi_gpu": False, "width": cameras["width"], "height": cameras["height"]})
    import carb
    import omni.usd
    import omni.replicator.core as rep
    from isaacsim.core.api import SimulationContext
    from pxr import Gf, UsdGeom, UsdPhysics

    settings = carb.settings.get_settings()
    if not omni.usd.get_context().open_stage(str(args.scene_dir / package["scene"])):
        raise RuntimeError("Isaac Sim could not open the exported scene")
    for _ in range(5):
        app.update()
    stage = omni.usd.get_context().get_stage()
    settings.set_bool("/physics/updateToUsd", True)
    if len(package["physics_scenes"]) != 1:
        raise ValueError("Expected one exported physics scene")
    check = package["floor_probe"]
    if check is None:
        raise ValueError("Scene package needs a measured floor-contact probe for physical validation")
    probe = UsdGeom.Sphere.Define(stage, "/World/standalone_floor_probe")
    probe.CreateRadiusAttr(check["radius"])
    probe.AddTranslateOp().Set(Gf.Vec3d(*check["position"]))
    probe.CreateVisibilityAttr("invisible")
    UsdPhysics.CollisionAPI.Apply(probe.GetPrim())
    UsdPhysics.RigidBodyAPI.Apply(probe.GetPrim())
    UsdPhysics.MassAPI.Apply(probe.GetPrim()).CreateMassAttr(.05)
    sim = SimulationContext(physics_dt=1 / 120, rendering_dt=1 / 60, stage_units_in_meters=1,
                            physics_prim_path=package["physics_scenes"][0])
    k = np.asarray(cameras["intrinsics"])
    cam = UsdGeom.Camera.Define(stage, "/World/standalone_camera")
    translate = cam.AddTranslateOp()
    orient = cam.AddOrientOp()
    cam.GetFocalLengthAttr().Set(50)
    cam.GetHorizontalApertureAttr().Set(cameras["width"] * 50 / k[0, 0])
    cam.GetVerticalApertureAttr().Set(cameras["height"] * 50 / k[1, 1])
    cam.GetClippingRangeAttr().Set(Gf.Vec2f(.05, 100))
    sim.initialize_physics()
    sim.play()
    for _ in range(120):
        sim.step(render=False)
    z = float(UsdGeom.XformCache().GetLocalToWorldTransform(probe.GetPrim()).ExtractTranslation()[2])
    if abs(z-check["expected_center_z"]) > check["tolerance_m"]:
        raise RuntimeError(f"Standalone physical floor contact failed: probe z={z}")
    joint_checks = []
    for state in package["joint_states"]:
        prim = stage.GetPrimAtPath(state["path"])
        actual = prim.GetAttribute(f"state:{state['axis']}:physics:position").Get()
        passed = actual is not None and abs(actual - state["position"]) <= state["settling_tolerance"]
        joint_checks.append({**state, "actual_position": actual, "pass": passed})
    if any(not check["pass"] for check in joint_checks):
        args.output.mkdir(parents=True)
        (args.output / "joint_initialization_check.json").write_text(json.dumps(joint_checks, indent=2) + "\n")
        raise RuntimeError("Standalone joint state changed during initialization; inspect joint_initialization_check.json")
    sim.pause()
    product = rep.create.render_product(cam.GetPath(), (cameras["width"], cameras["height"]))
    rgb = rep.AnnotatorRegistry.get_annotator("rgb")
    rgb.attach([product.path])
    # Stage / simulation / render-product initialization may replace renderer settings.
    for key, value in package["render_settings"].items():
        settings.set(key, value)
    args.output.mkdir(parents=True)
    (args.output / "cameras.json").write_bytes(args.cameras.read_bytes())
    (args.output / "joint_initialization_check.json").write_text(json.dumps(joint_checks, indent=2) + "\n")
    for view in cameras["views"]:
        q = view["orientation_xyzw_opengl"]
        translate.Set(Gf.Vec3d(*view["position"]))
        orient.Set(Gf.Quatf(q[3], *q[:3]))
        for _ in range(args.warmup):
            rep.orchestrator.step(delta_time=0.0, rt_subframes=1)
        fx = cameras["width"] * cam.GetFocalLengthAttr().Get() / cam.GetHorizontalApertureAttr().Get()
        fy = cameras["height"] * cam.GetFocalLengthAttr().Get() / cam.GetVerticalApertureAttr().Get()
        actual_k = np.array([[fx, 0, cameras["width"] / 2], [0, fy, cameras["height"] / 2], [0, 0, 1]])
        if not np.allclose(actual_k, k, rtol=1e-4, atol=.1):
            raise ValueError(f"Standalone camera intrinsics differ: {actual_k}")
        pixels = rgb.get_data()
        if pixels is None or not pixels.size:
            raise RuntimeError(f"Isaac Sim returned no RGB for {view['id']}")
        pixels = pixels[:, :, :3]
        if pixels.dtype != np.uint8 or pixels.shape != (cameras["height"], cameras["width"], 3):
            raise ValueError(f"Unexpected standalone RGB: {pixels.dtype}, {pixels.shape}")
        Image.fromarray(pixels).save(args.output / f"{view['id']}.png")
        print(f"Rendered {view['id']} in standalone Isaac Sim", flush=True)
    if any(name == "omnigibson" or name.startswith("omnigibson.") for name in sys.modules):
        raise RuntimeError("Standalone runtime imported OmniGibson")
    info = {"backend": "Isaac Sim", "scene_package": str(args.scene_dir), "omnigibson_imported": False,
            "actual_intrinsics": actual_k.tolist(), "warmup_render_frames": args.warmup,
            "physics_stepped_during_capture": False, "floor_contact": {"probe_center_z": z, "pass": True},
            "scene_objects": len(package["objects"]),
            "joint_initialization_pass": True, "joint_initialization_count": len(joint_checks),
            "actual_render_settings": {key: settings.get(key) for key in package["render_settings"]}}
    (args.output / "render_info.json").write_text(json.dumps(info, indent=2) + "\n")
    rgb.detach([product.path])
    product.destroy()
    app.close()


if __name__ == "__main__":
    main()
