# Random Views and Strict Comparison

## Check the reconstruction method first

Inspect the scene, generation scripts, and per-object inventory against the [asset modeling boundaries](assets.md#object-identity-and-modeling-boundaries). Verify object identity evidence, BEHAVIOR asset search and inspection, actual reused/edited geometry, and the justification for any complex custom modeling. Materials come from native OmniGibson sources, and final physics structures must meet OmniGibson requirements. Architectural finishes and working lighting must pass the early [foundation review](room_foundation.md#foundation-review-before-proceeding); precise object material matching and complete physics checks follow later priorities. Approximate library assets may be labeled placeholders; self-authored simple object substitutes are prohibited even initially. Native materials, bevels, matching bounds, or physics passes do not exempt them. Scan meshes, PLY/3DGS, and reference renders are references only, never candidate backgrounds or objects. Do not bake their colors into textures, vertex colors, or emissive surfaces. Existing native material textures may remain.

Save `reconstruction_method_pass` and source-check evidence in scene acceptance records. Set it to `false` for prohibited simple substitutes, unsupported geometry provenance, or scan-derived reconstruction; preserve failure evidence and replace affected objects under the asset rules. Check historical checkpoints too: stage-retention flags and prior physics passes do not override this rule. `ply-scene compare-views` checks images and cameras only, not modeling compliance; `metric_pass` or exit code 0 cannot override this failure.

## Stage checks and repair loop

First review the room shell, finishes, and lighting under the [foundation workflow](room_foundation.md). Missing tiles or ineffective illumination must be repaired before broad furnishing; image metrics do not compute this review. Then follow the four priorities in [SKILL.md](../SKILL.md); do not use score rankings directly as development order:

1. **Object presence, pose, and dimensions**: open the foundation and a reused prototype early, verify the foundation, then add large and small objects by region, and verify category, count, position, orientation, opening state, dimensions, support, and occlusion. Use inventory, measurements, and SAM 3 count/position/area differences. Keep adequate objects and defer shape refinement and full physics validation.
2. **Color**: once the foundation is verified and objects, poses, and dimensions are broadly correct across the scene, keep geometry and lighting/exposure stable and adjust main colors. Record texture and gloss differences for later.
3. **Shape**: after broad color alignment, replace or edit native assets; use complex custom modeling only under the asset rules. Address important overall shapes before necessary decoration and material detail, preserving results verified in the first two stages.
4. **SimReady correctness**: repair and check collision, mass/inertia, joints, contact, and stability; complete formal asset admission and runtime navigation/interaction tests, then full visual acceptance and post-freeze verification.

`prototype_opened: true` means actual loading and inspection only. Early visual prototypes may include explicitly marked static approximations and `simready_status: pending`; they must not claim physics success. The final formal physics entry point must apply the [SimReady protocol](simready.md), replacing or validating all placeholders as formal assets.

**Early scores identify important object differences; they are not a pixel-level refinement queue.** Record `good_enough_for_stage: true` with evidence for adequate objects and move to other gaps, retaining RGB, fine-boundary, and physics tasks honestly. This stage flag is not an evaluator pass field and must not turn `metric_pass`, `stage_segmentation_pass`, `segmentation_pass`, or `simready_pass` into passes.

Each round follows: compare 10 fresh random views → identify problems at the current priority → edit → retest the same batch. Save `iteration_focus`, object IDs, selection reasons, before/after evidence, and `deferred_issues`. Foundation defects reopen the affected checks; otherwise important omissions and pose/dimension errors come first. Do not repeatedly refine adequate objects because unrelated issues lower image scores. Stage advancement requires neither final numerical success nor relaxed thresholds. After freezing, sample 10 entirely new views; any acceptance batch used for repairs becomes development data.

Use the [object issue ledger](object_issues.md) to associate confirmed SAM differences with stable object IDs and retain cross-round evidence and unresolved issues. Segmentation record counts are not object counts. Use [version regression](version_regression.md) to compare per-view or fixed-object-region errors before and after changes under identical cameras. Averages from different seeds cannot directly establish version improvement or regression.

## Camera and spatial contract

Complete [coordinate alignment](coordinate_alignment.md) before building camera maps or sampling batches. Render the verified aligned PLY and reconstruction in the same aligned world. Keep raw source poses as provenance; apply the exact source-to-aligned transform once to imported cameras. Rigid normalization preserves scene identity and reference appearance and is not per-image registration. Do not align images after rendering. Regenerate source-frame occupancy rasters and geometry measurements after alignment.

`ply-scene sample-views` reads a previously measured free-space PNG. Pure white pixels mark known valid camera positions; black marks obstacles or unknown regions. Image row 0 corresponds to maximum Y. `--origin X_MIN Y_MIN` locates the lower-left corner in world coordinates; `--resolution` is meters per pixel. Account for floor occupancy, cabinets, hanging objects within the selected camera-height range, and unscanned space.

The script randomly samples position, yaw, pitch, and height from valid pixels after clearance erosion. It does not perform 3D collision checks. Confirm in both reference geometry and reconstruction that cameras are not inside walls or objects. Record reasons and resample an entire invalid batch; do not selectively discard low-scoring views. Add dedicated batches for separate rooms or key objects if needed, without replacing random batches.

```bash
python -m ply_scene_reconstructor sample-views \
  --free-space /work/free_space.png --origin -8 -5 --resolution 0.05 \
  --floor-z -0.19 --height 1.2 1.6 --clearance 0.35 --count 10 --seed 6101 \
  --output /work/evaluation/batch_6101/cameras.json
```

Outputs retain Z-up/meters conventions, original intrinsics K, OpenCV camera-to-world matrices (right/down/forward), and corresponding OpenGL camera rotations xyzw (right/up/back). Blender and USD cameras use the latter. Every rendering backend reads the same file and copies it unchanged to output `cameras.json`; the comparator verifies equality.

## Viewpoints for dense small-object regions

For desks, counters, dressing tables, shelves, and similar dense regions, establish diagnostic viewpoints that reveal objects before inventory, modeling, and comparison:

- Prefer a frontal view aimed at the desktop center. Adjust distance and height so the complete target surface occupies enough of the image to distinguish object contours and styles. A modest downward angle helps reveal front/back arrangement, spacing, orientation, and support. Do not infer small objects solely from distant or grazing views along the edge.
- If front-row objects obscure rear items, add left/right oblique or elevated views to confirm count, shape, color, and placement. Do not move or hide objects to remove occlusion. Mark areas still lacking scan evidence as unknown.
- Save selected viewpoints in a separate `cameras.json` shared by PLY and the current OmniGibson scene. Rerender both sides and provide original-resolution PLY-left/OmniGibson-right pairs. If detail is insufficient, adjust actual camera positions or matching imaging parameters on both sides, never substitute one-sided crops, enlargement, or images from different poses.
- Reconstruct per object after inspecting the reference. Compare count, relative placement, occlusion, and appearance from these fixed viewpoints. Use stage-appropriate fine-grained SAM 3 prompts while checking originals for missed small objects. Retest the same views after edits, retaining the complete target region rather than showing only repaired portions.

These close-ups are supplemental diagnostics, not replacements for each round's 10 random views or the 10 fresh post-freeze views, and do not relax existing score thresholds.

For repeated target close-ups, use [plan_object_views.py](object_views.md) to generate and verify candidates. Planning checks only supplied spatial evidence; reference-depth validation reports framing and visible-surface support. Full 3D clearance and object identity still require verification.

## Three rendering backends

Original 3DGS reference: use an existing torch/gsplat environment supporting the current GPU. Do not reinstall the user's CUDA stack just to run this script.

```bash
python -m ply_scene_reconstructor render-ply-views \
  --ply /data/scene.ply --cameras /work/evaluation/batch_6101/cameras.json \
  --output /work/evaluation/batch_6101/reference
```

The tool supports raw 3DGS DC/higher-order SH, log-scale, logit-opacity, and wxyz rotations. Ordinary RGB PLY does not meet this interface and fails explicitly. For ordinary point clouds, establish a fixed surfel/mesh reference renderer with the same output contract. Sparse scans cannot establish photorealistic agreement in unobserved regions; large blank areas must not pass acceptance.

Blender modeling preview, preserving the `.blend` lighting/color settings:

```bash
blender --background --python-exit-code 1 /work/scene.blend --python "$(python -m ply_scene_reconstructor resource blender_entry.py)" -- render-blender-views \
  --cameras /work/evaluation/batch_6101/cameras.json --output /work/evaluation/batch_6101/blender
```

Render scenes for user review with OmniGibson or the agreed standalone Isaac Sim runtime, labeled with the actual backend. Blender is for internal modeling diagnostics only. See [isaac_runtime.md](isaac_runtime.md) for standalone export and validation. Run in the project's working OmniGibson environment/container:

```bash
python -m ply_scene_reconstructor render-og-views \
  --socket /work/runtime/og.sock --cameras /work/evaluation/batch_6101/cameras.json \
  --output /work/evaluation/batch_6101/omnigibson
```

Start the [resident runtime](resident_runtime.md), request incremental `update` after manifest changes, and capture only after success. The startup/description/update interfaces in `build_scene.py` retain one Environment; do not rebuild the scene for every render. The explicit one-shot compatibility entry point still accepts `--scene-builder /work/build_scene.py` and calls argument-free `build_scene()`. Capture renders without stepping physics between cameras to avoid comparing different object states, and verifies actual poses and intrinsics. Calibrate and record exposure, background, white balance, color space, and lighting in the scene/renderer. Never automatically modify images during comparison.

All renders are original-resolution RGB PNGs such as `view_000.png`. Reference output also includes `view_000.alpha.npy` for observed coverage, not an ignore mask for low-scoring regions. The 3DGS tool saves expected camera-Z depth for geometry diagnostics; do not interpret it directly as Euclidean range.

## Provide paired images for external review

Use the same workflow for every scene viewpoint in prototypes, local checks, progress updates, and final reports: render PLY and the current OmniGibson scene using shared cameras, then generate review pairs after both finish. The backends need not occupy the GPU simultaneously, but must use the same cameras and the round's recorded inputs. Never pair images merely because their angles look similar.

```bash
python -m ply_scene_reconstructor make-review-pairs \
  --cameras /work/evaluation/batch_6101/cameras.json \
  --reference /work/evaluation/batch_6101/reference --candidate /work/evaluation/batch_6101/omnigibson \
  --output /work/evaluation/batch_6101/review
```

The script depends only on Pillow, verifies byte-identical `cameras.json` files and equal RGB resolutions, and requires candidate `render_info.json` backend `OmniGibson` or `Isaac Sim` and reference `source` pointing to the original `.ply`. The raw 3DGS backend already supplies these files; custom ordinary-PLY renderers must write the same provenance. Provenance supports traceability but does not replace actual rendering and camera calibration.

Outputs such as `view_000_pair.png` are lossless two-column images, PLY left and OmniGibson right, labeled with the shared view ID without altering either image's pixels. `review_manifest.json` retains both sources, render records, camera hash, and the complete pair list; the output also retains original `cameras.json`. This script does not score images, and creating pairs does not establish acceptance.

Any positive number of views is supported. Single-view prototypes or diagnostics may be shown before LPIPS scoring, but cannot replace random 10-view or final acceptance batches. Even a single view requires both sides rendered from the same single-view camera list. Missing images, provenance, or mismatched cameras raise errors; do not show one-sided images before completing the pair.

Review links in messages, reports, image references, and overviews must point to paired images, not raw one-sided screenshots for users to compare themselves. Scoring triptychs may supplement them in the fixed order PLY, OmniGibson, error. Preserve both complete images rather than showing only error heatmaps. Thumbnail sheets are indexes only; detailed review requires original-resolution pairs.

## Comparison and acceptance

Every round runs both the RGB comparator below and the [SAM 3 two-sided instance evaluator](segmentation_evaluation.md). The latter independently segments both same-camera originals and produces per-object metrics and repair tasks, with complete category-coverage review required to pass. Both evaluators must pass every view before the fresh post-freeze 10-view verification. Segmentation success does not replace material, color, or interaction checks.

```bash
python -m ply_scene_reconstructor compare-views \
  --cameras /work/evaluation/batch_6101/cameras.json \
  --reference /work/evaluation/batch_6101/reference --candidate /work/evaluation/batch_6101/omnigibson \
  --output /work/evaluation/batch_6101/comparison --device cpu
```

Use `python` directly when matching dependencies are installed. First use of LPIPS may download official torchvision AlexNet weights. Missing dependencies/weights must fail explicitly; never substitute an untrained network or skip LPIPS.

Default `acceptance.json`, located with `ply-scene resource acceptance.json`, is this skill's strict engineering acceptance profile, **not a recognized theorem of visual indistinguishability**:

| Condition, per image | Default threshold |
|---|---|
| Fraction of original reference pixels with alpha ≥ 0.95 | ≥ 95% |
| PSNR | ≥ 35 dB |
| SSIM | ≥ 0.98 |
| LPIPS / AlexNet | ≤ 0.03 |
| RGB absolute error, 95th percentile (0–1) | ≤ 0.05 |
| Lowest PSNR / SSIM across 4×4 local tiles | ≥ 28 dB / ≥ 0.93 |

Every metric in all 10 images must pass for `metric_pass: true`. Numerically identical images record PSNR as 100 dB to avoid JSON Infinity. The script does not resize, reorder, register, or crop images. PNG mode/size, camera, or count mismatches fail immediately.

Outputs are `report.json`, one triptych per image (reference/reconstruction/error amplified 5×), and `contact_sheet.jpg`. Exit code 0 means this batch passed numerical metrics; 1 means it did not. Exceptions also exit nonzero with a traceback. Automated workflows must read the report to distinguish metric failure from execution errors, never swallow nonzero exits.

Record specific edits, worst views, geometry/material causes, and score changes each round. After passing, freeze the model and sample another 10-view batch with a new seed, render, and compare identically. Finally inspect every pair in both batches and complete navigation and joint-dynamics tests. Explicitly cite both score reports, visual reviews, and interaction tests. Use `--profile` only when the user explicitly changes acceptance criteria. Outputs record profile contents and hash; never silently lower thresholds.
