# PLY Scene Reconstructor

Rebuild PLY point clouds and 3D Gaussian scenes into editable, interactive rooms using OmniGibson assets.
Use the Codex skill to guide reconstruction, review matching camera views, and validate delivery in standalone Isaac Sim.
The tools are also available through the `ply-scene` CLI and Python API.

Current reconstruction prioritizes rigid objects while retaining bedding and curtains with appropriate cloth or volumetric soft-body dynamics. Other hanging or draped garments and suspended bags remain deferred. Existing implementations retain their actual validation status; visual plausibility alone does not establish SimReady. See [textile scope and version handling](skills/reconstruct-ply-scene/references/cloth_simulation.md#current-textile-scope).

Track progress with the project-defined **rigid-object SimReady Rate**: rigid and articulated targets passing all applicable checks divided by the frozen rigid target inventory. The provisional rigid staged-release threshold is **80% plus all critical rigid and scene conditions passing**; missing and untested rigid targets remain in the denominator. Cloth/soft-body acceptance and architectural/whole-room gates are reported separately. Maintain a [per-object readiness ledger](skills/reconstruct-ply-scene/references/rigid_readiness_ledger.md) to preserve evidence and identify affected checks after edits. The JSON-only `ply-scene simready-rate` v1 evaluator still reports all inventory kinds; derive the rigid result from its object rows as described in [definition and compatibility](skills/reconstruct-ply-scene/references/simready_rate.md). This is a project policy, not an NVIDIA standard or an experimentally calibrated optimum.

Full whole-scene acceptance remains a separate objective: applicable NVIDIA asset profiles plus whole-scene loading, support, gravity, articulation, deformable, navigation, and scan-fidelity checks. See [official SimReady integration](skills/reconstruct-ply-scene/references/official_simready.md). A successful asset check or scene export alone is not a whole-room pass.

## Requirements

- Python 3.10+ for the CLI and CPU tools.
- A Linux machine with an NVIDIA GPU and configured OmniGibson / Isaac Sim environments for reconstruction and simulation.
- Local BEHAVIOR assets and their access key, a PLY reference, and separate gsplat, SAM 3, and Blender environments.

Follow the [runtime setup guide](skills/reconstruct-ply-scene/references/program.md) and
[SAM 3 setup](skills/reconstruct-ply-scene/references/segmentation.md) before starting reconstruction.
Keep simulator, rendering, and segmentation dependencies in their respective environments.

## Install

```bash
GIT_LFS_SKIP_SMUDGE=1 git clone https://github.com/xuao575/ply-scene-reconstructor.git
cd ply-scene-reconstructor
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[geometry,recording,usd]'
ply-scene --help
```

This installs the CLI and CPU tools. Configure the GPU runtimes separately using the guides above.
The clone skips model weights; use an existing SAM 3 checkpoint or follow the
[weight download and restoration instructions](models/sam3/README.md).

Index your local asset library:

```bash
ply-scene asset-index build --dataset /path/to/behavior-1k-assets
```

## Run with Codex

Register the skill once from the repository root. Skip this step if it is already installed:

```bash
mkdir -p "${CODEX_HOME:-$HOME/.codex}/skills"
ln -s "$PWD/skills/reconstruct-ply-scene" "${CODEX_HOME:-$HOME/.codex}/skills/reconstruct-ply-scene"
```

Open the repository in a new Codex session and provide your input, output, asset, and runtime paths. For example:

```text
Use $reconstruct-ply-scene to rebuild /absolute/path/room.ply.
Save the project in /absolute/path/room-project.
Use the BEHAVIOR assets at /absolute/path/behavior-1k-assets and my configured runtime environments.
Show same-camera reference/reconstruction pairs during iteration.
Export a standalone Isaac Sim scene and validate its visual and physical behavior.
```

The [skill guide](skills/reconstruct-ply-scene/SKILL.md) describes the reconstruction steps and review process.
For individual tools, run `ply-scene --help` or `ply-scene <command> --help`.

## View the results

Scene files, paired renders, saved versions, and validation reports live in the project workspace you specified.
Retained repair batches are saved as immutable numbered milestones even while whole-scene acceptance remains incomplete. Recovery reconciles later candidates and required runtime bindings before selecting the active version; new milestones always exceed the highest saved number. See [version and rollback integrity](skills/reconstruct-ply-scene/references/version_regression.md#milestone-and-rollback-integrity).
Use the [Isaac Sim guide](skills/reconstruct-ply-scene/references/isaac_runtime.md) to load and render an exported scene,
and the [replay guide](skills/reconstruct-ply-scene/references/scene_recording.md) to export a construction timeline or video.

## Development

In a separate development environment, install the test dependencies and run:

```bash
python -m pip install -e '.[geometry,recording,usd,evaluation]'
python -m unittest discover -s tests -v
```

See [architecture](docs/architecture.md) for the program structure and [runtime setup](skills/reconstruct-ply-scene/references/program.md)
for installing the package into existing simulator environments.

## License

Code and documentation: [0BSD](LICENSE). SAM 3 weights, datasets, and assets retain their own licenses;
see [third-party notices](THIRD_PARTY_NOTICES.md).
