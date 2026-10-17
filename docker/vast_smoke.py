#!/usr/bin/env python3
"""Check Vast-style build injection and real SSH using a local tools image.

Requires Docker, ssh and ssh-keygen on the host. Binds only to localhost, uses
throwaway keys, and never starts a paid instance or pulls an image for validation.
"""
import argparse
import json
from pathlib import Path
import re
import subprocess
import tempfile
import time
import uuid


def run(*args, **kwargs):
    return subprocess.run(args, check=True, text=True, capture_output=True, **kwargs)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image")
    args = parser.parse_args()
    if not re.fullmatch(r"[a-zA-Z0-9./:_@-]+", args.image):
        parser.error("Invalid image reference")
    # Require the image locally before asking BuildKit to use it as a base.
    run("docker", "image", "inspect", args.image)
    check_tag = "ply-vast-build-check:" + uuid.uuid4().hex[:12]
    container = None
    try:
        with tempfile.TemporaryDirectory(prefix="ply-vast-smoke-") as temp:
            root = Path(temp)
            (root / "Dockerfile").write_text(
                f"FROM {args.image}\n"
                # Do not invoke our entrypoint: Vast injects this at build time.
                "RUN echo 'PS1=vast-build-test' >> ~/.bashrc\n"
                "RUN test -s ~/.bashrc && test $(id -u) -eq 0\n"
            )
            run("docker", "build", "--pull=false", "-t", check_tag, temp)
            run("docker", "run", "--rm", "--network", "none", "--entrypoint",
                "/bin/sh", args.image, "-ec",
                'test -d "$HOME"; test -L /state/codex/skills/reconstruct-ply-scene; '
                'test -z "$(find /etc/ssh -maxdepth 1 -name \'ssh_host_*\' -print)"')
            key = root / "ssh_test_key"
            run("ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(key))
            container = run(
                "docker", "run", "-d", "--rm", "-p", "127.0.0.1::22",
                "--mount", f"type=bind,src={key}.pub,dst=/tmp/test_key.pub,readonly",
                "--entrypoint", "/bin/sh", args.image, "-ec",
                "ssh-keygen -A >/dev/null; mkdir -p /root/.ssh /run/sshd; "
                "chmod 700 /root/.ssh; "
                "install -m 600 /tmp/test_key.pub /root/.ssh/authorized_keys; "
                "exec /usr/sbin/sshd -D -e -o UsePAM=no "
                "-o PasswordAuthentication=no -o KbdInteractiveAuthentication=no "
                "-o PermitRootLogin=prohibit-password",
            ).stdout.strip()
            port = run("docker", "port", container, "22/tcp").stdout.strip().split(":")[-1]
            command = (
                'set -e; command -v codex; command -v ply-scene; '
                'test "$CODEX_HOME" = /state/codex; '
                'test -f "$PLY_REFERENCE_PLY"; test -d "$PLY_MODULES_DIR"; '
                'codex --version; ply-scene --version'
            )
            for attempt in range(8):
                try:
                    output = run(
                        "ssh", "-T", "-p", port, "-i", str(key),
                        "-o", "IdentitiesOnly=yes", "-o", "BatchMode=yes",
                        "-o", "ConnectTimeout=3", "-o", "StrictHostKeyChecking=no",
                        "-o", f"UserKnownHostsFile={root / 'known_hosts'}",
                        "root@127.0.0.1", command,
                    ).stdout
                    break
                except subprocess.CalledProcessError:
                    if attempt == 7:
                        raise
                    time.sleep(0.5)
            print(json.dumps({
                "image": args.image,
                "build_time_bashrc_write": "passed",
                "no_baked_ssh_host_keys": "passed",
                "ssh_tools_and_input_paths": "passed",
                "ssh_output": output.splitlines(),
                "vast_cloud_instance_tested": False,
                "simulator_runtime_tested": False,
            }, indent=2))
    finally:
        if container:
            subprocess.run(["docker", "rm", "-f", container], capture_output=True)
        subprocess.run(["docker", "image", "rm", check_tag], capture_output=True)


if __name__ == "__main__":
    main()
