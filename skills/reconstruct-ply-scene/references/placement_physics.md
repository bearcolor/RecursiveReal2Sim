# Placement penetration checks and gravity settling

`simready_pass` establishes a per-asset structural contract, not penetration-free placement or landing on the intended support. Run read-only penetration diagnostics in stage 1; perform settling, contact, and interaction validation after formal admission in stage 4. Early prototype diagnostics cannot become a SimReady pass.

## Read-only penetration checks

Run after the resident service has loaded this tool version:

```bash
python -m ply_scene_reconstructor check-scene-placement \
  --socket /work/runtime/og.sock --output /work/physics/placement_v01
```

The tool neither steps physics nor moves objects. It reads current rigid-body poses and collision geometry, uses object AABBs for broad-phase filtering, then checks each convex piece with separating axes. Supported representations:

- `convexHull`, `convexDecomposition`: retrieve individual cooked convex pieces through PhysX and inspect them separately, preserving cavities. Do not collapse an entire concave mesh or furniture object into a single convex hull.
- `boundingCube` and USD Cube: inspect the actual local box and transform.
- Unsupported representations such as SDF, triangle meshes, spheres/capsules, or objects lacking valid collision geometry produce `coverage_issues`, not a penetration-free pass. Extend the corresponding geometry algorithm when needed; do not silently replace narrow-phase checks with bounding boxes.

Update collision pieces using live link poses. Physics steps without rendering may not refresh Fabric world matrices, so cached transforms cannot establish post-settling contact.

Outputs:

- `collision_snapshot.json`: objects, links, collision pieces, and world-space vertices, with resident session/revision and loaded-manifest provenance. This is diagnostic data, never visible scene geometry.
- `report.json`: object pairs, collision pieces, per-convex-pair penetration depth/separation direction, approximate locations, and coverage gaps. `location_world_m` is the overlapping AABB center, **not a PhysX contact point**. `max_piece_penetration_m` is not the globally minimal translation for a composite object.

For deforming textiles, use the separate [practical cloth criteria](cloth_simulation.md#minor-interpenetration-and-stopping-criteria): preserve overlap measurements, but do not use this rigid-proxy checker's default as an automatic rejection of minor cloth overlap. This does not relax rigid furniture, architectural junction, or joint-clearance checks.

Default tolerance is `--tolerance-m 0.003` meters. Small penetrations/gaps are `within_tolerance`; penetrations exceeding tolerance are `penetrating`. Preserve actual values. Tolerance accommodates numerical contact error and must not be repeatedly relaxed to hide overlaps. Normal adjacent contact is not penetration; complete containment inside a solid collider must still be detected.

Independent CPU verification requires NumPy / SciPy without starting a simulator:

```bash
python -m ply_scene_reconstructor check-scene-placement \
  --snapshot /work/physics/placement_v01/collision_snapshot.json --output /work/physics/replay_v01
```

Checks cover collision proxies between different objects, not self-collision between links of one object or visible meshes. Geometric overlap checks do not apply simulation collision filters: filtered pairs can still visibly intersect. Use `--exclusions exclusions.json` for justified exceptions such as intentional architectural joins; each entry must contain two object IDs and a specific reason:

```json
[{"objects": ["wall_east", "wall_north"], "reason": "Independent walls join at a measured architectural corner, without affecting passages or furniture"}]
```

Exceptions appear explicitly in the report. Never automatically ignore fixed-fixed pairs or severe furniture/support penetration. `collision_proxy_check_pass` covers only supported proxies, the inspected objects, and explicit exclusions; it does not replace full-scene physics, navigation, or image acceptance. Unknown representations and unchecked objects remain unfinished.

## Bounded settling previews

Final delivery requires [natural gravity settling for every unanchored object and deformable draping for every cloth object](simready.md#mandatory-gravity-settling-and-cloth-draping). The optional placement offset and bounded rigid-body previews below do not replace complete-scene gravity, cloth, reset, and delivery-runtime validation.

Dynamic rigid objects such as cups, books, and boxes may start slightly above their target support and settle under gravity. Confirm horizontal placement, orientation, and intended support first. Gravity will not correct a table's horizontal offset and can tip or slide objects. This rigid-body tool does not handle cloth deformation, door hinges, or drawer motion.

Queries explicitly select objects and intended supports and bound downward/upward movement, horizontal drift, and rotation:

```json
{
  "schema_version": 1,
  "objects": [{"id": "cup_01", "support_id": "desk_01", "max_drop_m": 0.10,
               "max_horizontal_m": 0.03, "max_rotation_deg": 10}],
  "settings": {"max_seconds": 3, "stable_seconds": 0.4, "min_seconds": 0.5,
               "linear_speed_m_s": 0.01, "angular_speed_rad_s": 0.02,
               "penetration_tolerance_m": 0.003}
}
```

```bash
python -m ply_scene_reconstructor settle-scene --socket /work/runtime/og.sock \
  --query /work/physics/settle_query.json --output /work/physics/settle_v01
```

- Selected objects must already be unfixed dynamic rigid bodies with gravity enabled and no movable joints. The tool does not release fixed bases, change collisions, or rewrite mass. Select dynamic support objects too, so adopting an upper object's pose does not omit movement underneath it.
- If initial penetration checks fail or collision coverage is incomplete, do not advance physics; save the rejection reason. Query `exclusions` can explicitly record architectural joins in the format above.
- Simulate no longer than the requested duration, capped at 30 seconds. Track speed, displacement, and rotation each step and stop immediately on a bound violation. Require sustained low speed, final support contact, and no penetration beyond tolerance. Final support is upward-contact evidence from collision geometry, not a contact-force or load-bearing measurement.
- The preview advances the entire physics scene, then restores every object's pose, velocity, and joints. Simulation time still advances; this does not rewind time-dependent tasks. Reject settling if an unselected object changes by more than 3 mm, 0.1 degree, or in joint position, preventing partial adoption from breaking nearby relationships.
- Save before/after collision snapshots/reports, step trajectories, original poses, and `proposed_poses.json`. Proposed poses are **root world positions and xyzw quaternions, not bounding-box centers**. Save failed results for diagnosis, but never adopt them directly.
- `settling_pass` covers selected objects under this preview's constraints, not per-asset admission, complete dynamic stability, joints, or navigation. Physics errors propagate; restoration failure terminates the service rather than rendering an unknown state.

After verifying a pass, write proposed poses into a new manifest, load it through resident `update`, and recheck. The tool never automatically overwrites the original layout. Prototype interfaces expecting box centers must convert root poses using asset center offsets instead of copying fields. Recapture affected regions as same-camera PLY / reconstruction pairs, retaining the iteration's 10 fresh random views and RGB/SAM evaluation. If settled poses break the reference layout, correct initial placement or collision proxies rather than assuming physics will fix placement errors.

## Validation and API references

Run ordinary tests with `python -m unittest discover -s tests -p 'test_scene_placement.py' -v`. Explicitly run `python tests/placement_runtime_smoke.py /work/new_smoke_output` inside an existing OmniGibson / Isaac Sim environment to test collision snapshots, real gravity drops, restoration, initial-penetration rejection, and fixed-object rejection. This synthetic fixture is not a scene's SimReady admission report.

The implementation uses installed OmniGibson live rigid-body interfaces and the [PhysX cooking / scene-query API](https://docs.omniverse.nvidia.com/kit/docs/omni_physics/107.3/extensions/runtime/source/omni.physx/docs/api/python.html). Ordinary `overlap_mesh` uses a convex approximation of the input mesh, so its results alone are not definitive penetration evidence inside concave cavities.
