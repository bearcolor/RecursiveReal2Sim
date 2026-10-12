# Supplemental Diagnostic Cameras for Target Objects

`ply-scene plan-object-views` creates four candidates around a specified target box: frontal, left/right oblique, and elevated. It then verifies projected size and visible-geometry support using saved original PLY depth and alpha. The tool reads scene data only, starts no renderer, SAM, or simulator, and changes no objects. These fixed close-ups supplement the round's 10 random views; they do not replace random acceptance.

Prepare a measured free-space grayscale PNG: pure white means known valid positions, other pixels mean obstacles or unknown space. Row 0 corresponds to maximum Y, `origin_xy` is the lower-left map corner, and resolution is meters/pixel. Declare the scene-height range covered by measurements; an empty floor does not establish overhead clearance. Target boxes, maps, and 3D obstacles all use meters and Z-up **scene coordinates**. `scene_to_world` explicitly transforms scene coordinates into the reference PLY camera world through a rigid transform, without scale, reflection, or shear.

Save `/work/object_views/query.json`:

```json
{
  "schema_version": 1,
  "units": "meters",
  "up_axis": "Z",
  "scene_to_world": [[1,0,0,0],[0,1,0,0],[0,0,1,0],[0,0,0,1]],
  "target": {"id": "cabinet_1", "bbox_center": [1.2, 2.0, 0.7], "size_xyz_m": [0.8, 0.5, 1.4], "yaw_deg": 90},
  "free_space": {
    "path": "free_space.png",
    "origin_xy": [-4, -4],
    "resolution_m": 0.05,
    "measured_height_range_scene_m": [0.5, 3.5]
  },
  "obstacle_evidence": "obstacles.json",
  "parameters": {"width": 960, "height": 640, "clearance_m": 0.35}
}
```

`bbox_center` is the box center, not the asset root's `position`. `size_xyz_m` gives full box dimensions on local axes before rotation. Upright targets accept `yaw_deg` only, not quaternions. **Local -Y is the nominal front**; the tool does not infer the furniture's real front. Until box orientation is verified, the generated frontal view remains an unconfirmed candidate. Paths resolve relative to the query file or may be absolute.

Save measured 3D obstacle boxes in `obstacles.json` alongside it:

```json
{
  "schema_version": 1,
  "units": "meters",
  "up_axis": "Z",
  "coordinate_frame": "scene",
  "coverage": "partial",
  "boxes": [
    {"id": "measured_shelf", "bbox_center": [0.0, 1.0, 1.0], "size_xyz_m": [0.4, 0.6, 2.0], "yaw_deg": 0}
  ]
}
```

Obstacle boxes accept `yaw_deg` or a unit `orientation_xyzw`. Without measured 3D obstacles, use `boxes: []` and still declare `coverage: "partial"`; unknown space does not become obstacle-free. The tool checks camera-to-box clearance, including the target box. A few boxes cannot replace complete reference/reconstruction 3D collision checks.

Generate cameras:

```bash
python -m ply_scene_reconstructor plan-object-views plan \
  --query /work/object_views/query.json --output /work/object_views/plan_01
```

The output directory must not exist; it contains standard `cameras.json` and `plan.json`. Cameras follow existing OpenCV camera-to-world, OpenGL xyzw, original-intrinsics, and resolution conventions, with poses in the original PLY reference world. Both renderers may use this file only if the OmniGibson/Isaac Sim scene is also aligned to that world. `scene_to_world` transforms input measurements and cameras, not the reconstruction scene. With a nonidentity transform, a manifest still in scene coordinates cannot directly use these world cameras for two-sided comparison.

Fixed cameras have no random seed. Distances derive from the target bounding sphere, field of view, and `framing_margin`. Default directions are frontal, left/right 35° oblique, and elevated 55° downward. Low camera positions use a 15° upward-looking angle toward the target.

`plan.json` retains all four candidates and rejection reasons: outside the map, unknown/occupied pixels, insufficient map clearance, outside measured heights, nearby measured 3D obstacles, insufficient framing, or too few target pixels. Map clearance conservatively subtracts half an obstacle pixel's diagonal and the camera's actual XY offset from its free-pixel center from center distances. Only unrejected candidates enter `cameras.json`, still marked `candidate_requires_capture`. All candidates retain `collision_free_confirmed: false`. If all are rejected, report `no_candidates` with an empty camera list; check measurements and target parameters before making a new plan.

Actually render the PLY and current simulation scene with the generated shared cameras using the existing workflow. For example, in an existing local 3DGS environment:

```bash
python -m ply_scene_reconstructor render-ply-views \
  --ply /data/scene.ply --cameras /work/object_views/plan_01/cameras.json --output /work/object_views/reference_01

python -m ply_scene_reconstructor plan-object-views validate \
  --plan /work/object_views/plan_01/plan.json --reference /work/object_views/reference_01 \
  --output /work/object_views/capture_01.json
```

`validate` needs no GPU. It rejects modified plan cameras, requires reference `cameras.json` to match the plan byte for byte and `render_info.json` to declare original `.ply` provenance and `Expected camera-space Z, meters`, and reads original-resolution `.depth.npy` and `.alpha.npy` per view. Depth is compared with target OBB ray intervals in camera-Z parameterization, reusing the intersection and classification methods in [object geometry verification](object_geometry.md).

Validation records per view:

- `reference_depth_supported`: framing and pixel size meet parameters, sufficient reference depth is valid, and the required fraction of rays has depth inside the target box.
- `foreground_occluded`: at least 80% of valid rays end before the box, indicating foreground occlusion in the target direction.
- `no_volume_depth_support`: at least 80% of valid rays end behind the box. The target box lacks corresponding depth support; this does not establish that the object is absent.
- `low_support`: insufficient valid depth or alpha support.
- `mixed_depth_unconfirmed` / `target_not_framed`: mixed evidence or failed framing/pixel checks.

Defaults: `framing_margin: 1.25`, `vertical_fov_deg: 65`, `min_projected_side_px: 64`, `min_in_frame_fraction: 0.95`, `stride_px: 4`, `alpha_min: 0.95`, `depth_tolerance_m: 0.1`, `min_valid_rays: 32`, `min_valid_fraction: 0.8`, and `min_in_volume_fraction: 0.5`. Override explicitly in query `parameters`. In-frame fraction concerns the projected bounding rectangle, not SAM object-mask coverage. Tolerance expands the depth-compatible interval; verify it against target scale. A tiny object combined with a large tolerance does not confirm identity.

Reports save SHA-256 hashes for the query, map, obstacle evidence, cameras, plan, depth, alpha, rendering metadata, and tool source. `numeric_diagnostic_checks_pass` describes only those numerical checks. Every view remains `semantic_identity_confirmed: false`, `collision_free_confirmed: false`, and `review_required: true`. Mirrors, glass, hollow boxes, and blended Gaussian depths require other views and same-camera original pairs. Visible depth cannot prove full dimensions, semantic identity, or absence of additional reconstruction-side occlusion. Continue with `ply-scene make-review-pairs` and the existing random-batch acceptance workflow.
