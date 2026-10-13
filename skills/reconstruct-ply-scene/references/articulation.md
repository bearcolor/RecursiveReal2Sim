# Design interactive objects using OmniGibson structures

Use this reference to check interactions in reused assets or build missing cabinets, drawers, washing-machine doors, and similar objects in Blender. Treat the installed OmniGibson loader and comparable assets as executable references; APIs can vary by version.

Follow the four priorities: object presence/pose/dimensions, color, shape, then SimReady correctness. Preserve native joints early and record interaction gaps without delaying placement for friction tuning, drive forces, or full travel tests. When splitting parts during the shape stage, inspect real joint references and preserve cavities and pivot layouts. Complete physics parameters and the dynamic validation below in stage 4. An open-door pose in a static preview is not an implemented interaction.

## Inspect references before designing

1. Select design references by category, part count, and opening mechanism. An asset with incompatible dimensions may be a reference without qualifying for reuse. Prefer cabinet-door hinges for cabinet doors and drawer slides for drawers.
2. Use `ply-scene decode-asset` to inspect the model and `.inspection.json`, or run this on an existing USD:

   ```bash
   python -m ply_scene_reconstructor inspect-articulation \
     --usd /work/reference/cabinet.usda --output /work/reference/cabinet_joints.json
   ```

3. Record the reference category/model and exact joint path, then inspect:
   - `PhysicsRevoluteJoint` / `PhysicsPrismaticJoint`, body0/body1, and parent/child links.
   - `physics:axis`, `localPos0/1`, `localRot0/1`, lower/upper limits, drives, damping, friction, and authored joint-collision settings.
   - Both link transforms and their actual geometry. The axis belongs to the **joint's local frame**; `axis=Z` alone does not establish a vertical world-space axis.
   - USD revolute limits use degrees and prismatic limits use stage length units; OmniGibson controls usually use radians/meters. Inspect the conversion chain to avoid mixing units.

Inspection reports encode unbounded USD values such as `inf` / `-inf` as strings, avoiding nonstandard JSON `Infinity` values.

## Blender and USD / URDF

- Split objects into rigid links for the base, each door, and each drawer. Attach handles to their moving link or through a fixed joint; do not leave them attached to the cabinet body.
- Define closed poses, pivots, and local part origins explicitly. Place hinges at door edges and drawer axes along the slides. Recompute both local joint frames from the new object's actual dimensions instead of copying reference positions.
- Revolute/prismatic limits must be reachable, avoid penetration, and match the intended opening motion. Test small positive and negative motions to verify the axis sign. Allow adequate wall thickness, door gaps, and handle clearance.
- Preserve visual meshes and materials when reusing or editing assets. New geometry must follow the [asset modeling boundaries](assets.md#object-identity-and-modeling-boundaries); passing joint or collision tests cannot legitimize simple visual substitutes. Bind suitable native materials, create UVs as needed, and never bake scan textures. Generate collisions, mass, and inertia per link. Preserve cavities in containers and cabinets; avoid convex hulls that seal openings or weld drawers to their bodies.
- Use the current OmniGibson URDF conversion workflow or explicit USD Physics articulations. Blender hierarchies, ordinary USD exports, and animation keyframes do not replace runtime joints. Check rigid bodies, collisions, articulation roots, fixed bases, and mass properties.
- For states such as `Open`, `Inside`, or toggles, inspect the reference asset's abilities, category, metadata links, and corresponding state-class requirements. Rotation alone does not establish compatibility with all BEHAVIOR predicates.
- Check extensions accepted by the runtime loader before import. OmniGibson 3.9.3 `add_asset_to_stage` accepts `.usd` / `.usda`, not `.usdc`; binary USD may use a `.usd` suffix. Being readable by usd-core does not establish simulator import compatibility.
- Ordinary `USDObject` / furniture joints are usually passive in OmniGibson. Even with USD DriveAPI, `joint.set_pos(..., drive=True)` may be rejected because `is_driven=False`. Test passive doors using bounded `set_effort` torques with physics steps or actual robot contact. Do not alter internal flags to impersonate a controllable robot, or use teleportation to bypass dynamic validation.

## Dynamic validation

After loading in OmniGibson, record each movable joint at closed, intermediate, near-limit, and returned-closed positions with images and actual physics steps. Verify:

- Drives/forces produce motion, joint coordinates agree with physical door/drawer movement, and fixed cabinet bodies neither drift nor become unstable.
- Doors and handles move together; links avoid unintended penetration; limits and collision blocking work. Teleporting a joint position does not prove dynamic interaction.
- Open interiors are accessible, colliders do not block placement/grasp paths, and the object is stable after closing.
- If OmniGibson states such as `Open` / `Inside` are claimed, query and validate them. Explicitly leave unsupported capabilities unfinished.

Restore interactive objects to their PLY capture poses before final image comparisons. Report image metrics and interaction checks separately; neither substitutes for the other.

Official references: [DatasetObject](https://github.com/StanfordVL/BEHAVIOR-1K/blob/main/OmniGibson/omnigibson/objects/dataset_object.py), [asset conversion utilities](https://github.com/StanfordVL/BEHAVIOR-1K/blob/main/OmniGibson/omnigibson/utils/asset_conversion_utils.py), and [object states](https://behavior.stanford.edu/omnigibson/object_states.html).
