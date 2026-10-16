# syntax=docker/dockerfile:1
FROM node:24.20.0-bookworm-slim@sha256:ba849c60be29959425b8734d57b8b4b7d56f98edd9504c9af091d5281095a71e AS node
ARG CODEX_VERSION=0.163.0
RUN npm install --global "@openai/codex@${CODEX_VERSION}" && npm cache clean --force

FROM ubuntu:24.04@sha256:534baea6a22c03a63003dbc8dbe78fe34bc0d7e595d9a9dc9834884ff530eb55
ARG BEHAVIOR_REVISION=bd049de3119acdcdf2334fe9e1ebe060fa20c108
ENV DEBIAN_FRONTEND=noninteractive PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PATH=/opt/ply-tools/bin:/opt/node/bin:$PATH \
    CODEX_HOME=/state/codex HOME=/state/home PYTHONUNBUFFERED=1
COPY --from=node /usr/local/ /opt/node/
RUN apt-get update && apt-get install -y --no-install-recommends \
    python3 python3-venv ca-certificates git curl tini libgomp1 \
    && rm -rf /var/lib/apt/lists/* \
    && python3 -m venv /opt/ply-tools
# Fetch only upstream code. Never copy the user's installed simulator or data.
RUN git init /tmp/behavior && git -C /tmp/behavior remote add origin https://github.com/StanfordVL/BEHAVIOR-1K.git \
    && git -C /tmp/behavior fetch --depth=1 origin "${BEHAVIOR_REVISION}" \
    && git -C /tmp/behavior checkout --detach FETCH_HEAD \
    && test "$(git -C /tmp/behavior rev-parse HEAD)" = "${BEHAVIOR_REVISION}" \
    && mkdir -p /opt/behavior-1k/docs/assets /opt/behavior-1k/joylo \
    && cp -a /tmp/behavior/OmniGibson /opt/behavior-1k/OmniGibson \
    && cp -a /tmp/behavior/bddl3 /opt/behavior-1k/bddl \
    && cp -a /tmp/behavior/joylo/gello /opt/behavior-1k/joylo/gello \
    && cp /tmp/behavior/docs/assets/OmniGibson_logo.png /opt/behavior-1k/docs/assets/ \
    && cp /tmp/behavior/LICENSE /opt/behavior-1k/LICENSE \
    && rm -rf /tmp/behavior
WORKDIR /opt/ply-scene
COPY pyproject.toml README.md LICENSE THIRD_PARTY_NOTICES.md ./
COPY src/ ./src/
COPY tests/ ./tests/
COPY skills/ ./skills/
COPY docker/ /opt/ply-deploy/
COPY .dockerignore /opt/ply-deploy/source.dockerignore
RUN --mount=type=cache,target=/pip-cache \
    ln -s /opt/ply-deploy /opt/ply-scene/docker \
    && PIP_CACHE_DIR=/pip-cache PIP_DEFAULT_TIMEOUT=180 pip install -r /opt/ply-deploy/tools-requirements.txt '.[geometry,recording,usd]' \
    && pip freeze > /opt/ply-deploy/tools-installed.txt \
    && mkdir -p /state /workspace /data /opt/ply-inputs \
    && chmod 1777 /state /workspace \
    && chmod +x /opt/ply-deploy/entrypoint /opt/ply-deploy/ply-container \
    && ply-scene --version && mkdir -p /tmp/codex-build-check \
    && CODEX_HOME=/tmp/codex-build-check codex --version \
    && rm -rf /tmp/codex-build-check
WORKDIR /workspace
USER 1000:1000
ENTRYPOINT ["/usr/bin/tini", "--", "/opt/ply-deploy/entrypoint"]
CMD ["help"]
ENV PLY_MODULES_DIR=/opt/ply-inputs/modules PLY_REFERENCE_PLY=/opt/ply-inputs/19F_gaussian.ply

ARG SOURCE_REVISION=unknown
LABEL org.opencontainers.image.title="PLY Scene Reconstructor tools" \
      org.opencontainers.image.source="https://github.com/xuao575/ply-scene-reconstructor" \
      org.opencontainers.image.revision="${SOURCE_REVISION}" \
      org.opencontainers.image.description="Reconstruction tools, Codex CLI, and local Isaac Sim / OmniGibson deployment recipe; no simulator binaries or datasets" \
      io.ply-scene.behavior.revision="${BEHAVIOR_REVISION}"
