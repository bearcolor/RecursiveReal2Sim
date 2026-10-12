# Query Object Position, Dimensions, and Spatial Relations

`ply-scene inspect-object-geometry` extracts geometric evidence from saved camera-Z depth, alpha, keypoints, ROIs, or existing SAM masks and compares candidate bounding boxes with runtime AABBs. Use it to verify adjacency, front/back relations, support height, visible dimensions, and placement conflicts. It runs on CPU with NumPy, SciPy, and Pillow, starts no simulator or new SAM inference, and does not modify the scene.

## Input and coordinate contract

Query JSON must contain `schema_version: 1`, `depth_convention: "camera_z_m"`, explicit `world_to_scene`, and `sources`. Paths resolve relative to the query directory or may be absolute. `world_to_scene` transforms reference-camera world coordinates to the current scene frame; write the identity matrix even if they coincide. Only finite 4×4 rigid transforms are accepted, without scale, shear, or reflection.

Each source supplies `cameras`, `reference`, and `view_id`:

- `reference/cameras.json` must match the selected camera file byte for byte. Cameras declare `units: meters`, `up_axis: Z`, intrinsics, width/height, and the selected view's `camera_to_world_opencv`.
- `reference/render_info.json` must declare `depth: "Expected camera-space Z, meters"`. The directory contains original-resolution `<view_id>.depth.npy` and `<view_id>.alpha.npy`. Finite alpha values must be in `[0,1]`; do not pass a `0/255` grayscale image.
- Depth is camera-Z in meters, not Euclidean distance or normalized depth. The tool backprojects pixel centers `(x + 0.5, y + 0.5)`, then applies `world_to_scene`.
- Keypoint and ROI coordinates use integer pixel indices from unscaled reference originals. Explicitly subtract paired-image titles, padding, and column offsets first; paired-image coordinates are not original-image coordinates.

Output `provenance` saves paths and SHA-256 hashes for the query, tool and visible-geometry module, manifest, runtime AABBs, cameras, rendering metadata, depth, alpha, and masks. It also records intrinsics, original `camera_to_world_opencv`, and combined `camera_to_scene_opencv`. These identify input sources; the caller must still verify object identity within groups.

## Example query

Paths, IDs, and pixels below illustrate the format only; replace them with verified project values. The output parent directory must exist and the output file must not exist.

```bash
python -m ply_scene_reconstructor inspect-object-geometry \
  --query /work/measurements/geometry_query.json \
  --output /work/measurements/geometry_report.json
```

```json
{
  "schema_version": 1,
  "depth_convention": "camera_z_m",
  "world_to_scene": [[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]],
  "sources": {
    "front": {"cameras": "/work/views/front/cameras.json", "reference": "/work/views/front/reference", "view_id": "front_000"},
    "side": {"cameras": "/work/views/side/cameras.json", "reference": "/work/views/side/reference", "view_id": "side_000"}
  },
  "manifest": "/work/layout/scene_manifest.json",
  "runtime_objects": "/work/layout/runtime_objects.json",
  "selections": [
    {"id": "corners", "view": "front", "keypoints": {"left": [120, 160], "right": [260, 160], "top": [190, 100]}},
    {"id": "side_corner", "view": "side", "keypoints": {"same_top": [175, 90]}},
    {"id": "front_surface", "view": "front", "roi_xyxy": [130, 110, 250, 150], "fit_plane": true},
    {"id": "side_surface", "view": "side", "mask": "/work/segmentation/masks/side_surface.png"}
  ],
  "groups": [
    {"id": "observed_object", "selections": ["front_surface", "side_surface"], "scene_object_id": "cabinet_1"}
  ],
  "relations": [
    {"id": "edge_width", "from": ["corners", "left"], "to": ["corners", "right"]}
  ],
  "correspondences": [
    {"id": "top_across_views", "points": [["corners", "top"], ["side_corner", "same_top"]], "tolerance_m": 0.05}
  ],
  "box_checks": [
    {"id": "placement", "scene_object_id": "cabinet_1", "views": ["front", "side"], "entry_scene_z_range_m": [0.3, 1.1]}
  ]
}
```

`sources` keys are query-local view aliases; `view_id` is the original camera-file ID. `selection.view` and `box_checks.views` use aliases. A query needs nonempty `sources` and at least one selection or box check. Omit `selections`, `groups`, `relations`, `correspondences`, or `box_checks` as needed; IDs must be unique within each list. Point/surface measurements can omit the manifest and runtime files. Candidate comparisons and box checks require corresponding manifest objects.

## Keypoints, surfaces, grouping, and relations

Each selection chooses exactly one input: `keypoints`, `roi_xyxy`, or `mask`. Keypoints map names to `[x,y]`. ROIs are `[x0,y0,x1,y1]` with exclusive right/bottom bounds. Masks are existing SAM or manually verified, same-resolution binary `.npy` or grayscale PNG files with values `0/1/255` only. Masks default to 2-pixel erosion. ROI/mask sampling defaults to stride 2, filtering invalid depth and alpha < 0.95.

Keypoints check a radius-1 local patch by default. The center pixel must be valid, valid fraction at least 0.8, depth range at most 0.05 m, and median-to-center depth difference at most 0.02 m. Accepted points use median patch depth; reports retain `central_camera_z_m`, `median_minus_center_m`, and depth spread. Insufficient support returns `insufficient_depth`; excessive spread or center deviation returns `unstable_depth`. Neither outputs a 3D point. Failed points at edges or occlusion boundaries are not reliable dimensions.

ROI/mask selections with fewer than 32 valid points record `insufficient_depth`. With at least 32 but valid fraction below `surface_valid_fraction: 0.8`, they record `low_support`. The denominator is selected pixels after erosion and stride sampling. Non-`ok` selections retain partial geometry of valid samples but set `eligible_for_group_measurement: false`, reject plane fitting, and are excluded from group measurements. Fewer than 3 points do not produce extent estimates. `geometry.status: ok` does not mean selection depth-support checks passed.

`geometry` returns the visible-point median center, 2%–98% quantile AABB, visible OBB dimensions along XY principal axes, and orientation axis, always retaining `partial_geometry: true`. A surface median is not the complete object's `bbox_center`, and visible bounds are not full dimensions. `yaw_axis_deg` has a 180° ambiguity; do not use it to orient objects when `yaw_axis_reliable: false`.

`fit_plane: true` fits selected points, requiring at least 32 points and second-axis standard deviation at least 0.02 m. Nearly collinear points return `degenerate`; 95th-percentile residual above 0.02 m or smallest/second-smallest eigenvalue ratio above 0.1 returns `nonplanar`. Only `status: ok` provides plane center and normal. Normal sign remains ambiguous, and its XY direction is not the object's front. Do not fit points from different faces as one plane.

A group combines valid points from passing selections to increase view coverage. `point_counts_by_selection` and `excluded_selections` retain counts and exclusion reasons. Groups do not balance weights across views, so large ROIs may dominate. `association: "user_asserted_not_automatically_verified"` marks the caller's same-object assertion, not automatic identity association.

`relations.from/to` reference `[selection_id, keypoint_name]`. Outputs include `delta_scene_xyz_m` (to minus from), 3D distance, and horizontal distance. Invalid endpoints yield `insufficient_depth`. Interpret distances alongside surfaces and occlusion; distances alone do not prove support or contact.

`correspondences.points` uses the same reference format to assert the same physical feature across views. Require at least two distinct keypoints from at least two source views and an explicit positive finite `tolerance_m`. The report records `identity: "user_asserted_same_physical_point"` and `maximum_pairwise_distance_m`. A maximum pairwise distance within tolerance is `consistent`, otherwise `inconsistent`; any invalid point yields `insufficient_depth`. Only consistent results include `mean_point_scene_m`. This detects coordinate, pixel, or depth contradictions but does not automatically establish the asserted identity.

## Compare candidate boxes and runtime AABBs

Candidates are located by `id` in manifest `objects` and `visual_prototypes`. Compared entries must explicitly provide a box center, dimensions along local object axes, and rotation, for example:

```json
{"id": "cabinet_1", "bbox_center": [1.2, 2.3, 0.7], "size_xyz_m": [0.7, 0.45, 1.2], "yaw_deg": 90}
```

`bbox_center` is the bounding-box center in scene coordinates; `position` is the asset/root pose and is not interchangeable. `size_xyz_m` gives complete local XYZ dimensions before rotation, not the rotated world AABB. A unit `orientation_xyzw` takes precedence over `yaw_deg`; otherwise `yaw_deg` around scene Z is required.

A group's `scene_object_id` enables `candidate_comparison`: fraction of visible points inside the candidate OBB, signed box-distance quantiles (negative inside), and observed spans along candidate local axes. Containment means positional compatibility only, not confirmed identity, full dimensions, or matching surfaces.

`runtime_objects` is a JSON list containing `id`, `aabb_min`, and `aabb_max` per entry. Values must already use current scene coordinates, typically OmniGibson world AABBs in the same scene frame. The tool does not apply `world_to_scene` to them; never mix runtime values from another frame. Groups return the 5 nearest `runtime_aabb_neighbors`, ranked by median visible-point-to-AABB distance. Box overlap cannot confirm identity.

`box_checks` samples rays from selected views, intersects candidate OBB entry/exit, and compares reference depth. Optional `entry_scene_z_range_m` filters scene Z height **where each ray enters the box**, focusing on a height band. It is neither a camera-depth interval nor clipping the box along the entire ray.

| Result | Interpretable evidence |
| --- | --- |
| `foreground` / `foreground_occluded` | Depth precedes box entry, possibly indicating foreground occlusion; it does not disprove an occluded object. |
| `in_volume` / `depth_compatible_with_candidate_volume` | Depth lies inside the box or tolerance, compatible with its volume but not confirming identity or surfaces. |
| `behind` / `depth_contradicts_candidate_volume` | Depth is beyond box exit, challenging solid-volume placement there; first review gaps, cavities, transparency, and blended depth. |
| `invalid` / `insufficient_depth` | Insufficient alpha/depth or valid-ray count/fraction prevents a conclusion. |
| `mixed_depth_evidence` | Mixed evidence requires per-view review; this is not a pass. |

All box checks retain `review_required: true` and disagreements between views. Do not automatically delete objects or declare space empty from these results. Expected Gaussian depth may blend multiple surfaces; even high alpha is not calibrated confidence. Glass and mirrors especially do not directly establish physical surfaces or hidden full dimensions.

## Parameters and saved results

Override the following defaults through query `parameters`; unknown keys raise errors.

| Parameter | Default |
| --- | --- |
| `alpha_min` / `patch_valid_fraction` | `0.95` / `0.8` |
| `patch_radius_px` / `patch_depth_spread_max_m` | `1` / `0.05` |
| `patch_center_difference_max_m` / `surface_valid_fraction` | `0.02` / `0.8` |
| `stride_px` / `mask_erode_px` | `2` / `2` |
| `plane_residual_max_m` / `plane_min_span_m` | `0.02` / `0.02` |
| `box_stride_px` / `box_tolerance_m` | `4` / `0.1` |
| `box_min_valid_rays` / `box_min_valid_fraction` | `32` / `0.8` |
| `box_contradiction_fraction` | `0.9` |

`box_contradiction_fraction` is the majority threshold for behind, foreground, and in_volume classifications. Pixel radius and erosion count may be 0; stride and minimum ray count must be positive integers. Ratios are in `(0,1]`, and metric tolerances are positive finite values. Sampling grids begin at original pixel `(0,0)`; changing stride changes ray counts.

Results retain `selections`, `groups`, `relations`, `correspondences`, `box_checks`, effective parameters, and source hashes. Write only conclusions verified through paired images and other views into the manifest; preserve partial geometry, failed points, occlusion, and unknown regions. This query supplements [SAM 3 measurement](segmentation.md). Existing two-sided evaluation, paired review, and 10 fresh random views still follow the [evaluation workflow](evaluation.md).
