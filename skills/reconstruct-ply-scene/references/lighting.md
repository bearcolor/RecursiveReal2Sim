# Reconstructing Light Fixtures and Illumination

Use this sub-workflow during the initial [room foundation](room_foundation.md), before broad furnishing and color tuning, and whenever a fixture is unlit, a glowing bulb/tube looks gray, lighting changes after an asset conversion, or a lamp's placement/output differs from the reference. For daylight through glazing, use [windows](windows.md#exterior-illumination). Keep the requested scope: correcting one fixture does not require changing every light or retuning the entire room.

Missing fixtures, ineffective light sources, and a substantially dark or misdirected illumination baseline are early reconstruction defects. Verify approximate room-wide brightness and local spill with the initial wall/floor finishes already present. Save the effective lighting and renderer settings as the baseline for later color comparisons; only fine refinement waits for later stages. Reopen the foundation review when later geometry, recovery, or conversion changes the light behavior.

## Separate appearance from illumination

A reconstructed light has three independently verifiable parts:

| Part | Evidence to check | Typical edit |
|---|---|---|
| Native fixture geometry | Housing, tube/shade, mounting, cable and emitting surface match the reference | Edit the actual library asset; preserve joints, UVs and colliders |
| Visible emitting surface | A lit white bulb/tube/diffuser reads as luminous white under the scene's exposure, not gray plastic or bare metal | Bind a separate emissive material to the confirmed native emitting faces |
| Illumination of nearby surfaces | The wall, counter or floor receives light with plausible direction, extent, color and shadows | Preserve/configure a native light or add a real renderer light at the emitting surface |

White diffuse tint alone does not make a tube glow. A bright patch on the wall does not prove that the tube looks lit. An emissive surface may contribute differently in real-time and path-traced renderers; verify its actual lighting contribution before adding another source or increasing power. Do not double an already working native emitter.

For the white fluorescent/LED appearance seen in the reference, inspect the visible tube itself and require a white luminous result. The housing, metal reflector and end caps need not emit. A neutral-white visible tube and slightly warm illumination can be appropriate under exposure and tone mapping; do not derive all shader parameters from one saturated reference pixel. Colored or unlit reference fixtures need their observed appearance instead.

For observed lit fixtures, prefer a reasonably bright starting output: the intended worktop, wall or floor should receive clearly visible illumination. If a correctly bound, unobstructed source still looks weak, increase its effective output and compare at unchanged exposure; a visibly white tube alone is not enough. This preference does not prescribe one intensity across different source areas, normalization modes or renderers. Tune from the brighter prototype using the reference and several views, retaining surface detail and avoiding broad clipping or excessive bloom. Preserve genuinely dim or switched-off reference fixtures, and do not brighten the global environment to compensate for one weak lamp.

## Establish the source and inspect the asset

Use several same-camera references to identify which fixture is on, its emitting area, spill on nearby surfaces, shadow direction and approximate color. Measure its position from reliable surface depth. Glare, reflection and saturated pixels are poor geometry evidence. Keep light output approximate unless actual photometry is available.

Keep a per-fixture inventory of observed on/off state, visible emission, actual illumination and verification views. Similar-looking tubes may be separate instances with different mounting and output. Record remaining unlit fixtures explicitly when a correction covers only part of the room.

Inspect the decoded USD, material bindings and installed runtime before editing. A library category such as `wall_mounted_light` is not proof that a light prim exists. For example, the inspected `wall_mounted_light/mbhxbg` fixture supplied native geometry/materials but no `UsdLux` emitter; the inspected `room_light/wvctnb` supplied an emitter on a fixed child link. These are asset-revision observations, not category-wide rules.

Enumerate actual lights on an offline stage or the initialized `og.sim.stage`:

```python
from pxr import UsdLux

def light_inventory(stage):
    records = []
    for prim in stage.Traverse():
        if not prim.HasAPI(UsdLux.LightAPI):
            continue
        api = UsdLux.LightAPI(prim)
        records.append({
            "path": str(prim.GetPath()), "type": prim.GetTypeName(),
            "intensity": api.GetIntensityAttr().Get(),
            "exposure": api.GetExposureAttr().Get(),
            "normalize": api.GetNormalizeAttr().Get(),
            "color": list(api.GetColorAttr().Get()),
        })
    return records
```

Also inspect emitting dimensions, parent transforms, world emission direction, visibility, shader inputs and the material resolved on the visible mesh/subset. Save both authored and initialized light settings. Missing authored shader inputs can use MDL defaults; they do not necessarily mean zero.

**Asset conversion can change effective light output without changing the authored light.** In the inspected OmniGibson implementation, `DatasetObject._initialize` applies `gm.FORCE_LIGHT_INTENSITY` when configured and sets `inputs:normalize=True`; a converted `USDObject` does not run that DatasetObject override. Copying the original USD's intensity can therefore darken the scene. Preserve the intended initialized settings explicitly in the new asset/manifest, and verify after loading. Inspect the installed `objects/dataset_object.py` and `macros.py`; do not hard-code a global intensity from an earlier scene or change global defaults to repair one lamp.

## Place a real light and retain mounting

Use a source shape supported by the target renderer that approximates the emitting area. A narrow area light is a useful approximation for a tube; a point source gives different falloff and shadows. Locate it at the physical diffuser, slightly clear of opaque housing if needed, and orient it toward the surfaces it should illuminate. Do not put it inside opaque geometry and compensate with excessive intensity.

`UsdLux.RectLight` spans local X/Y and emits along local **-Z**. Derive the world direction through the entire parent transform; a fixture's long axis is not its forward direction. For an under-shelf strip, a downward light can illuminate both the counter and the wall below it. Keep it clear of the shelf and lamp casing. A wall-mounted fixture may need a different orientation.

An exposed wall tube can illuminate above and below, while an otherwise similar tube under a cabinet is blocked above. Follow the observed mounting and spill instead of copying one light orientation to all instances. If multiple area sources approximate one fixture's emission, allocate its intended output between them and verify occlusion; do not give each a duplicate full-power source.

When transferring a verified fixture to another instance, separate reusable **native emitting-face/material edits** from **installation-specific light settings**. Reuse face indices only when mesh topology matches; check scale, housing clearance, parent transforms and source direction at the destination. A verified white tube does not make its previous source placement or output suitable for another wall. Keep earlier version assets immutable and record which instances adopt the new configuration.

The following creation helper assumes a confirmed native fixture link, local placement and an unused child path. Width/height, color, intensity and normalization are explicit inputs, not matching presets. Use it in a new versioned asset, or inside `og.sim.editing_usd()` with an equivalent persistent builder/manifest edit:

```python
from pxr import Gf, UsdLux

def add_rect_emitter(stage, path, *, local_position, rotation_xyz_deg,
                     width, height, intensity, normalize, color):
    if stage.GetPrimAtPath(path):
        raise ValueError("Existing prim: inspect/update it instead of adding a duplicate")
    light = UsdLux.RectLight.Define(stage, path)
    light.CreateWidthAttr(width)
    light.CreateHeightAttr(height)
    light.CreateIntensityAttr(intensity)
    light.CreateNormalizeAttr(normalize)
    light.CreateColorAttr(Gf.Vec3f(*color))
    light.AddTranslateOp().Set(Gf.Vec3d(*local_position))
    light.AddRotateXYZOp().Set(Gf.Vec3f(*rotation_xyz_deg))
    return light
```

When adjusting an existing source, set its existing transform operations instead of repeatedly appending them. Follow the fixture's rigid link so moving it also moves the emitter. With normalization disabled, increasing area at fixed intensity increases total output; with normalization enabled, output is held independent of area and surface radiance changes. Record this choice alongside intensity, exposure and dimensions. Values are renderer-dependent controls unless independently calibrated.

For a hanging lamp height correction, measure the shade's lower rim and ceiling mounting point separately. Raise the shade and attached emitter, shorten the native cable, and retain the canopy at the ceiling. If the emitter is on a separate fixed link, update both its local transform and the relevant joint anchor. Check visible contact, collider clearance and attachment; a frozen pose is not a mounting test. See [placement physics](placement_physics.md).

An added `UsdLux` source is lighting, not a substitute visible lamp. Keep the visible native geometry. Check the active renderer's source visibility in direct, reflected and refracted views: an unintended luminous rectangle or duplicate source can appear even when direct visibility is disabled. Do not delete legitimate reflections or move the light for individual cameras. Use the renderer-specific notes in [windows](windows.md#exterior-illumination) when diagnosing visibility/transmission.

## Make native bulbs and tubes visibly luminous

Identify the actual bulb/tube/diffuser mesh or faces from the native asset. Keep the original topology and UVs. If a material is shared with the housing, create an object-local material instance and bind it only to the emitting region. Verify face selection from more than one angle; an internal bulb hidden by an opaque cover will not make the outer cover look luminous.

For a pendant, inspect the bulb inside the shade separately. A functioning native light and a white shade do **not** establish that the bulb surface emits. Select the native bulb envelope/globe faces and give them their own emission binding; keep the socket, cable, canopy and opaque shade on their intended materials. If these components share one mesh, use inspected connected components or explicit face IDs. Remove those faces from any previous material subset so bindings do not overlap. Include a same-camera view from below or an oblique angle where the bulb is visible; a top or distant view can conceal this error.

Inspect the actual MDL/shader, rather than mixing similarly named inputs:

| Inspected shader | Emission controls |
|---|---|
| `OmniGibsonVRayMtl` | `emission_color` (color), `emission_intensity` (float) |
| `OmniPBR` | `enable_emission` (bool), `emissive_color` (color), `emissive_intensity` (float) |

Confirm these against the installed shader/material wrapper. The current `tune-materials` interface handles diffuse tint/albedo and supported roughness, **not emission**; author emission on the target's shader and persist it in the versioned asset or scene builder. Preserve the native material where suitable. Do not use the object's temporary highlight state as a permanent light setting.

When using `GeomSubset` bindings, inspect `ComputeBoundMaterial` on the subset and binding strength on its ancestors. A mesh bound `strongerThanDescendants` can defeat the tube's material. Make the intended parent binding weaker where appropriate, validate subset indices/families, and verify again after runtime initialization. A material appearing in `Looks` is not proof that visible faces use it.

At fixed camera exposure, adjust **surface emission** until the confirmed lit tube reads luminous white. Check the tube region, not the wall hotspot. Native emission strength has no universal value: a small nonzero setting can still look gray next to strong scene lighting. First rule out wrong bindings, hidden faces, missing MDL parameters and state overrides; then tune intensity. Do not raise the area light or global exposure merely to whiten the tube. Conversely, increasing only visible emission may leave the room unlit in the selected renderer.

Use constant emission supported by the fixture's identity and on/off state. Do not encode a reference image, wall hotspot, shadow or scan-derived lighting pattern in emissive textures/vertex colors. Avoid making non-emitting casing glow or erasing its silhouette with excessive bloom. Ordinary diffuse corrections remain in [materials](materials.md).

## Verify both results and preserve them across versions

- Render the original user cameras with fixed renderer, exposure, tone mapping, environment and other lights. Inspect **two regions separately**: the bulb/tube/diffuser, and nearby wall/counter/floor. A white emitting surface and actual surface illumination are separate acceptance observations. Check front and oblique views, including reflective windows.
- For unclear illumination, capture a diagnostic on/off comparison under identical settings. Disable the relevant transport contribution, including emissive transport when supported, and measure a fixed non-emitting surface region. Do not compare an emissive lamp pixel and call it room illumination. Screen-space brightness is evidence of a rendered effect, not calibrated lumens or lux.
- For several fixtures, check each one's visible emitting surface and local spill; a brighter room can hide an unlit instance. In a new capture, also revisit previously corrected bulbs/tubes. This catches lost material bindings or light settings after an asset replacement without relying on an older successful image.
- If the tube is white but surroundings remain dark, inspect source existence, direction, occlusion, normalization, glass/shadow support and effective runtime intensity. If surroundings brighten but the tube remains gray, inspect the emitting face binding and surface emission. If the entire room changes after a local material edit, check loader overrides and render settings before retinting furniture.
- Save the fixture/source IDs, emitting mesh/subset and shader paths, geometry-edit provenance, local/world pose, source dimensions, authored and initialized light settings, emission inputs, runtime/settings and unresolved approximations. Save new immutable asset paths and use the same [resident recording](resident_runtime.md); do not rely on an unrecorded session edit.
- Complete the iteration's **10 fresh same-camera PLY/reconstruction pairs and independent SAM 3 evaluation**, plus the original diagnostic camera. Review all pairs. SAM checks object matching, not radiometric correctness, and may miss overexposed tubes or count reflected fixtures. Record those errors without distorting the scene to satisfy them.
- Check support/collisions when placement or geometry changes. A lighting-only edit should preserve geometry, poses and physics; verify that rather than assuming it. For standalone delivery, verify emission, light output, material dependencies and renderer settings again in [Isaac Sim](isaac_runtime.md). A USD save, white tube or improved patch does not establish whole-scene visual/physics acceptance.

### A reproducible wall-patch check

The kitchen lighting correction was verified using both native emitting-surface inspection and before/after measurements on the surrounding wall. To repeat the measurement in another scene:

1. Pick a non-emitting wall or counter point from reliable geometry/depth, away from the lamp, glare and occluding objects. For an exposed wall tube, check above and below separately; for a cabinet tube, check below it and on the worktop where visible.
2. Project the homogeneous world point `p_world = [x, y, z, 1]` through the saved camera: `p_camera = inverse(camera_to_world_opencv) @ p_world`, then `q = K @ p_camera[:3]` and `(u, v) = q[:2] / q[2]`. Require positive camera depth and an in-frame sample. Inspect the rendered patch to confirm it actually covers the intended surface; projection alone does not establish visibility.
3. Measure the same small pixel patch in the before, after and reference originals, under identical camera/render settings. Record its coordinates, dimensions, mean RGB and the brightness definition. Mean sRGB luma can establish a screen-space change, but is neither linear radiance nor illuminance. Never independently reposition patches to improve agreement.
4. Keep the surface-emission observation separate from the wall measurement. A wall becoming brighter confirms illumination changed; it does not prove the bulb is white, that spill extent/color matches, or that the whole scene passes. Preserve the paired images, camera and manifest hashes, runtime revision and unresolved differences alongside the measurements.

Use this check to diagnose and document the rendered effect, not as a target to maximize. A saturated white hotspot can hide excessive output; inspect its surroundings, fixture silhouette and other views as well. Keep measured values and scene-specific scripts in the scene workspace rather than turning one successful intensity or patch size into a skill default.

The native-material controls and conversion behavior above come from the installed OmniGibson `prims/material_prim.py`, `materials/omnigibson_vray_mtl.mdl`, `objects/dataset_object.py` and `macros.py`. Recheck these when runtime versions change. Scene-specific scripts, measured intensities and images belong in the scene workspace, not this skill.
