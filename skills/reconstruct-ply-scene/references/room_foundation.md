# Room Shell, Surface Finishes, and Lighting

Complete this foundation at the start of stage 1, after coordinate alignment and before broad furniture or small-object placement. Walls, floor finishes, and working illumination establish the spatial and appearance baseline for everything placed later. An early runtime smoke test may use unfinished architecture; opening that prototype does not satisfy this requirement.

On resume, inspect the saved scene and paired evidence. If the foundation is missing or incorrect, repair it before adding more objects or tuning their colors. Keep useful existing objects and the same construction log; do not restart the scene. Later evidence can reopen this foundation without enforcing a one-way pipeline.

## Build the shell and its finish together

1. Measure floor, walls, ceiling, partitions, openings, and visible finish boundaries from the aligned reference. Record uncertain or unscanned regions separately. Build independent architectural geometry with coherent thickness, joined corners, and structural collision surfaces. Close unintended gaps at wall intersections, floor, ceiling, and opening reveals; a luminous seam is a geometry or lighting defect to investigate.
2. Select the observed surface family immediately: ceramic tile, painted plaster, wood, or another supported finish. Use native material sources and measured UV scale. A gray wall or wood floor is not an adequate retained baseline for a visibly tiled bathroom. Establish approximate base color now so later lighting checks are meaningful; precise color and gloss matching remain iterative.
3. For tiles, follow [native tiled surfaces](assets.md#tiled-walls-and-ceramic-tiles) during wall/floor construction. Measure tile pitch, grout width, orientation, row alignment, and tiled height. Use a suitable native tiled material or repeat/edit actual native tile meshes when relief or layout requires it. Fit boundary tiles around corners, doors, windows, and changes of finish. Preserve useful bevels and native UVs; keep grout and tile colors separately adjustable where needed. Do not derive textures from the scan.
4. Keep finishes attached to the structural surface. Avoid coplanar layers, duplicate collision surfaces, and decorative tiles becoming hundreds of free rigid bodies. Account for finish thickness when fitting doors, frames, fixtures, and later wall-mounted objects. Verify contact and visible junctions in the loaded runtime.

Fine scratches, exact grout wear, subtle glaze, and decorative detail can wait. The visible surface family, tile layout/scale, coverage, and approximate base color cannot be deferred under “texture refinement in stage 3.”

## Doorframes and opening junctions

Treat the wall aperture, jambs, head, casing, and movable leaf as one installation. Measure the finished wall thickness and aperture before adapting a native door/frame asset. Fit the jamb depth to the wall returns; casing should overlap the finished wall around the opening, rather than stopping beside it or floating in front of it. Record the actual overlap and any remaining gap in the loaded scene. A world-aligned bounding-box overlap alone does not establish that the visible surfaces meet.

Inspect both accessible sides, the upper corners, and oblique views. Reject unintended through-gaps, detached trim, misaligned returns, and luminous seams. Distinguish these defects from the small intentional leaf-to-jamb operating clearance. Repair the frame/wall junction itself; do not conceal it with an unrelated solid or seal the usable doorway. Preserve native frame details, the real hinge, and the measured opening.

Validate the frame's attachment to architecture and collision coverage at the jambs and wall returns. Architectural overlap may close the installation seam; it does not authorize interpenetration of the moving leaf or neighboring objects. Repeat full intended door travel with the surrounding room present after resizing or repositioning a frame. Reopen `foundation_review.shell` and the affected support, penetration, and joint checks whenever this installation changes. A working joint or a favorable front view cannot override a failed junction check.

## Install and verify illumination before furnishing

Read [light fixtures and illumination](lighting.md) now, rather than waiting for a dark render or a later material stage. Inspect native lamp assets and their initialized light settings; loading a fixture does not establish that it lights the room.

- Place the observed fixtures and their actual emitters early, with correct mounting, orientation, emitting area, and on/off state. For windows, establish the aperture, glazing, and exterior illumination using [windows](windows.md). Preserve native geometry and keep the housing distinct from emitting faces.
- Verify both the visible bulb/tube/diffuser and the illumination it casts. A white diffuse surface, an emissive material alone, or a generic overhead fill light is not sufficient evidence. Inspect local spill and shadows on actual wall/floor surfaces, including an on/off diagnostic if the contribution is unclear.
- Establish plausible room-wide brightness, light direction, and color against several same-camera reference views, including the darkest visible region. Check for blocked emitters, missing lights, duplicate output, clipping, luminous seams, and unwanted visible area-light rectangles. Reuse the existing lighting guide's diagnostics instead of compensating with furniture tint or per-camera exposure.
- Save effective runtime source settings, renderer, exposure, tone mapping, and environment settings. Use one configuration across all views. If an unseen source must be approximated, record that assumption and the evidence for its broad effect; do not invent a visible fixture or claim calibrated photometry.

Later furniture may alter occlusion and reflections, so recheck illumination after major placement changes. Stable lighting is an experimental control, not a reason to preserve a demonstrably wrong baseline: fix the cause, record the lighting change, and rerender regression views before resuming color comparisons.

## Foundation review before proceeding

Save a scene-local `foundation_review` entry in the version manifest with these named checks and links to the supporting measurements, settings, and paired images:

| Check | Evidence needed to proceed |
|---|---|
| `shell` | Measured boundaries/openings and joined visible surfaces; no unexplained light leaks or misaligned reveals |
| `finishes` | Correct surface family and coverage; visible tile pitch, grout, orientation, and approximate base color established where applicable |
| `lighting` | Observed fixtures mounted; emitting faces and actual local illumination verified; plausible room-wide brightness under one saved configuration |

Use `pending`, `pass`, or `fail` per check, with reasons and unresolved details. Set `foundation_review.status` to `pass` only after all three have current runtime evidence. These are author-reviewed workflow records, not fields computed by the RGB/SAM tools or proof of SimReady acceptance. Exact unseen details may remain explicitly unknown; known missing finishes or ineffective lights remain failures.

Include wall/floor/opening junctions, tile close-ups, and lit/dark regions in same-camera diagnostics as needed, in addition to the version's 10 fresh random pairs and independent SAM 3 evaluation. Inspect original pairs for lighting and materials; segmentation cannot validate them. Preserve low image scores and pending physics honestly. Final visual thresholds need not pass to establish the foundation.

Once the foundation is adequate, continue stage 1 with large assets and then small objects. Reopen the affected checks after shell, finish, fixture, renderer, or lighting changes, and verify persisted settings after runtime recovery or export.
