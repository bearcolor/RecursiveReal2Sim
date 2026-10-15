"""CPU invariants for native geometry preservation and honest deformation evidence."""

import argparse
import json
from pathlib import Path
import tempfile
import unittest

import numpy as np
import trimesh
from pxr import Gf, Sdf, Usd, UsdGeom, UsdShade

from ply_scene_reconstructor.deformable_asset import fingerprint, mesh_data, prepare, select_surface, topology
from ply_scene_reconstructor.deformable_runtime import load_is_retained, load_skin_gap, rigid_aligned_rms, summarize, tetrahedral_volumes


class DeformableAssetTests(unittest.TestCase):
    def source(self, directory):
        path = directory / "source.usda"
        stage = Usd.Stage.CreateNew(str(path))
        root = UsdGeom.Xform.Define(stage, "/Native")
        stage.SetDefaultPrim(root.GetPrim())
        UsdGeom.SetStageUpAxis(stage, "Z")
        UsdGeom.SetStageMetersPerUnit(stage, 1)
        root.AddTranslateOp().Set(Gf.Vec3d(2, 3, 4))
        shape = trimesh.creation.box(extents=[.5, .4, .02])
        mesh = UsdGeom.Mesh.Define(stage, "/Native/visual")
        mesh.CreatePointsAttr(shape.vertices.tolist())
        mesh.CreateFaceVertexCountsAttr([3] * len(shape.faces))
        mesh.CreateFaceVertexIndicesAttr(shape.faces.ravel().tolist())
        uv = UsdGeom.PrimvarsAPI(mesh).CreatePrimvar("st", Sdf.ValueTypeNames.TexCoord2fArray, "faceVarying")
        uv.Set([[float(i), float(i + 1)] for i in range(len(shape.faces) * 3)])
        material = UsdShade.Material.Define(stage, "/Native/Looks/Fabric")
        shader = UsdShade.Shader.Define(stage, "/Native/Looks/Fabric/Shader")
        shader.CreateIdAttr("UsdPreviewSurface")
        shader.CreateInput("roughness", Sdf.ValueTypeNames.Float).Set(.9)
        material.CreateSurfaceOutput().ConnectToSource(shader.ConnectableAPI(), "surface")
        UsdShade.MaterialBindingAPI.Apply(mesh.GetPrim()).Bind(material)
        stage.GetRootLayer().Save()
        return path

    def args(self, directory, source, mode="volume", surface_axis=None):
        return argparse.Namespace(source=source, mesh="/Native/visual", asset_id="test/native", mode=mode,
                                  surface_axis=surface_axis, scale=[1., 1., 1.], mass=.3, mdl_directory=None,
                                  output=directory / "package")

    def test_volume_keeps_native_material_uv_and_metric_shape(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            args = self.args(root, self.source(root))
            prepare(args)
            stage, mesh, points, faces = mesh_data(args.output / "geometry.usda", "/Asset/visual")
            self.assertTrue(topology(points, faces)["watertight"])
            np.testing.assert_allclose(np.ptp(points, axis=0), [.5, .4, .02], atol=1e-6)
            self.assertAlmostEqual(points[:, 2].min(), 0.)
            material, _ = UsdShade.MaterialBindingAPI(mesh).ComputeBoundMaterial()
            self.assertEqual(str(material.GetPath()), "/Asset/Looks/Fabric")
            self.assertEqual(len(UsdGeom.PrimvarsAPI(mesh).GetPrimvar("st").ComputeFlattened()), 36)
            with self.assertRaises(FileExistsError):
                prepare(args)

    def test_cloth_extraction_selects_original_faces_and_their_uvs(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            args = self.args(root, self.source(root), "cloth", "z")
            prepare(args)
            config = json.loads((args.output / "config.json").read_text())
            stage, mesh, points, faces = mesh_data(args.output / "geometry.usda", "/Asset/visual")
            self.assertFalse(topology(points, faces)["watertight"])
            selected = np.asarray(config["selected_source_faces"])
            expected = np.arange(36).reshape(12, 3)[selected].ravel()
            uv = np.asarray(UsdGeom.PrimvarsAPI(mesh).GetPrimvar("st").ComputeFlattened())
            np.testing.assert_array_equal(uv[:, 0], expected)
            self.assertEqual(len(faces), 2)

    def test_closed_mesh_cannot_silently_become_zero_pressure_cloth(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            with self.assertRaisesRegex(ValueError, "closed solid"):
                prepare(self.args(root, self.source(root), "cloth"))

    def test_material_mutation_invalidates_cache_identity(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "texture.png").write_bytes(b"original")
            before = fingerprint(root)
            (root / "texture.png").write_bytes(b"changed")
            self.assertNotEqual(before, fingerprint(root))

    def test_surface_extraction_retains_steep_native_wrinkles_without_holes(self):
        xy = [-.5, -.0025, 0., .0025, .5]
        top = np.array([[x, y, .02 if x == y == 0 else 0.] for y in xy for x in xy])
        bottom = top.copy()
        bottom[:, 2] = -.005
        faces = []
        for y in range(4):
            for x in range(4):
                i = y * 5 + x
                faces.extend([[i, i + 1, i + 6], [i, i + 6, i + 5]])
        top_count = len(faces)
        faces.extend((np.asarray(faces)[:, ::-1] + 25).tolist())
        ring = [0, 1, 2, 3, 4, 9, 14, 19, 24, 23, 22, 21, 20, 15, 10, 5]
        for a, b in zip(ring, ring[1:] + ring[:1]):
            faces.extend([[a, a + 25, b + 25], [a, b + 25, b]])
        points, faces = np.vstack([top, bottom]), np.asarray(faces)
        np.testing.assert_array_equal(select_surface(points, faces, "z"), np.arange(top_count))

    def test_rigid_fall_and_rotation_are_not_deformation(self):
        p = np.random.default_rng(0).normal(size=(100, 3))
        rotation = np.array([[0, 1, 0], [-1, 0, 0], [0, 0, 1]])
        self.assertLess(rigid_aligned_rms(p, p @ rotation + [0, 0, -1]), 1e-12)
        self.assertGreater(rigid_aligned_rms(p, p * [1, 1, .8]), .05)

    def test_static_or_penetrating_states_do_not_pass_probe(self):
        times = np.arange(121) / 10
        points = np.array([[0, 0, .1], [1, 0, .1], [0, 1, .1]])
        states = np.broadcast_to(points, (121, 3, 3)).copy()
        speed = np.zeros((120, 3, 3))
        result = summarize(times, states, speed, 12)
        self.assertFalse(result["deformation_pass"])
        self.assertFalse(result["gravity_pass"])
        states[-1, 0, 2] = -.02
        self.assertFalse(summarize(times, states, speed, 12)["sampled_contact_pass"])

    def test_contact_uses_collision_surface_not_exterior_fem_grid_nodes(self):
        times = np.arange(121) / 10
        simulation = np.zeros((121, 4, 3))
        simulation[:, :, 2] = -.02
        collision = simulation.copy()
        collision[:, :, 2] = .001
        result = summarize(times, simulation, np.zeros((120, 4, 3)), 12, contact_states=collision)
        self.assertTrue(result["sampled_contact_pass"])
        collision[-1, 0, 2] = -.01
        result = summarize(times, simulation, np.zeros((120, 4, 3)), 12, contact_states=collision)
        self.assertFalse(result["sampled_contact_pass"])

    def test_tetrahedral_volume_detects_compression_and_inversion(self):
        points = np.array([[0., 0., 0.], [1, 0, 0], [0, 1, 0], [0, 0, 1]])
        cells = np.array([[0, 1, 2, 3]])
        self.assertAlmostEqual(tetrahedral_volumes(points, cells)[0], 1 / 6)
        self.assertAlmostEqual(tetrahedral_volumes(points * [1, 1, .8], cells)[0], .8 / 6)
        self.assertLess(tetrahedral_volumes(points * [1, 1, -1], cells)[0], 0)

    def test_fallen_or_tipped_load_cannot_count_as_sustained_compression(self):
        self.assertTrue(load_is_retained([0, 0, .15, 0, 0, 0, 1]))
        self.assertFalse(load_is_retained([0, 0, .025, 0, 0, 0, 1]))
        self.assertFalse(load_is_retained([.3, 0, .15, 0, 0, 0, 1]))
        self.assertFalse(load_is_retained([0, 0, .15, 2 ** -.5, 0, 0, 2 ** -.5]))

    def test_load_contact_is_measured_against_the_visible_surface(self):
        surface = np.array([[0., 0, .1], [.01, .01, .09]])
        self.assertAlmostEqual(load_skin_gap(surface, [0, 0, .122, 0, 0, 0, 1]), .002)
        self.assertGreater(load_skin_gap(surface, [0, 0, .15, 0, 0, 0, 1]), .006)
        self.assertLess(load_skin_gap(surface, [0, 0, .1, 0, 0, 0, 1]), -.003)
        self.assertIsNone(load_skin_gap(surface, [1, 1, .122, 0, 0, 0, 1]))


if __name__ == "__main__":
    unittest.main()
