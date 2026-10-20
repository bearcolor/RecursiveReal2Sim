# Standalone Isaac Sim runtime

OmniGibson remains the asset source and construction tool. Scenes intended for viewing, navigation, and physics interaction can be delivered as standard USD with native material dependencies, without BEHAVIOR task evaluation. Exporting USD does not automatically support OG Python state effects such as particles, heating, or wetness; implement and validate these separately if requested.

Prefer the [resident OmniGibson service](resident_runtime.md) for construction and iteration, keeping the scene loaded for incremental edits. Use its `export` command, or call the following in an initialized OmniGibson environment with placement and materials configured for the current stage:

```python
from ply_scene_reconstructor.export_isaac_scene import export_scene
export_scene(env, output_directory)
```

The output directory must not exist. Export reads current object/link poses from Fabric, preserves joints, rigid bodies, and collisions, copies required native textures and OG MDL, and removes process-specific render graphs. `scene_package.json` records objects, resource summaries, and render settings. The dataset and key are needed only during construction, but the package still contains licensed assets and is not committed or publicly redistributed by default.

Link poses alone do not preserve an open door: PhysX may reset joints to zero when initializing an articulation. `standalone-isaac-scene-v2` also writes actual joint positions and velocities through `PhysicsJointStateAPI`, converting runtime radians to USD degrees and using meters for translation. It does not alter pivots or add drives to freeze the image. Re-export v1 packages with the current tool.

Run with the target Isaac Sim Python:

```bash
python -m ply_scene_reconstructor render-isaac-views --scene-dir /path/to/package \
  --cameras /path/to/cameras.json --output /path/to/new_render
```

The tool opens the USD, runs a ground-contact probe, renders each camera, and checks that the process has not imported OmniGibson. Construction must include a settled sphere named `floor_contact_probe`; export records its position, radius, and resting height. Standalone validation drops an equal-sized sphere from above and checks landing-height error. Container validation mounts only the scene package, tools, and cameras, without the dataset or key.

After stepping physics, the tool checks every exported joint state and writes `joint_initialization_check.json`. Rendering stops if a position changes by more than 2% of its travel; unbounded revolute and prismatic joints use 1 degree and 1 cm respectively. Distinguish lost export state from motion/collision still present in the source scene, then repair and re-export instead of skipping the check. Preserved initialization does not prove full joint motion or scene interaction.

## Live physics is the default delivery

**Final delivery starts after settling, not before it.** Run real physics on the complete scene first. A loose cup must fall and an unsupported plate must tip during preparation; repair remaining support problems, then save the actual stable result as the version's initial state. Final USD packages, viewer entrypoints, cover images and videos must all refer to this same saved state. An authored placement that will settle only after the user opens it is not a final scene.

Use **5 seconds of actual simulation** as the default preparation interval, following the user's current requirement. Do not apply a blanket 60-second wait to every scene. If an object remains visibly unsupported or unstable, diagnose and repair that object, then repeat the short check; five elapsed seconds alone do not certify its support. Preserve earlier longer runs as historical evidence with their true durations.

Preserve rigid poses and velocities, articulation state, included cloth/soft-body state and their real attachments. Saving only rendered transforms while losing joint or deformable state on reload is incomplete. A one-time native state restoration during initialization is permitted for a fingerprinted saved checkpoint; it must restore measured simulation results, preserve physical parameters, and be explicitly distinguished from playback. Do not repeatedly reset poses, zero velocities, relax the deformable rest state or use per-frame state setters to hold a picture still.

Compare the loader's state and display bindings with every active native cloth/FEM body in the USD. A legacy loader may bind a repaired blanket while omitting existing pillows or cushions. Successful restoration of its partial list is not complete scene restoration; reject the checkpoint until all included deformables are covered.

Reload the saved version in a fresh process, verify its first presented physical state matches the saved settled result, and continue stepping to check support and stability. Record settling duration, the stability observation window and criteria, saved-state hashes, reload error and subsequent motion. Elapsed time alone is not a settling pass. Preserve failed or still-moving objects as unresolved; do not publish them as final simply because simulation ran.

Use `ply-scene live-physics-scene` in the Isaac Sim Python environment to capture actual physics and check solver-to-render consistency:

```bash
ply-scene live-physics-scene --package PACKAGE --cameras CAMERAS --output PREPARE \
  --headless --seconds 5 --support-audit
ply-scene live-physics-scene --package PACKAGE --cameras CAMERAS --output RELOAD \
  --initial-state PREPARE/native_state --headless --seconds 5 --support-audit
```

Outputs must be new directories. Inspect `report.json`, `state_restoration.json`, display checks, actual contact coverage, and the saved state; an exit code alone does not establish success. The native checkpoint records measured state and initially has `settled_delivery_pass: false`. `bundle_live_runtime` creates a portable launcher for a new package without replacing its original loader. Its normal entry requires fingerprinted settled-state acceptance with support, stability, and fresh-reload evidence; `--diagnostic-unsettled` is only for explicitly unfinished diagnostics. Freeze runtime source files during validation so later edits cannot change the code loaded by an in-progress run.

Official scene launchers must then start real physics automatically from that verified state. Delivered videos must advance real physics between frames, including rigid bodies, articulations and included deformables. Do not conceal unsupported placement by stopping the timeline, disabling gravity, making loose props kinematic, replaying authored poses, or rendering a frozen reconstruction. Genuine architectural and mounting constraints remain in place and require the [support audit](placement_physics.md#whole-scene-support-and-mounting-audit).

Zero-time [Replicator subframes](https://docs.isaacsim.omniverse.nvidia.com/5.1.0/replicator_tutorials/tutorial_replicator_getting_started.html) may converge a render of the current physical state. They do not advance simulation and cannot replace physics steps between video frames. For a video, record physics frequency, actual completed steps, simulation time, camera-frame mapping, capture frequency and any playback speed change. Use cumulative step targets to avoid rounding drift. Clearly label deliberately frozen diagnostic or historical replay captures; these are not the default live scene or dynamic acceptance evidence.

Verify that the rendered transforms match the native solver after stepping: Fabric can otherwise keep displaying the authored pose while PhysX has moved the object. One-way solver-to-render updates may synchronize display but must not write solver poses, velocities or masses. Deformable visual updates must target a separate nonphysical skin, not recook the active simulation mesh. Confirm that rendering leaves native rigid and deformable states unchanged and does not silently reset physics. Preserve before/after images, motion traces and source fingerprints. Merely loading physics schemas, showing a Play icon or recording a nonzero frame count does not establish live behavior.

Settle and inspect every included object on its actual support, correct placement or collision defects, save accepted changes under a new version, and repeat from a fresh load. Keep gravity active in the delivered version; settling is not permission to freeze it. Preserve failed runs and unresolved support cases rather than presenting a stable-looking image as a pass.

Match PLY intrinsics and pass results to `ply-scene make-review-pairs`, `ply-scene compare-views`, and `ply-scene evaluate-sam3-views`, reporting the actual backend and physical capture state. Record standalone operation, visual quality, navigation, and joint validation separately. On the first export, compare OG and Isaac Sim with the same cameras; fix lighting, material, or pose differences in the export/runtime settings before continuing scene scoring.
