# Native Material Color Adjustment

For window glazing, separate frame/glass bindings, and exterior daylight, read [windows of arbitrary dimensions](windows.md). Glass parameters and light visibility require their own configuration; diffuse tint does not repair transparency.

For lit bulbs, tubes, diffusers and actual scene illumination, read [light-source reconstruction](lighting.md). Emission needs its own shader settings and visible-face checks; diffuse white does not make a fixture glow, and a bright wall does not prove the emitting surface itself is lit.

`ply-scene tune-materials` lists actual material slots, bound parts, and adjustable parameters, and saves/applies numerical overrides per object instance. Begin color iteration on existing native materials; defer texture and gloss differences requiring material replacement. Preserve native textures, UVs, geometry, collision, and joints. Colors here are material parameters, not scan-derived textures or edits to native texture files.

Follow [SKILL.md](../SKILL.md): establish the [room foundation](room_foundation.md), including architectural finish families, tile layout/scale, approximate base colors, and working illumination, at the start of stage one. Then prioritize object presence, pose, and dimensions first; color second; shape third; SimReady correctness fourth. Preserve existing object materials during placement in stage one and bind comparable native materials to permitted edited or complex custom geometry. Material reuse alone does not satisfy [asset reuse](assets.md#object-identity-and-modeling-boundaries) or permit simple substitute geometry. Do not start color tuning one adequate object while others are missing. For object prototypes, repair missing materials, black surfaces, or incorrect transparency when they impede inspection. The foundation requirement takes precedence over deferring material work: a plain wall cannot stand in for observed tiles, nor an unrelated floor finish remain as the baseline. Adjust main colors in stage two; match materials, textures, and gloss precisely after important shape differences in stage three.

## Adjustable parameters

| Native material | Parameter | Meaning |
|---|---|---|
| `OmniGibsonVRayMtl`, `OmniPBR` | `diffuse_tint: [r, g, b]` | Nonnegative finite **linear RGB multipliers**; `[1,1,1]` adds no tint, and values may exceed 1. These are neither screen sRGB values nor guaranteed output colors |
| Same as above | `albedo_add` | Diffuse brightness offset in `[-1,1]`; moderately brighten dark native materials without substituting emission for color |
| `OmniPBR` | `roughness` | `[0,1]`, higher means rougher; sets native `reflection_roughness_constant` and explicitly sets roughness texture influence to 0, preserving files and other parameters |

The current VRay MDL exposes a reflection glossiness texture but no independent numerical roughness input; passing `roughness` raises an error. Other shaders are not converted automatically. Emission, texture replacement, and transparency are outside this tool's writable parameters.

Native VRay diffuse color follows `diffuse_tint × (native texture color + albedo_add)`. Lighting, exposure, reflections, and the original texture also affect the rendered image. Parameters are not pixel colors; global tint cannot remove patterns or correct geometry. Do not make large color changes to erase real shadows.

## Inspect actual material slots first

After decoding candidates under existing authorization, inspect them offline using Python with the program and `usd-core` installed:

```bash
python -m ply_scene_reconstructor tune-materials inspect \
  --usd /local/decoded/bed_smmmaf.usd --object bed_south_pink=/smmmaf \
  --output /local/work/material_catalog.json
```

`consumers` lists meshes/face sets actually bound to the material; `material` is relative to the object root. A `null` in `authored_parameters` means the USD has not authored that parameter and uses the MDL default, not an effective zero. Separate slots allow per-part tinting; a shared frame/mattress/bedding slot changes all three. The tool does not assign faces from SAM masks or guess slots from part names. If necessary, choose a better asset or establish independent geometry/material bindings in the appropriate later stage before tuning.

Configuration contains only scene object names, relative material paths, and parameters, and lives in the local scene workspace. For example:

```json
{
  "schema_version": 1,
  "overrides": [
    {
      "object": "bed_south_pink",
      "material": "Looks/OmniGibsonVRayMtl",
      "parameters": {"diffuse_tint": [1.1, 0.55, 1.2], "albedo_add": 0.16},
      "reason": "Match the bed color in same-camera PLY views; the shared slot also affects the frame and needs review"
    }
  ]
}
```

The unit of adjustment is **a material slot on a specific instance**; another bed using the same model must remain unchanged. Materials and shaders must be inside the object, and the tool checks all scene binding consumers. Cross-object shared shaders, instance proxies, or connected color inputs raise errors. Create an independent native material instance for the target before retrying; never edit a globally shared slot. Validate all requests before writing the current scene layer; source asset layers are not saved.

## Apply in an OmniGibson scene

Install the package in the runtime as described in [program setup](program.md). Start `og.Environment` before importing the tool (`pxr` may be unavailable before Isaac Sim starts). Call after object initialization and retain the configuration for every reload:

```python
import json
from pathlib import Path
import omnigibson as og

# env was created by the current project's scene entry point.
from ply_scene_reconstructor.tune_materials import apply_omnigibson, inspect_materials

objects = {obj.name: obj.prim_path for obj in env.scene.objects}
catalog = inspect_materials(og.sim.stage, objects)
config = json.loads(Path("material_overrides.json").read_text())
report = apply_omnigibson(env, config)
Path("material_changes.json").write_text(json.dumps(report, indent=2) + "\n")
```

Do not rebuild or replace OmniGibson material wrappers, or install session overrides stronger than native state effects. Tinting does not change joints, collision, or object-state logic. Native states such as burning or soaking can later change tint/albedo, and returning to normal may reset color. This tool **does not preserve custom base colors across state transitions**; do not overwrite state effects every frame. For tasks using those states, test appearance after transitions and record differences.

Native parameters come from the model; the configuration describes only this increment. To restore, reload the source scene without the configuration. Setting everything to white is not restoration: native materials may already have tint.

Offline `apply` writes a new scene override referencing the original USD for inspection or `USDObject` loading. It neither overwrites the input nor packages/decodes dependencies:

```bash
python -m ply_scene_reconstructor tune-materials apply \
  --usd /local/decoded/bed_smmmaf.usd --object bed_south_pink=/smmmaf \
  --config /local/work/material_overrides.json --output /local/work/tuned_bed.usda
```

The file references local absolute asset paths, so dependencies need resolving on another machine. `DatasetObject` still loads native models by category/model and uses the runtime configuration above. Do not treat the override as an arbitrary replacement model-path argument.

## Adjustment and evaluation

Record configuration paths, native material sources, reasons, and unresolved differences in `scene_manifest.json`. Adjust major colors by region in stage two; tune surface parameters and search for closer materials after important shape issues in stage three. During color iteration, keep geometry and verified lighting/exposure stable. If the lighting baseline fails, repair and record it first, then recapture regression controls. Rerender the same 10 cameras and add this round's 10 fresh random views. Provide original PLY-left/reconstruction-right pairs and RGB/SAM 3 evaluation. Color changes do not establish layout or instance-segmentation improvements.

SAM masks can help select objects and diagnose visible color. Use them only to choose a few material parameters, never projections, textures, or vertex colors. Segmentation IoU does not measure color. Combine RGB scores and multi-view originals to inspect highlights, shadows, patterns, and shared-slot side effects. Passing tool tests does not establish color or whole-scene acceptance.

For confirmed objects or parts, use fixed regions with [compare_scene_versions.py](version_regression.md) to measure before/after color and reference deviations under identical cameras. The tool excludes invalid reference coverage and retains sample counts. Results describe rendered appearance only: materials, shadows, lights, textures, and geometry can all contribute. Do not interpret pixel colors directly as `diffuse_tint`.
