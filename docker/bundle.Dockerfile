# syntax=docker/dockerfile:1
# Build the base from docker/Dockerfile, then provide the explicit scene_inputs context.
ARG BASE_IMAGE=ply-scene-tools:local
FROM ${BASE_IMAGE}
COPY --from=scene_inputs --chown=0:0 / /opt/ply-inputs/
RUN python /opt/ply-deploy/verify_inputs.py
LABEL org.opencontainers.image.description="Reconstruction tools, Codex CLI, seven reusable modules and the 19F Gaussian reference; local Isaac/OmniGibson deployment recipe" \
      io.ply-scene.input-bundle="19f-2026.10.16"
