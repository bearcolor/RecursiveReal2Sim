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

    def test_link_velocity_cache_is_separate_from_canonical_velocity(self):
        import numpy as np
        from ply_scene_reconstructor.native_scene_state import checkpoint_readback_errors
        saved = {"rigid_velocities": np.zeros((3, 6)),
                 "articulation_0000__dof_velocities": np.array([[0.2]])}
        actual = {k: v.copy() for k, v in saved.items()}
        actual["rigid_velocities"][2, 0] = 0.07
        errors, derived = checkpoint_readback_errors(saved, actual, [0, 1], [2])
        self.assertEqual(max(errors.values()), 0)
        self.assertEqual(derived, 0.07)
        actual["rigid_velocities"][0, 0] = 0.04
        actual["articulation_0000__dof_velocities"][0, 0] = 0.3
        errors, _ = checkpoint_readback_errors(saved, actual, [0, 1], [2])
        self.assertAlmostEqual(errors["rigid_velocities"], 0.04)
        self.assertAlmostEqual(errors["articulation_0000__dof_velocities"], 0.1)


if __name__ == "__main__":
    unittest.main()
