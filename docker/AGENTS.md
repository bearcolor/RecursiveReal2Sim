# Container runtime

Work in `/workspace`; files there and in `/state` survive container exit when launched
with `ply-container`. Use `/opt/ply-scene/skills/reconstruct-ply-scene/SKILL.md` for
reconstruction. The installed skill is also registered under `$CODEX_HOME/skills`.

- CPU geometry, USD inspection and recording: `ply-scene` or `/opt/ply-tools/bin/python`.
- Isaac Sim / OmniGibson Python: `/isaac-sim/python.sh` or
  `/opt/ply-deploy/entrypoint sim-python SCRIPT`.
- Simulator-backed project commands: `/opt/ply-deploy/entrypoint sim-tool COMMAND`.
- Authorized BEHAVIOR data: `/data`, mounted read-only; outputs go in `/workspace`.
- Runtime diagnostics: `/opt/ply-deploy/entrypoint smoke isaac` and `smoke og`.
- Do not install another USD or Torch distribution into Isaac's Python.
- SAM 3, gsplat, Blender and official NVIDIA SimReady validation use separately
  configured environments; they are not included in this image. Check availability
  before selecting those tools and report unavailable checks accurately.
- A smoke pass verifies the runtime only, not whole-room SimReady acceptance.

Do not publish credentials, BEHAVIOR assets, decryption keys or the locally combined
Isaac runtime. The public tools image and deployment code are the release artifacts.
