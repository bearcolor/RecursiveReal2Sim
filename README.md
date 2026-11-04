# Recursive Self-Improvement for Real-to-Sim Scene Reconstruction

https://github.com/user-attachments/assets/ff0e9aed-fa11-4dca-a00c-7818bbf11bdc

RecursiveReal2Sim is an agent-guided real-to-sim workflow that reconstructs PLY / 3D Gaussian room captures as editable scenes for robot simulation.
It combines OmniGibson asset construction, comparison against the captured reference, and physical checks, with export to standalone Isaac Sim.

[![Hugging Face](https://img.shields.io/badge/%F0%9F%A4%97-Hugging%20Face-yellow.svg)](https://huggingface.co/datasets/xuao575/RSI-Renovator-Scenes)

## What it does

- **Room reconstruction:** establish the room shell, finishes, and lighting, then place and refine objects from measured references and native assets.
- **Visual verification:** compare reference and reconstruction from identical cameras, with independent SAM 3 instance evaluation.
- **Physical validation:** check support, collisions, and interactions such as opening doors and drawers in the simulator.
- **Editable delivery:** export USD scenes for standalone Isaac Sim, with asset manifests and saved checkpoints.

## How RSI works

**Recursive self-improvement (RSI)** reviews and revises the instructions, tools, and procedures used during reconstruction. A review module queues checks every N rounds (default **10**) or on tool request.
The agent diagnoses recurring problems, makes reusable improvements when needed, validates them, and retains successful remedies for later work.

## Get started

Reconstruction requires Linux, an NVIDIA GPU, Python 3.10+, and local BEHAVIOR assets with an access key.
See [runtime setup](skills/reconstruct-ply-scene/references/program.md) and [SAM 3 setup](skills/reconstruct-ply-scene/references/segmentation.md) for GPU dependencies. Install the CLI in a separate CPU environment:

```bash
GIT_LFS_SKIP_SMUDGE=1 git clone https://github.com/xuao575/RecursiveReal2Sim.git
cd RecursiveReal2Sim
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[geometry,recording,usd]'
ply-scene --help
```

This installs the CLI and CPU tools. Simulator, rendering, and segmentation dependencies stay in their own environments.

### Run with Codex

Register the skill once from the repository root; skip this if it is already installed:

```bash
mkdir -p "${CODEX_HOME:-$HOME/.codex}/skills"
ln -s "$PWD/skills/reconstruct-ply-scene" "${CODEX_HOME:-$HOME/.codex}/skills/reconstruct-ply-scene"
```

Open the repository in Codex with **GPT-6 Astra** and **high reasoning or above**, as required by the skill. Provide your input, workspace, and asset paths:

```text
Use $reconstruct-ply-scene to rebuild /absolute/path/room.ply.
Save outputs in /absolute/path/room-project.
Use BEHAVIOR assets at /absolute/path/behavior-1k-assets and my configured runtimes.
Export a standalone Isaac Sim scene with paired-view and physics validation.
```

## Code and runtime

Keep this repository a small collection of research scripts: direct code, one implementation per tool, and errors that fail visibly. See [coding conventions](AGENTS.md).

The tools live in `src/ply_scene_reconstructor/`. Run them with `ply-scene COMMAND` or `python -m ply_scene_reconstructor COMMAND`; Python callers import the package directly. The CLI loads each tool's dependencies only when needed. Default profiles and templates are available through `ply-scene resource NAME`.

SimReady validation and settling tools are grouped in one package:

```text
src/ply_scene_reconstructor/
├── cli.py
├── simready/
│   ├── asset.py            # Asset checks and conversion
│   ├── admission.py        # Formal scene admission
│   ├── official.py         # NVIDIA validator client
│   ├── _official_worker.py # Official validator environment
│   ├── rate.py             # Per-object readiness assessment
│   ├── scene.py            # Whole-scene evidence assessment
│   ├── placement.py        # Placement checks
│   ├── support.py          # Support checks
│   └── settle.py           # Physics settling
└── ...                     # Reconstruction, rendering, and recording tools
```

CLI names stay the same, for example `ply-scene simready`, `ply-scene simready-rate`, and `ply-scene settle-scene`. Python imports use the subpackage, for example `from ply_scene_reconstructor.simready.admission import preflight`.

- **Program:** measurement, asset preparation, evaluation, physics checks, and recording.
- **Resident runtime:** `og-scene-service` holds OmniGibson state and loads the scene workspace's builder. Clients send update, capture, export, and physics requests over a Unix socket.
- **Skill:** reconstruction priorities and evidence requirements, with detailed procedures in references.
- **Scene workspace:** inputs, versioned manifests, modeling code, assets, images, reports, and checkpoints stored outside this repository.

The program runs independently of Codex and the skill. Keep simulator, Blender, SAM 3, and rendering dependencies in their own environments; see [program setup](skills/reconstruct-ply-scene/references/program.md). The [scene recorder](skills/reconstruct-ply-scene/references/scene_recording.md) uses the existing runtime and saved logs; offline replay needs no simulator.

## Outputs and documentation

Each scene workspace keeps the scene assets, object manifests, numbered milestones, paired renders, build logs, and validation reports.
Reports distinguish visual quality, rigid-object readiness, and whole-scene acceptance.

Scene acceptance depends on measured runtime evidence. [SimReady Rate](skills/reconstruct-ply-scene/references/simready_rate.md) audits supplied, version-bound evidence; it does not run physics. Its staged release result is separate from full-scene acceptance. The skill's [rigid readiness ledger](skills/reconstruct-ply-scene/references/rigid_readiness_ledger.md) keeps the rigid/articulated summary separate from deformable and whole-scene results.

[Reconstruction workflow](skills/reconstruct-ply-scene/SKILL.md) · [RSI reviews](skills/reconstruct-ply-scene/references/rsi_review.md) · [Isaac Sim delivery](skills/reconstruct-ply-scene/references/isaac_runtime.md)

## License

[0BSD](LICENSE). Third-party assets, datasets, and model weights retain their [own licenses](THIRD_PARTY_NOTICES.md).
