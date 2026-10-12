# Floor and room-axis alignment

Normalize the reference frame before object segmentation, measurements, free-space maps, prototype placement, and recorder initialization. The floor must lie at `z=0` with normal `+Z`; the dominant room directions must align with X/Y. This removes a global yaw/tilt from every later placement calculation. Alignment is a rigid change of coordinates, not a reconstruction or permission to use scan surfaces as scene geometry.

Preserve the raw source, original scene ID, and numeric index mapping. Save a new aligned PLY and a report containing source/output hashes and both transforms. Never overwrite source data, rescale based on appearance, shear walls into right angles, or reassign scene IDs. For an already aligned source, retain the inspection evidence and skip rewriting an identical reference.

## Inspect before applying

Use the program's `geometry` environment. Establish metric scale from calibration or other reliable evidence first. Confirm one point on the actual floor from source geometry, calibration, or a reference depth pick. Supply an approximate up direction in source coordinates; it must be within 25 degrees of the floor normal. Source-only previews and plane inspection are allowed for this prerequisite. Do not use furniture PCA or a camera heading alone to choose room axes.

Create an `alignment.query.json` in the scene workspace; paths resolve relative to it:

```json
{
  "ply": "../../datasets/room/source.ply",
  "frame": {
    "units": "meters",
    "scale_evidence": "measurements/scale_verification.json",
    "up_hint_source": [0, 0, 1],
    "floor_point_source": [3.0, 2.0, 0.15],
    "floor_point_evidence": "Confirmed unobstructed floor depth pick; see measurements/floor_pick.json"
  },
  "cameras": [
    {"path": "reference/raw_cameras.json"},
    {"path": "reference/transforms_train.json", "convention": "opencv"}
  ]
}
```

The example floor point is illustrative; measure it for the current scene. Optional `heading_hint_source` selects the nearest X/Y axis orientation to a supplied direction; it does not replace wall evidence. The tool otherwise prefers source +X, or +Y when +X is approximately vertical. The choice has a 90/180-degree semantic ambiguity: a front door does not define a universal positive axis. Record a deliberate heading hint if a consistent front direction is needed.

```bash
ply-scene align-ply-scene inspect \
  --query /work/room/alignment.query.json \
  --output /work/room/reference/alignment_proposal.json
```

Inspection voxelizes points for plane fitting only. For 3DGS, opacity and Gaussian-size filters affect fitting, not the saved PLY. It identifies a supported floor near the confirmed point, fits wall directions perpendicular to that floor, and estimates orthogonal axes from their weighted fourfold angular distribution. Read the floor support/residual, wall directions, concentration, axis errors, correction angle, and `already_aligned` flag. Check that the selected planes represent floor and walls in the reference; a large cabinet or tabletop can also be planar.

Weak or competing directions fail explicitly. For independently rotated rooms, choose separate room workspaces or justified room-specific reference inputs; one rigid transform cannot straighten all of them. Genuine sloped walls, ramps, steps, and non-rectangular geometry remain unchanged. A floor seed on the wrong level must be corrected, not hidden by threshold relaxation. If scale, up direction, floor identity, or heading remains unresolved, preserve the evidence and resolve it before placing objects.

The fit accepts overrides from the coarse plane fitter through `parameters` when point spacing requires it. Defaults use 3 cm voxels, a 2 cm plane tolerance, and at least 1 m plane spans. At least 80% of wall support must agree with the dominant axes within 2 degrees; inspect smaller divergent regions separately. These are coordinate-fit checks, not visual or physics acceptance thresholds.

## Apply one shared transform

```bash
ply-scene align-ply-scene apply \
  --alignment /work/room/reference/alignment_proposal.json \
  --output /work/room/reference/aligned_v001
```

The output directory must be new. `aligned.ply` preserves vertex order, face indices, scalar properties, RGB, opacity, and Gaussian log-scales. It transforms XYZ and optional XYZ normals. For standard uncompressed 3DGS, it also left-multiplies wxyz Gaussian rotations and rotates each real spherical-harmonic band through degree 4. Rotating only centers, or centers and quaternions while leaving SH unchanged, is incorrect because appearance depends on viewing direction. Packed/compressed Gaussian schemas and incomplete SH bands fail; decode them explicitly first.

Each input camera file produces `cameras_000.json`, `cameras_001.json`, etc., with source paths/hashes in the report. Shared manifests retain IDs, intrinsics, resolution, and synchronized OpenCV matrices, world positions, and OpenGL xyzw quaternions. Standard pinhole training `frames` and `test_frames` require an explicit OpenCV/OpenGL convention and become shared manifests; split, image name, and bad-frame flags survive. Raw training metadata is retained separately rather than carrying possibly unrelated legacy bounds into the new world. Undistort non-pinhole cameras first. Additional shared manifests may be passed with repeated `--cameras FILE` arguments. Already transformed camera manifests are rejected to prevent double application.

`alignment.json` is written last as the completion marker, with a frame ID, output hash, camera mapping, and inverse transform. Do not use an incomplete output directory after interruption; retain it for inspection and rerun into a new directory. The conversion does not change units, scale, opacity, or point count.

## Verify and adopt

Before accepting the aligned reference:

1. Check transformed floor samples near `z=0`, the floor normal near +Z, wall axes, room bounds, and a roofless top-down reference view. A low residual alone does not prove the correct plane was selected.
2. For 3DGS, render raw PLY with original cameras and aligned PLY with the exactly transformed cameras, using identical settings, resolution, and intrinsics. Compare RGB, alpha, and camera-Z depth; appearance and projections should agree up to floating-point renderer tolerances. This is a coordinate-conversion diagnostic, not a reconstruction score. Do not register, resize, crop, or recolor either output.
3. Record the observed errors and provenance. Numerical Gaussian covariance, SH radiance, and camera projection checks supplement actual renders. If the render changes visibly, fix the transform before proceeding.
4. Set the project reference to the verified `aligned.ply` and store `alignment_report`, `coordinate_frame_id`, and original-source provenance. Use the aligned frame for all subsequent manifests, measurements, segmentation, maps, cameras, and runtime objects. A coarse-segmentation `world_to_scene` is normally identity; never apply the saved source-to-aligned matrix twice.

Existing boxes, depth-derived world coordinates, floor heights, occupancy images, proposal reports, and cached renders belong to the original frame. Regenerate them after alignment; old raster sampling metadata is retained only as source provenance. Retain obsolete results with their frame identity instead of relabeling them. Never silently reframe a running reconstruction or mix old and new cameras in one recording: preserve the old history, migrate deliberately into a new frame/version, and initialize a separate fixed-camera log only when the camera frame actually changes. Conversation interruption alone still requires resuming the same log.

Continue with [coarse 3D segmentation](coarse_segmentation.md), then [the four reconstruction stages](iteration_workflow.md). Reference normalization does not change any requirement for independent geometry/materials, paired reviews, fresh random views, SAM evaluation, or physical acceptance.
