import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location("smoke_runner", Path(__file__).resolve().parents[1] / "docker/smoke_runner.py")
runner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runner)


class SmokeEvidenceTest(unittest.TestCase):
    def test_zero_exit_without_fresh_evidence_fails(self):
        with tempfile.TemporaryDirectory() as directory:
            # A previous successful run must not conceal a Kit shutdown/error.
            report = Path(directory) / "isaac.json"
            report.write_text('{"passed": true}')
            with patch.object(runner.subprocess, "run", return_value=SimpleNamespace(returncode=0)):
                self.assertEqual(runner.main(["isaac", "--output", directory]), 1)
            self.assertFalse(report.exists())

    def test_fresh_success_is_required(self):
        with tempfile.TemporaryDirectory() as directory:
            def simulate(_):
                (Path(directory) / "og.json").write_text(json.dumps({"passed": True}))
                return SimpleNamespace(returncode=0)
            with patch.object(runner.subprocess, "run", side_effect=simulate):
                self.assertEqual(runner.main(["og", "--output", directory]), 0)

    def test_process_failure_is_not_hidden(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(runner.subprocess, "run", return_value=SimpleNamespace(returncode=23)):
                self.assertEqual(runner.main(["isaac", "--output", directory]), 23)


if __name__ == "__main__":
    unittest.main()
