# Compare Scene Versions with Identical Cameras

## Milestone and rollback integrity

Saving progress and accepting a scene are separate decisions. Once a repair batch is retained on evidence, publish an immutable numbered milestone with its remaining failures. Do not leave useful work indefinitely in experiments because unrelated whole-room gates are still failing. Do not promote a known regressive experiment merely because its candidate number is higher.

Before resuming, recovering, or rolling back, reconcile the active project, saved versions, candidate manifests, construction log, loader code, runtime bindings, and cover provenance. Record which repairs are already included, which verified later repairs are missing, and which trials were rejected. A candidate's manifest version may collide with a later numbered trial; use source/dependency hashes and lineage, not its label alone. If the requested rollback would omit later retained repairs, state that concrete consequence before treating the rollback as a restoration of current progress.

For a consolidated milestone:

1. Allocate `max(all saved version numbers) + 1`; never overwrite an existing version or silently modify its package. Preserve both the prior entry and all experiments.
2. Include the composed scene, native assets/materials, required cloth/FEM bindings, actual tested loader and reset behavior, selected cameras, repair provenance, and scoped validation. A visually correct image without the corresponding runtime is not delivery.
3. Check dependency closure, applied physics schemas, effective transforms/materials/colliders, and runtime configuration. Reuse old tests only for the unchanged scope and record that equivalence. Version renaming is not a fresh physics test.
4. Independently load the package. Where a repair depends on simulation, run its actual loader and inspect live geometry after settling; do not substitute an authored zero-step image for a settled result.
5. Update the root scene, manifest, package metadata, project active version, runtime entry, cover version/source hashes, and existing construction log coherently. Retain `full_scene_simready_pass: false` and the failure list until all required gates pass.

An explicit exact-version checkout still selects that immutable version and preserves higher trials. Resolve the active version from project metadata, not a directory maximum. Subsequent reconstruction must use a new number above the saved maximum; an exact checkout must never be described as including repairs found only in later candidates.

`ply-scene compare-scene-versions` reads shared reference RGB/alpha, before/after reconstruction RGB, and two manifests on CPU to compare views and confirmed object regions under fixed cameras. It uses NumPy, SciPy, Pillow, and scikit-image, starts no simulator, SAM, or LPIPS, and does not modify the scene.

It identifies what improved or regressed in these fixed images. This regression report does not replace fresh random 10-view batches, two-sided SAM evaluation, coverage, manual review, or physics acceptance. It always outputs `fresh_random_acceptance:false` and `overall_acceptance:"not_evaluated"`.

## Inputs and minimal query

Paths resolve relative to the query JSON directory or may be absolute. Use existing render directories containing original-resolution `<view_id>.png`, `cameras.json`, and `render_info.json` on each side; the shared reference also has `<view_id>.alpha.npy`. Images must be RGB PNGs. Alpha is coverage in `[0,1]`; nonfinite and below-threshold pixels are excluded. Image width and height must each be at least 7 pixels.

All three `cameras.json` files must match the query's camera file byte for byte, including view IDs, poses, intrinsics, resolution, and seed. Do not compare averages across different seeds, resize, crop, register, or adjust color afterward. Regression batches need not contain 10 views; reuse a prior batch or fixed diagnostic close-ups.

This is a minimal runnable schema for existing OG renders. Replace paths and version labels and describe settings based on actual evidence. Both manifests require `reconstruction_targets`, `objects` or `visual_prototypes`. When present, `reconstruction_targets` supplies object identities for regions and manifest diffs, preserving individual floors and walls after physical asset bundling; otherwise `objects` and `visual_prototypes` are combined. Rerunning physics admission is not required.

```json
{
  "schema_version": 1,
  "cameras": "shared/cameras.json",
  "reference": "shared/reference",
  "before": {"version_id": "v1", "renders": "v1/omnigibson", "manifest": "v1/scene_manifest.json"},
  "after": {"version_id": "v2", "renders": "v2/omnigibson", "manifest": "v2/scene_manifest.json"},
  "unverified_settings": {
    "lighting": "Both captures used the same lighting configuration; render_info lacks actual lighting, so this is supported only by project capture records.",
    "exposure": "Both captures used the same fixed exposure; render_info does not record actual exposure.",
    "render_settings": "Both captures used the same renderer configuration; render_info does not fully record actual settings."
  }
}
```

```bash
python -m ply_scene_reconstructor compare-scene-versions \
  --query /work/review/version_query.json \
  --output /work/review/version_report.json
```

The output parent must exist and the report file must not. Successful exit means comparison evidence was generated; both improvements and regressions exit normally. Camera, resolution, backend, or setting mismatches and missing required assertions fail directly without writing a report.

## Recorded settings versus assertions

Before/after `render_info.backend` must match. The tool compares recorded `warmup_render_frames`, `physics_stepped_during_capture`, `actual_render_settings`, `actual_lighting`, `actual_exposure`, and other `actual_*` settings. Values recorded on both sides must agree; one-sided or differing records fail immediately. Matching records do not independently verify the absence of unrecorded runtime changes.

Missing, `null`, empty-string, empty-object, or recursively unknown settings require nonempty explanations in `unverified_settings`. Map `actual_render_settings` to `render_settings`, `actual_lighting` to `lighting`, and `actual_exposure` to `exposure`; use original field names for other settings. Reports label these `caller_asserted_not_verified` rather than upgrading assertions to measurements.

If `actual_intrinsics` exists, both sides must match specified cameras within existing renderer tolerances. If `actual_views` exists, both view sets, positions, and unit-quaternion orientations must match specified cameras. Missing records require explicit `unverified_settings.actual_intrinsics` or `unverified_settings.actual_views` assertions. Older standalone Isaac captures often lack `actual_views`. One-sided records reject comparison.

When `render_info.manifest_sha256` exists, it must match the corresponding manifest SHA-256. Otherwise add `manifest_binding_assertion` separately to `before` and `after`, explaining capture-to-version association. Their `version_id` values must differ. Labels are caller-supplied; actual worker `session_id`/`revision` values are saved separately. Manifest hashes do not cover referenced external assets or prove those files were never overwritten.

## Fixed object regions and optional color

Add the following fields to the minimal query as needed. Each `regions` entry needs a unique `id`, `view_id`, an `object_id` present in both manifests, `identity_confirmed:true`, and exactly one `mask` or `roi_xyxy`. The caller must verify identity and regions first; the tool performs no SAM inference or automatic association.

```json
{
  "rgb_encoding": "srgb",
  "parameters": {"alpha_min": 0.95, "mask_erode_px": 2},
  "regions": [
    {"id": "cabinet_color", "view_id": "view_000", "object_id": "cabinet_1", "identity_confirmed": true,
     "mask": "confirmed_masks/cabinet_1.png", "color": true},
    {"id": "table_area", "view_id": "view_001", "object_id": "table_1", "identity_confirmed": true,
     "roi_xyxy": [100, 120, 320, 260]}
  ]
}
```

This snippet supplements the complete query and is not independently runnable. ROIs use original integer pixel coordinates `[x0,y0,x1,y1]` with exclusive right/bottom bounds. Masks are original-resolution binary NPY or grayscale PNG with values `0/1/255` only. Apply the same fixed region to reference, before, and after; do not select favorable pixels separately.

Regions default to 2 erosion iterations (four-neighbor, one pixel per iteration), then exclude reference alpha < 0.95 and nonfinite pixels. Both parameters are configurable; unknown parameters are rejected. Reports record initial, post-erosion, alpha-excluded, and final supported counts. Zero support fails directly. Small regions retain values and counts without claiming to represent the whole object adequately.

`color:true` requires a mask and explicit `rgb_encoding:"srgb"`. The tool decodes the standard sRGB transfer function and converts to CIELAB with D65 white. It reports mean Lab per side, signed/absolute lightness deviation from reference, signed chromatic deviations, mean/median ΔE76, and before/after change in mean ΔE76. sRGB is the caller's assertion about capture encoding, not a verified fact.

Color statistics describe rendered appearance at these fixed visible pixels only. Lighting, exposure, textures, reflections, pose, occlusion, and geometry can all change them. Do not infer base colors, material parameters, or root causes directly, or use them to bake scan textures.

## Interpretation and provenance

`views` and `regions` retain before/after MAE, MSE, PSNR, SSIM, and `delta_after_minus_before`. RGB values are normalized to `[0,1]`. Lower MAE/MSE and higher PSNR/SSIM are better. `mae_direction` and `mse_direction` report only their own `improved`/`degraded`/`unchanged` states. Metrics may disagree and are not automatically combined into a quality conclusion.

All metrics use fixed support selected by reference alpha. SSIM generates a full-image 7×7 window map but averages only centers whose entire window lies within support, recording `ssim_pixel_count` separately. SSIM is `null` without complete windows. Zero MSE yields PSNR `null` with `psnr_infinite:true`; PSNR differences involving infinity are also `null`.

The report retains paths and SHA-256 hashes for query configuration, tool, shared cameras, all three directories' cameras/render_info, both manifests, all used reference RGB/alpha, candidate RGB, and object masks. Region ROIs, actual parameters, worker versions, and unverifiable-setting assertions are embedded. `manifest_changes` compares only object-entry additions, removals, and edits, without resolving external resource dependencies.

Use per-view and fixed-region regression evidence alongside same-camera paired review. This tool does not generate review images. For visual presentation, continue using `ply-scene make-review-pairs` according to the [evaluation workflow](evaluation.md).
