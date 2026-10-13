# PLY Scene Reconstructor

A Python program for rebuilding interactive scenes object by object from PLY / 3DGS references. Its shared `ply-scene` CLI and Python API support measurement, asset retrieval, rendering, segmentation, physics checks, and build recording. Codex calls the same program through the `reconstruct-ply-scene` skill.

This repository distributes the program, skill, tests, and its SAM 3 dependency. Scene-specific modeling scripts, layouts, assets, checkpoints, comparisons, and runtime evidence stay in local project workspaces and are not committed here. Local `examples/`, `scenes/`, `outputs/`, and `artifacts/` are ignored.

```text
src/ply_scene_reconstructor/      Implementation, CLI, configuration, and page templates
skills/reconstruct-ply-scene/     Codex instructions and thin legacy command entry points
tests/                          Program, protocol, and installation compatibility tests
models/sam3/                    Separately managed model weights and license
```

The core implementation does not depend on the skill or Codex. A resident simulator executes the scene, while a client recorder captures meaningful steps; each scene workspace holds its own versions and logs. See [architecture](docs/architecture.md) for module boundaries and compatibility.

First [normalize the reference coordinates](skills/reconstruct-ply-scene/references/coordinate_alignment.md): verify scale, put the confirmed floor at `z=0`, and align dominant room directions to X/Y. The alignment tool transforms point/Gaussian geometry, directional SH colors, and cameras together while preserving raw inputs and scene IDs. Then work through four priorities:

1. **Object presence, pose, and dimensions**: open a visual prototype using existing models, add large and small objects by region, and correct counts, positions, orientations, joint poses, and dimensions. Keep objects that are adequate for this stage and move to other missing items.
2. **Color**: once objects, poses, and dimensions are broadly correct across the scene, keep geometry stable and align the main colors.
3. **Shape**: once the main colors align, use paired evidence to replace or edit native assets; allow complex custom modeling only under the skill's asset rules. Address important overall shapes before necessary decorative and material details.
4. **SimReady correctness**: check, convert, and repair collisions, mass/inertia, joints, contact, and stability. Complete formal physics admission, navigation/interaction validation, and final visual acceptance.

These priorities apply to the whole scene; do not finish every detail of one object before placing the next. Preserve existing native materials and physics early on, record unverified interactions as pending, and make only the repairs required to load, inspect, and hold the intended pose. A visual prototype is not physics-ready: every asset must still pass the SimReady protocol before delivery.

Record `good_enough_for_stage: true` with evidence for adequate objects; defer color, shape, material, and physics issues to their corresponding priorities. Do not repeatedly polish the same objects early because of low RGB or fine-boundary scores. Stage decisions never change scores or final thresholds. Full checks and a fresh random-view evaluation after freezing the scene remain mandatory.

Tools and constraints:

- [Coordinate alignment](skills/reconstruct-ply-scene/references/coordinate_alignment.md): inspect floor and wall evidence, then create an aligned RGB / 3DGS PLY and matching cameras before segmentation or placement. Retain a reversible, source-hashed rigid transform; do not distort non-orthogonal rooms.
- [Resident OmniGibson](skills/reconstruct-ply-scene/references/resident_runtime.md): start once and reuse the loaded scene for successive renders. Update poses, joints, and colors directly; reload only affected objects when models or dimensions change. Preserve process and scene-version provenance.
- [Build logs and timelapse replay](skills/reconstruct-ply-scene/references/scene_recording.md): record diffs, manifests, and fixed-camera pairs for each meaningful edit batch. Resume interrupted steps from saved transactions without duplicating completed updates. Optionally include detailed value changes and full USD checkpoints. Export offline interactive timelines, animated WebP, or MP4 with explicit history gaps, and import history only from genuinely saved versions.
- Identify objects from reference views, then inspect and select local BEHAVIOR assets: `reuse` strictly filters dimensions, `prototype` returns approximate library placeholders with actual dimensional errors, and `design-reference` provides modeling references. Do not distort models to force a fit.
- Follow the [asset modeling boundaries](skills/reconstruct-ply-scene/references/assets.md#object-identity-and-modeling-boundaries): never replace objects with self-authored simple geometry, even temporarily. Creative approximations must edit actual library geometry; complex custom modeling requires evidence and prior native search/inspection. Native materials, bevels, or physics passes do not make a primitive substitute acceptable.
- When no defensible native placeholder exists, keep the object unresolved and continue other work. In the shape stage, edit suitable assets and preserve source model/part provenance and real joint structures. Perform formal physics admission after SimReady checks/conversion in stage 4. For unresolved objects, generate a [procurement list](skills/reconstruct-ply-scene/references/simready.md) with fillable OBJ / Sketchfab mappings.
- Preserve existing OmniGibson native materials in stage 1 and tune colors in stage 2. Precisely match materials, including native textures, after important stage-3 shape issues. Never bake or project PLY colors or reference images into scene textures, or replace object-by-object reconstruction with a scanned backdrop.
- [Material tuning](skills/reconstruct-ply-scene/references/materials.md): inspect actual material slots and adjust color multipliers and brightness per instance in stage 2. Refine roughness and other surface properties after important shape issues. Save replayable settings and preserve native textures and physics. Shared slots change together; segmentation does not automatically split faces.
- Decode selected assets as needed with the local `omnigibson.key`, then inspect joint types, axes, local frames, limits, and parent/child links.
- Segment PLY views with local SAM 3 weights and combine masks with depth to estimate visible dimensions, orientation axes, and cross-view association candidates for inventory and asset search. Check occlusion and full dimensions manually before using the estimates.
- Start inventory with [model-free coarse 3D segmentation](skills/reconstruct-ply-scene/references/coarse_segmentation.md): generate unknown-category plane and object proposals directly from PLY without cameras or SAM, confirm categories, and roughly place assets. Import proposals into the editor to merge, split, and link them to the manifest.
- [Editable point instances](skills/reconstruct-ply-scene/references/point_instances.md): map existing masks and depth back to original PLY/Gaussian indices and preserve stable IDs across iterations. Pick, box-select, exclude, split, merge, and bind instances to the reconstruction manifest in a browser, retaining contested points and partial geometry.
- [Object geometry queries](skills/reconstruct-ply-scene/references/object_geometry.md): use existing depth and keypoints/ROIs/SAM masks on CPU to check visible dimensions, spatial relations, and candidate box placement while preserving coordinate transforms and source hashes.
- [Object issue ledger](skills/reconstruct-ply-scene/references/object_issues.md): associate confirmed SAM discrepancies with stable object IDs, preserving verification, repair, and stage-retention records across iterations. A missed detection in a new view must not automatically close an issue.
- [Diagnostic object cameras](skills/reconstruct-ply-scene/references/object_views.md): propose close-ups of target regions, then check frustum coverage and visible support using existing reference depth and alpha. Fixed close-ups do not replace random batches.
- [Version regression and color diagnostics](skills/reconstruct-ply-scene/references/version_regression.md): compare per-view and fixed-object-region errors before and after edits using identical cameras, references, and render settings. Record versions and input hashes.
- In every iteration, independently segment matching PLY and OmniGibson views with SAM 3. Compare instance counts, IoU, boundaries, positions, and areas to produce a repair queue. Expand and verify coverage of every visible category; continue editing and testing failures.
- Sample 10 random views per iteration. Render the original PLY and reconstruction with shared cameras, compare PSNR, SSIM, LPIPS, and local errors per view, and produce difference maps.
- **Every review view must be a same-camera comparison**: PLY on the left and OmniGibson on the right, with matching poses, intrinsics, and resolution. Use pairs for initial previews, progress updates, local inspections, and final reports; do not provide standalone reconstruction screenshots.
- Re-render in the agreed delivery runtime, evaluate a fresh random batch, and validate navigation and real joint interaction. Deliver a standalone scene package when only Isaac Sim is required.

This is a Codex-driven measurement, retrieval, modeling, and validation workflow, not a one-shot model that automatically converts any PLY into a complete interactive scene. Passing tool tests and meeting a particular scene's quality targets are separate achievements.

## Installation and usage

From the repository root, install the program into the Python environment that will run it. If dependencies are already configured, use an editable installation to share this source tree:

```bash
uv pip install --python /path/to/python --no-deps -e .
/path/to/python -m ply_scene_reconstructor --help
/path/to/python -m ply_scene_reconstructor scene-recorder --help
```

Once that environment is active, `ply-scene` is also available directly. In a new CPU environment, install `.[geometry,recording,usd]` as needed; RGB scoring requires the `evaluation` extra. Keep SAM, gsplat, Blender, and OG / Isaac Sim in their separately configured environments, installing the base package or mounting its source in each. See [runtime environments and migration](skills/reconstruct-ply-scene/references/program.md). The base package has no third-party dependencies; index queries and runtime requests do not load the simulator.

For the Codex workflow, link [skills/reconstruct-ply-scene](skills/reconstruct-ply-scene) to `~/.codex/skills/reconstruct-ply-scene`, or the `skills` subdirectory of `CODEX_HOME` when set. Inspect and back up any existing directory before replacing it. For a new installation:

```bash
mkdir -p "${CODEX_HOME:-$HOME/.codex}/skills"
ln -s "$PWD/skills/reconstruct-ply-scene" "${CODEX_HOME:-$HOME/.codex}/skills/reconstruct-ply-scene"
```

The skill provides workflow and invocation instructions only; copying it alone does not install the program. Legacy `scripts/<tool>.py` entries temporarily forward to the installed package. New code should use the CLI or `from ply_scene_reconstructor...`.

Example request in a new session:

```text
Use $reconstruct-ply-scene to rebuild this PLY as an OmniGibson / Isaac Sim scene.
Prioritize object presence, pose, and dimensions: open a prototype with reused models, complete the whole scene, and retain adequate objects.
Then address color, shape, and SimReady correctness in that order; avoid premature detail work.
Sample 10 fresh random views each iteration and provide same-camera PLY / reconstruction pairs for review.
Complete physics admission, real joint interaction, and navigation validation before acceptance under the original criteria.
```

Entry point: [SKILL.md](skills/reconstruct-ply-scene/SKILL.md). Detailed instructions: [asset index](skills/reconstruct-ply-scene/references/assets.md), [SAM 3 segmentation and measurement](skills/reconstruct-ply-scene/references/segmentation.md), [joint design](skills/reconstruct-ply-scene/references/articulation.md), and [random views and scoring](skills/reconstruct-ply-scene/references/evaluation.md).

## Tools and runtime environments

| Tool | Purpose | Environment |
|---|---|---|
| `ply-scene asset-index` | Indexing, category queries, strict dimension matching, prototype placeholders, and design references | Python standard library |
| `ply-scene decode-asset` | Locally decode selected USD assets and generate joint reports | cryptography + usd-core |
| `ply-scene inspect-articulation` | Inspect joints in existing or newly authored USD | usd-core |
| `ply-scene simready` / `ply-scene admit-scene` | Physics checks, conversion, estimation records, and per-asset admission | NumPy + usd-core |
| `ply-scene check-scene-placement` / `ply-scene settle-scene` | Live collider penetration checks, bounded gravity-settling previews, and scene restoration; [usage](skills/reconstruct-ply-scene/references/placement_physics.md) | Resident OG / PhysX; snapshot checks need only NumPy + SciPy |
| `ply-scene procurement` / `ply-scene import-obj-blender` | Missing-asset lists, ID-to-file/URL mappings, and metric OBJ import | Python standard library / Blender |
| `ply-scene tune-materials` | Native material slots, per-instance colors, and OmniPBR roughness; CLI override files and runtime API | usd-core; actual rendering in OmniGibson |
| `ply-scene sample-views` | Random camera sampling from a free-space map | NumPy + SciPy + Pillow |
| `ply-scene render-ply-views` | Paired 3DGS reference RGB, alpha, and depth | CUDA-configured torch + gsplat + plyfile |
| `ply-scene render-blender-views` | Blender modeling previews | Blender Python |
| `ply-scene og-scene-service` / `og_scene_manifest.py` | Resident service, incremental loading, state, and checkpoint export | OG server; standard-library-only client |
| `ply-scene render-og-views` | Paired rendering through the resident service by default; legacy one-shot entry retained | Standard-library-only client; capture in OG |
| `export_isaac_scene.py` / `ply-scene render-isaac-views` | Export actual poses and dependencies; validate and render in standalone Isaac Sim | OG for construction, Isaac Sim for delivery |
| `ply-scene make-review-pairs` | Verify cameras and provenance; produce PLY-left / reconstruction-right pairs labeled with backend and seed | Pillow |
| `ply-scene scene-recorder` | Build steps, diffs, optional USD checkpoints, interruption recovery, explicit gaps, history import, and timelapse replay | Pillow; resident OG for live capture, FFmpeg for MP4 |
| `ply-scene align-ply-scene` | Fit floor/wall axes; rigidly transform PLY coordinates, normals, Gaussian rotations/SH, and cameras | CPU / NumPy + SciPy + Pillow + plyfile |
| `ply-scene segment-ply-views` | SAM 3 segmentation, depth measurements, cross-view association proposals, and paired annotations | Separate Python 3.12 / CUDA / SAM 3 environment; see segmentation instructions |
| `ply-scene segment-point-instances` | Original point/Gaussian indices, stable instance IDs, browser corrections, visible boxes, and manifest links | CPU / NumPy + SciPy + Pillow + plyfile; no new SAM inference |
| `ply-scene coarse-segment-ply` | Model-free 3D segmentation, plane retention, geometry/color graph grouping, original indices, and coarse boxes | CPU / NumPy + SciPy + Pillow + plyfile; no cameras or models |
| `ply-scene inspect-object-geometry` | Existing-depth and keypoint/ROI/mask geometry queries, spatial relations, and candidate box/AABB comparisons | CPU / NumPy + SciPy + Pillow; no new SAM inference |
| `ply-scene track-object-issues` | Aggregate SAM issues for confirmed identities, maintain a cross-iteration ledger, and close issues with explicit evidence | CPU / Python standard library |
| `ply-scene plan-object-views` | Propose close-up cameras and check frustum coverage/visible support against existing reference depth | CPU / NumPy + SciPy + Pillow |
| `ply-scene compare-scene-versions` | Same-camera version regression, fixed-object-region errors, and rendered-color statistics | CPU / NumPy + SciPy + Pillow + scikit-image |
| `ply-scene evaluate-sam3-views` | Independent segmentation on both sides, one-to-one matching, instance scoring, repair queues, and coverage audits | Shared SAM 3 environment; see [evaluation usage](skills/reconstruct-ply-scene/references/segmentation_evaluation.md) |
| `ply-scene checkpoint-parts` | Lossless splitting and verified restoration of Git LFS checkpoint parts | Python standard library |
| `ply-scene compare-views` | Strict per-view scoring and comparison images | torch + torchvision + LPIPS + scikit-image |

Rendering scripts do not install or reconfigure CUDA / OmniGibson. The first LPIPS invocation may download torchvision's AlexNet weights. The local Blender CLI can be used directly when no Blender skill is available.

Default acceptance requires PSNR >= 35 dB, SSIM >= 0.98, and LPIPS <= 0.03 for every view, plus local-error and reference-coverage checks. These are strict engineering thresholds, not a mathematical guarantee of visual indistinguishability. Manual per-view review and fresh views after freezing remain necessary. Do not lower thresholds to pass a failure.

Segmentation requires per-instance IoU >= 0.90, boundary F1 >= 0.90, center displacement <= 1% of the image diagonal, area error <= 10%, and no unmatched instances. Pass `--stage` and `--granularity` explicitly each iteration: expand stage 1 from large `coarse` objects to small `fine` objects, retain coverage during color work, and use `all` for shape and final stages. Historical default mappings remain for compatibility but do not define the current development order; see [segmentation evaluation](skills/reconstruct-ply-scene/references/segmentation_evaluation.md). Expand prompts to cover every visible object. Final `segmentation_pass` requires stage 4 + `all`, all 10 views passing, and a completed coverage audit. Retain genuine failures early; stage adequacy is not a numerical or physics pass.

## Tests

Run in an environment with NumPy, SciPy, Pillow, scikit-image, torch, torchvision, LPIPS, and usd-core installed:

```bash
python -m unittest discover -s tests -v
```

Synthetic fixtures test dimensional/orientation matching, rejection of forced scaling, separation of placeholders from strict reuse/design references, reproducible cameras, camera conventions, paired pixels and provenance, identical-image acceptance, rejection of a local defect in one view, and camera mismatch rejection. Tests also cover depth backprojection, visible-dimension labeling, association conflicts, checkpoint restoration, and corruption rejection. Material tests use real USD reference composition to check per-instance isolation, preservation of native textures/UVs/joints, shared slots, invalid parameters, and override reloads. No original dataset, SAM 3 weights, or key is required.

SimReady tests cover conversion of missing physics parameters, joint preservation, missing-joint rejection, cavity protection, material binding, report invalidation after resource/contract changes, and required checks even for user-supplied assets. This is the project's admission protocol, not NVIDIA certification. Ground contact, joint motion, and final visual acceptance require separate validation.

The repository includes the program, skill, tests, and losslessly split SAM 3 weights managed through **Git LFS**; see [weight provenance, license, and restoration](models/sam3/README.md). Original PLY data, BEHAVIOR assets, decoded files, and keys are excluded. Asset use remains subject to the respective upstream licenses and existing authorization.

## License

Original project code, documentation, tests, and skill instructions use the [BSD Zero Clause License (0BSD)](LICENSE). It permits use, modification, and redistribution for any purpose, including commercial use, without requiring attribution or publication of modifications. See the [OSI license text](https://opensource.org/license/0bsd).

SAM 3 weights retain their [SAM License](models/sam3/LICENSE). Third-party software, datasets, and assets keep their own terms; see [third-party notices](THIRD_PARTY_NOTICES.md). Installing this program does not grant redistribution rights to those materials.
