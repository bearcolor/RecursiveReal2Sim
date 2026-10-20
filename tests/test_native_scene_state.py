"""A loader's partial soft-body inventory cannot certify a full checkpoint."""
import importlib.util
import unittest


@unittest.skipUnless(importlib.util.find_spec("numpy"), "Requires the USD/geometry NumPy dependency")
class NativeSoftCoverageTests(unittest.TestCase):
    def test_legacy_blanket_only_loader_rejects_omitted_pillows(self):
        from ply_scene_reconstructor.native_scene_state import require_soft_coverage
        authored = ["/World/blanket/cloth", "/World/pillow_left/fem", "/World/pillow_right/fem"]
        with self.assertRaisesRegex(ValueError, "pillow_left"):
            require_soft_coverage(authored, ["/World/blanket/cloth"])

    def test_all_native_bodies_are_covered_independently_of_order(self):
        from ply_scene_reconstructor.native_scene_state import require_soft_coverage
        authored = ["/World/curtain/cloth", "/World/pillow/fem"]
        require_soft_coverage(authored, list(reversed(authored)))

    def test_duplicate_or_stale_bindings_are_rejected(self):
        from ply_scene_reconstructor.native_scene_state import require_soft_coverage
        for paths in [["/World/pillow/fem"] * 2, ["/World/old_pillow/fem"]]:
            with self.subTest(paths=paths), self.assertRaises(ValueError):
                require_soft_coverage(["/World/pillow/fem"], paths)


if __name__ == "__main__":
    unittest.main()
