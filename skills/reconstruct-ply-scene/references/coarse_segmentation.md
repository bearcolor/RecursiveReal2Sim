# Model-free coarse 3D segmentation

After [floor and room-axis alignment](coordinate_alignment.md), run `ply-scene coarse-segment-ply` on the verified aligned PLY to quickly obtain object proposals and initial spatial extents. It uses PLY 3D points and optional colors directly, without SAM, model weights, cameras, reference depth, or an existing reconstruction. Use proposals for rough inventory and prototype placement, then confirm categories from views, merge fragments, and split touching objects.

Outputs are **geometric proposals with unknown categories**, not guaranteed complete objects. Adjacent/contacting objects may merge, while one object may split by color, edges, or occlusion. Do not treat proposal counts as actual object counts, visible bounds as full dimensions, or export proposal scan points as reconstructed geometry or textures.

## Standalone execution

Use NumPy, SciPy, Pillow, and plyfile in a CPU environment, or install the program's `geometry` extra. Create `coarse.query.json` in the project workspace with paths relative to that file. Use the aligned PLY and its alignment report as frame evidence; normally `world_to_scene` is identity. Do not apply `source_to_aligned` a second time. `world_to_scene` accepts only Z-up-preserving rigid transforms and never guesses scale implicitly.

```json
{
  "ply": "source/scene.ply",
  "frame": {
    "units": "meters",
    "up_axis": "Z",
    "scale_evidence": "Verified against camera/dataset metadata; see measurements/scale_verification.json",
    "world_to_scene": [[1,0,0,0],[0,1,0,0],[0,0,1,0],[0,0,0,1]]
  },
  "parameters": {"voxel_size_m": 0.02, "graph_scale": 4.0, "seed": 0}
}
```

Run from the skill root; the output directory must not exist:

```bash
python -m ply_scene_reconstructor coarse-segment-ply --query /path/to/project/coarse.query.json --output /path/to/project/coarse/v001
```

Ordinary PLY uses XYZ and optional `red/green/blue` values (integers 0-255 or floats 0-1). Standard uncompressed 3DGS uses Gaussian centers, filtered by sigmoid opacity and exp(scale). Colors are clamped SH DC approximations in 0-1 used only for grouping. Centers are not exact surfaces, and full view-dependent SH is not evaluated. Decode compressed PLY first; do not treat it as an ordinary point cloud.

## Algorithm and granularity

1. **Voxel aggregation**: default 2 cm voxels retain original point-index mappings and prevent dense Gaussian regions from dominating clustering.
2. **Outlier filtering and local PCA**: estimate normals and curvature at voxel centers; do not invent normals for poorly supported or nearly collinear regions.
3. **Plane proposals**: seeded normal-guided RANSAC, plane refitting, and spatial connected-component checks. Retain planes separately; a plane is not automatically a wall or floor, and may be a tabletop or cabinet surface.
4. **Remaining-region grouping**: build an adjacency graph constrained by distance, normals, and color. Split a minimum spanning forest by boundary cost and group size, then absorb small fragments along permitted edges. This reduces whole-scene merging caused by distance-only connectivity but does not guarantee object boundaries.

Key parameters are recorded in the output report. Write a new directory when changing parameters; do not alter old reports:

| Parameter | Default | Purpose |
|---|---:|---|
| `voxel_size_m` | 0.02 | Computation resolution; large values lose small objects and narrow gaps |
| `cluster_radius_m` | 0.045 | Adjacency distance; large values bridge object gaps |
| `normal_radius_m` | 0.08 | Neighborhood radius for normal estimation |
| `normal_angle_deg` | 55 | Maximum unsigned normal angle for adjacency edges |
| `color_distance` | 0.3 | Maximum Euclidean distance in normalized RGB; 0 disables color constraints |
| `graph_scale` | 4.0 | Smaller values favor splitting, larger values merging; try 2.0 for dense clutter |
| `min_cluster_voxels` | 24 | Minimum retained group; do not erase small objects just to reduce counts |
| `plane_distance_m` | 0.012 | Plane distance tolerance |
| `plane_min_span_m` | 0.35 | Minimum span along both in-plane axes |
| `max_planes` | 8 | Plane-fitting rounds; 0 disables fitting, and one plane may yield disconnected proposals |
| `opacity_min` / `max_gaussian_scale_m` | 0.5 / 0.1 | 3DGS opacity and maximum standard-deviation filters |

See script `DEFAULTS` for other parameters. Dimensional parameters use meters. Fixed inputs, seed, parameters, and environment reproduce proposal labels. IDs are not guaranteed to match across different parameters or PLY files; maintain persistent identity through the editor's version chain.

## Outputs and reconstruction integration

- `proposals.json`: input/tool/query hashes, parameters, CPU time, plane/object proposals, and visible bounds/principal axes. All categories are `unknown`, with identities awaiting review.
- `labels.npy`: exactly one entry per original PLY vertex row. Positive integers identify proposals; 0 means filtered or unassigned.
- `points/coarse_*.npy`: original vertex indices per proposal; the source PLY is not rewritten.
- `voxel_centers_world.npy` / `voxel_labels.npy`: downsampled points and labels used by the algorithm, for measurement diagnostics only.

Proposal boxes use the 2%-98% quantile extent of voxel centers. The horizontal principal axis of a Z-up OBB has a 180-degree ambiguity. Large planes and square surfaces are especially unsuitable for inferring an object's front direction directly.

After opening a prototype and obtaining paired captures, add the following to a new [editable point instance](point_instances.md) query:

```json
"proposals": "coarse/v001/proposals.json"
```

Fill `ply`, `frame`, `sources`, and optional `scene_manifest` according to the editor contract. Omit `segmentation` from `sources` to import without SAM. The tool verifies PLY hashes, coordinate frames, and point-index hashes and retains `coarse_*` IDs; importing the same report again does not duplicate objects. Correct categories with `category`, then use `merge`, `split`, `bind`, and `confirm` as needed. When also importing SAM instances, identities are not automatically equated; overlapping points become conflicts requiring review.

Use proposal bounds to locate major objects during initial inventory, then have Codex inspect PLY references to confirm categories, retrieve approximate assets, and place them. Keep uncertain proposals unknown rather than forcing fragment merges. Whole-scene segmentation need not run every iteration; reuse manually corrected stable IDs. User reviews still require same-camera PLY / reconstruction pairs. Coarse segmentation does not replace per-iteration RGB, independent SAM evaluation, or final physics acceptance.
