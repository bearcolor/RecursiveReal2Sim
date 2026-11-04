# Local asset index

Asset selection first addresses object presence, pose, and dimensions. Retain models with imperfect colors and record the mismatch, then use [material tuning](materials.md) after the scene's objects and layout are broadly correct. Iterate shape after color, and precisely match materials after important shape issues. Color or decorative differences should not immediately trigger model replacement, geometry reconstruction, or a material search.

## Object identity and modeling boundaries

1. Identify the actual object from reference views before choosing geometry. If identity is uncertain, inspect additional views and retain the uncertainty; a bounding box or SAM label is not enough to turn an unknown item into a generic box.
2. Search BEHAVIOR/OmniGibson categories and inspect actual candidate previews. Select for object identity and structure as well as dimensions. Open a native prototype before deciding to edit or replace it. An approximate library asset may serve as a labeled placeholder; if none is defensible, leave the object unresolved while continuing other work.
3. Adapt the closest suitable asset when an exact match is unavailable. Creative approximations must start from actual library geometry, preserving useful shape, parts, materials, and interactions. Record category/model, source files, retained parts, and edits. Copying only a material or model ID onto unrelated geometry does not count as asset reuse.
4. Do not author simple visual substitutes from scratch, including temporary boxes, rounded boxes, cylinders, or combinations of basic solids. A box-like target still requires asset search and inspection. Bevels, extra subdivisions, decorative seams, a native texture, or more primitive parts do not turn a coarse substitute into a complex reconstruction.
5. Complex custom modeling is allowed after native search and inspection establish why reuse or editing cannot reproduce the observed structure. It must reconstruct evidence-supported contours, components, openings, and surface structure, with editable sources and paired review. Complexity is judged by faithful structure, not polygon or primitive count. Keep unsupported creative choices within edits to library assets and record them as approximations.

The prohibition concerns visible object substitutes. Measured walls, floors, ceilings, wall apertures, invisible collision proxies, and diagnostic bounds may use simple geometry for their actual purpose. They cannot masquerade as reconstructed objects. Resize window components from inspected native geometry as described in [windows](windows.md).

Record identity evidence, search results, candidate inspection, source category/model, geometry provenance, edit reasons, and unresolved discrepancies in `scene_manifest.json`. On resumption, flag existing primitive substitutes for replacement; historical stage-retention or physics passes do not exempt them. Passing dimensions, RGB/SAM scores, or SimReady checks cannot override this method requirement.

## Search the local library

Set `SKILL_DIR` to the current skill directory. `ply-scene asset-index` uses only the Python standard library. Its default database is `~/.cache/reconstruct-ply-scene/assets.sqlite`, respecting `XDG_CACHE_HOME`. Manage separate datasets with `--index`, placed before the subcommand.

```bash
python -m ply_scene_reconstructor asset-index build --dataset /data/behavior-1k-assets
python -m ply_scene_reconstructor asset-index categories --contains cabinet
python -m ply_scene_reconstructor asset-index search \
  --category bottom_cabinet --category metal_bottom_cabinet --size 0.6 1.2 0.9
python -m ply_scene_reconstructor asset-index show --category washer --model ziomqg
```

`--size` gives XYZ dimensions in meters in the target object's own frame, not an arbitrary world AABB. Add the returned `yaw_offset_deg` to the object's scene yaw. By default, only original dimensions are evaluated. With explicit justification, `--max-scale-change 0.1` permits +/-10% **uniform** scaling. Default `--purpose reuse` requires `abs(candidate-target)/target <= --tolerance` on every axis.

`no_match` is a normal result; do not automatically relax tolerance. Zero-thickness planar assets remain indexed but are excluded from 3D dimension matching. `needs_visual_review` requires further appearance and interaction checks before a final reuse decision.

## Prototype placeholders and later design references

When the initial scene has no exact match, search for approximate models that can be placed:

```bash
python -m ply_scene_reconstructor asset-index search \
  --category bottom_cabinet --size 0.8 1.8 1.0 --purpose prototype
```

`prototype_only` returns candidates and `dataset_object` loading configuration ordered by dimensional error, allowing dimensions outside tolerance. It preserves the original tolerance, `size_compatible`, and per-axis errors, with no scaling by default. It does not assess appearance, actual passage clearance, or collisions. Inspect previews and select the closest suitable asset that fits the space instead of blindly choosing the first result. Even dimension-compatible results remain prototype candidates in this mode, not automatically accepted reuse assets.

For library-asset placeholders, record `decision: prototype_placeholder`, category/model, target and actual dimensions, pose, dimensional errors, appearance/interaction gaps, and `next_action` in `scene_manifest.json`. If no suitable approximate asset exists, retain an unresolved inventory entry; do not fill it with basic geometry. Save an initial scene that can be opened, then iterate pose/dimensions, color, shape, and physics in order. Decide on native edits or permitted complex modeling during the shape stage using paired views. Formal reuse requires strict dimensional, appearance, and interaction checks; removing the placeholder flag is insufficient.

Once the object is placed with broadly correct pose and dimensions and renders normally, record `good_enough_for_stage: true` and address other missing items. Preserve placeholder and discrepancy records. Do not repeatedly search for an already adequate object just to change its color, decorate its silhouette, or slightly improve an image score. Stage retention is not final reuse acceptance.

Only after comparisons establish that custom modeling is needed, search for joint and part-design references:

```bash
python -m ply_scene_reconstructor asset-index search \
  --category bottom_cabinet --size 0.8 1.8 1.0 --min-links 2 --purpose design-reference
```

Models marked `design_reference_only` may have incompatible dimensions; they provide part and joint references without `dataset_object` loading configuration. This differs from `prototype`, which permits temporary placement. Neither is final acceptance. Multiple links may be connected only by fixed joints; inspect the USD to establish movable joints.

## Decode on demand

Use `DatasetObject(category=..., model=...)` for isolated candidate previews. Decode as needed for clearly labeled stage-1 visual prototypes instead of exporting the entire library. Formal physics admission in stage 4 requires the [SimReady protocol](simready.md):

```bash
python -m ply_scene_reconstructor decode-asset \
  --category washer --model ziomqg --key /data/omnigibson.key --output /work/reference/washer.usda
```

The script uses the same Fernet read procedure as OmniGibson and writes a USD with a matching `.inspection.json` containing joints and model dimensions. `--key` takes a file path, never key contents. New outputs cannot overwrite existing files. Materials still reference local dataset resources; this is not a portable standalone asset package. Do not publish decoded files, resources, or keys with the skill.

`ply-scene decode-asset` / `ply-scene inspect-articulation` use the program's `usd` extra. In an existing USD environment, install only the base package. The program does not install OmniGibson; see [environments](program.md).

## Select and reuse native materials

Select geometry and materials independently. A candidate with unsuitable dimensions or shape may still supply a similar material without qualifying as a final reused object. Establish architectural surface families, tile layouts, and approximate base colors in the [room foundation](room_foundation.md). Preserve native object candidate materials during placement in stage 1 and bind existing same-category materials to permitted edited or complex custom geometry so it renders normally; tune colors in stage 2. Material reuse does not satisfy the geometry provenance requirement above. Use the process below immediately for architectural finishes and inspection-blocking material defects; defer exhaustive object material matching until after important stage-3 shape issues.

1. Search similar categories or surfaces: cabinet wood, painted appliance metal, handle metal, glass, and plastic. Compare color, texture scale, gloss, roughness, metallic appearance, and transparency to select the closest native material.
2. `ply-scene asset-index` indexes object metadata, not a standalone material library. Search objects, decode or load candidates as needed, and inspect actual material bindings and shaders. Dimension searches do not establish material matches.
3. Reuse complete material networks and dependencies, binding them by part to new geometry. Create UVs where required and verify their scale. Original asset textures are allowed; do not replace, generate, or bake textures from PLY colors, photographs, or reference renders.
4. Compare candidates in the current OmniGibson renderer, not only Blender previews. Adjust color, roughness, and other parameters from similar native materials as needed. Use actual lights for illumination, not emissive materials encoding captured scan lighting.
5. Record source category/model, exact material prim paths, dependencies, bound objects, parameter changes, and selection evidence per part. Mark unresolved material gaps instead of filling them with scan textures. Material resources remain subject to dataset permissions and are not distributed with the skill.

## Tiled walls and ceramic tiles

Install observed tile finishes during [foundation construction](room_foundation.md), alongside the walls or floor they cover. Do not retain a plain gray wall or wood floor for a visibly tiled room while adding furniture and small props. BEHAVIOR includes assets suitable for constructing tiled wall and floor surfaces. Search both `walls` and `ceramic_tile`; a plain architectural wall is not the only available option. Inspected examples include `walls/dzmpgj`, with a hexagonal tile finish, and `ceramic_tile/bpaedx`, an individual pale rectangular ceramic tile with native bevels and material. Treat these IDs as search starting points, not mandatory matches; verify availability and inspect geometry, UVs, and actual material bindings in the installed dataset.

```bash
python -m ply_scene_reconstructor asset-index show --category walls --model dzmpgj
python -m ply_scene_reconstructor asset-index show --category ceramic_tile --model bpaedx
```

Choose the construction method from the observed pattern and relief:

- Reuse a suitable native wall asset or bind its complete native tile material network to independently measured architectural geometry. Set UV scale from measured tile pitch; do not stretch the pattern to fit the whole wall. Material reuse here supplies an architectural finish, not proof of object-geometry reuse.
- When tile dimensions, layout, or edge relief require geometry, repeat and edit an inspected native tile mesh. Preserve its useful bevel profile, UVs, and material dependencies; adjust tile edges to the measured pitch and clip boundary tiles at wall edges and openings. Keep tile faces and grout independently adjustable when their colors differ.

Measure tile width/height, grout width, row alignment, and decorative bands from reference evidence. Different wall regions may use different layouts; record assumptions for occluded areas rather than copying one scene's dimensions. Keep the finish attached to the structural wall or floor with appropriate collision and mounting relationships. Include finish thickness when aligning frames, thresholds, and wall-mounted fixtures; avoid overlapping coplanar surfaces and duplicate colliders. Decorative tiles need not become separate dynamic bodies unless the requested interaction requires them.

Verify seam contrast, pattern scale, and glaze in actual same-camera runtime pairs. Keep source category/model, edits, material parameters, and unresolved differences in the manifest. Native textures are allowed; scanned or projected reference textures remain prohibited. Tiled appearance alone does not establish SimReady correctness.

## Place assets

Prefer the asset's original category and materials; record category/model/scale. Formal physics admission must load the checked USD returned by `ply_scene_reconstructor.simready.admission.preflight`, not validate a converted copy and substitute the original through `DatasetObject`. Object origins often differ from bounding-box centers. Compute the rotated origin offset using `bbox_center_local` from the inspection report, or use an asset API that explicitly supports bounding-box-center placement. Do not pass a measured box center directly to a base-pose interface.

OmniGibson configuration and rotation quaternions usually use xyzw, while USD joint local rotations usually use wxyz; verify against the installed source. In stage 1, remeasure world bounds after loading to confirm target height, orientation, and placement. Fully validate ground contact, collisions, and passage clearance in stage 4. Visual dimension retrieval does not replace final physics checks.

Local index rebuild tests used 8,635 models. This is a tested dataset snapshot, not a count to hard-code or require of future datasets.
