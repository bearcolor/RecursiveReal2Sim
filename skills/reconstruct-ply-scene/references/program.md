# Program entry points and environments

`ply-scene-reconstructor` is an independent Python package; the skill supplies workflow and quality requirements. The program does not read the skill or depend on Codex. Scene data stays in project workspaces. The CLI and Python API share the implementation in `src/ply_scene_reconstructor/`.

## Installation and interpreter selection

From the program repository root, install into the Python environment that will actually run the tools:

```bash
uv pip install --python /path/to/python --no-deps -e .
/path/to/python -m ply_scene_reconstructor --help
/path/to/python -m ply_scene_reconstructor scene-recorder --help
```

Use `--no-deps` for environments with configured dependencies. For a new CPU environment, use `uv pip install --python /path/to/python -e '.[geometry,recording,usd]'`. RGB evaluation additionally requires the `evaluation` extra; SAM 3 uses a separate environment and `requirements-sam3.txt`. The base package depends only on the standard library and the CLI loads selected modules on demand, so index queries and runtime requests do not require torch, USD, or a simulator.

`ply-scene COMMAND` is equivalent to `python -m ply_scene_reconstructor COMMAND`. Select Python explicitly when using multiple environments to avoid resolving the wrong interpreter through PATH. Do not combine OG, Isaac Sim, Blender, and SAM 3 dependencies in one environment, especially by installing PyPI `usd-core` or another torch into the simulator. Install a dependency only when the corresponding tool needs it and it is missing.

Default configuration and HTML templates are installed with the program, without duplicate copies in the skill:

```bash
python -m ply_scene_reconstructor resource acceptance.json
python -m ply_scene_reconstructor resource evaluation_prompts.json
```

For project-specific thresholds or prompts, copy configuration into the project workspace and pass it explicitly while preserving the original acceptance contract. Do not edit shared configuration in the installation directory.

NVIDIA validation runs in another dedicated Python 3.12 environment installed from `requirements-simready.txt`. Set `PLY_SCENE_SIMREADY_PYTHON` or pass `simready-official --python`; the standard-library client invokes the official API in that interpreter. Do not install its USD/PhysX schema wheels into Isaac Sim or OmniGibson. See [official SimReady setup and acceptance](official_simready.md). The official Benchmark needs a separately configured compatible engine; discovering tests or producing a plan does not execute them.

## Simulator and Blender

Install the base package with `--no-deps` in each runtime's Python, or mount the repository read-only and set `PYTHONPATH=/mounted/reconstructor/src`. Mounted source supports `python -m ply_scene_reconstructor ...` without installing dependencies or generating code copies. Containers must see the complete `src` directory; mounting only the skill no longer provides the implementation.

Blender uses a dedicated packaged entry point that imports the program relative to its own path. The Python interpreter locating that entry and Blender must see the same installation or source. Other Blender scripts importing through `PYTHONPATH` also need `--python-use-system-env`, because Blender ignores that variable by default:

```bash
export PYTHONPATH=/path/to/ply-scene-reconstructor/src
blender --background --python-exit-code 1 /work/scene.blend \
  --python "$(python -m ply_scene_reconstructor resource blender_entry.py)" -- \
  render-blender-views --cameras /work/cameras.json --output /work/preview
```

Use package-qualified Python imports, for example:

```python
from ply_scene_reconstructor.og_scene_service import request
from ply_scene_reconstructor.og_scene_manifest import read_manifest, apply_update
from ply_scene_reconstructor.scene_recorder import record_live
```

Consult each tool's `--help` and reference for exact arguments. The socket protocol, scene-builder interface, manifests, and build-log format remain compatible. The recorder remains a client invoked per step and needs no additional resident process.

## Migrating existing projects

Legacy `scripts/<tool>.py` paths temporarily remain as thin forwarding entries. The base package must be installed in their interpreter or importable through `PYTHONPATH`. Legacy projects adding scripts to `sys.path` also import the same package. New scripts should import `ply_scene_reconstructor` directly, without copying or modifying compatibility shims.

Legacy PEP 723 dependency auto-installation is no longer used: install the package and the command's dependencies before invoking the CLI. Copying the skill alone does not install the program. On a development machine, inspect differences before linking the installed skill to `skills/reconstruct-ply-scene` in the repository, and use an editable installation to share code. Retain the replaced directory as a migration backup.

An existing resident worker does not automatically upgrade when files move. Save its state and explicitly restart it once at a suitable time to load new code. Do not restart a process executing a task or hot-replace its imported modules.
