# PLY Scene Reconstructor

Rebuild PLY point clouds and 3D Gaussian scenes into editable, interactive rooms using OmniGibson assets.
Use the Codex skill to guide reconstruction, review matching camera views, and validate delivery in standalone Isaac Sim.
The tools are also available through the `ply-scene` CLI and Python API.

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

### Cloth and cushions

`ply-scene deformable-asset` prepares a selected native mesh with its materials, authors particle cloth or a volumetric soft body,
and runs isolated live-solver probes in Isaac Sim 5.1. Install `.[deformable]` in the CPU environment for preparation;
use the simulator's own Python for `build` and `validate`. Do not install `usd-core` into Isaac Sim.
See the [conversion workflow](skills/reconstruct-ply-scene/references/deformable_assets.md) for supported topology, commands,
cache identity, and scene integration. The [validation scope](docs/deformable-assets.md) distinguishes category labels,
isolated deformation tests, and whole-scene SimReady acceptance; the current backend uses version-pinned, upstream-deprecated PhysX helpers.

## View the results

Scene files, paired renders, saved versions, and validation reports live in the project workspace you specified.
Use the [Isaac Sim guide](skills/reconstruct-ply-scene/references/isaac_runtime.md) to load and render an exported scene,
and the [replay guide](skills/reconstruct-ply-scene/references/scene_recording.md) to export a construction timeline or video.

## Development

In a separate development environment, install the test dependencies and run:

```bash
python -m pip install -e '.[geometry,recording,usd,evaluation,deformable]'
python -m unittest discover -s tests -v
```

See [architecture](docs/architecture.md) for the program structure and [runtime setup](skills/reconstruct-ply-scene/references/program.md)
for installing the package into existing simulator environments.

## License

Code and documentation: [0BSD](LICENSE). SAM 3 weights, datasets, and assets retain their own licenses;
see [third-party notices](THIRD_PARTY_NOTICES.md).
