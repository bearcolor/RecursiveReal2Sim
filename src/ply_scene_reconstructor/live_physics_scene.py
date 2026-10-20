"""Run a standalone scene with real gravity and checked solver-to-render updates.

Existing package loaders retain their validated cloth/FEM bindings. Legacy
packages use their diagnostic object's native physics definitions. No native
position, velocity, or kinematic-target setters are used during playback.
"""
from pathlib import Path
import argparse
import hashlib
import json
import sys


def frame_step_target(frame, fps, physics_hz):
    """Cumulative integer steps prevent rounding drift at non-divisor frame rates."""
    if frame < 0 or fps <= 0 or physics_hz <= 0:
        raise ValueError("Expected nonnegative frame and positive rates")
    return round((frame + 1) * physics_hz / fps)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--package", type=Path, required=True)
    parser.add_argument("--cameras", type=Path, required=True)
    parser.add_argument("--helpers", type=Path, default=Path(__file__).parent / "data/live_physics",
                        help="Validated live_render, rigid_render_guard and rigid_visual_binding modules")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--seconds", type=float, default=5,
                        help="Actual preparation/diagnostic simulation duration (default: 5 seconds)")
    parser.add_argument("--fps", type=float, default=24)
    parser.add_argument("--capture-every", type=float, default=1)
    parser.add_argument("--trajectory", action="store_true")
    parser.add_argument("--headless", action="store_true")
    parser.add_argument("--initial-state", type=Path,
                        help="Restore a fingerprinted measured native checkpoint once before playback")
    parser.add_argument("--support-audit", action="store_true",
                        help="Record native cooked collision geometry and pairwise support forces")
    a = parser.parse_args(argv)
    if a.seconds <= 0 or a.capture_every <= 0 or a.fps <= 0:
        parser.error("Duration and capture interval must be positive")
    package, output = a.package.resolve(), a.output.resolve()
    if output.exists():
        parser.error("Output must be a new directory")
    output.mkdir(parents=True)
    sha = lambda p: hashlib.sha256(Path(p).read_bytes()).hexdigest()
    source_sha = sha(package / "scene.usdc")
    cameras = json.loads(a.cameras.read_text())
    put = lambda p, d: Path(p).write_text(json.dumps(d, indent=2, allow_nan=False) + "\n")
    put(output / "protocol.json", {
        "package": str(package), "source_sha256": source_sha,
        "camera_sha256": sha(a.cameras), "requested_seconds": a.seconds,
        "trajectory": a.trajectory, "fps": a.fps, "physics_enabled": True,
        "playback_solver_state_setters": False, "autoplay": True,
        "initial_state": str(a.initial_state) if a.initial_state else None,
        "support_audit": a.support_audit,
        "runtime_sources": {str(p): sha(p) for p in [
            Path(__file__), Path(__file__).with_name("native_live_room.py"),
            Path(__file__).with_name("native_support_snapshot.py"),
            Path(__file__).with_name("native_scene_state.py"),
            *sorted(a.helpers.glob("*.py")),
        ]},
        "scope": "Live gravity and display diagnostic; not complete SimReady acceptance",
    })
    sys.path.insert(0, str(a.helpers.resolve()))
    sys.path.insert(0, str(package / "runtime"))
    sys.path.insert(0, str(package / "runtime_support"))
    loader = package / "run_scene.py"
    if loader.exists():
        source = loader.read_text()
        delimiter = "\nroom=Room()\n"
        if source.count(delimiter) != 1:
            raise ValueError("Unsupported package loader structure; preserve it for review")
        prefix = source.split(delimiter)[0]
        prefix = prefix.replace("P/'runtime/cameras.json'", f"Path({str(a.cameras.resolve())!r})")
        sys.argv = [str(loader), "--headless", "--seconds", str(a.seconds),
                    "--output", str(output / "package_loader")]
        if not a.headless:
            sys.argv.remove("--headless")
        g = {"__file__": str(loader), "__name__": "__live_physics_package__"}
        (output / "executed_loader_prefix.py").write_text(prefix)
        exec(compile(prefix, str(loader), "exec"), g)
        room = g["Room"]()
        app, np = g["app"], g["np"]
    else:
        from .native_live_room import create_room
        room, app, np = create_room(package, a.cameras.resolve(), output, a.headless)
    from rigid_render_guard import RigidRenderGuard
    from rigid_visual_binding import RigidVisualBinding
    # Independently verify visual state even for older package loaders without guards.
    guard = RigidRenderGuard(room.stage, room.tensor)
    assert guard.paths == list(guard.view.prim_paths), "Rigid body order does not match native view"
    display = RigidVisualBinding(room.stage, guard)
    from .native_scene_state import NativeSceneState
    native_state = None
    try:
        native_state = NativeSceneState(room, guard, package / "scene.usdc")
        if a.initial_state:
            put(output / "state_restoration.json", native_state.restore_once(a.initial_state))
            room.update_visuals()
            display.sync()
    except Exception:
        import traceback
        import omni.kit.app
        (output / "state_initialization_failure.txt").write_text(traceback.format_exc())
        omni.kit.app.get_app().post_quit(1)
        display.close()
        if native_state:
            native_state.close()
        guard.close()
        room.close()
        app.close()
        raise
    initial = guard.state()
    put(output / "rigid_paths.json", guard.paths)
    authored_initial = initial["transforms"].copy()
    states, times, speeds, checks, forces = [], [], [], [], []
    support = None
    try:
        if a.support_audit:
            from .native_support_snapshot import NativeSupportSnapshot
            metadata = json.loads((package / "scene_package.json").read_text())
            support = NativeSupportSnapshot(room.stage, room.tensor, guard.paths, metadata["objects"])
            put(output / "collision_initial.json", support.capture(initial["transforms"],
                {"scene_sha256": source_sha, "physics_steps": room.steps[0]}))
    except Exception:
        import traceback
        import omni.kit.app
        (output / "support_initialization_failure.txt").write_text(traceback.format_exc())
        omni.kit.app.get_app().post_quit(1)
        if support:
            support.close()
        display.close()
        native_state.close()
        guard.close()
        room.close()
        app.close()
        raise
    print("LIVE_READY", len(guard.paths), "bodies", flush=True)

    def soft_state():
        result = {}
        for oid, (kind, view) in room.views.items():
            getter = view.get_positions if kind == "cloth" else view.get_sim_nodal_positions
            result[oid] = getter().detach().cpu().numpy().copy()
            if kind == "cloth":
                result[oid + "__masses"] = view.get_masses().detach().cpu().numpy().copy()
        return result

    initial_soft = soft_state()

    def observe(capture=False, initial_capture=False):
        room.update_visuals()
        before = guard.state()
        soft_before = soft_state()
        for key, value in soft_before.items():
            assert np.isfinite(value).all(), ("Nonfinite native deformable state", key)
            if key.endswith("__masses"):
                assert np.array_equal(value, initial_soft[key]), ("Physics reset cloth masses", key)
        display.sync()
        if capture:
            room.render.capture(output / ("initial" if initial_capture else "frames"),
                                room.time, room.steps, readback=False, warmup=8)
        after = guard.state()
        soft_after = soft_state()
        assert all(np.array_equal(v, soft_after[k]) for k, v in soft_before.items()), "Rendering changed native deformable state or mass"
        delta = guard.compare(before, after)
        assert max(delta.values()) == 0, ("Rendering changed solver state", delta)
        check = guard.audit()
        assert check["pass"], ("Display does not match physics", check)
        states.append(after["transforms"])
        speeds.append(after["velocities"])
        times.append(room.time)
        checks.append({"seconds": room.time, "physics_steps": room.steps[0],
                       "render_state_unchanged": True,
                       "max_position_error_m": check["max_position_error_m"],
                       "max_rotation_error_deg": check["max_rotation_error_deg"]})
        if support:
            forces.append(support.contact_forces(room.dt))
        # An interrupted process must retain its measured states, not only images.
        # Replace atomically so a reboot cannot turn the previous sample into a
        # partially written archive. This is evidence, not a scene-pose override.
        temporary = output / "observed_partial.tmp.npz"
        np.savez_compressed(temporary, times=np.array(times),
            transforms=np.array(states), velocities=np.array(speeds),
            initial=authored_initial, final=after["transforms"])
        temporary.replace(output / "observed_partial.npz")
        if capture:
            print("LIVE_CAPTURE", round(room.time, 4), "steps", room.steps[0], flush=True)
        return after

    try:
        observe(True, initial_capture=True)
        hz = round(1 / room.dt)
        start_steps, start_time = room.steps[0], room.time
        if a.trajectory:
            for i, view in enumerate(cameras["views"]):
                target = start_steps + frame_step_target(i, a.fps, hz)
                room.step(target - room.steps[0])
                room.render.move(view)
                observe(True)
                if i % 24 == 0:
                    put(output / "progress.json", {"completed_frames": i + 1,
                        "total_frames": len(cameras["views"]), "physics_steps": room.steps[0],
                        "simulation_seconds": room.time})
        elif a.headless:
            target = start_steps + round(a.seconds * hz)
            stride = max(1, round(a.capture_every * hz))
            while room.steps[0] < target:
                room.step(min(stride, target - room.steps[0]))
                observe(True)
                put(output / "progress.json", {"simulation_seconds": room.time,
                    "physics_steps": room.steps[0], "requested_seconds": a.seconds})
        else:
            import omni.ui as ui
            from omni.kit.viewport.utility import get_active_viewport
            viewport = get_active_viewport()
            if viewport:
                viewport.camera_path = str(room.render.cam.GetPath())
            state = {"playing": True}
            window = ui.Window("Scene — live physics", width=310, height=115)
            with window.frame:
                with ui.VStack():
                    label = ui.Label("Physics running")
                    with ui.HStack():
                        ui.Button("Play", clicked_fn=lambda: state.update(playing=True))
                        ui.Button("Pause", clicked_fn=lambda: state.update(playing=False))
            last_check = room.time
            while app.is_running():
                if state["playing"]:
                    room.step(max(1, hz // 60))
                room.update_visuals()
                display.sync()
                app.update()
                label.text = f'{"Running" if state["playing"] else "Paused"} | {room.time:.2f} s | {room.steps[0]} steps'
                if room.time - last_check >= 1:
                    observe()
                    put(output / "progress.json", {"physics_playing": state["playing"],
                        "physics_steps": room.steps[0], "simulation_seconds": room.time,
                        "render_state_verified": True})
                    last_check = room.time
        final = guard.state()
        np.savez_compressed(output / "rigid_trajectory.npz", times=np.array(times),
            transforms=np.array(states), velocities=np.array(speeds),
            initial=authored_initial, final=final["transforms"])
        final_soft = soft_state()
        np.savez_compressed(output / "soft_initial_final.npz",
            **{k + "__initial": v for k, v in initial_soft.items()},
            **{k + "__final": v for k, v in final_soft.items()})
        if a.support_audit:
            from pxr import UsdGeom
            visible = {}
            if hasattr(room, "references"):
                for oid, ref in room.references.items():
                    visible[oid] = {"path": str(ref["mesh"].GetPath()),
                                    "points": np.asarray(ref["mesh"].GetPointsAttr().Get())}
            else:
                for oid, (_, mesh) in room.bindings.items():
                    visible[oid] = {"path": str(mesh.GetPath()),
                                    "points": np.asarray(mesh.GetPointsAttr().Get())}
            np.savez_compressed(output / "soft_visible_final.npz",
                                **{k: v["points"] for k, v in visible.items()})
            put(output / "soft_visible_paths.json", {k: v["path"] for k, v in visible.items()})
        put(output / "display_checks.json", checks)
        if support:
            put(output / "collision_final.json", support.capture(final["transforms"],
                {"scene_sha256": source_sha, "physics_steps": room.steps[0]}))
            np.savez_compressed(output / "contact_forces.npz", times=np.array(times),
                                forces=np.array([v[0] for v in forces]),
                                net_forces=np.array([v[1] for v in forces]))
        native_state.save(output / "native_state", simulated_seconds=room.time - start_time,
                          physics_steps=room.steps[0] - start_steps)
        put(output / "report.json", {
            "source_sha256": source_sha, "source_unchanged": sha(package / "scene.usdc") == source_sha,
            "physics_steps": room.steps[0], "new_physics_steps": room.steps[0] - start_steps,
            "simulation_seconds": room.time - start_time, "native_rigid_bodies": len(guard.paths),
            "display_verified": all(c["max_position_error_m"] <= 1e-5 for c in checks),
            "maximum_body_displacement_m": float(np.linalg.norm(final["transforms"][:, :3] - authored_initial[:, :3], axis=1).max()),
            "full_scene_simready_pass": False,
        })
        assert sha(package / "scene.usdc") == source_sha
    except Exception:
        import traceback
        import omni.kit.app
        (output / "failure.txt").write_text(traceback.format_exc())
        omni.kit.app.get_app().post_quit(1)
        raise
    finally:
        if support:
            support.close()
        display.close()
        native_state.close()
        guard.close()
        room.close()
        app.close()


if __name__ == "__main__":
    main()
