# Resident OmniGibson Rendering and Incremental Loading

Keep one OmniGibson process and its loaded scene throughout iteration instead of restarting the simulator or rebuilding the Environment for each camera request. The client uses only the Python standard library and a local Unix socket. All simulator operations run serially on the service's main thread. Idle time and capture do not advance physics or continuously consume GPU rendering time.

## Start once, request repeatedly

Start the service in the project's working OG environment. Containers must mount the socket directory and project workspace at the same absolute paths used by the client. Reuse existing read-only dataset/key mounts; do not include them in requests or logs. For a root-run container, pass the host user's UID as `--owner-uid`; socket permissions are 0600.

```bash
OMNIGIBSON_HEADLESS=1 python -m ply_scene_reconstructor og-scene-service serve \
  --scene-builder /work/build_scene.py --scene-dir /work/reconstruction_v1 \
  --socket /work/runtime/og.sock > /work/runtime/worker.log 2>&1
```

This is a persistent foreground command; run it under the project's persistent process/container management. Wait for `og.ready.json` and a successful `status` response before submitting work. The ready file is not a live health check. Do not rerun startup for each request.

```bash
python -m ply_scene_reconstructor og-scene-service status --socket /work/runtime/og.sock
python -m ply_scene_reconstructor og-scene-service update --socket /work/runtime/og.sock --scene-dir /work/reconstruction_v2
python -m ply_scene_reconstructor render-og-views --socket /work/runtime/og.sock \
  --cameras /work/batch_6102/cameras.json --output /work/batch_6102/omnigibson
python -m ply_scene_reconstructor og-scene-service export --socket /work/runtime/og.sock --output /work/checkpoint_v2
```

Capture a version only after `update` succeeds. Persist changes in the project manifest and versioned assets before requesting incremental loading. Results include the session ID, process PID, revision, loaded manifest hash, initial load duration, and incremental update duration. Each capture saves this provenance and actual camera poses/intrinsics. Never report a new on-disk manifest hash as a scene that has not loaded. Output directories must be new.

Record ordinary construction through the [scene recorder](scene_recording.md) by wrapping incremental update and fixed-camera capture with `record --scene-dir NEW_VERSION --title "Edit description"`. Log meaningful edit batches, not every API call. This uses existing `status/update/render/export` commands and does not require upgrading or restarting the worker. Random-view evaluation remains separate.

After interruption, inspect the same log with `scene-recorder status --log LOG` and finish pending steps with `scene-recorder resume --log LOG` before further edits. Completed captures can recover offline; supply `--socket` if missing outputs require the saved version loaded in OG. Recovery verifies state before any update, preserves original attempts, and labels new captures with their actual time. It does not restart the worker itself or reproduce unrecorded physics motion.

`ply-scene render-og-views --scene-builder ...` remains an explicit one-shot compatibility entry point, not the default for iteration. Stop the service explicitly with `ply-scene og-scene-service shutdown --socket ...`. Client timeout does not mean a task was never executed: inspect the process, logs, and outputs before retrying updates or renders. A command failure terminates the service; never render from a partially updated state. Verify the old process has exited before removing stale socket/ready files and restarting from the saved manifest.

## Scene builder interface

The project's `build_scene.py` provides three functions. Do not enter a UI loop at module scope:

- `build_scene(scene_dir)`: create the Environment only at service startup, perform initialization required by the current stage, and return the environment.
- `describe_scene(env)`: return provenance such as the loaded manifest path/hash, current stage, and prototypes awaiting SimReady validation.
- `update_scene(env, scene_dir)`: validate new inputs, update affected objects, then save the updated environment description and return a change report. Never call `build_scene()` again or recreate the whole Environment.

Projects using this skill's `objects` / `simready` / `visual_prototypes` format can use `og_scene_manifest.py`:

```python
from ply_scene_reconstructor.og_scene_manifest import read_manifest, apply_update

# After the initial build_scene call, save a snapshot matching the inputs actually loaded.
env._reconstruction_manifest = read_manifest(scene_dir / "scene_manifest.json")

def update_scene(env, scene_dir):
    after = read_manifest(scene_dir / "scene_manifest.json")
    report = apply_update(env, env._reconstruction_manifest, after)
    env._reconstruction_manifest = after
    return report
```

This helper retains `ply_scene_reconstructor.simready.admission.preflight` for formal assets; visual prototypes must explicitly declare `simready_status: pending`. Position/orientation/joint-state changes update directly. Model, scale, and physics changes reload only affected objects. Unchanged instances persist, with other object states restored after structural initialization. Formal dimensions come from checked USD files; prototypes allow positive uniform scale only. Write assets and dependencies to new immutable version paths; never overwrite files already referenced by the USD layer cache.

Submit material changes through the manifest's `material_overrides` file. Additions and value changes apply directly; deleted parameters reload only affected objects to restore native values. This keeps restart and resident-update configurations identical instead of creating hidden in-process patches. Coordinate-system, global physics, scene-type, or service-code changes require explicit restart; adding objects should not restart the whole scene.

Before adding, removing, or replacing assets, save unchanged object states, stop the physics timeline, edit USD, and restore the timeline and states. This does not restart the process, Environment, or all assets, and prevents native articulation loading/collider rebuilds from invalidating PhysX tensor views midway through loading. Pose, color, and render-only changes do not stop the timeline. Structural initialization may step physics; capture does not. This is not a substitute for stage-four physics tests. Retain prototype and interaction tasks, and do not equate rendering success with dynamic stability. Export reads the current runtime state; standalone Isaac Sim validation still follows [isaac_runtime.md](isaac_runtime.md).

## GPU memory and paired review

The service supports `check_placement` and `settle_preview`, invoked by `ply-scene check-scene-placement --socket` and `ply-scene settle-scene --socket`; see [placement physics checks](placement_physics.md). The first reads live collision geometry. The second advances physics within bounds, restores object states, and saves proposed poses without changing the manifest or revision. Adoption requires a new manifest and `update`. If an old worker lacks these commands, checkpoint and restart once for the service upgrade. Do not send unknown commands to old workers or restart for every check.

A resident process retains GPU memory. Schedule PLY and SAM 3 work according to available memory: render the round's PLY first, then run evaluations that fit while the resident worker is idle. Concurrent GPU tasks are optional. If memory is insufficient, document the reason, checkpoint, explicitly shut down for the larger task, and restore afterward. Unconditional shutdown each round is not resident operation.

The random-camera and review contract is unchanged: 10 views with a fresh seed per round plus necessary local diagnostics, shared camera files for PLY and OG, and pairs created by `ply-scene make-review-pairs`. Faster service does not permit stale reconstruction captures, fewer views, changed resolution, or relaxed scores.

Validate the resident implementation with at least two consecutive captures sharing the same session ID/PID and no second full load. Then update one pose and one asset and verify that only expected objects change. Record actual timings; startup savings do not imply proportional acceleration of GPU rendering itself.
