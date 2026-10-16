# syntax=docker/dockerfile:1
# This image is assembled locally, never published to the public registry.
ARG TOOLS_IMAGE=xuao575/ply-scene-reconstructor:2026.10.16
FROM ${TOOLS_IMAGE} AS tools
FROM nvcr.io/nvidia/isaac-sim:5.1.0@sha256:f3563cb2ba0c18af0b2fb321360dcb73a917b899f879e3213623d6bee484fa54
ARG ACCEPT_EULA=N
USER root
SHELL ["/bin/bash", "-euo", "pipefail", "-c"]
RUN test "${ACCEPT_EULA}" = Y || { echo 'Accept the NVIDIA terms with the deployment build command.' >&2; exit 1; }
ENV DEBIAN_FRONTEND=noninteractive PIP_DISABLE_PIP_VERSION_CHECK=1 PIP_NO_CACHE_DIR=1
RUN apt-get update && apt-get install -y --no-install-recommends \
    python3 python3-venv build-essential ffmpeg git curl tini libgomp1 libxt6 \
    && rm -rf /var/lib/apt/lists/*
COPY --from=tools /opt/node /opt/node
COPY --from=tools /opt/ply-deploy/runtime-constraints.txt /opt/ply-deploy/runtime-constraints.txt
COPY --from=tools /opt/behavior-1k /opt/behavior-1k
# Pin the upstream floating LeRobot dependency to the revision used in our runtime.
# Isaac 5.1 shares packaging helpers across its prebundle and pip vendor tree;
# restore the helper removed when pip replaces the prebundled distribution.
RUN --mount=type=cache,target=/pip-cache \
    unset PIP_NO_CACHE_DIR; export PIP_CACHE_DIR=/pip-cache PIP_DEFAULT_TIMEOUT=120; \
    /isaac-sim/python.sh -m pip install 'pip==25.2' \
    && sed -i 's|https://github.com/wensi-ai/lerobot@release/b1k|https://github.com/wensi-ai/lerobot@436812bd8ee39b768c645c248c91f1330834e687|' /opt/behavior-1k/OmniGibson/setup.py \
    && /isaac-sim/python.sh -m pip install -c /opt/ply-deploy/runtime-constraints.txt \
       -e /opt/behavior-1k/bddl -e '/opt/behavior-1k/OmniGibson[eval]' \
       'warp-lang==1.12.0' plyfile lpips \
    && mkdir -p /isaac-sim/exts/omni.isaac.core_archive/pip_prebundle/packaging \
        /isaac-sim/kit/python/lib/python3.11/site-packages/pip/_vendor/packaging \
    && cp /isaac-sim/kit/python/lib/python3.11/site-packages/packaging/_structures.py \
        /isaac-sim/exts/omni.isaac.core_archive/pip_prebundle/packaging/_structures.py \
    && cp /isaac-sim/kit/python/lib/python3.11/site-packages/packaging/_structures.py \
        /isaac-sim/kit/python/lib/python3.11/site-packages/pip/_vendor/packaging/_structures.py \
    && /isaac-sim/python.sh -m pip freeze > /opt/ply-deploy/runtime-installed.txt
COPY --from=tools /opt/ply-scene /opt/ply-scene
COPY --from=tools /opt/ply-deploy /opt/ply-deploy
# Separate CPU/USD tools from Isaac's Python and bundled USD / Torch.
RUN --mount=type=cache,target=/pip-cache \
    unset PIP_NO_CACHE_DIR; export PIP_CACHE_DIR=/pip-cache PIP_DEFAULT_TIMEOUT=120; \
    python3 -m venv /opt/ply-tools \
    && /opt/ply-tools/bin/pip install -r /opt/ply-deploy/tools-requirements.txt '/opt/ply-scene[geometry,recording,usd]'
RUN /isaac-sim/python.sh -m pip install --no-deps /opt/ply-scene
ENV PATH=/opt/ply-tools/bin:/opt/node/bin:$PATH \
    PYTHONPATH=/opt/behavior-1k/joylo \
    PYTHONUNBUFFERED=1 HOME=/state/home CODEX_HOME=/state/codex \
    XDG_CACHE_HOME=/state/cache \
    OMNIGIBSON_DATA_PATH=/data OMNIGIBSON_APPDATA_PATH=/state/omnigibson \
    OMNIGIBSON_HEADLESS=1 \
    PLY_MODULES_DIR=/opt/ply-inputs/modules PLY_REFERENCE_PLY=/opt/ply-inputs/19F_gaussian.ply
RUN mkdir -p /state /workspace /data && chmod 1777 /state /workspace && chmod 755 /isaac-sim \
    && for name in cache data logs; do ln -s "/state/kit/$name" "/isaac-sim/kit/$name"; done \
    # OG refreshes these three app files on launch, including for a host-mapped UID.
    && for name in omnigibson_5_1_0.kit omnigibson_5_1_0_vr.kit; do \
         install -m 666 "/opt/behavior-1k/OmniGibson/omnigibson/$name" "/isaac-sim/apps/$name"; done \
    && install -m 666 /opt/behavior-1k/docs/assets/OmniGibson_logo.png /isaac-sim/apps/OmniGibson_logo.png \
    && chmod +x /opt/ply-deploy/entrypoint /opt/ply-deploy/ply-container \
    && /isaac-sim/python.sh -c 'from importlib.metadata import version; assert version("omnigibson") == "3.9.3"; assert version("bddl") == "3.7.0"; assert version("torch") == "2.7.0+cu128"'
WORKDIR /workspace
COPY --from=tools /opt/ply-inputs /opt/ply-inputs
USER 1234:1234
ENTRYPOINT ["/usr/bin/tini", "--", "/opt/ply-deploy/entrypoint"]
CMD ["bash"]
