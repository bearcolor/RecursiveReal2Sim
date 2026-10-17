# Portable reconstruction environment

Public image: `xuao575/ply-scene-reconstructor:2026.10.16` (Linux amd64).
It contains the program, CPU geometry/USD tools, reconstruction skill, Codex CLI
0.163.0, the 19F reconstruction inputs described below, and the source/recipe for
OmniGibson 3.9.3 + BDDL 3.7.0. The older `2026.10.15` tag remains available without inputs.
The launcher builds the combined runtime locally from the official Isaac Sim
5.1.0 image, pinned by digest. No simulator or asset installation on the host is needed.

## First deployment

The host needs Linux x86_64, Docker with build support, NVIDIA Container Toolkit,
an RTX-capable NVIDIA GPU and a compatible driver. The pinned Isaac image declares
driver 570.169 as its minimum; newer GPUs can require a newer driver. A100/H100
without RTX rendering support are not equivalent to RTX GPUs. Allow at least
80 GB free disk excluding assets, 32 GB RAM, and preferably 24 GB VRAM for furnished rooms.
See [Isaac requirements](https://docs.isaacsim.omniverse.nvidia.com/5.1.0/installation/requirements.html).
The initial build downloads tens of GB; later starts reuse the local image and caches.

### Vast SSH tools template

Use `xuao575/ply-scene-reconstructor:2026.10.17-vast2` for Vast's **Interactive
shell server, SSH** mode. Set the version tag to `2026.10.17-vast2`, leave the
on-start script empty, and remove any previous BC training command. This public
tag needs no registry credentials. It retains the complete 2026.10.16 input bundle.

The original tools tag uses `HOME=/state/home`, creating that directory in its
entrypoint. Vast writes `~/.bashrc` during a derived-image build before that
entrypoint runs, causing exit code 2 because the directory does not exist. The
Vast variant uses the existing `/root` home and root for platform SSH setup,
prepares the skill registration during image build, and makes the tools available
to SSH shells. The original non-root host-launcher image is unchanged. SSH host
keys are not baked into the image. A package-diverted `sshd` wrapper creates
missing keys when the platform starts SSH, even when our entrypoint is bypassed.
Existing keys survive restarts; separate containers receive separate identities.

Do not use `2026.10.17-vast`: its cloud startup logs exposed another failure,
`sshd: no hostkeys available -- exiting`. Vast does not generate keys when the
OpenSSH package is already installed. The first local smoke test generated keys
itself, masking this failure; the revised test directly starts the shipped sshd
wrapper and verifies startup, persistence, and unique per-container keys.

This is an SSH compatibility fix, **not a complete simulator image**. It does not
add Isaac Sim, renderers, model checkpoints, or BEHAVIOR data. Ordinary Vast Docker
instances cannot be assumed to support the nested Docker build used by
`ply-container`. The complete local runtime workflow below requires a host or VM
with Docker and NVIDIA Container Toolkit support.

To rebuild the SSH variant from this source:

```bash
docker build -f docker/vast.Dockerfile \
  -t xuao575/ply-scene-reconstructor:2026.10.17-vast2 .
```

### Assemble the local simulator runtime

```bash
mkdir -p ply-deployment
cd ply-deployment
docker pull xuao575/ply-scene-reconstructor:2026.10.16
docker run --rm --user "$(id -u):$(id -g)" \
  -v "$PWD:/export" xuao575/ply-scene-reconstructor:2026.10.16 init /export

# Read the NVIDIA license linked below before accepting it.
./ply-container build --accept-nvidia-eula
./ply-container run smoke isaac
./ply-container tools codex login --device-auth
./ply-container run bash
```

The shell has `codex`, `ply-scene`, and `/isaac-sim/python.sh`. The skill is installed
in `/state/codex/skills/reconstruct-ply-scene`. Codex is the CLI, not the desktop app;
authentication and an eligible account/API billing are separate. Device login may
need to be enabled in your account. See [Codex authentication](https://developers.openai.com/codex/auth/).
Do not copy credentials into Dockerfiles or image layers. The launcher only forwards
`OPENAI_API_KEY` when explicitly set; otherwise use the login persisted in `state/codex`.

For agent shell commands, Docker must allow Codex to create its inner sandbox.
On AppArmor-enabled hosts, load the supplied named profile once as an administrator:

```bash
sudo apparmor_parser -r codex.apparmor
# Optional local sandbox check; no model API call or login is required.
./ply-container agent sandbox -- python /opt/ply-deploy/sandbox_smoke.py
./ply-container agent
```

`agent` applies the supplied seccomp profile and, where supported, the named
AppArmor profile. It keeps Codex's sandbox and approvals enabled. For an interactive
shell that will also run Codex, use `PLY_CODEX_SANDBOX=1 ./ply-container run bash`.
The [profile details](security-profiles.md) explain the limited changes and removal
command. Ordinary simulation, login and CPU tool commands use Docker's default
profiles. The host must support unprivileged user namespaces. See
[OpenAI's container sandbox guidance](https://learn.chatgpt.com/docs/agent-approvals-security).

## Workspaces and assets

`workspace/` is mounted at `/workspace`, and `state/` at `/state`. Files are written
as your host UID/GID. Override these with absolute `PLY_WORKSPACE` and `PLY_STATE_DIR`
paths. Use the same directories to resume after container exit or server migration.
Treat `state/codex` as credentials, not as a shareable artifact.

For OmniGibson, use your separately authorized upstream data installation:

```bash
export BEHAVIOR_DATA_DIR=/absolute/path/to/behavior-datasets
# Expected layout: omnigibson-robot-assets/, behavior-1k-assets/, and the upstream key location.
./ply-container run smoke og
```

BEHAVIOR assets mount read-only at `/data`. Obtain data through the upstream
[BEHAVIOR installation process](https://behavior.stanford.edu/getting_started/installation.html)
under its own terms. The image contains no BEHAVIOR dataset, decryption key,
reconstructed room, or model checkpoint. This deployment does not grant rights to
redistribute exported BEHAVIOR geometry. A room must be copied separately, with its
references and applicable permissions; do not assume absolute host paths are portable.

### Included 19F reconstruction inputs

The `2026.10.16` image preserves the supplied `modules` directory and Gaussian PLY:

| Input | Path inside both tools and locally assembled runtime images |
| --- | --- |
| Seven reusable asset modules | `/opt/ply-inputs/modules` (`$PLY_MODULES_DIR`) |
| Gaussian reference, 8,685,511 vertices | `/opt/ply-inputs/19F_gaussian.ply` (`$PLY_REFERENCE_PLY`) |
| SHA256 inventory | `/opt/ply-inputs/bundle_manifest.json` |

The modules are `cabinet`, `chair`, `office_desk`, `storage_cabinet_3door`,
`wheelchair`, `wheelchair_arms`, and `xf9600`. Their USD/URDF files, meshes,
materials, source files, previews and existing acceptance reports are preserved.
Use each module's primary `usd/` asset or its top-level preview scene. Historical
benchmark scratch scenes under `reports/` retain their original absolute paths;
they are archived evidence, not portable scene entry points.
The snapshot contains 973 payload files totaling 823,588,743 bytes, plus its manifest.
These are user-supplied inputs; their inclusion does not relicense them under the
program's 0BSD license or constitute a new physics/whole-room acceptance test.

```bash
./ply-container tools verify-inputs
# Optional writable copy in workspace/reconstruction-inputs/ on the host:
./ply-container tools export-inputs /workspace
```

Use the bundled paths as source inputs. Write aligned PLYs, changed assets and
reconstruction outputs into `/workspace` so they survive container replacement.
For an existing deployment, export `init` into a fresh directory and keep your
existing `PLY_STATE_DIR` and `PLY_WORKSPACE`; then build the new runtime tag to
include the bundled assets and PLY. Updating the tools image alone does not update
an already-built local runtime.

Example commands inside the runtime:

```bash
ply-scene asset-index build --dataset /data/behavior-1k-assets
/opt/ply-deploy/entrypoint sim-python /workspace/my_scene/build_scene.py
/opt/ply-deploy/entrypoint sim-tool render-isaac-views \
  --scene-dir /workspace/my_scene/isaac --cameras /workspace/cameras.json \
  --output /workspace/renders
# Start the interactive agent with ./ply-container agent on the host.
```

CPU tools use `/opt/ply-tools/bin/python`; simulation uses `/isaac-sim/python.sh`.
Do not install CPU `usd-core` or a different Torch into Isaac's Python.
SAM 3, gsplat reference rendering, Blender and the NVIDIA SimReady validator are
**not bundled**; configure their separate environments using
the reconstruction skill's runtime guide. The image supports simulation, scene
editing and Codex orchestration; a complete reconstruction pipeline also needs
those optional tools and checkpoints as appropriate.

## Remote viewing

```bash
PUBLIC_IP=your-server-address ./ply-container stream
```

This explicitly enables host networking. Connect using NVIDIA's Isaac Sim WebRTC
client, and restrict access to trusted clients (49100/TCP and 47998/UDP). Headless
batch commands use Docker's default network and expose no ports. No Docker socket
or privileged container is required. Add scene-opening arguments after `stream`
as documented by NVIDIA; normal `run sim-python` executes project scripts.

## Release and licenses

The development GitHub repository is currently private. The public image includes
the original program/skill source, licenses and Docker build recipes. Export a
standalone source snapshot without GitHub access:

```bash
docker run --rm --user "$(id -u):$(id -g)" -v "$PWD:/export" \
  xuao575/ply-scene-reconstructor:2026.10.16 export-source /export
tar -xzf ply-scene-reconstructor-source.tar.gz
cd ply-scene-reconstructor
```

Build the tools base from the exported source or the development repository root:

```bash
docker build --platform linux/amd64 -f docker/Dockerfile \
  --build-arg SOURCE_REVISION=local-rebuild \
  -t ply-scene-tools:local .
```

The normal build context deliberately excludes binary inputs. To reproduce the
bundled release, first export its inputs with `export-inputs` into a host mount,
then add that explicit directory as a separate build context:

```bash
docker build --platform linux/amd64 -f docker/bundle.Dockerfile \
  --build-arg BASE_IMAGE=ply-scene-tools:local \
  --build-context scene_inputs=/absolute/path/to/reconstruction-inputs \
  -t xuao575/ply-scene-reconstructor:2026.10.16 .
```

`export-source` exports program source and recipes; `export-inputs` exports the
asset/PLY snapshot separately. The bundle build verifies every payload hash.

`PLY_TOOLS_IMAGE` can pin a published digest for the local assembly. The Isaac base
and BEHAVIOR commit are pinned; Python runtime constraints preserve their ABI.
Installed package inventories are saved under `/opt/ply-deploy/*-installed.txt`.
Transitive dependencies not constrained there can change at build time.

Our code and recipes are 0BSD. OmniGibson/BDDL source retains its MIT license;
Codex retains Apache-2.0 and its notices. Other packages retain their licenses.
Isaac Sim's Kit runtime is governed by the
[NVIDIA additional license](https://docs.isaacsim.omniverse.nvidia.com/5.1.0/common/license-isaac-sim-additional.html),
including redistribution restrictions. **Do not push the locally assembled
`ply-scene-runtime:*-local` image to a public registry.** Downloading NVIDIA's own
image directly on each deployment host avoids republishing its runtime here.

The smoke tests check GPU rendering, repeated rigid-body settling, and native
OmniGibson asset loading. They do not certify any reconstructed room as SimReady;
room acceptance still requires the version-bound whole-scene checks in the skill.
Recorded release checks are in `VALIDATION.md` in the exported source snapshot.
