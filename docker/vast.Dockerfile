# syntax=docker/dockerfile:1
# SSH-compatible tools image. This does not add the Isaac Sim runtime.
ARG TOOLS_IMAGE=xuao575/ply-scene-reconstructor:2026.10.16@sha256:35c42f0db4d4bca53c23002e5f9a0938b2aba00eeb2d6f36d089c0fa9a2dc9eb
FROM ${TOOLS_IMAGE}
USER root
# Vast injects build steps and replaces ENTRYPOINT in SSH mode. Its build-time
# ~/.bashrc writes must work before our entrypoint has created any directories.
ENV HOME=/root
RUN apt-get update && apt-get install -y --no-install-recommends \
        openssh-server tmux rsync procps \
    && rm -rf /var/lib/apt/lists/* \
    && rm -f /etc/ssh/ssh_host_* \
    && mkdir -p /root /run/sshd /workspace /state/codex/skills \
    && touch /root/.bashrc \
    && /opt/ply-deploy/entrypoint /bin/true
RUN dpkg-divert --local --add --rename --divert /usr/sbin/sshd.distrib /usr/sbin/sshd
COPY --chmod=755 docker/vast-sshd /usr/sbin/sshd
COPY docker/vast-shell.sh /etc/profile.d/ply-tools.sh
# Put this before Ubuntu's non-interactive early return so SSH command execution
# can find the tools as well as interactive/login shells.
RUN { printf '. /etc/profile.d/ply-tools.sh\n'; cat /root/.bashrc; } > /root/.bashrc.ply \
    && mv /root/.bashrc.ply /root/.bashrc
COPY docker/vast.Dockerfile docker/vast-shell.sh docker/vast-sshd docker/vast_smoke.py docker/README.md docker/VALIDATION.md /opt/ply-deploy/
ARG SOURCE_REVISION=unknown
LABEL org.opencontainers.image.revision="${SOURCE_REVISION}" \
      org.opencontainers.image.title="PLY Scene Reconstructor tools for Vast SSH" \
      org.opencontainers.image.description="Tools and 19F inputs with build-time SSH initialization; no Isaac Sim runtime"
