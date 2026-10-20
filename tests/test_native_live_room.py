"""Native skin correspondence must preserve geometry and actual deformation."""
import unittest
import numpy as np
from ply_scene_reconstructor.native_live_room import native_tet_correspondence, bind_native_skin


class NativeTetCorrespondenceTests(unittest.TestCase):
    def test_contained_skin_preserves_exact_affine_deformation(self):
        nodes = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1.1]], float)
        tets = np.array([[0, 1, 2, 3]])
        visible = np.array([[.1, .1, .85], [.2, .2, .1]])
        ids, weights, _, passed = native_tet_correspondence(nodes, tets, visible)
        self.assertGreater(passed["minimum_barycentric_weight"], -1e-4)
        self.assertLess(passed["rest_max_error_m"], 1e-7)
        transform = np.array([[.9, .1, 0], [0, 1.2, .2], [.1, 0, .8]])
        translation = np.array([2, -1, .3])
        deformed = nodes @ transform + translation
        skin = (deformed[tets[ids]] * weights[..., None]).sum(1)
        np.testing.assert_allclose(skin, visible @ transform + translation, atol=1e-12)

    def test_external_geometry_still_fails_domain_condition(self):
        nodes = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1.]], float)
        *_, report = native_tet_correspondence(nodes, np.array([[0, 1, 2, 3]]),
                                              np.array([[0, 0, 1.1]]))
        self.assertLess(report["minimum_barycentric_weight"], -1e-4)
        with self.assertRaisesRegex(ValueError, "exceeds 3 mm"):
            bind_native_skin(nodes, np.array([[0, 1, 2, 3]]), np.array([[0, 0, 1.1]]))

    def test_submillimeter_skin_detail_follows_full_affine_deformation(self):
        nodes = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1.]], float)
        original = nodes.copy()
        tets = np.array([[0, 1, 2, 3]])
        visible = np.array([[.1, .1, .8002], [.2, .2, .1]])
        ids, weights, inverse, offsets, report = bind_native_skin(nodes, tets, visible)
        self.assertGreaterEqual(weights.min(), 0)
        self.assertLess(report["maximum_render_offset_m"], .001)
        matrix = np.array([[.9, .1, 0], [0, 1.2, .2], [.1, 0, .8]])
        translation = np.array([2, -1, .3])
        deformed_tets = (nodes @ matrix + translation)[tets]
        gradient = inverse @ (deformed_tets[:, 1:] - deformed_tets[:, :1])
        skin = (deformed_tets[ids] * weights[..., None]).sum(1)
        skin += np.einsum("ni,nij->nj", offsets, gradient[ids])
        np.testing.assert_allclose(skin, visible @ matrix + translation, atol=1e-12)
        np.testing.assert_array_equal(nodes, original)


if __name__ == "__main__":
    unittest.main()
