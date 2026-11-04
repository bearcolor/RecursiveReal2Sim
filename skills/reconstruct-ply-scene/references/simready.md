# Formal SimReady Admission and Missing Assets

## Whole-scene objective and official tools

Use [rigid-object SimReady Rate](simready_rate.md) for staged delivery: the provisional target is 80% of rigid/articulated targets with all critical rigid and scene conditions passing. Maintain the [persistent readiness ledger](rigid_readiness_ledger.md), including failed, unverified, and needs-retest records. Architecture and deformable results remain separate from that percentage. Full whole-scene acceptance remains a separate, stronger claim. Define the inventory, physical representations, intended joints/tasks, runtime, fidelity tolerances, and measurable acceptance criteria early. Keep the complete room and its contents present during final tests. Detailed repair can follow the visual working priorities, but physics requirements must not be discovered only after furnishing.

Apply the [current textile and suspended-bag scope](cloth_simulation.md#current-textile-scope) before freezing the delivered inventory: retain bedding, curtains, and bags resting on supporting surfaces; explicitly defer other hanging/draped textiles and suspended bags. Whole-scene physics checks cover every object in that declared composition. Record omitted source objects separately; scope deferral is neither a physics pass for an omitted object nor complete scan coverage. Objects still present cannot evade checks by being labeled deferred. A scope change requires a new contract/snapshot and affected evidence, not relabeling old failures.

Use [official SimReady tools and whole-scene acceptance](official_simready.md) for NVIDIA profile validation, optional-feature requirements, Benchmark discovery, and the version-bound final evidence audit. Prefer official implementations of standard asset checks; retain project-specific provenance, support, scan fidelity, and scene behavior checks. The legacy admission path below remains a project gate and compatibility mechanism, not proof that official profiles or the complete room pass. Replace overlapping checks only after comparing their actual coverage, rather than deleting working checks on the assumption of equivalence.

## Fourth priority: distinguish visual prototypes from formal physics scenes

Follow [SKILL.md](../SKILL.md): presence, pose, and dimensions first, then color, shape, and finally SimReady correctness. Complete admission requirements here apply to stage four and final physics delivery. They do not prevent corresponding objects with unverified physics from entering early visual prototypes.

- The visual-prototype entry point checks loading, normal display, units, pose, dimensions, inter-object penetration, and whole-scene support/mounting while preserving native physics structures. Support is an early placement requirement, not deferred until stage four. An unsupported object remains a reported failure even when frozen for inspection. Do not dismantle working joints to improve appearance. If physics blocks inspection, use an explicitly marked static preview copy, retaining the original, actual issues, and tasks. Do not claim interaction or navigation support.
- Record `simready_status: pending` for unfinished physics validation and retain required joints and physics requirements. Never set `required_movable_joints` to 0, fabricate reports, or turn failures into passes to admit an asset. Static opening states are for display, not joint validation.
- Project entry points explicitly distinguish visual prototypes from formal physics loading. Prototype paths do not borrow `ply_scene_reconstructor.simready.admission.preflight` pass claims; formal paths still invoke the existing checker strictly. No new option skips failures while reporting success. Retain actual completed structural/runtime checks; a priority change does not require repeating them.
- Stage four completes each actual object's physics structures. All assets must pass the following gate before formal physics admission, followed by measured dynamics and navigation. Final delivery cannot contain unverified visual substitutes.

## Meaning of admission

`reconstruction-rigid-v1` defines this project's rigid-body/articulated-asset admission requirements using [NVIDIA SimReady physics guidance](https://docs.omniverse.nvidia.com/simready/latest/simready-asset-creation/physics-best-practices.html) and USDPhysics. It is not NVIDIA certification and does not cover cloth, fluid, or sensor simulation. Rigid approximations of cloth are allowed only in explicitly marked visual prototypes with pending physics. They cannot satisfy final cloth acceptance. The current rigid-body checker does not certify deformable cloth; retain pending status until cloth-specific structural and runtime validation is available and passes.

`simready_pass` means the current USD passes structural checks and may enter runtime validation. Still check grounding/contact, collision space and traversability, penetration, stability, and every required opening joint. Fixed cabinets need anchored bases; kinematic doors/drawers do not substitute for movable mechanisms. The loader anchors the base, and standalone Isaac Sim export must preserve that fixed joint. Save runtime evidence and image acceptance separately; structural success does not imply either.

Use [penetration checking and gravity settling](placement_physics.md) for scene placement: check overlap per collision part; small items may settle onto specified supports in bounded dynamic previews before candidate poses are saved and reviewed. Checking collision proxies or passing settling does not replace per-asset admission, real-joint tests, or navigation validation.

Checks cover the default root, metric Z-up and explicit kilogram units, finite geometry and mesh topology, visible-surface materials and external USD dependencies, collision and dynamic-mesh approximations, per-link mass/center of mass/inertia/principal axes, physical friction/restitution, joint targets/finite travel/local frames, articulation roots, and rigid-body hierarchy. The checker cannot prove proxy fidelity to every detail, native material provenance, or complete visible-object coverage. Verify these through provenance, collision inspection, and runtime tests.

## Mandatory gravity settling and cloth draping

Natural settling is a required part of this project's final SimReady standard, not an optional visual refinement. Static renders, structural `simready_pass` reports, and plausible hand-authored poses do not establish it.

- **Cover every object.** Record its support and whether it rests freely, belongs to anchored architecture, or has a real mounting/hanging connection. All unanchored objects, including large furniture and small props, must remain dynamic with gravity enabled. Preserve genuine anchors, joints, and attachments; walls and mounted fixtures need not fall. Remove prototype-only pose locks from free objects in a new candidate version. `fixed_base`, kinematic control, disabled gravity, or continually resetting poses cannot substitute for physical support.
- **Simulate every included cloth object as cloth.** Included textiles must deform under gravity, drape onto actual supporting surfaces, or hang from physically represented attachments. Use suitable volumetric soft-body simulation for included pillows and mattresses instead of treating them as thin cloth. Configure a suitable deformable mesh, mass, material response, collisions, and self-collision as needed; material appearance alone is insufficient. Constrain only the parts actually attached to a rail or other support, leaving the remaining cloth free to deform. A rigid folded mesh, a whole garment falling as one solid object, or a frozen drape does not pass. Deferred hanging garments are omitted under the scope rule, not admitted as rigid substitutes.
- **Run physics in the complete scene.** Advance actual physics steps with gravity and the required rigid-body/cloth solver enabled, keeping nearby furniture, supports, and objects present. Rendering frames alone is not simulation. Release unsupported objects from justified initial placements and allow them to reach equilibrium. An object already resting correctly need not visibly fall, but its dynamic response must be verified with a controlled release or perturbation followed by reset. Do not expect gravity to repair horizontal placement.
- **Measure stable outcomes.** Declare settling duration, a sustained stability interval, motion limits, and contact/penetration tolerances before running. Check rigid-body linear/angular motion and cloth particle motion/deformation, actual support contact, and retained attachments. For cloth, use the [practical acceptance criteria](cloth_simulation.md#practical-acceptance): bounded micro-motion and transient speed peaks are acceptable when they do not visibly disturb the drape, cause drift or unacceptable penetration, or impair required interactions. Minor localized cloth interpenetration is also acceptable under those practical criteria when support, appearance, and required interactions remain adequate. Do not impose zero velocity, zero cloth penetration, or a rigid-body cutoff as an automatic cloth failure. Reject persistent floating, falling through supports, unacceptable penetration, sliding, tipping, or solver instability. Recheck scan-relative pose, dimensions, and appearance after settling; excessive drift is a reconstruction failure even if the final pose is physically stable. Repeat after reset to verify acceptable outcomes, without requiring identical particle trajectories.
- **Preserve evidence and working physics.** Save the manifest/USD fingerprints, runtime version, gravity, time step, solver and attachment settings, initial/final rigid and cloth states, trajectories or measurements, and before/after images. Save the accepted settled state with its deformable representation and constraints, then reload and repeat validation in the actual delivery runtime. Do not replace the verified result with a frozen mesh or disable dynamics for delivery.

`ply-scene settle-scene` is a bounded rigid-body preview, not a cloth validator or a whole-scene acceptance tool. The existing `reconstruction-rigid-v1` admission path cannot establish cloth readiness. Missing cloth support in a loader/exporter, incomplete object coverage, or absent runtime evidence leaves final SimReady acceptance **pending/failed**; do not bypass the gate or relabel a rigid approximation as cloth-ready. Gravity and cloth acceptance is additional to joint, navigation, collision, and visual checks.

## Check → convert → recheck

Save a physical contract `spec.json` for each object. Values are object-specific estimates, not universal defaults:

```json
{
  "id": "bed_north_bunk",
  "category": "bunk_bed",
  "role": "fixed",
  "required_movable_joints": 0,
  "mass_kg": 65,
  "static_friction": 0.6,
  "dynamic_friction": 0.5,
  "restitution": 0.05,
  "collision_strategy": "existing",
  "preserve_cavities": true,
  "estimates": {
    "mass": "Approximately 65 kg for a wooden bunk bed and two mattresses",
    "inertia": "Estimate from each link's bounding box when missing",
    "friction": "Approximation for dry indoor furniture contact surfaces"
  }
}
```

`role`: `static` means fixed architectural collision without a rigid body; `fixed` means anchored furniture bases with movable articulated parts; `dynamic` means objects movable by physics. Architecture whose OG loader creates rigid bodies may use `fixed` with a reasonable mass estimate.

Set `required_movable_joints` from the target's required interaction, never to 0 merely to admit a jointless candidate. Optional `expected_size_xyz_m` specifies local XYZ dimensions with default relative tolerance 0.15; geometry is not automatically scaled. Incorrect units/orientation require actual geometry transforms, not metadata-only changes.

```bash
python -m ply_scene_reconstructor simready check --usd source.usd --spec spec.json --report before.json
python -m ply_scene_reconstructor simready convert --usd source.usd --spec spec.json --output ready.usd --report report.json
```

Failure exits nonzero with report reasons. Conversion must use a new output path and preserve originals. It supplies kilogram units, physical materials, missing mass/center of mass/inertia, and the selected collision approximation. Existing valid mass/inertia remain unless explicitly setting `reestimate_mass: true`. `link_mass_kg` can specify masses by full link prim path. Reports record every estimate.

Cabinets, shelves, and tables with cavities need per-part proxies or inspected convex decomposition, never one whole-object hull sealing cavities. Default `collision_strategy: existing` preserves collision. Explicit `convexHull` suits only simple solid objects without collision. Complex shapes may use `convexDecomposition`, whose cooked result must be inspected in Isaac Sim. The converter does not split OBJ doors, design hinges, repair joint axes, or create missing cavities automatically. Return to Blender after failure, edit, and reconvert.

Standalone Isaac scenes without BEHAVIOR states may explicitly set `strip_og_metadata: true` to remove `meta__` state-marker links and associated fixed joints, preserving other visible geometry and real joints. Do not use this for OG state-machine tasks. Record native MDL host search directories in `mdl_search_paths` or configure `MDL_USER_PATH`. Textures and custom MDL files must exist.

Blender import/export may lose native MDL and joints. Rebind and verify using source USD/native articulation references. For simple models needing one material throughout, spec `native_material: {"usd": "/path/to/donor.usd", "prim": "/model/Looks/Material"}` binds that native material during conversion. Bind multi-material/local-UV objects per part in USD first; do not overwrite those bindings with this whole-object option.

## Formal physics entry points must enforce checks

Add per-asset mappings to `scene_manifest.json`, including architecture and every placeholder. Paths are manifest-relative:

```json
"simready": {
  "architecture": {"usd": "assets/architecture/ready.usd", "spec": "assets/architecture/spec.json", "report": "assets/architecture/report.json"},
  "bed_north_bunk": {"usd": "assets/bed_north_bunk/ready.usd", "spec": "assets/bed_north_bunk/spec.json", "report": "assets/bed_north_bunk/report.json"}
}
```

Run `python -m ply_scene_reconstructor admit-scene --manifest scene_manifest.json`, or call `preflight(manifest_path)` before creating objects in the formal loader. **Load only the returned checked USD files**; do not check converted copies and then load original `DatasetObject` assets. Preflight rechecks USD/contracts, report fingerprints, and complete object coverage. Geometry, joint, external texture, or contract edits invalidate old reports. Formal entry points must enforce this gate. Older prototypes without reports need conversion and checks first; changing their label does not make them physics-ready.

Preflight excludes invisible runtime diagnostic spheres/cameras, which are not reconstruction targets. Material tint and placement apply to checked asset instances. Geometry, collision, mass, or joint changes require new checks, while scene-instance runtime physics still needs testing. Fingerprints use raw USD layers and actual dependency contents to avoid false mismatches from serialization across USD versions. Built-in OmniGlass/OmniPBR modules come from the renderer installation; verify compatibility through actual runtime tests.

## Procurement list and user mapping

Identify the object, search and inspect native assets, then edit the closest suitable model. Follow the [asset modeling boundaries](assets.md#object-identity-and-modeling-boundaries): simple scratch substitutes are prohibited, and complex custom modeling requires evidence. Only unresolved objects receive `sourcing_status: needs_user_asset`. Record:

- `id`, `category`, `measured_target_xyz_m`, and `required_movable_joints`.
- `sourcing_description`, `sourcing_reason`, and `paired_references` (same-camera PLY/reconstruction image paths).
- `sourcing_attempts`: entries `{method, result, reason}`, including methods `native_search`, `blender_scratch`, `edit_native`, and `simready_conversion`. Results are `failed`, `no_match`, `impractical`, or `not_applicable` with a concrete reason. Never fabricate attempts. For `blender_scratch`, document a permitted complex-modeling attempt or mark it `not_applicable` with the reason; never author a prohibited simple substitute to complete this field. If no geometry exists for conversion, explicitly state "Not applicable: no geometry available."

```bash
python -m ply_scene_reconstructor procurement build --manifest scene_manifest.json --output sourcing_round_1
python -m ply_scene_reconstructor procurement bind --mapping sourcing_round_1/procurement.json \
  --id lamp_desk_north --source /path/to/lamp.obj --units-m 0.01 --up-axis Z
```

This produces human-readable `procurement.md` and editable `procurement.json`. `source_uri` accepts local assets or Sketchfab/download links; a recorded link does not mean a file was obtained or loaded. Use new directories for new rounds and preserve existing user mappings. A replacement source resets status to pending import/checks rather than retaining old passes. Native-model mismatch alone does not justify an early OBJ request.

Import received OBJ files with explicit source units and orientation:

```bash
blender --background --python-exit-code 1 --python "$(python -m ply_scene_reconstructor resource blender_entry.py)" -- import-obj-blender \
  --obj /path/to/lamp.obj --units-m 0.01 --up-axis Z --output imported_lamp
```

Save editable `.blend` and metric Z-up geometry USD, remove third-party surface materials, and bind existing native materials first. They may enter clearly labeled visual prototypes for pose/dimension checks under the rules above. Follow later priorities for color, shape, and finally separate links/joints, physical contracts, conversion, and rechecking. OBJ does not carry reliable physics joint information; separate cabinet meshes do not establish articulation. Update formal admission mappings only after checks pass. Retain failures as pending; never label the prototype or whole scene physics-approved.
