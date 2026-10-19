# RSI-Renovator

Rebuild captured rooms from PLY / 3D Gaussian references into editable environments for robot simulation,
using OmniGibson assets and standalone Isaac Sim delivery.

**[Download the reconstructed scenes on Hugging Face](https://huggingface.co/datasets/xuao575/RSI-Renovator-Scenes)**:
ten latest room snapshots, with download and local setup instructions. Decryption keys are not included.

**Recursive self-improvement (RSI) is part of the reconstruction workflow.** A fixed review module runs every N rounds
(default **10**) and accepts immediate requests from any tool. The agent reviews recurring problems, missing capabilities,
regressions, and reusable lessons, then decides whether to continue, reuse a remedy, improve the skill/tools, or record an external blocker.
Required improvements must pass validation before reconstruction retries.

```text
Reconstruct → periodic/tool-requested review → decide → improve if needed → validate → retain → resume
```

The recorder queues reviews automatically; the agent supplies the judgment and runs the checks.
See the [review module and tool interface](skills/reconstruct-ply-scene/references/rsi_review.md).
Model weights can stay fixed. The package remains `ply-scene-reconstructor`, the CLI `ply-scene`, and the skill `$reconstruct-ply-scene`.

## Requirements

- Python 3.10+ for the CLI and CPU tools.
- A Linux machine with an NVIDIA GPU and configured OmniGibson / Isaac Sim environments for reconstruction and simulation.
- Local BEHAVIOR assets and their access key, a PLY reference, and separate gsplat, SAM 3, and Blender environments.

Follow the [runtime setup guide](skills/reconstruct-ply-scene/references/program.md) and
[SAM 3 setup](skills/reconstruct-ply-scene/references/segmentation.md) before starting reconstruction.
Keep simulator, rendering, and segmentation dependencies in their respective environments.

## Install

```bash
GIT_LFS_SKIP_SMUDGE=1 git clone https://github.com/xuao575/RSI-Renovator.git
cd RSI-Renovator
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

Open the repository in a new Codex session with **GPT-6 Astra and at least high reasoning**, as required by the skill's model preflight.
Provide your input, output, asset, and runtime paths. For example:

```text
Use $reconstruct-ply-scene to rebuild /absolute/path/room.ply.
Save the project in /absolute/path/room-project.
Use the BEHAVIOR assets at /absolute/path/behavior-1k-assets and my configured runtime environments.
Show same-camera reference/reconstruction pairs during iteration.
When difficulties arise, improve and validate the skill or tools before retrying, and retain reusable remedies.
Export a standalone Isaac Sim scene and validate its visual and physical behavior.
```

Set the review interval or inspect pending reviews using the same recording log directory:

```bash
ply-scene rsi-review --workspace /path/to/room-project/recording configure --interval 10
ply-scene rsi-review --workspace /path/to/room-project/recording status
```

Tools can submit a review request immediately with `rsi-review ... submit --event request.json` or the Python API.
The [skill guide](skills/reconstruct-ply-scene/SKILL.md) describes the reconstruction steps and review process.
For individual tools, run `ply-scene --help` or `ply-scene <command> --help`.

## View the results

Scene files, paired renders, saved versions, and validation reports live in the project workspace you specified.
The skill preserves numbered milestones, a [readiness ledger](skills/reconstruct-ply-scene/references/rigid_readiness_ledger.md),
and RSI episode evidence for continued work. Progress uses [rigid-object SimReady Rate](skills/reconstruct-ply-scene/references/simready_rate.md);
full [scene acceptance](skills/reconstruct-ply-scene/references/official_simready.md) also requires visual and physical validation.
See [current textile scope](skills/reconstruct-ply-scene/references/cloth_simulation.md#current-textile-scope) for bedding, curtains, and deferred items.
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
