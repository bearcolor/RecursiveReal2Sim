"""Host launch boundaries, without a daemon or GPU."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

LAUNCHER = Path(__file__).resolve().parents[1] / "docker" / "ply-container"


class ContainerLauncherTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="ply deploy ")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        binary = self.root / "docker"
        binary.write_text("#!/usr/bin/env python3\nimport json, os, sys\n"
                          "open(os.environ['DOCKER_ARG_LOG'], 'w').write(json.dumps(sys.argv[1:]))\n"
                          "sys.exit(int(os.environ.get('DOCKER_FAKE_EXIT', '0')))\n")
        binary.chmod(0o755)
        self.log = self.root / "docker-args.json"
        self.env = {"PATH": f"{self.root}:{os.environ['PATH']}",
                    "PLY_STATE_DIR": str(self.root / "state"),
                    "PLY_WORKSPACE": str(self.root / "room with spaces"),
                    "DOCKER_ARG_LOG": str(self.log)}

    def launch(self, *args, **env):
        return subprocess.run(["bash", str(LAUNCHER), *args],
                              env=self.env | env, capture_output=True, text=True)

    def argv(self):
        return json.loads(self.log.read_text())

    def test_build_requires_explicit_terms(self):
        self.assertEqual(self.launch("build").returncode, 2)
        self.assertFalse(self.log.exists())

    def test_failed_build_does_not_record_acceptance(self):
        self.assertNotEqual(self.launch("build", "--accept-nvidia-eula", DOCKER_FAKE_EXIT="17").returncode, 0)
        self.assertFalse((self.root / "state/nvidia-eula-accepted").exists())

    def test_tools_need_no_gpu_or_nvidia_acceptance(self):
        self.assertEqual(self.launch("tools", "codex", "--version").returncode, 0)
        args = self.argv()
        self.assertNotIn("--gpus", args)
        self.assertEqual(args[-2:], ["codex", "--version"])
        self.assertIn(f"type=bind,src={self.root / 'room with spaces'},dst=/workspace", args)

    def test_runtime_mounts_assets_read_only_and_preserves_arguments(self):
        assets = self.root / "asset library"
        assets.mkdir()
        result = self.launch("run", "sim-python", "script with spaces.py", "$(not-a-shell-command)",
                             ACCEPT_EULA="Y", BEHAVIOR_DATA_DIR=str(assets))
        self.assertEqual(result.returncode, 0, result.stderr)
        args = self.argv()
        self.assertIn(f"type=bind,src={assets},dst=/data,readonly", args)
        self.assertEqual(args[-2:], ["script with spaces.py", "$(not-a-shell-command)"])
        self.assertNotIn("--privileged", args)
        self.assertNotIn("--network", args)

    def test_explicit_key_forwarded_by_name_not_value(self):
        self.assertEqual(self.launch("tools", "codex", OPENAI_API_KEY="test-secret-sentinel").returncode, 0)
        self.assertIn("OPENAI_API_KEY", self.argv())
        self.assertNotIn("test-secret-sentinel", self.log.read_text())

    def test_stream_requires_address(self):
        self.assertNotEqual(self.launch("stream", ACCEPT_EULA="Y").returncode, 0)
        self.assertFalse(self.log.exists())

    def test_agent_preserves_inner_sandbox_without_privileged_mode(self):
        result = self.launch("agent", "--version", ACCEPT_EULA="Y")
        self.assertEqual(result.returncode, 0, result.stderr)
        args = self.argv()
        self.assertIn(f"seccomp={LAUNCHER.parent}/codex-seccomp.json", args)
        self.assertEqual(args[-2:], ["codex", "--version"])
        self.assertNotIn("--privileged", args)
        self.assertNotIn("--cap-add", args)
        self.assertNotIn("--dangerously-bypass-approvals-and-sandbox", args)


if __name__ == "__main__":
    unittest.main()
