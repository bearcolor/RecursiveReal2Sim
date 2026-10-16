"""A packaged input must never pass verification after loss or corruption."""
import hashlib
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

script = Path(__file__).resolve().parents[1] / "docker" / "verify_inputs.py"
spec = importlib.util.spec_from_file_location("verify_inputs", script)
verifier = importlib.util.module_from_spec(spec)
spec.loader.exec_module(verifier)


class InputIntegrityTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.payload = self.root / "reference.ply"
        self.payload.write_bytes(b"test input")
        manifest = {"schema_version": 1, "modules": [], "reference_ply": "reference.ply",
                    "files": [{"path": "reference.ply", "bytes": 10,
                               "sha256": hashlib.sha256(b"test input").hexdigest()}]}
        (self.root / "bundle_manifest.json").write_text(json.dumps(manifest))

    def test_valid_snapshot(self):
        self.assertTrue(verifier.verify(self.root)["passed"])

    def test_same_size_corruption_is_rejected(self):
        self.payload.write_bytes(b"bad! input")
        with self.assertRaisesRegex(ValueError, "SHA256"):
            verifier.verify(self.root)

    def test_missing_or_extra_files_are_rejected(self):
        self.payload.unlink()
        with self.assertRaisesRegex(ValueError, "inventory"):
            verifier.verify(self.root)
        self.payload.write_bytes(b"test input")
        (self.root / "untracked.txt").write_text("extra")
        with self.assertRaisesRegex(ValueError, "inventory"):
            verifier.verify(self.root)

    def test_external_symlink_is_rejected(self):
        self.payload.unlink()
        self.payload.symlink_to("/etc/passwd")
        with self.assertRaisesRegex(ValueError, "symlink"):
            verifier.verify(self.root)


if __name__ == "__main__":
    unittest.main()
