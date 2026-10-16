"""Invalid capture input must fail before contacting the resident scene."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from ply_scene_reconstructor import og_scene_service, render_og_views


class CapturePreflightTests(unittest.TestCase):
    def test_invalid_capture_never_contacts_worker(self):
        cases = [([], 32, False, ValueError), ([{}], 0, False, ValueError), ([{}], 32, True, FileExistsError)]
        for views, warmup, existing_output, error in cases:
            with self.subTest(views=views, warmup=warmup, existing_output=existing_output), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                cameras = root / "cameras.json"
                cameras.write_text(json.dumps({"views": views}))
                output = root / "capture"
                if existing_output:
                    output.mkdir()
                argv = ["render-og-views", "--socket", str(root / "og.sock"), "--cameras", str(cameras),
                        "--output", str(output), "--warmup", str(warmup)]
                with patch.object(sys, "argv", argv), patch.object(og_scene_service, "request") as request:
                    with self.assertRaises(error):
                        render_og_views.main()
                    request.assert_not_called()
