# Third-Party Materials

The root [0BSD license](LICENSE) covers original project code, documentation, tests, and skill instructions. It does not relicense third-party weights, software, datasets, or assets.

## SAM 3 weights

The unmodified SAM 3 checkpoint shards in `models/sam3/sam3.pt.part-*` are copyright Meta Platforms, Inc. and affiliates and remain under the [SAM License](https://github.com/xuao575/ply-scene-reconstructor/blob/main/models/sam3/LICENSE). The repository retains that license at `models/sam3/LICENSE`, with provenance and hashes in `models/sam3/README.md` and `models/sam3/manifest.json`. The weight files are stored with Git LFS and are not included in the Python wheel or source distribution.

## External software and assets

SAM 3 source and other installed dependencies retain their upstream licenses. OmniGibson, BEHAVIOR assets, Blender, Isaac Sim, and other tools are separate dependencies; this project's license grants no additional rights to them.

Reference PLY/3DGS datasets, downloaded or decoded assets, and scene-specific deliverables are managed in external workspaces. Their use and redistribution remain subject to their respective licenses and access terms. A reconstructed scene or exported package must account for every included asset and dependency; the program's 0BSD license does not automatically apply to those materials.

## Container distribution

The public container distributes the program, Codex CLI (Apache-2.0), and pinned
OmniGibson / BDDL source (MIT), retaining their license files. It excludes NVIDIA
Isaac Sim / Kit binaries, BEHAVIOR assets and keys, and model checkpoints.
The `2026.10.16` release additionally includes the user-supplied reusable `modules`
and `19F_gaussian.ply` snapshot. Original files and acceptance reports are preserved;
the program's 0BSD license does not automatically relicense these inputs.
The deployment recipe obtains the official NVIDIA image directly on the user's
host after explicit license acceptance. The resulting local runtime is not a
public redistribution artifact. See [container deployment](docker/README.md).
