# Windows of Arbitrary Dimensions

Use this workflow for fixed, hinged, or sliding windows, including a bright exterior whose geometry is unknown. Treat the opening, frame, sash, glass, and illumination as separate components. In stage one, establish dimensions, placement, opening state, and working transparency; defer decorative profiles and detailed materials. Keep scene-specific generators and evidence in the scene workspace.

## Learn from native construction

Inspect the installed runtime and decoded assets rather than assuming every window category has identical construction:

- `fixed_window/yzxhbp` has an opaque `base_link`, a separate `glass` link connected by a fixed joint, and distinct `OmniGibsonVRayMtl` and `OmniGlass` bindings. Its native dimensions are approximately 0.051 × 0.673 × 2.026 m. It is a structural reference, not a universal size match. This inspected asset contains no light prim; exterior illumination is a separate scene decision.
- `openable_window/jdxnzi` has a sliding `leaf0` with glass fixed to it. `openable_window/yorgot` has hinged leaves with glass attached to each leaf. Other models, such as `tuztdv`, use VRay bindings. Verify material consumers, shaders, joint frames, and limits; category names alone do not establish working transparency or an opening mechanism.
- `omnigibson.utils.render_utils.make_glass(prim)` binds shared `/Looks/OmniGlass` to the selected prim's visual meshes. Passing the entire window converts its frame too. Select glazing meshes or glass-only links. Create per-window material instances before changing individual panes; do not edit the global shared material.
- Asset conversion processes links tagged `glass` and binds OmniGlass to their visual meshes. Light metadata is processed independently into USD lights. Transparency, emission, and collision are separate properties.

Search `fixed_window` and `openable_window` with `asset-index`, decode an exemplar, inspect materials/joints, and actually open a native prototype. If measured dimensions do not fit, parameterize edits to its actual frame/sash geometry, retaining useful profiles, seals, handles, materials, and interactions. Follow the [asset modeling boundaries](assets.md#object-identity-and-modeling-boundaries): a fresh plain-bar frame borrowing only native materials is not an asset edit. Do not distort the complete native asset with `bounding_box` or nonuniform root scaling merely to fit the hole.

## Measure and parameterize

Distinguish wall aperture, outer frame, sash, and clear glass area. Measure frame edges, reveals, sill height, and handle location across views. Glass pixels can contain reflected or distant geometry; overexposure can erase boundaries. Their depth is not reliable evidence of the window plane. Record uncertain sash mechanisms separately.

A useful local convention is **X = width, Z = up, +Y = indoors**, with the outer-frame center at the origin. Native models often use X as depth, so derive the model-to-window rotation explicitly. Store world pose separately from construction dimensions.

| Parameter | Meaning |
|---|---|
| `W`, `H` | Outer-frame width and height, fitted to the measured aperture with an explicit installation allowance |
| `D`, `b` | Frame depth and face width, preserved when only width/height changes |
| `g`, `s`, `Ds` | Sash clearance, sash face width, and sash depth |
| `t` | Physical glass thickness, separate from its visual representation |
| `rows`, `columns`, `m` | Pane layout and mullion width where the reference supports subdivisions |
| `sill_depth`, `reveal_depth` | Independent dimensions, not whole-window scale multipliers |
| `opening`, `hinge_side` | Fixed/hinged/sliding construction and observed opening state |

For a rectangular outer frame, these local XYZ envelopes locate the four native frame sections; they are sizing constraints, not a recipe to replace detailed sections with cuboids:

| Part | Center | Dimensions |
|---|---|---|
| Left/right jamb | `(±(W-b)/2, 0, 0)` | `(b, D, H)` |
| Bottom/top rail | `(0, 0, ±(H-b)/2)` | `(W-2b, D, b)` |

This leaves a real `(W-2b) × (H-2b)` hole and avoids overlapping bar ends. For one inset sash:

```text
Ws = W - 2*b - 2*g
Hs = H - 2*b - 2*g
glass_width  = Ws - 2*s
glass_height = Hs - 2*s
```

Build the sash with the same four-bar rule using `Ws`, `Hs`, `s`, and `Ds`; set its depth separately. For `N` equal columns, clear cell width before sash clearance is `(W - 2*b - (N-1)*m) / N`. Use explicit fractions of the remaining span for unequal cells and the analogous rule for rows. Reject nonpositive cells or glass dimensions. Arbitrary width/height means valid dimensions within the chosen construction, not automatic support for curved shapes or unlimited sash spans.

Edit native component geometry in Blender and retain the source category/model, dimension specification, retained-part mapping, and editable source. Complex custom construction, when necessary, must satisfy the asset rules. When resizing:

1. Adjust frame-section lengths/centers, pane extents, mullions, and sill/reveal geometry. Preserve native cross-section profiles, corner details, section widths/depths, glass thickness, gaps, handle dimensions, and seals unless separately edited.
2. Move handles and hinges from declared edge offsets. Recompute joint anchors and sliding travel instead of scaling old joint transforms.
3. Regenerate per-part colliders and update mass/inertia estimates. Preserve native materials with suitable UVs and texel density; do not stretch a complete atlas across the opening.
4. Resize/reposition exterior lights from the new opening. Save a new asset/version and reload only affected windows through the resident workflow.

Build the wall around the aperture. A transparent pane in front of a solid wall remains blocked. Include visible sills/reveals, and remove superseded frames or duplicate coplanar panes when replacing a prototype.

## Glazing and motion

Bind opaque frame and transmissive glass separately, preferably using native window materials. Inspect the material resolved on the actual pane mesh or face subset, not just the `Looks` folder. A parent binding does not prove that stronger child/subset bindings were replaced.

For ordinary flat glazing, one visual sheet with double-sided rendering and OmniGlass `thin_walled=true` is a useful starting point; provide a separate finite-thickness collision box. Alternatively, use a closed solid glass mesh with a deliberate volumetric material configuration. Avoid accidentally combining both representations. Transparent rendering does not disable collision.

OmniGlass controls include `glass_color`, `glass_ior`, `thin_walled`, and `frosting_roughness`. Neutral tint, IOR around 1.49, and low roughness are starting values for clear glazing, not universal matching settings. Roughness textures may affect the result. `tune-materials` does not expose glass parameters: author them on the window's own shader and persist them in the asset or manifest. Diffuse white, cutout alpha, and emission do not replace clear glass.

For an opening sash, its frame, handle, and glass move together. They can share a rigid link, or the glass can be a child connected by a fixed joint, as in native exemplars. Keep the outer frame fixed. Use separate frame-bar colliders; a single convex hull would seal the opening. Closed glass may correctly block passage.

Very thin convex meshes can fail GPU collision cooking even when rendering succeeds. Prefer a box collision representation for a rectangular pane, check the installed loader's support for analytical boxes or a box approximation, and inspect cooking logs. A CPU fallback is not verified GPU/particle collision support. Do not thicken the visible glass or change measured dimensions just to suppress the warning.

With the convention above, a left-edge hinge with identity joint frames and `axis=Z` opens inward for a positive angle; a right-edge hinge needs the opposite sign. This does not transfer to differently oriented native joint frames. Sliding windows need separate tracks and travel derived from cell width and overlap. Do not claim tilt-and-turn behavior from a generic hinge when the mechanism is unknown or unfinished.

## Exterior illumination

When outside geometry is unknown, a neutral exterior area light is usually sufficient for the indoor reconstruction. This is an illumination approximation, not reconstructed exterior geometry. Keep the frame and glass as geometry. Do not substitute scan imagery, a photographed background, or a scan-colored emissive pane.

Place a `UsdLux.RectLight` on the exterior side of the glazing with its **local -Z emission axis facing indoors**. Measure the actual pane center and clear opening; the asset root or outer bounding-box center need not coincide with them. This fragment assumes an existing, unscaled `window_anchor` Xform with the window's world pose and the local convention above. `pane_center_local` is measured in that anchor's coordinates at the reference closed pose. Apply edits inside `og.sim.editing_usd()` in the running environment:

```python
from pxr import Gf, Sdf, UsdLux

# The anchor remains fixed; it is not under the moving sash.
light = UsdLux.RectLight.Define(stage, window_anchor + "/ExteriorDaylight")
emitter_center = Gf.Vec3d(*pane_center_local) + Gf.Vec3d(0, -outside_offset, 0)
light.AddTranslateOp().Set(emitter_center)
light.AddRotateXOp().Set(90)  # local -Z becomes window-local +Y
light.CreateWidthAttr(clear_width + 2 * under_frame_overlap)
light.CreateHeightAttr(clear_height + 2 * under_frame_overlap)
light.CreateColorAttr(Gf.Vec3f(1, 1, 1))
light.CreateIntensityAttr(intensity)
light.CreateNormalizeAttr(False)
light.GetPrim().CreateAttribute("visibleInPrimaryRay", Sdf.ValueTypeNames.Bool).Set(True)
```

This is a creation fragment. On adjustment, set existing transform ops and light attributes rather than appending duplicate `AddTranslateOp`/`AddRotateXOp` operations. After moving a physics object, verify that the separate fixed light anchor received the actual world pose too.

Use the wall/reveal to delimit illumination. For a deliberately visible bright window, keep the emitter parallel to and just outside the glass, with its edges hidden behind opaque frame sections. Choose `outside_offset` and `under_frame_overlap` from the pane depth, available frame coverage, and intended viewing angles, not a universal distance or margin. Avoid coplanar overlap, wall/ceiling intersections, and an emitter protruding into the room. Keep the light fixed when the sash opens, and inspect the resulting open-window appearance separately. Add directional sunlight only when shadow evidence supports it.

### Exposed light planes and oblique parallax

A finite visible area light is not an infinite bright exterior. A light that looks centered from the front can appear as a detached white strip from the side when it sits too far behind the glass. For parallel planes, their projected edge displacement grows approximately as `depth_gap * tan(view_angle_from_normal)`; sizing from the outer frame alone does not prevent this. An inspected room had emitters about 0.372 m behind the panes and exposed their edges in oblique views. That offset is failure evidence, not a recommended setting.

Do not reduce the gap toward zero without a rendered check. A trial with a 1 mm gap covered the aperture mathematically but rendered black through the glass. Check the runtime pane pose, occlusion, and renderer ray-origin/shadow offsets when this happens; choose sufficient separation and recompute frame overlap. Removing the visible white strip by making the entire window black is not a repair.

Before accepting a window or an export:

1. Transform the actual glass corners and emitter corners into the same window coordinate system. Check center, width/height axes, parallelism, inward emission, and exterior depth. Inspect composed world transforms and nonuniform parent scale; a local translate value alone is insufficient. Remove stale unused transform ops when replacing an exported matrix, rather than editing an op that is absent from `xformOpOrder`.
2. Verify coverage through the clear aperture from frontal, close oblique, and both side views. Inspect neighboring perpendicular windows too: an oversized emitter can cross a wall or become visible through another opening. Do not enlarge it blindly to hide parallax or reintroduce luminous wall seams.
3. If a remote area light is required, separate illumination from the exterior background. Configure its camera/refraction visibility deliberately and provide a consistent neutral environment when needed. Do not replace glass with an opaque emissive sheet, move the emitter per camera, or change exposure to conceal its edges.
4. Test the delivered interactive viewer as well as offline renders. Record the effective renderer and light/transmission settings after stage initialization. A path-traced image does not establish correct appearance in a viewer that overrides the scene to `RaytracedLighting`. Inspect open and closed sash states without moving the fixed light with the leaf.

At fixed intensity with normalization disabled, a larger area emits more total power. With normalization enabled, the same intensity setting instead holds power independent of area, changing radiance when the opening changes. Choose and record the convention; do not resize the aperture and unknowingly compensate by changing exposure. Exact intensity depends on renderer, tone mapping, glass, and other lights.

Inspect values after loading too: some OmniGibson versions apply `gm.FORCE_LIGHT_INTENSITY` to lights inside `DatasetObject` and enable normalization. A scene-owned exterior light avoids that asset initialization path; keep its configuration in the scene manifest.

Primary-ray visibility and reflection/refraction visibility are separate. A light may be visible through a pane for a deliberately bright unknown exterior. An invisible light may still appear in glass reflections/refractions. Check the actual runtime. OmniGibson can force area lights visible globally: supported RTX versions use integer `/rtx/raytracing/showLights` values `0` for per-light settings, `1` for forced visibility, and `2` for forced invisibility. `0` does not mean globally off.

For legacy `RaytracedLighting`, inspect `/rtx/translucency/enabled`, refraction bounce limits, and `/rtx/material/translucencyAsOpacity`. The latter changes the rendering model rather than repairing a bad material. Real-Time 2.0/path tracing can expose different controls. Query installed settings, record the active renderer, and persist configuration across worker restarts and standalone export.

In the inspected Isaac Sim 5.1 fixture, both `RaytracedLighting` and `RealTimePathTracing` showed transparent panes but strongly attenuated exterior illumination on the floor. `PathTracing` produced clear light-on/off differences with the same closed glazing and exterior lights. Use path tracing as a diagnostic baseline for suspected transmission/shadow errors; switching between real-time modes alone is not evidence of a fix. This fixture result is version/configuration-specific, not a universal brightness preset.

## Validate and diagnose

First test tall, wide, and small valid dimensions. Check outer bounds, unchanged section widths, positive openings, material consumers, collision separation, and recalculated joints. In closed and partly open poses, glass and handle must follow the sash while the outer frame/light remain fixed. Kinematic poses establish placement only; force-driven motion/contact still require the later SimReady stage.

Verify transparency with a known simple object behind the pane. Compare exterior light on/off under unchanged exposure, measuring a fixed floor/furniture region as well as the window. Temporarily disable other illumination in a diagnostic fixture: OmniGibson's ambient illumination can conceal missing daylight. A white rectangle cannot distinguish glass from an opaque surface or an empty hole. Inspect normals, bindings, wall occlusion, light direction, renderer settings, and thickness before raising brightness. If the renderer's glass-shadow approximation blocks direct illumination, investigate its transmission/shadow support; record any approximation instead of silently deleting glass collisions or moving the supposed exterior light indoors.

In the actual scene, use PLY-left/reconstruction-right frontal and oblique pairs, a view showing daylight on nearby furniture, and relevant opening states. Include changes in placement checks and the iteration's fresh 10-view/SAM review. Fixture tests and valid USD files do not establish whole-scene or standalone Isaac Sim acceptance.

## Sources and provenance

The component structure follows inspected OmniGibson assets; parameterization is a reconstruction recipe, not a built-in arbitrary-window API. Retain native model IDs, material/consumer paths, joint references, dimension specs, lighting settings, and fixture results. The exemplars above were inspected for the project's Isaac Sim 5.1 / OmniGibson 3.9.3 environment; check asset revisions and runtime defaults when environments differ.

- [OmniGibson glass binding utility](https://behavior.stanford.edu/reference/utils/render_utils.html) and [asset conversion source](https://github.com/StanfordVL/BEHAVIOR-1K/blob/main/OmniGibson/omnigibson/utils/asset_conversion_utils.py).
- [OmniGlass parameters](https://docs.omniverse.nvidia.com/materials-and-rendering/latest/templates/OmniGlass.html) and [SimReady glass guidance](https://docs.omniverse.nvidia.com/simready/latest/simready-asset-creation/material-best-practices.html).
- [USD rectangular light coordinates](https://openusd.org/dev/user_guides/schemas/usdLux/RectLight.html), [RTX light visibility](https://docs.omniverse.nvidia.com/materials-and-rendering/latest/rtx-renderer_common.html), and [legacy RTX translucency](https://docs.omniverse.nvidia.com/materials-and-rendering/latest/rtx-renderer_rt_legacy.html).
