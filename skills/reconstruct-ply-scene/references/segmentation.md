# SAM 3 Assisted Object Measurement

This tool provides reference-view object candidates for verification. It neither generates models nor decides that reconstruction is complete. Choose prompts for the current stage, establish review evidence from PLY and OmniGibson renders of the same camera batch, then verify inventory and dimensions before searching native assets.

To quantify differences between reconstruction and reference, use the [SAM 3 two-sided instance evaluator](segmentation_evaluation.md). It runs independent inference on both sides, one-to-one matching, per-instance scoring, and coverage review. The one-sided measurement tool below does not provide those evaluations.

With saved reference depth and SAM masks, use `ply-scene inspect-object-geometry` following [object geometry queries](object_geometry.md) to verify keypoints, ROIs, visible bounds, spatial relations, and candidate boxes on CPU. It needs no new SAM inference, requires original pixels, camera-Z depth, and explicit `world_to_scene`, and does not automatically establish cross-view identity or full dimensions.

To map observations to original PLY vertices, preserve cross-round IDs, or edit manually, use `ply-scene segment-point-instances` following [editable point instances](point_instances.md). It reads this tool's `objects.json` and masks, creates a paired browser editor, and supports point/box selection, exclusion, splitting, merging, and inventory binding. It does not modify original reports or treat point labels as full geometry or acceptance results.

## Installation and local weights

Create a separate Python 3.12 environment at the repository root to avoid changing OmniGibson's torch/NumPy environment:

```bash
uv venv --python 3.12 .venv-sam3
uv pip install --python .venv-sam3/bin/python -r requirements-sam3.txt
uv pip install --python .venv-sam3/bin/python --no-deps -e .
git lfs install --local
git lfs pull --include='models/sam3/sam3.pt.part-*'
.venv-sam3/bin/python -m ply_scene_reconstructor checkpoint-parts restore \
  --manifest models/sam3/manifest.json --output models/sam3/sam3.pt
```

The runtime uses PyTorch 2.7.1 with CUDA 12.8 and needs a compatible NVIDIA driver. SAM 3 source is pinned to `8f0b7f4d4e7eda2ed606ebde6702c93359ad01da`. The complete checkpoint is about 3.45 GB, split losslessly into four Git LFS shards. Restoration verifies each shard and the complete SHA-256 and refuses to overwrite existing files. See repository `models/sam3/README.md` and `models/sam3/LICENSE` for provenance and licensing.

Pass an existing local `sam3.pt` directly instead of downloading/restoring shards. Inference specifies `load_from_HF=False`, disabling online Hub access; dependency installation requires a network. Copying the skill alone still requires this environment and weights separately. Do not duplicate large weights inside the skill directory.

Measurement and two-sided evaluation share `--model-dtype float32|bfloat16`, default `float32`. Explicitly choose `bfloat16` when GPU memory is constrained: convert weights on CPU before uploading. Native decoder `linear1`/`linear2` layers that disable autocast retain original FP32 weights; others use BF16. SAM positional-encoding initialization still uses CUDA caches. The tool preserves existing BF16 autocast, encoding resolution, and thresholds, recording the actual mixed policy, FP32 module paths, and loader hash without automatic fallback or retry. Precision changes may affect detections; review again after switching. Both sides must use the same policy and establish a new baseline under the [evaluation guide](segmentation_evaluation.md).

## Segment a reference-view batch

`reference/` must contain RGB, alpha, camera-Z depth, and metadata from `ply-scene render-ply-views`. `candidate/` must contain same-camera OmniGibson/Isaac Sim RGB and actual backend metadata. Both `cameras.json` files must match the input byte for byte. After checking cameras, provenance, and resolution, the tool first generates unannotated review pairs.

```bash
.venv-sam3/bin/python -m ply_scene_reconstructor segment-ply-views \
  --checkpoint models/sam3/sam3.pt \
  --cameras outputs/round_01/cameras.json \
  --reference outputs/round_01/reference \
  --candidate outputs/round_01/omnigibson \
  --output outputs/round_01/segmentation \
  --stage 1 --granularity fine
```

The output directory must not exist. Prompts and `--stage`/`--granularity` are shared with the evaluator via `evaluation_prompts.json`, located with `ply-scene resource evaluation_prompts.json`. For compatibility, omitted granularity defaults to stage 1 / `coarse` (22 categories), stage 3 uses `fine` (49), and stage 4 uses `all` (77 including parts). This workflow passes granularity explicitly: stage-one inventory expands from large-item `coarse` to small-item `fine`; color retains coverage; shape and final stages use `all`. Do not defer small objects until physics. Granularity adds categories cumulatively without lowering thresholds; extend prompts for the scene. The original three-category `segmentation_prompts.json` (bed, cabinet, washing machine), located with `ply-scene resource segmentation_prompts.json`, can still be passed with `--prompts` for targeted measurement, never whole-scene coverage. Prompt files are JSON:

```json
{"cabinet": {"text": "cabinet", "min_granularity": "coarse", "asset_categories": ["wardrobe", "bottom_cabinet", "top_cabinet"]}}
```

`text` is the English SAM 3 text prompt. Optional `asset_categories` suggests next-step index categories without guaranteeing library availability. Missing mappings yield empty lists; verify actual categories through the asset index. Parts need no invented independent asset category. Defaults are `--score 0.5`, `--merge-distance 0.12` meters, and `--merge-overlap 0.2`. Record thresholds; segmentation adjustments must not change scene acceptance thresholds.

## Outputs and interpretation

- `objects.json`: checkpoint/camera hashes, prompts and thresholds, per-view observations, visible 3D bounds, candidate objects, and cross-view merge conflicts.
- `masks/`: per-observation binary masks. `surfaces/`: world-coordinate points filtered by alpha, depth, boundaries, and voxel sampling, for measurement only.
- `review/`: unannotated PLY/OmniGibson pairs and `review_manifest.json`. Scoring still reads original render directories, never annotated images.
- `annotated_review/`: PLY masks/candidate IDs on the left and unchanged same-camera OmniGibson images on the right. These explain segmentation and do not replace original paired review.

Reconstruct depth as camera-Z using pixel centers and OpenCV `camera_to_world`, outputting metric Z-up world coordinates. Boundary erosion, alpha ≥ 0.95, and depth clipping reduce some contamination, but blended Gaussian depths and occlusion can still cause errors.

Reflections in mirrors and glass may place depth in the reflected scene. Do not infer mirror position or full dimensions from reflected points. Establish the supporting plane from frames, adjacent solid walls, or other views, then intersect 2D boundary rays with that plane and retain plane uncertainty. Without a reliable plane, leave dimensions unconfirmed.

`visible_aabb_*` and `visible_obb_size_xyz_m` describe observed surfaces only. `center_world_m` is the surface-point median, not the complete object center. `yaw_axis_deg` comes from XY principal axes with a 180° ambiguity and becomes unstable for near-square or sparsely observed surfaces. `geometry: null` means insufficient depth support; do not invent dimensions from 2D boxes.

Cross-view association uses bidirectional nearest-neighbor coverage among same-category surfaces and forbids two same-view instances in one group. Results may still split one object or merge neighbors. `provisional_multiview` does not confirm identity. IDs are valid only within this run, and a missed detection does not prove empty space.

After review, write confirmed categories, complete dimensions, poses, and evidence into `scene_manifest.json`, then follow the original search, reuse, open, compare, and modeling-decision workflow. Never import automatic results directly as the formal inventory. Segmentation does not detect joint structures; search and inspect actual joints in native assets.
