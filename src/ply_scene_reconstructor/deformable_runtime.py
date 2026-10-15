"""Isaac Sim 5.1 adapter. Import only after the CLI has selected a GPU operation."""

import json
import hashlib
from pathlib import Path

from .deformable_asset import fingerprint, write_json


def rigid_aligned_rms(reference, current):
    """Remove translation and rotation, but not scale, from a shape-change measurement."""
    import numpy as np

    a, b = reference - reference.mean(0), current - current.mean(0)
    u, _, vh = np.linalg.svd(a.T @ b)
    correction = np.eye(3)
    correction[-1, -1] = np.linalg.det(u @ vh)
    return float(np.sqrt(np.mean(np.sum((a @ u @ correction @ vh - b) ** 2, axis=1))))


def tetrahedral_volumes(points, indices):
    import numpy as np

    t = points[indices]
    return np.einsum("ij,ij->i", t[:, 1] - t[:, 0], np.cross(t[:, 2] - t[:, 0], t[:, 3] - t[:, 0])) / 6


def load_is_retained(pose):
    """Reject a load that rolls/falls off the cushion in the declared standard fixture."""
    up = 1 - 2 * (pose[3] ** 2 + pose[4] ** 2)
    return bool(pose[0] ** 2 + pose[1] ** 2 < .1 ** 2 and .08 < pose[2] < .25 and up > .95)


def load_skin_gap(points, pose):
    """Vertical gap to native visible vertices within the load's footprint, in its local frame."""
    import numpy as np

    x, y, z, w = pose[3:]
    rotation = np.array([[1 - 2 * (y*y + z*z), 2 * (x*y - z*w), 2 * (x*z + y*w)],
                         [2 * (x*y + z*w), 1 - 2 * (x*x + z*z), 2 * (y*z - x*w)],
                         [2 * (x*z - y*w), 2 * (y*z + x*w), 1 - 2 * (x*x + y*y)]])
    local = (points - np.asarray(pose[:3])) @ rotation
    inside = (np.abs(local[:, :2]) <= .15).all(axis=1)
    return float(-.02 - local[inside, 2].max()) if inside.any() else None


def configure_readback(sim):
    """Configure the tested standalone adapter before physics initialization, for the whole stage."""
    import carb

    context = sim.get_physics_context()
    context.enable_gpu_dynamics(True)
    context.set_broadphase_type("GPU")
    context.enable_fabric(False)
    settings = carb.settings.get_settings()
    for key, value in {"suppressReadback": False, "updateToUsd": True, "updateParticlesToUsd": True,
                       "updateVelocitiesToUsd": True, "outputVelocitiesLocalSpace": False}.items():
        settings.set_bool("/physics/" + key, value)


def summarize(times, states, velocities, seconds, support_box=None, contact_states=None):
    import numpy as np

    recent = times[1:] >= seconds - 5
    motion = np.linalg.norm(np.diff(states, axis=0), axis=2)
    shape = [rigid_aligned_rms(states[0], s) for s in states]
    contact = states if contact_states is None else contact_states
    penetration = float(max(0, -contact[:, :, 2].min()))
    if support_box is not None:
        low, high = np.asarray(support_box)
        depth = np.minimum(contact - low, high - contact).min(axis=2)
        penetration = max(penetration, float(max(0, depth.max())))
    result = {"centroid_drop_m": float(states[0].mean(0)[2] - states[-1].mean(0)[2]),
              "maximum_rigid_aligned_shape_rms_m": max(shape), "final_shape_rms_m": shape[-1],
              "final_window_sample_motion_p95_m": float(np.quantile(motion[recent], .95)),
              "final_window_sample_motion_max_m": float(motion[recent].max()),
              "maximum_sampled_speed_m_s": float(np.linalg.norm(velocities, axis=2).max()),
              "sampled_support_penetration_m": penetration}
    result["gravity_pass"] = result["centroid_drop_m"] > .02
    result["deformation_pass"] = max(shape) > .005
    result["sampled_settling_pass"] = result["final_window_sample_motion_p95_m"] <= .002 and result["final_window_sample_motion_max_m"] <= .005
    result["sampled_contact_pass"] = penetration <= .003
    return result


def author(stage, config):
    from omni.physx.scripts import deformableUtils, particleUtils, physicsUtils
    from pxr import PhysxSchema, UsdPhysics

    mesh = stage.GetPrimAtPath(config["mesh_path"])
    if config["mode"] == "cloth":
        c = config["cloth"]
        particleUtils.add_physx_particle_system(stage, "/Asset/ParticleSystem",
            contact_offset=c["rest_offset_m"] + .003, rest_offset=c["rest_offset_m"],
            particle_contact_offset=c["particle_contact_offset_m"], solid_rest_offset=c["rest_offset_m"],
            fluid_rest_offset=0., solver_position_iterations=config["solver_position_iterations"])
        particleUtils.add_pbd_particle_material(stage, "/Asset/PhysicsMaterial", friction=c["friction"],
                                                damping=c["damping"], drag=.1, lift=0.)
        physicsUtils.add_physics_material_to_prim(stage, stage.GetPrimAtPath("/Asset/ParticleSystem"), "/Asset/PhysicsMaterial")
        particleUtils.add_physx_particle_cloth(stage, mesh.GetPath(), None, "/Asset/ParticleSystem",
            spring_stretch_stiffness=c["stretch"], spring_bend_stiffness=c["bend"], spring_shear_stiffness=c["shear"],
            spring_damping=c["spring_damping"], self_collision=True, self_collision_filter=True, particle_group=0, pressure=0.)
        PhysxSchema.PhysxAutoParticleClothAPI(mesh).CreateDisableMeshWeldingAttr(False)
        UsdPhysics.MassAPI.Apply(mesh).CreateMassAttr(config["mass_kg"])
    else:
        c = config["volume"]
        ok = deformableUtils.add_physx_deformable_body(stage, mesh.GetPath(), simulation_hexahedral_resolution=c["resolution"],
            collision_simplification=c["collision_simplification"],
            solver_position_iteration_count=config["solver_position_iterations"], self_collision=True)
        if not ok:
            raise RuntimeError("PhysX rejected the volume conversion")
        ok = deformableUtils.add_deformable_body_material(stage, "/Asset/PhysicsMaterial",
            density=config["mass_kg"] / config["after"]["signed_volume_m3"], dynamic_friction=c["dynamic_friction"],
            youngs_modulus=c["youngs_modulus_pa"], poissons_ratio=c["poissons_ratio"], damping_scale=c["damping_scale"])
        if not ok:
            raise RuntimeError("PhysX rejected the soft-body material")
        physicsUtils.add_physics_material_to_prim(stage, mesh, "/Asset/PhysicsMaterial")
        collision = PhysxSchema.PhysxCollisionAPI(mesh)
        collision.CreateRestOffsetAttr(c["rest_offset_m"])
        collision.CreateContactOffsetAttr(c["contact_offset_m"])


def fixture(stage, path, size, position, mass=None):
    from pxr import Gf, PhysxSchema, UsdGeom, UsdPhysics

    cube = UsdGeom.Cube.Define(stage, path)
    cube.CreateSizeAttr(1)
    cube.AddTranslateOp().Set(Gf.Vec3d(*position))
    cube.AddScaleOp().Set(Gf.Vec3d(*size))
    cube.CreateDisplayColorAttr([(.35, .38, .42)])
    UsdPhysics.CollisionAPI.Apply(cube.GetPrim())
    PhysxSchema.PhysxCollisionAPI.Apply(cube.GetPrim()).CreateRestOffsetAttr(0.)
    if mass is not None:
        UsdPhysics.RigidBodyAPI.Apply(cube.GetPrim())
        UsdPhysics.MassAPI.Apply(cube.GetPrim()).CreateMassAttr(mass)
    return cube.GetPrim()


def validate(app, args, config, runtime):
    import numpy as np
    import omni.physics.tensors
    import omni.physx
    import omni.replicator.core as rep
    import omni.usd
    from isaacsim.core.api import SimulationContext
    from PIL import Image
    from pxr import Gf, PhysxSchema, Usd, UsdGeom, UsdLux, UsdPhysics

    if args.seconds < 12 or args.repeats < 2:
        raise ValueError("Use at least 12 seconds and two resets, including a final five-second measurement window")
    package_hash = fingerprint(args.package)
    build = json.loads((args.package / "build.json").read_text())
    for name, expected in build["inputs"].items():
        if hashlib.sha256((args.package / name).read_bytes()).hexdigest() != expected:
            raise ValueError(f"{name} changed after physics authoring; create and test a new package")
    args.output.mkdir(parents=True, exist_ok=False)
    # The package is immutable. All fixtures, cameras, and solver readback are in a separate stage.
    omni.usd.get_context().new_stage()
    stage = omni.usd.get_context().get_stage()
    UsdGeom.SetStageMetersPerUnit(stage, 1)
    UsdGeom.SetStageUpAxis(stage, "Z")
    UsdPhysics.SetStageKilogramsPerUnit(stage, 1)
    world = stage.DefinePrim("/World", "Xform")
    stage.SetDefaultPrim(world)
    asset = stage.DefinePrim("/World/Asset", "Xform")
    asset.GetReferences().AddReference(str((args.package / "asset.usda").resolve()))
    cloth = config["mode"] == "cloth"
    release = .65 if cloth else .25
    UsdGeom.Xformable(asset).AddTranslateOp().Set(Gf.Vec3d(0, 0, release))
    mesh_path = "/World" + config["mesh_path"]
    mesh = UsdGeom.Mesh(stage.GetPrimAtPath(mesh_path))
    scene = UsdPhysics.Scene.Define(stage, "/physicsScene")
    scene.CreateGravityDirectionAttr(Gf.Vec3f(0, 0, -1))
    scene.CreateGravityMagnitudeAttr(9.81)
    scene_api = PhysxSchema.PhysxSceneAPI.Apply(scene.GetPrim())
    scene_api.CreateEnableGPUDynamicsAttr(True)
    scene_api.CreateBroadphaseTypeAttr("GPU")
    scene_api.CreateSolverTypeAttr("TGS")
    fixture(stage, "/World/Floor", [3., 3., .1], [0, 0, -.05])
    support_box = None
    load_api = None
    if cloth:
        # Diagnostic furniture fixture, not visible reconstructed object geometry.
        fixture(stage, "/World/DrapeSupport", [.16, .8, .45], [0, 0, .225])
        support_box = [[-.08, -.4, 0], [.08, .4, .45]]
        stage.GetPrimAtPath("/World/Asset/ParticleSystem").GetRelationship("simulationOwner").SetTargets([scene.GetPath()])
    else:
        load = fixture(stage, "/World/LoadProbe", [.3, .3, .04], [0, 0, .65], mass=1.)
        load_api = PhysxSchema.PhysxRigidBodyAPI.Apply(load)
        load_api.CreateDisableGravityAttr(True)
    light = UsdLux.DomeLight.Define(stage, "/World/Light")
    light.CreateIntensityAttr(700)
    camera = UsdGeom.Camera.Define(stage, "/World/Camera")
    camera.AddTransformOp().Set(Gf.Matrix4d().SetLookAt(Gf.Vec3d(1.4, -1.5, 1.2), Gf.Vec3d(0, 0, .3), Gf.Vec3d(0, 0, 1)).GetInverse())
    camera.CreateClippingRangeAttr(Gf.Vec2f(.01, 100))
    camera.CreateFocalLengthAttr(35.)
    stage.GetRootLayer().Export(str(args.output / "fixture.usda"))
    protocol = {"format": "deformable-probe-v1", "package_sha256": package_hash, "asset_id": config["asset_id"],
                "runtime": runtime, "seconds": args.seconds, "repeats": args.repeats, "physics_hz": 120,
                "sample_period_s": .1, "final_window_s": 5., "load_release_s": 5. if not cloth else None,
                "load_probe": None if cloth else {"size_xyz_m": [.3, .3, .04], "mass_kg": 1.,
                                                    "release_center_z_m": .22, "release_velocity_z_m_s": -.01},
                "scope": "isolated native-asset gravity, shape, sampled settling/contact and reset probes",
                "state_source": "GPU PhysX solver with explicit live USD position/velocity readback; direct-GPU pipeline disabled",
                "worker_lifecycle": "isolated CLI process; stop simulation and flush evidence, then exit without Kit stage teardown",
                "runtime_source_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                "full_scene_simready_pass": False, "parameters": config}
    write_json(args.output / "protocol.json", protocol)
    sim = SimulationContext(physics_dt=1 / 120, rendering_dt=1 / 60, stage_units_in_meters=1,
                            physics_prim_path="/physicsScene", backend="numpy", device="cpu",
                            sim_params={"use_gpu_pipeline": False, "use_fabric": False})
    configure_readback(sim)
    product = rep.create.render_product(camera.GetPath().pathString, (640, 480))
    rgb = rep.AnnotatorRegistry.get_annotator("rgb")
    rgb.attach([product])
    rep.orchestrator.set_capture_on_play(False)
    sim.initialize_physics()
    if abs(sim.get_physics_dt() - 1 / 120) > 1e-9:
        raise RuntimeError("Unexpected simulator time step")
    results = []
    initial_states = []
    for run_index in range(args.repeats):
        if load_api:
            load_api.GetDisableGravityAttr().Set(True)
        sim.play()
        tensor = omni.physics.tensors.create_simulation_view("numpy")
        tensor.set_subspace_roots("/")

        def world_points(value):
            points = np.asarray(value, dtype=float)
            matrix = np.asarray(UsdGeom.XformCache().GetLocalToWorldTransform(mesh.GetPrim()))
            return (np.c_[points, np.ones(len(points))] @ matrix)[:, :3]

        def collision_points():
            return world_points(mesh.GetPrim().GetAttribute("physxDeformable:collisionPoints").Get())

        def live():
            # GPU dynamics with explicit solver readback, not the direct-GPU tensor pipeline.
            # This updates both native visible geometry and solver channels in the live USD stage.
            omni.physx.get_physx_interface().update_transformations(False, True, True)
            positions = mesh.GetPointsAttr().Get() if cloth else mesh.GetPrim().GetAttribute("physxDeformable:simulationPoints").Get()
            velocities = mesh.GetVelocitiesAttr().Get() if cloth else mesh.GetPrim().GetAttribute("physxDeformable:simulationVelocities").Get()
            points = world_points(positions)
            speed = np.asarray(velocities, dtype=float).reshape(-1, 3).copy()
            if not len(points) or len(speed) != len(points):
                raise RuntimeError("Missing live PhysX readback channels")
            if not np.isfinite(points).all() or not np.isfinite(speed).all():
                raise RuntimeError("Nonfinite live deformation state")
            return points, speed

        first, _ = live()
        load_view = None if cloth else tensor.create_rigid_body_view("/World/LoadProbe")
        tetrahedra = None if cloth else np.asarray(mesh.GetPrim().GetAttribute("physxDeformable:simulationIndices").Get()).reshape(-1, 4)
        initial_states.append(first)
        states, velocities, times = [first], [], [0.]
        contacts = [first if cloth else collision_points()]
        visual_initial = world_points(mesh.GetPointsAttr().Get())
        visual_states = [visual_initial]
        frames = args.output / f"run_{run_index + 1}_frames"
        frames.mkdir()
        for _ in range(8):
            rep.orchestrator.step(delta_time=0., rt_subframes=1, pause_timeline=False)
        for step in range(round(args.seconds * 120)):
            if load_api and step == 600:
                indices = np.array([0], dtype=np.uint32)
                pose = load_view.get_transforms().copy()
                pose[0, :3] = [0, 0, .22]  # Move only the diagnostic load into its controlled release pose.
                load_view.set_transforms(pose, indices)
                load_view.set_disable_gravities(np.zeros_like(load_view.get_disable_gravities()), indices)
                release_velocity = np.zeros_like(load_view.get_velocities())
                release_velocity[:, 2] = -.01  # Wake the diagnostic load; never write the target's state.
                load_view.set_velocities(release_velocity, indices)
            sim.step(render=False)
            if (step + 1) % 12:
                continue
            points, speed = live()
            states.append(points)
            contacts.append(points if cloth else collision_points())
            visual_states.append(world_points(mesh.GetPointsAttr().Get()))
            velocities.append(speed)
            times.append((step + 1) / 120)
            sim.render()
            # Save a sequence, not just a still, to permit a visual residual-motion review.
            if (step + 1) % 24 == 0:
                rep.orchestrator.step(delta_time=0., rt_subframes=1, pause_timeline=False)
                pixels = np.asarray(rgb.get_data())
                if not pixels.size:
                    raise RuntimeError("Renderer returned no RGB evidence")
                Image.fromarray(pixels[:, :, :3]).save(frames / f"{step + 1:06d}.png")
            if (step + 1) % 120 == 0:
                write_json(args.output / "progress.json", {"run": run_index + 1, "simulation_s": times[-1]})
        states, velocities, times = np.asarray(states), np.asarray(velocities), np.asarray(times)
        visual_final = world_points(mesh.GetPointsAttr().Get())
        result = summarize(times, states, velocities, args.seconds, support_box, np.asarray(contacts))
        result["visual_vertex_change_max_m"] = float(np.linalg.norm(visual_final - visual_initial, axis=1).max())
        result["live_visual_update_pass"] = result["visual_vertex_change_max_m"] > .005
        result["visual_floor_penetration_m"] = float(max(0, -np.asarray(visual_states)[:, :, 2].min()))
        result["visible_contact_pass"] = result["visual_floor_penetration_m"] <= .003
        if not cloth:
            before_load = states[np.argmin(abs(times - 4.9))]
            result["load_shape_rms_m"] = rigid_aligned_rms(before_load, states[-1])
            result["load_response_pass"] = result["load_shape_rms_m"] > .001
            load_pose = load_view.get_transforms()[0]
            result["load_final_pose_xyzw"] = load_pose.tolist()
            result["load_retained_pass"] = load_is_retained(load_pose)
            gap = load_skin_gap(visual_final, load_pose)
            result["load_skin_gap_m"] = gap
            result["load_contact_pass"] = gap is not None and -.003 <= gap <= .006
            rest_volume = tetrahedral_volumes(first, tetrahedra)
            final_volume = tetrahedral_volumes(states[-1], tetrahedra)
            result["final_volume_ratio"] = float(np.abs(final_volume).sum() / np.abs(rest_volume).sum())
            result["inverted_tetrahedra_final"] = int(np.count_nonzero(final_volume * rest_volume <= 0))
            result["volume_retention_pass"] = .6 <= result["final_volume_ratio"] <= 1.4 and result["inverted_tetrahedra_final"] == 0
        result["reset_start_max_error_m"] = float(np.linalg.norm(first - initial_states[0], axis=1).max())
        result["reset_pass"] = result["reset_start_max_error_m"] <= .005
        result["isolated_probe_pass"] = all(v for k, v in result.items() if k.endswith("_pass"))
        np.savez_compressed(args.output / f"run_{run_index + 1}.npz", times=times, points=states, velocities=velocities,
                            contact_points=np.asarray(contacts), visual_points=np.asarray(visual_states),
                            visual_initial=visual_initial, visual_final=visual_final)
        write_json(args.output / f"run_{run_index + 1}.json", result)
        results.append(result)
        print(json.dumps({"run": run_index + 1, **result}), flush=True)
        sim.stop()
        for _ in range(3):
            app.update()
    report = {"protocol": {k: v for k, v in protocol.items() if k != "parameters"}, "runs": results,
              "isolated_probe_pass": all(r["isolated_probe_pass"] for r in results), "full_scene_simready_pass": False,
              "pending": ["visual sequence review", "whole-scene contacts and interactions", "task-specific manipulation",
                          "complete-scene export/reload", "material calibration", "continuous collision analysis"]}
    if fingerprint(args.package) != package_hash:
        raise RuntimeError("The package changed during validation")
    write_json(args.output / "report.json", report)
    # Release capture resources while Kit and the stage are still alive. Posting a quit
    # before SimulationApp.close() can run teardown during Replicator's final updates.
    rgb.detach([product.path])
    product.destroy()
    rep.orchestrator.stop()
    rep.orchestrator.wait_until_complete()
    load_view = None
    tensor.invalidate()
    omni.physics.tensors.reset()
    SimulationContext.clear_instance()
    return report


def run(args):
    import os
    import sys

    args.package = args.package.resolve()
    config = json.loads((args.package / "config.json").read_text())
    if config["backend"] != "isaac-5.1-physx-107.3-legacy":
        raise ValueError("Unsupported deformable backend")
    os.environ["MDL_USER_PATH"] = str(args.package / "materials") + os.pathsep + os.environ.get("MDL_USER_PATH", "")
    from isaacsim import SimulationApp
    app = SimulationApp({"headless": True, "multi_gpu": False, "limit_cpu_threads": 8, "fast_shutdown": False})
    try:
        from isaacsim.core.version import get_version
        from pxr import Usd
        runtime = str(get_version())
        # Legacy schemas and tensor APIs are deliberately pinned; do not silently run a different backend.
        if get_version()[2:4] != ("5", "1"):
            raise RuntimeError(f"Expected Isaac Sim 5.1, found {runtime}")
        if args.command == "build":
            output = args.package / "asset.usda"
            if output.exists():
                raise FileExistsError(output)
            stage = Usd.Stage.Open(str(args.package / "geometry.usda"))
            author(stage, config)
            stage.GetRootLayer().Export(str(output))
            result = {"status": "physics_authored", "runtime": runtime, "full_scene_simready_pass": False,
                      "inputs": {name: hashlib.sha256((args.package / name).read_bytes()).hexdigest()
                                 for name in ["config.json", "geometry.usda"]}}
            write_json(args.package / "build.json", result)
            result["package_sha256"] = fingerprint(args.package)
        else:
            result = validate(app, args, config, runtime)
    except Exception:
        # The worker owns its process; exceptions must retain a nonzero status.
        import traceback
        traceback.print_exc()
        sys.stdout.flush()
        sys.stderr.flush()
        os._exit(1)
    print(json.dumps(result, indent=2), flush=True)
    # Dedicated worker boundary: Isaac 5.1 can crash while closing a particle-cloth
    # stage and again while finalizing wrappers after plugin unload. Validation has
    # stopped physics, released capture/tensor resources, and closed all evidence
    # files. Let the OS reclaim this worker's remaining GPU/native resources instead
    # of running the faulty Kit teardown. Never use this entry point in a service.
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(1 if result.get("isolated_probe_pass") is False else 0)
