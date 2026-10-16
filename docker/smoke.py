"""Real simulator smoke tests; synthetic test geometry is not a room reconstruction."""
import argparse
import json
import traceback
import sys
from pathlib import Path

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("backend", choices=["isaac", "og"])
parser.add_argument("--output", type=Path, default=Path("/workspace/container-smoke"))
parser.add_argument("--category", default="bowl")
parser.add_argument("--model", default="kthvrl")
args = parser.parse_args()
sys.argv[:] = [sys.argv[0]]  # Do not forward the test's flags to Kit's own parser.
args.output.mkdir(parents=True, exist_ok=True)


def save_report(report):
    path = args.output / f"{args.backend}.json"
    path.write_text(json.dumps(report, indent=2) + "\n")
    print("PLY_CONTAINER_SMOKE " + json.dumps(report), flush=True)


if args.backend == "isaac":
    from isaacsim import SimulationApp

    app = SimulationApp({"headless": True, "width": 640, "height": 480,
                         "renderer": "RaytracedLighting", "anti_aliasing": 0,
                         "multi_gpu": False,
                         "extra_args": ["--/plugins/carb.tasking.plugin/threadCount=8",
                                        "--/plugins/omni.tbb.globalcontrol/maxThreadCount=8"]})
    try:
        import numpy as np
        import omni.replicator.core as rep
        from PIL import Image
        from isaacsim.core.api import World
        from isaacsim.core.api.objects import DynamicCuboid, FixedCuboid

        world = World(stage_units_in_meters=1.0)
        # Synthetic local geometry keeps this test independent of remote asset servers.
        world.scene.add(FixedCuboid(prim_path="/World/SmokeFloor", name="smoke_floor",
                                    position=np.array([0.0, 0.0, -0.05]),
                                    scale=np.array([10.0, 10.0, 0.1]),
                                    color=np.array([0.55, 0.55, 0.55])))
        cube = world.scene.add(DynamicCuboid(
            prim_path="/World/SmokeCube", name="smoke_cube",
            position=np.array([0.0, 0.0, 1.0]), scale=np.array([0.2, 0.2, 0.2]),
            color=np.array([0.12, 0.3, 0.8]), mass=1.0))
        settled = []
        for _ in range(3):
            world.reset()
            for _ in range(150):
                world.step(render=False)
            position, _ = cube.get_world_pose()
            settled.append([float(v) for v in position])
            assert 0.07 < position[2] < 0.14, f"Gravity/contact failed: {position}"
        world.pause()
        camera = rep.create.camera(position=(2, 2, 1.6), look_at=(0, 0, 0.15))
        rep.create.light(light_type="Dome", intensity=600)
        product = rep.create.render_product(camera, (640, 480))
        rgb = rep.AnnotatorRegistry.get_annotator("rgb")
        rgb.attach([product.path])
        for _ in range(16):
            rep.orchestrator.step(delta_time=0.0, rt_subframes=1)
        pixels = np.asarray(rgb.get_data())
        assert pixels.shape[:2] == (480, 640), pixels.shape
        assert float(pixels[..., :3].std()) > 1.0, "Renderer produced a blank frame"
        Image.fromarray(pixels).save(args.output / "isaac.png")
        save_report({"passed": True, "backend": "isaac", "resets": 3,
                     "settled_positions_m": settled, "image": "isaac.png",
                     "scope": "synthetic gravity/contact and GPU rendering smoke; not scene SimReady acceptance"})
    except Exception as exc:
        traceback.print_exc()
        save_report({"passed": False, "error": str(exc)})
    finally:
        app.close()
else:
    # An authorized data installation is required. Never initiate data downloads silently.
    import os
    data = Path(os.environ.get("OMNIGIBSON_DATA_PATH", "/data"))
    if not (data / "omnigibson-robot-assets").is_dir() or not (data / "behavior-1k-assets").is_dir():
        parser.error("Mount BEHAVIOR_DATA_DIR containing omnigibson-robot-assets/ and behavior-1k-assets/ (with its authorized key).")
    import omnigibson as og
    from omnigibson.macros import gm
    import torch
    import numpy as np
    from PIL import Image
    from importlib.metadata import version
    from scipy.spatial.transform import Rotation

    gm.ENABLE_TRANSITION_RULES = False
    gm.ENABLE_OBJECT_STATES = False
    gm.USE_GPU_DYNAMICS = False
    gm.RENDER_VIEWER_CAMERA = True
    gm.DEFAULT_VIEWER_WIDTH, gm.DEFAULT_VIEWER_HEIGHT = 640, 480
    try:
        env = og.Environment(configs={
            "render": {"viewer_width": 640, "viewer_height": 480},
            "scene": {"type": "Scene", "use_floor_plane": True, "use_skybox": False},
            "objects": [{"type": "DatasetObject", "name": "smoke_asset",
                         "category": args.category, "model": args.model,
                         "position": [0.0, 0.0, 1.0]}],
        })
        obj = env.scene.object_registry("name", "smoke_asset")
        from pxr import UsdLux
        with og.sim.editing_usd():
            UsdLux.DomeLight.Define(og.sim.stage, "/World/SmokeDome").CreateIntensityAttr(600.0)
        position = np.array([2.0, 2.0, 1.8])
        forward = np.array([0.0, 0.0, 0.15]) - position
        forward /= np.linalg.norm(forward)
        right = np.cross(forward, [0.0, 0.0, 1.0])
        right /= np.linalg.norm(right)
        up = np.cross(right, forward)
        orientation = Rotation.from_matrix(np.column_stack((right, up, -forward))).as_quat()
        og.sim.viewer_camera.set_position_orientation(
            position=torch.tensor(position, dtype=torch.float32),
            orientation=torch.tensor(orientation, dtype=torch.float32))
        start, _ = obj.get_position_orientation()
        start = start.clone()
        for _ in range(180):
            env.step({})
        end, _ = obj.get_position_orientation()
        assert torch.isfinite(end).all(), end
        assert 0.0 < float(end[2]) < float(start[2]) - 0.2, (start, end)
        frame = og.sim.viewer_camera.get_obs()[0]["rgb"].cpu().numpy()
        assert frame.shape[:2] == (480, 640), frame.shape
        assert float(frame[..., :3].std()) > 1.0, "Renderer produced a blank frame"
        Image.fromarray(frame).save(args.output / "og.png")
        save_report({"passed": True, "backend": "omnigibson", "version": version("omnigibson"),
                     "bddl_version": version("bddl"), "category": args.category, "model": args.model,
                     "start_m": start.tolist(), "settled_m": end.tolist(), "image": "og.png",
                     "scope": "native encrypted asset loading and gravity smoke; not scene SimReady acceptance"})
    except Exception as exc:
        traceback.print_exc()
        save_report({"passed": False, "error": str(exc)})
    finally:
        og.shutdown()
