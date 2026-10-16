# SAM 3 Two-Sided Instance Segmentation Evaluation

Use instance evaluation, original RGB metrics, and paired review every round. SAM 3 quantifies object-level differences: check omissions, count, and pose first, then outlines, visible area, and occlusion. Identical masks may still hide material, color, lighting, and joint differences; segmentation does not replace existing acceptance.

## Prepare category coverage

Build complete English prompts from PLY views and the object inventory. In stage one, cover architecture and large items before adding small items. Do not wait for color, shape, or physics to inventory small objects; ultimately cover every visible object. Default `evaluation_prompts.json`, located with `ply-scene resource evaluation_prompts.json`, provides 77 object/part categories as a starting point, **not a guarantee of automatic discovery**. Keep unidentified objects, distant small items, and unknown categories pending. Never select only easy categories to improve scores.

Explicitly pass `--stage 1|2|3|4` and `--granularity coarse|fine|all` so development priority and inventory scope remain separately traceable:

| Development priority | Explicit round granularity | Purpose |
|---|---|---|
| 1: Presence, pose, dimensions | Expand `coarse` to `fine`, or `all` as needed | Check large items, add small ones, calibrate placement, and retain adequate objects |
| 2: Color | Retain preceding `fine` / `all` coverage | Do not shrink inventoried categories; assess color with RGB |
| 3: Shape | `all` | Include small objects and parts; correct important shape differences based on evidence |
| 4: SimReady and final acceptance | `all` | Visual regression after physics repairs and final all-object coverage review |

For compatibility, omitted `--granularity` still maps stages 1/2 to `coarse`, 3 to `fine`, and 4 to `all`. These legacy defaults are not current development-stage advancement criteria. The evaluator defaults to stage 4 / `all` if no stage is supplied. Do not rely on omitted arguments to defer small-object inventory. Default prompts contain 22 `coarse`, 49 `fine`, and 77 `all` categories and still need scene-specific expansion.

Granularity changes object/part scope, not confidence, IoU, other acceptance thresholds, or image resolution. Fine levels retain all coarse categories to avoid losing whole objects while adding detail. `all` runs every catalog entry; it does not cover every possible real-world object. Final review must still reconcile inventory, unknown categories, and unsegmented regions. Add synchronously rendered close-up batches on both sides for distant small objects. Never score one-sided enlargement/crops or replace the 10 random views.

Custom entries may set `min_granularity`, for example `"tiny_handle": {"text": "drawer handle", "min_granularity": "all", "instance_kind": "part"}`. Omitted values mean `coarse` for compatibility. Each output records stage, effective granularity, included/excluded categories, and includes them in its evaluation hash. Establish a new baseline when changing granularity; averages across different scopes cannot directly establish improvement.

Keep the `{"bed": {"text": "bed"}}` prompt format, with category IDs using letters, digits, and underscores. Both sides must use identical prompts, checkpoint, confidence threshold, and SAM 3 configuration, inferring independently from original RGB. Never copy PLY boxes, masks, or prompt positions onto reconstruction images. Synonyms, whole objects, and parts may overlap, such as beds and pillows, so category counts cannot be summed as total scene objects. Define instance granularity from inventory and check issues such as duplicate bunk-bed segmentation.

Prompt wording must match the selected level. Bare `shelf` may segment individual boards, so coarse `shelf` defaults to `freestanding shelving unit` for the complete unit; `shelf_board` still evaluates boards at `all`. Verify actual mask granularity in annotated pairs. After correcting ambiguous prompts, rerun both sides and establish a new baseline. Count/score changes caused by granularity changes are not model improvements.

## Run

Use the separate SAM 3 environment and local weights from [segmentation.md](segmentation.md). Original PLY and OmniGibson inputs must share cameras and resolution. Defaults require exactly 10 distinct views; original references also need alpha-coverage files.

```bash
.venv-sam3/bin/python -m ply_scene_reconstructor evaluate-sam3-views compare \
  --checkpoint models/sam3/sam3.pt \
  --cameras outputs/round_01/cameras.json \
  --reference outputs/round_01/reference \
  --candidate outputs/round_01/omnigibson \
  --stage 1 --granularity fine \
  --prompts "$(.venv-sam3/bin/python -m ply_scene_reconstructor resource evaluation_prompts.json)" \
  --output outputs/round_01/sam3_evaluation
```

The output directory must be new. The tool loads local SAM 3 once, encodes each image separately, infers each category independently, and hashes originals, cameras, weights, prompts, configuration, and actual masks. It never automatically reuses prior-version images or segmentation. Hardware or inference errors fail directly without skipping cameras.

When sharing GPU memory with the resident scene, explicitly add `--model-dtype bfloat16` to convert weights on CPU before CUDA upload, avoiding the peak of uploading full FP32 weights first. Native decoder `forward_ffn` disables autocast, so the mixed policy preserves original checkpoint FP32 values in `transformer.decoder.layers.N.linear1`/`linear2`, using BF16 elsewhere. SAM positional-encoding initialization still uses CUDA caches. Default `float32` preserves prior loading behavior. Both modes retain existing BF16 autocast, 1008-pixel internal encoding, input images, and thresholds, without automatic downgrades or OOM retries. Both sides must use the same policy. Provenance and evaluation hashes include requested dtype, actual mixed policy, all FP32 module paths, autocast dtype, and loader-code hash. Precision may change segmentation; after switching, rerun both sides and establish a new baseline. Do not call average differences across policies reconstruction improvements or reuse old coverage audits.

## Matching and default thresholds

Within each view/category, use Hungarian one-to-one mask-IoU matching. First maximize the number of matches with IoU ≥ 0.05, then their total IoU. The 0.05 gate retains severely misaligned diagnostic pairs; it is not acceptance. List unmatched reference and candidate instances separately, without forced one-to-many or cross-category matching.

Defaults are in `segmentation_acceptance.json`, located with `ply-scene resource segmentation_acceptance.json`. These additional engineering thresholds do not guarantee SAM 3 accuracy:

| Scope | Passing condition |
|---|---|
| Each matched instance | Mask IoU ≥ 0.90 |
| Each matched instance | Boundary F1 ≥ 0.90 with 2-pixel tolerance |
| Each matched instance | Mask centroid displacement / original image diagonal ≤ 0.01 |
| Each matched instance | Relative visible-area error ≤ 0.10, using PLY mask area as denominator |
| Each observed category | One-to-one instances, with no unmatched reference or candidate instances |
| Each view | At least 0.95 of reference pixels have alpha ≥ 0.95, reference detections exist, and all observed categories pass |
| Entire batch | All 10 views pass, with complete category coverage and both sides' segmentation verified |

Also record Dice, matched-instance fraction, and `penalized_iou = sum of matched IoUs / max(instance counts on both sides)`. Missing and extra instances lower scores. Summaries average by category so large floors cannot hide missing small objects. Averages rank issues but cannot compensate for a failing instance or view. Categories undetected on both sides are `not_observed` with `null` scores, not 1. One-sided detection fails. Views with no detections on either side cannot pass.

## Outputs and coverage review

- `report.json`: per-view/category instance matches, metrics, checks, unmatched lists, and a prioritized `repair_queue`. `reference_index`/`candidate_index` identify records within one category, not global cross-view IDs.
- `masks/reference/`, `masks/candidate/`: independently inferred binary masks, for diagnostic evidence only, never scene geometry or textures.
- `review/`: unannotated, pixel-preserving same-camera pairs.
- `annotated_review/`: paired independent segmentation overlays. `category_review/`: per-category pairs for dense-object review. Matched objects share `category/Mnumber` labels and colors; unmatched references are red and candidates purple.
- `coverage_audit.template.json`: pending coverage records, initially unconfirmed with `null` instance counts. Detection counts are never automatically treated as actual counts.

`mask_metric_pass` means detected instances pass numerical checks only. `stage_segmentation_pass` additionally requires coverage review at the current granularity. Final `segmentation_pass` requires stage 4 + `all` and confirmed coverage of every visible object. Explicit stage-four `coarse`/`fine` may diagnose a subset but cannot provide final acceptance even with perfect scores. Codex reviews original and annotated pairs without asking the user to approve every item:

1. For each view, verify that prompts cover all objects in scope and set `in_scope_objects_covered`. Final `all` also requires all visible objects and required parts, setting `all_visible_objects_covered`. Expand prompts or add clear diagnostic viewpoints for omissions, retaining incomplete status until resolved.
2. Check both sides for false positives, missed instances, duplicate/merged masks, and object/part granularity. Set `both_sides_masks_reviewed` only after verification and retain open problems in `unresolved`.
3. Fill `reference_instances` with manually verified visible counts per category, including confirmed zero counts. Missing or detection-inconsistent values fail. Never copy automatic counts to conceal missed detections.
4. Preserve this run's `evaluation_sha256` and generate a new report using the completed audit:

```bash
.venv-sam3/bin/python -m ply_scene_reconstructor evaluate-sam3-views audit \
  --report outputs/round_01/sam3_evaluation/report.json \
  --audit outputs/round_01/sam3_evaluation/coverage_audit.reviewed.json \
  --output outputs/round_01/sam3_evaluation/reviewed_report.json
```

This step neither reruns inference nor overwrites old reports. Audits cannot erase numerical failures. Audits for changed images, masks, granularity, categories, thresholds, or models cannot be reused. `compare` exits 1 because coverage is not yet audited. `audit` exits 0 for `stage_segmentation_pass`, otherwise 1. Exit 0 may mean only coarse-stage success; read `segmentation_pass` for final acceptance. Use `report.json` and tracebacks to distinguish unmet criteria from execution errors; never swallow exceptions.

## Repair loop

Read `repair_queue`, verify segmentation credibility, and associate differences with specific `scene_manifest.json` objects. Unmatched instances may indicate missing/extra objects, severe misalignment, or detection errors. Area/centroid deviations first suggest checking pose, scale, and occlusion; boundary/IoU differences then suggest model outlines. Mask differences alone cannot establish which object occludes which; inspect other views and depth when needed.

Automatic `repair_queue` priority describes detection differences, not project development order. Stage one adds real omissions, corrects category/count, and calibrates pose/dimensions; retain objects that look adequate in originals. Stage two handles color, stage three shape/boundaries, and stage four SimReady correctness. Do not repeatedly refine one low-boundary-score object while other regions lack objects. Finer granularity discovers smaller omissions; it does not require perfecting every edge at the previous level first.

Apply [explicit textile and suspended-bag scope deferrals](cloth_simulation.md#current-textile-scope) when choosing repairs. Keep omitted hanging garments/towels and suspended bags in the source inventory and raw unmatched results, annotate their IDs as intentionally deferred, and do not automatically reconstruct them to improve a score. Curtains, bedding, and bags resting on supporting surfaces remain active targets. Do not mark `all_visible_objects_covered` true when known source objects are omitted or overwrite failed numerical gates. Report scoped progress and full-reference visual gaps separately; full-coverage failure does not reopen an explicitly deferred object.

After confirming an important current-stage difference, adjust pose, replace assets, fill gaps, or model from evidence. Save edits, object IDs, relevant views, and before/after metrics. Rerender the current reconstruction with the same cameras and rerun two-sided evaluation. For detector errors, correct prompts/instance definitions and establish a new full-batch baseline; never lower thresholds, delete difficult cases, or move objects to fit incorrect masks. Stage advancement follows object/layout evidence. Script pass fields retain their original thresholds and cannot be overwritten by stage-level adequacy.

Continue diagnosing and repairing failures. A good average, segmentation-only pass, or generated report does not mean scene completion. Final acceptance requires coverage review, per-instance thresholds, original RGB metrics, manual paired review, and navigation/joint validation. Freeze scene, prompts, weights, and thresholds, then repeat both evaluations and coverage review with 10 entirely new random views. Any repair converts that batch to development data and requires another fresh verification batch. Explicitly retain objects the detector cannot reliably cover as incomplete evidence; never claim unsupported whole-scene success.
