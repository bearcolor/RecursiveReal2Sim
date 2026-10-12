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

Rendering uses [Isaac Sim 5.1 Replicator captures with zero time steps](https://docs.isaacsim.omniverse.nvidia.com/5.1.0/replicator_tutorials/tutorial_replicator_getting_started.html), keeping physics fixed across a camera batch. Match PLY intrinsics and pass results to `ply-scene make-review-pairs`, `ply-scene compare-views`, and `ply-scene evaluate-sam3-views`, reporting the actual backend. Record standalone operation, visual quality, navigation, and joint validation separately. On the first export, compare OG and Isaac Sim with the same cameras; fix lighting, material, or pose differences in the export/runtime settings before continuing scene scoring.
