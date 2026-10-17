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
                # Match Vast: call sshd directly, without the image entrypoint
                # or test-side generation of the server's host keys.
                "mkdir -p /root/.ssh; "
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
            fingerprint = run(
                "docker", "exec", container, "ssh-keygen", "-lf",
                "/etc/ssh/ssh_host_ed25519_key.pub",
            ).stdout.split()[1]
            # Restart only the disposable test container. Its host identity must
            # survive; new keys on every start would break known_hosts checks.
            run("docker", "restart", container)
            run("docker", "exec", container, "/usr/sbin/sshd", "-t")
            restarted = run(
                "docker", "exec", container, "ssh-keygen", "-lf",
                "/etc/ssh/ssh_host_ed25519_key.pub",
            ).stdout.split()[1]
            if fingerprint != restarted:
                raise AssertionError("Host identity changed after container restart")
            second = run(
                "docker", "run", "--rm", "--network", "none", "--entrypoint",
                "/bin/sh", args.image, "-ec",
                '/usr/sbin/sshd -t >/dev/null; '
                'ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub',
            ).stdout.split()[1]
            if fingerprint == second:
                raise AssertionError("Fresh containers share a host identity")
            print(json.dumps({
                "image": args.image,
                "build_time_bashrc_write": "passed",
                "no_baked_ssh_host_keys": "passed",
                "ssh_tools_and_input_paths": "passed",
                "keys_generated_by_sshd_startup": "passed",
                "keys_preserved_after_restart": "passed",
                "fresh_container_keys_are_unique": "passed",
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
