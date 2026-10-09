"""Exercise instance isolation, native bindings, physics preservation and persisted overrides with real USD composition."""

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from pxr import Gf, Sdf, Usd, UsdGeom, UsdPhysics, UsdShade

SCRIPTS = Path(__file__).resolve().parents[1] / "skills/reconstruct-ply-scene/scripts"
sys.path.insert(0, str(SCRIPTS))
from tune_materials import apply_overrides, inspect_materials


class MaterialTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.asset = self.root / "native.usda"
        source = Usd.Stage.CreateNew(str(self.asset))
        source.SetDefaultPrim(UsdGeom.Xform.Define(source, "/asset").GetPrim())
        material = UsdShade.Material.Define(source, "/asset/Looks/cloth")
        shader = UsdShade.Shader.Define(source, "/asset/Looks/cloth/Shader")
        shader.SetSourceAsset(Sdf.AssetPath("omnigibson_vray_mtl.mdl"), "mdl")
        shader.SetSourceAssetSubIdentifier("OmniGibsonVRayMtl", "mdl")
        shader.CreateInput("diffuse_tint", Sdf.ValueTypeNames.Color3f).Set(Gf.Vec3f(1))
        shader.CreateInput("diffuse_texture", Sdf.ValueTypeNames.Asset).Set(Sdf.AssetPath("native_fabric.png"))
        material.CreateSurfaceOutput("mdl").ConnectToSource(shader.ConnectableAPI(), "out")
        for part in ("frame", "bedding"):
            mesh = UsdGeom.Mesh.Define(source, f"/asset/{part}")
            mesh.CreatePointsAttr([Gf.Vec3f(0), Gf.Vec3f(1, 0, 0), Gf.Vec3f(0, 1, 0)])
            mesh.CreateFaceVertexCountsAttr([3])
            mesh.CreateFaceVertexIndicesAttr([0, 1, 2])
            UsdGeom.PrimvarsAPI(mesh).CreatePrimvar("st", Sdf.ValueTypeNames.TexCoord2fArray, "vertex").Set([(0, 0), (1, 0), (0, 1)])
            UsdShade.MaterialBindingAPI.Apply(mesh.GetPrim()).Bind(material)
            UsdPhysics.CollisionAPI.Apply(mesh.GetPrim())
            UsdPhysics.RigidBodyAPI.Apply(mesh.GetPrim())
        joint = UsdPhysics.RevoluteJoint.Define(source, "/asset/joint")
        joint.CreateBody0Rel().SetTargets(["/asset/frame"])
        joint.CreateBody1Rel().SetTargets(["/asset/bedding"])
        joint.CreateLowerLimitAttr(0)
        joint.CreateUpperLimitAttr(90)
        source.GetRootLayer().Save()
        self.original_bytes = self.asset.read_bytes()
        self.stage = Usd.Stage.CreateInMemory()
        self.objects = {"bed_a": "/World/bed_a", "bed_b": "/World/bed_b"}
        for path in self.objects.values():
            self.stage.DefinePrim(path).GetReferences().AddReference(str(self.asset))

    def shader(self, object_name):
        return UsdShade.Shader(self.stage.GetPrimAtPath(f"{self.objects[object_name]}/Looks/cloth/Shader"))

    def config(self, **parameters):
        return {"schema_version": 1, "overrides": [{"object": "bed_a", "material": "Looks/cloth", "parameters": parameters}]}

    def test_isolated_instance_preserves_textures_geometry_and_articulation(self):
        from inspect_articulation import inspect
        joints_before = inspect(self.stage)
        mesh = UsdGeom.Mesh(self.stage.GetPrimAtPath("/World/bed_a/bedding"))
        points = mesh.GetPointsAttr().Get()
        uv = UsdGeom.PrimvarsAPI(mesh).GetPrimvar("st").Get()
        texture = self.shader("bed_a").GetInput("diffuse_texture").Get()
        report = apply_overrides(self.stage, self.objects, self.config(diffuse_tint=[1.2, .5, .7], albedo_add=.15))
        self.assertEqual(self.shader("bed_a").GetInput("diffuse_tint").Get(), Gf.Vec3f(1.2, .5, .7))
        self.assertEqual(self.shader("bed_b").GetInput("diffuse_tint").Get(), Gf.Vec3f(1))
        self.assertIsNone(self.shader("bed_b").GetInput("albedo_add").Get())
        self.assertEqual(inspect(self.stage), joints_before)
        self.assertEqual(mesh.GetPointsAttr().Get(), points)
        self.assertEqual(UsdGeom.PrimvarsAPI(mesh).GetPrimvar("st").Get(), uv)
        self.assertEqual(self.shader("bed_a").GetInput("diffuse_texture").Get(), texture)
        self.assertEqual(self.asset.read_bytes(), self.original_bytes)
        self.assertEqual(len(report["changes"][0]["affected_geometry"]), 2)
        self.assertFalse(report["textures_changed"])

    def test_inspection_exposes_shared_slot_and_real_controls(self):
        catalog = inspect_materials(self.stage, self.objects)
        slot = catalog["objects"][0]["materials"][0]
        self.assertEqual(set(slot["consumers"]), {"frame", "bedding"})
        self.assertEqual(slot["controls"], ["albedo_add", "diffuse_tint"])
        self.assertTrue(slot["object_local"])
        self.assertFalse(slot["external_consumers"])

    def test_preflight_rejects_unsupported_controls_before_any_edits(self):
        original = self.stage.GetRootLayer().ExportToString()
        config = self.config(albedo_add=.1)
        config["overrides"].append({"object": "bed_b", "material": "Looks/cloth", "parameters": {"roughness": .5}})
        with self.assertRaisesRegex(ValueError, "Unsupported settings"):
            apply_overrides(self.stage, self.objects, config)
        self.assertEqual(self.stage.GetRootLayer().ExportToString(), original)
        for parameters in ({"emission_intensity": 5}, {"diffuse_texture": "scan.png"}, {"diffuse_tint": [-1, 1, 1]},
                           {"albedo_add": float("nan")}):
            with self.assertRaises(ValueError):
                apply_overrides(self.stage, self.objects, self.config(**parameters))

    def test_external_shared_shader_and_connected_inputs_are_rejected(self):
        material = UsdShade.Material(self.stage.GetPrimAtPath("/World/bed_a/Looks/cloth"))
        UsdShade.MaterialBindingAPI(self.stage.GetPrimAtPath("/World/bed_b/frame")).Bind(material)
        with self.assertRaisesRegex(ValueError, "shared outside"):
            apply_overrides(self.stage, self.objects, self.config(albedo_add=.1))
        UsdShade.MaterialBindingAPI(self.stage.GetPrimAtPath("/World/bed_b/frame")).Bind(
            UsdShade.Material(self.stage.GetPrimAtPath("/World/bed_b/Looks/cloth")))
        graph = UsdShade.NodeGraph.Define(self.stage, "/World/bed_a/Looks/TintGraph")
        graph.CreateOutput("tint", Sdf.ValueTypeNames.Color3f)
        self.shader("bed_a").GetInput("diffuse_tint").ConnectToSource(graph.ConnectableAPI(), "tint")
        with self.assertRaisesRegex(ValueError, "connected"):
            apply_overrides(self.stage, self.objects, self.config(diffuse_tint=[.5, .5, .5]))

    def test_omnipbr_roughness_preserves_native_map_but_explicitly_disables_its_influence(self):
        shader = self.shader("bed_a")
        shader.SetSourceAsset(Sdf.AssetPath("OmniPBR.mdl"), "mdl")
        shader.SetSourceAssetSubIdentifier("OmniPBR", "mdl")
        shader.CreateInput("reflectionroughness_texture", Sdf.ValueTypeNames.Asset).Set(Sdf.AssetPath("native_roughness.png"))
        apply_overrides(self.stage, self.objects, self.config(roughness=.65))
        self.assertAlmostEqual(shader.GetInput("reflection_roughness_constant").Get(), .65)
        self.assertEqual(shader.GetInput("reflection_roughness_texture_influence").Get(), 0)
        self.assertEqual(shader.GetInput("reflectionroughness_texture").Get().path, "native_roughness.png")
        # A native state can still update the material; tuning does not shadow it with a stronger session layer.
        shader.CreateInput("albedo_add", Sdf.ValueTypeNames.Float).Set(-.25)
        self.assertEqual(shader.GetInput("albedo_add").Get(), -.25)

    def test_instance_proxies_and_shader_sharing_through_another_material_are_rejected(self):
        other = UsdShade.Material(self.stage.GetPrimAtPath("/World/bed_b/Looks/cloth"))
        other.GetSurfaceOutput("mdl").ConnectToSource(self.shader("bed_a").ConnectableAPI(), "out")
        with self.assertRaisesRegex(ValueError, "shared outside"):
            apply_overrides(self.stage, self.objects, self.config(albedo_add=.1))
        other.GetSurfaceOutput("mdl").ConnectToSource(self.shader("bed_b").ConnectableAPI(), "out")
        self.stage.GetPrimAtPath("/World/bed_a").SetInstanceable(True)
        self.assertTrue(self.shader("bed_a").GetPrim().IsInstanceProxy())
        with self.assertRaisesRegex(ValueError, "editable object-local"):
            apply_overrides(self.stage, self.objects, self.config(albedo_add=.1))

    def test_cli_persists_reference_wrapper_and_reload_restores_baseline(self):
        config = self.root / "overrides.json"
        config.write_text(json.dumps(self.config(diffuse_tint=[.8, .4, 1.0], albedo_add=.2)))
        output = self.root / "tuned.usda"
        result = subprocess.run([sys.executable, str(SCRIPTS / "tune_materials.py"), "apply", "--usd", str(self.asset),
                                 "--object", "bed_a=/asset", "--config", str(config), "--output", str(output)],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        stage = Usd.Stage.Open(str(output))
        self.assertEqual(stage.GetDefaultPrim().GetPath(), Sdf.Path("/asset"))
        shader = UsdShade.Shader(stage.GetPrimAtPath("/asset/Looks/cloth/Shader"))
        self.assertEqual(shader.GetInput("diffuse_tint").Get(), Gf.Vec3f(.8, .4, 1))
        self.assertEqual(stage.GetRootLayer().subLayerPaths, [str(self.asset)])
        self.assertNotIn('def Mesh', output.read_text())
        self.assertEqual(self.asset.read_bytes(), self.original_bytes)
        native = Usd.Stage.Open(str(self.asset))
        self.assertEqual(UsdShade.Shader(native.GetPrimAtPath("/asset/Looks/cloth/Shader")).GetInput("diffuse_tint").Get(), Gf.Vec3f(1))


if __name__ == "__main__":
    unittest.main()
