# Editable Original PLY Point Instances

Run `ply-scene segment-point-instances` to preserve object identity across views and rounds, correct missed/incorrect SAM selections, or associate measurements with the reconstruction inventory. It supplements `ply-scene segment-ply-views`, not two-sided SAM evaluation, full-dimension verification, or scene acceptance.

The tool runs on CPU with NumPy, SciPy, Pillow, and plyfile. Use an existing rendering environment or install the program's `geometry` extra. It starts no simulator, reruns no SAM inference, and downloads no models. Existing paired images, reference depth, and alpha suffice; SAM results are optional.

At initial construction without image masks, use [model-free 3D coarse segmentation](coarse_segmentation.md) directly on the PLY. After paired captures exist, add `"proposals": "coarse/v001/proposals.json"` to import candidates; omit `segmentation` to avoid a SAM dependency. Import verifies input hashes, identical `frame`, and original point indices, leaving categories unknown. Reimporting the same report creates no duplicates. Coarse segmentation itself needs no paired captures; browser review still requires same-camera images from both sides.

## Create the first version

Save query JSON in the scene workspace; paths resolve relative to it. PLY vertices and camera-world coordinates must already share a metric Z-up frame. `world_to_scene` is a Z-up-preserving rigid transform into the reconstruction scene, not a way to infer or change scale. Record existing scale-verification evidence in `scale_evidence`.

```json
{
  "ply": "../source/scene.ply",
  "frame": {
    "units": "meters",
    "up_axis": "Z",
    "scale_evidence": "Verified in measurements/scale_verification.json",
    "world_to_scene": [[1,0,0,0],[0,1,0,0],[0,0,1,0],[0,0,0,1]]
  },
  "scene_manifest": "../versions/v001/scene_manifest.json",
  "sources": [{
    "id": "batch_101",
    "cameras": "../evaluation/batch_101/cameras.json",
    "reference": "../evaluation/batch_101/reference",
    "candidate": "../evaluation/batch_101/omnigibson",
    "segmentation": "../evaluation/batch_101/segmentation/objects.json"
  }]
}
```

```bash
python -m ply_scene_reconstructor segment-point-instances --query scene/instances.query.json --output scene/instances/v001
```

`sources` may include multiple batches with unique IDs. Omit `segmentation` to start with manual selection. The reference directory needs camera-Z depth, alpha, provenance, and RGB from `ply-scene render-ply-views`. Candidates must be actual OmniGibson/Isaac Sim captures with byte-identical camera files. Ordinary point clouds are accepted but still need paired captures satisfying this depth/camera contract; this tool adds no ordinary point-cloud renderer.

Optional `scene_manifest` reads `objects` and `visual_prototypes` without modifying the inventory or scene. Bindings expose corresponding asset entries. With `bbox_center`, local `size_xyz_m`, and `yaw_deg` or `orientation_xyzw`, reports show visible-point fraction outside the candidate box, local extent differences, and visible-point median offset. These are not full-dimension errors or automatic pose corrections.

Later rounds may specify a new `scene_manifest`; bindings persist by stable inventory ID. Each view displays whether its capture-time manifest hash matches the currently associated manifest. Old candidate images must not masquerade as new-version captures; captures without a recorded hash are marked version-unverified.

## Browser correction and application

Open output `review/index.html` directly, without a server or network. It embeds same-camera pairs and visible point ownership, with PLY left and the actual reconstruction backend right, retaining original images and seed/diagnostic labels. Annotations affect only the left column and can be hidden. Pointer coordinates map back to original pixels; the right image and title are not selectable regions.

- **Select an existing object**: click a label to inspect its stable ID, visible bounds, identity status, and inventory association.
- **Select nearby points / box-select visible points**: add, exclude, or split selected points into a new object. Point selection has an adjustable radius and does not claim one-click semantic object segmentation.
- **Create / merge / correct category**: create an ID for a missed object or merge duplicate multi-view instances into a retained ID, preserving old-ID destinations and split provenance.
- **Bind inventory / confirm identity**: choose an inventory object ID and provide review evidence before confirming identity. Identity confirmation does not establish full dimensions or SimReady correctness.

The page explicitly displays a pending-operation queue with undo. **Point selections, measurements, and ownership maps always describe the saved version**, not pretend-applied queued edits. Export `instance_edits.json`, reference the old state in a new query, and apply into a new directory:

```json
{"previous": "v001/instances.json"}
```

```bash
python -m ply_scene_reconstructor segment-point-instances --query scene/revision.query.json \
  --edits scene/instance_edits.json --output scene/instances/v002
```

Then open the new version's `review/index.html` to check results. Exported edits bind to the old state SHA-256; a wrong version fails immediately. Do not directly edit saved point indices, masks, cameras, or render files. Add new source IDs/output directories for new evidence. Revert through the preceding saved state.

## Stable IDs and cross-round association

Query `previous` preserves original point indices, IDs, exclusions, inventory bindings, and edit history. List only new batches in `sources`; older sources are inherited. Reimporting the same SAM report does not duplicate objects. Same-category observations reuse an ID when they share enough original vertices without a close competing candidate. Two instances from the same report and view are never automatically merged. Associations remain pending review, and new observations reopen previously confirmed identity review.

Defaults require at least 32 shared points, intersection covering at least 0.5 of the smaller point set, and a best-candidate margin of at least 0.15 over the runner-up. With no shared points due to occlusion, do not guess identity; confirm paired images and merge explicitly. Equal categories do not imply equal objects. Original PLY hash, coordinate transform, and filter parameters remain fixed within a version chain. New inputs or thresholds require a new state.

## Outputs and scope of evidence

- `instances.json`: stable object IDs, numerical labels, source views/masks/hashes, association candidates, edit history, inventory bindings, visible geometry, and measurement support.
- `labels.npy`: one entry per original PLY vertex, **indexed exactly by the original vertex row**. `0` is unassigned, `-1` is disputed, and positive integers are object `label` values. Not every point must be classified.
- `points/<id>/points.npy` and `excluded_points.npy`: selected original indices and persistent excluded indices. A point may belong to multiple candidate sets, yielding a conflicting global label. Geometry uses only currently undisputed points.
- `review/index.html` and unannotated batch pairs: manual editing and review entry points, never scoring inputs.

3DGS uses standard uncompressed attributes. Defaults require sigmoid opacity at least 0.5 and maximum Gaussian standard deviation at most 0.1 m. Project **Gaussian centers** into original images, requiring alpha ≥ 0.95 and center camera-Z within 0.03 m of reference depth. SAM masks default to 2-pixel erosion. This is conservative approximate ownership, **not per-pixel Gaussian contribution weights from the rasterizer**, and can still select incorrect points or miss valid ones. Large splats, blended depths, transparent surfaces, and reflections especially require manual verification.

Explicit first-version `parameters` may override these defaults. Values and provenance are saved without changing reconstruction acceptance thresholds. Ordinary point clouds skip Gaussian-attribute filtering; image selections still check depth/alpha.

Boxes use selected points' 2%–98% quantile ranges; OBBs use PCA in the Z-up horizontal plane. Preserve the 180° orientation ambiguity; near-square or sparse samples yield `yaw_stable: false`. Visible point bounds are not full object dimensions. `measurement_support` records independent cameras currently supporting at least 3 undisputed points, historical observation count, conflict count, and identity-review status. Confidence is not a calibrated probability; occluded surfaces remain explicitly unknown. All scan points are measurement evidence only, never reconstruction geometry, textures, or backgrounds.

## Replayable programmatic edits

Write `operations` directly in queries for Codex to use existing ROIs or masks. Operations execute sequentially; failures produce no successful version. Points/boxes use left reference-original pixels without the 28-pixel title offset. Box right/bottom bounds are exclusive. `mask` resolves relative to the query; `erode_px` defaults to 0.

```json
{
  "previous": "v001/instances.json",
  "operations": [
    {"op":"create", "object_id":"bucket_red", "category":"bucket"},
    {"op":"add", "object_id":"bucket_red", "selection":{"source":"batch_101", "view":"view_000", "box_xyxy":[100,150,220,300]}},
    {"op":"remove", "object_id":"bucket_red", "selection":{"source":"batch_101", "view":"view_000", "point_xy":[110,160], "radius_px":6}},
    {"op":"bind", "object_id":"bucket_red", "scene_object_id":"cleaning_bucket_red"},
    {"op":"confirm", "object_id":"bucket_red", "review_note":"Verified front and side pairs; bucket and cart are separate"}
  ]
}
```

Other operations are `split` (`object_id`, `new_object_id`, `selection`, optional `category`), `merge` (retained `object_id`, `sources` ID list), `category` (corrected `category`), and unbinding via `bind` with `scene_object_id: null`. Explicitly unbind/correct objects with different inventory bindings before merging. Selection also accepts `{"point_indices":[12,45]}` as manually specified original indices without visibility filtering; this does not establish camera support.
