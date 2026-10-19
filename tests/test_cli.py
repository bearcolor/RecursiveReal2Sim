"""Check independent entry points, lazy dependencies and legacy import identity."""

from contextlib import redirect_stdout
import importlib
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from ply_scene_reconstructor import asset_index, cli, og_scene_service


ROOT = Path(__file__).resolve().parents[1]
LEGACY = ROOT / "skills/reconstruct-ply-scene/scripts"


class CommandTests(unittest.TestCase):
    def test_base_commands_run_without_site_packages_or_skill(self):
        # -S excludes all third-party packages, including the editable-install hook.
        code = "import sys; sys.path.insert(0, sys.argv.pop(1)); from ply_scene_reconstructor.cli import main; main()"
        with tempfile.TemporaryDirectory() as directory:
            for args in [["--help"], ["--version"], ["asset-index", "--help"], ["og-scene-service", "--help"],
                         ["render-og-views", "--help"], ["simready-rate", "--help"], ["rsi-review", "--help"], ["resource", "acceptance.json"]]:
                with self.subTest(args=args):
                    result = subprocess.run([sys.executable, "-S", "-c", code, str(ROOT / "src"), *args],
                                            cwd=directory, capture_output=True, text=True)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertTrue(result.stdout.strip())

    def test_legacy_imports_resolve_to_the_same_module(self):
        with patch.object(sys, "path", [str(LEGACY), *sys.path]):
            for name, expected in [("asset_index", asset_index), ("og_scene_service", og_scene_service)]:
                with self.subTest(name=name):
                    imported = importlib.import_module(name)
                    self.assertIs(imported, expected)
                    self.assertEqual(Path(imported.__file__).parent.name, "ply_scene_reconstructor")

    def test_legacy_and_new_cli_return_identical_index_results(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            model = root / "dataset/objects/cabinet/model/misc"
            model.mkdir(parents=True)
            (model / "metadata.json").write_text(json.dumps({"bbox_size": [1, 2, 3], "meta_links": {}, "base_link_offset": [0, 0, 0]}))
            (model.parent / "usd").mkdir()
            (model.parent / "usd/model.usd").write_text("#usda 1.0\n")
            index = root / "index.sqlite"
            subprocess.run([sys.executable, "-m", "ply_scene_reconstructor", "asset-index", "--index", str(index), "build",
                            "--dataset", str(root / "dataset")], check=True, capture_output=True)
            args = ["--index", str(index), "categories"]
            legacy = subprocess.run([sys.executable, str(LEGACY / "asset_index.py"), *args], check=True, capture_output=True)
            package = subprocess.run([sys.executable, "-m", "ply_scene_reconstructor", "asset-index", *args],
                                     check=True, capture_output=True)
            self.assertEqual(legacy.stdout, package.stdout)

    def test_parser_failure_and_runtime_failure_reach_callers(self):
        with tempfile.TemporaryDirectory() as directory:
            args = ["status", "--socket", str(Path(directory) / "missing.sock")]
            for command in [[sys.executable, "-m", "ply_scene_reconstructor", "og-scene-service"],
                            [sys.executable, str(LEGACY / "og_scene_service.py")]]:
                result = subprocess.run([*command, *args], capture_output=True, text=True)
                self.assertEqual(result.returncode, 1)
                self.assertIn("FileNotFoundError", result.stderr)
            result = subprocess.run([sys.executable, "-m", "ply_scene_reconstructor", "no-such-command"], capture_output=True)
            self.assertEqual(result.returncode, 2)

    def test_dispatch_restores_embedded_callers_argv_on_failure(self):
        previous = sys.argv
        with patch.object(og_scene_service, "main", side_effect=RuntimeError("failed worker")) as main:
            with self.assertRaisesRegex(RuntimeError, "failed worker"):
                cli.main(["og-scene-service", "status", "--socket", "/tmp/missing.sock"])
        main.assert_called_once_with()
        self.assertIs(sys.argv, previous)

    def test_resources_belong_to_program_and_reject_traversal(self):
        for name in ["acceptance.json", "evaluation_prompts.json", "segmentation_acceptance.json", "segmentation_prompts.json",
                     "point_instance_editor.html", "scene_timeline.html", "blender_entry.py"]:
            output = io.StringIO()
            with redirect_stdout(output):
                self.assertEqual(cli.main(["resource", name]), 0)
            path = Path(output.getvalue().strip())
            self.assertEqual(path.parent, cli.DATA.resolve())
            self.assertTrue(path.read_text())
        with self.assertRaises(SystemExit) as error, patch("sys.stderr", io.StringIO()):
            cli.main(["resource", "../cli.py"])
        self.assertEqual(error.exception.code, 2)


if __name__ == "__main__":
    unittest.main()
