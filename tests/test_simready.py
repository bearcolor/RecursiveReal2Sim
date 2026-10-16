"""Asset admission must reject incomplete physics, missing joints and stale conversions."""

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import numpy as np
from pxr import Gf, Sdf, Usd, UsdGeom, UsdPhysics, UsdShade

from ply_scene_reconstructor.admit_scene import preflight
from ply_scene_reconstructor.procurement import build
from ply_scene_reconstructor.simready import check, convert, require_ready


def cube(stage, path):
    mesh = UsdGeom.Mesh.Define(stage, path)
    mesh.CreatePointsAttr([(-.5,-.5,-.5), (.5,-.5,-.5), (.5,.5,-.5), (-.5,.5,-.5),
                          (-.5,-.5,.5), (.5,-.5,.5), (.5,.5,.5), (-.5,.5,.5)])
    mesh.CreateFaceVertexCountsAttr([4]*6)
    mesh.CreateFaceVertexIndicesAttr([0,3,2,1, 4,5,6,7, 0,1,5,4, 3,7,6,2, 0,4,7,3, 1,2,6,5])
    material = UsdShade.Material.Define(stage, "/asset/Looks/test")
    shader = UsdShade.Shader.Define(stage, "/asset/Looks/test/Shader")
    shader.CreateIdAttr("UsdPreviewSurface")
    shader.CreateOutput("surface", Sdf.ValueTypeNames.Token)
    material.CreateSurfaceOutput().ConnectToSource(shader.ConnectableAPI(), "surface")
    UsdShade.MaterialBindingAPI.Apply(mesh.GetPrim()).Bind(material)
    return mesh


class SimReadyTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)
        self.source = self.folder/"source.usda"
        stage = Usd.Stage.CreateNew(str(self.source))
        root = UsdGeom.Xform.Define(stage, "/asset")
        stage.SetDefaultPrim(root.GetPrim())
        UsdGeom.SetStageUpAxis(stage, "Z")
        UsdGeom.SetStageMetersPerUnit(stage, 1)
        cube(stage, "/asset/mesh")
        stage.GetRootLayer().Save()
        self.spec = {"id": "prop", "category": "test_prop", "role": "dynamic", "required_movable_joints": 0,
                     "mass_kg": 12, "static_friction": .6, "dynamic_friction": .4, "restitution": .1,
                     "collision_strategy": "convexHull", "estimates": {"mass": "12 kg test solid cube"}}

    def prepared(self):
        ready = self.folder/"ready.usda"
        report = convert(self.source, ready, self.spec)
        self.assertTrue(report["simready_pass"], report["issues"])
        spec_path, report_path = self.folder/"spec.json", self.folder/"report.json"
        spec_path.write_text(json.dumps(self.spec))
        report_path.write_text(json.dumps(report))
        return ready, spec_path, report_path

    def test_missing_physics_converts_and_admits_exact_asset(self):
        before = check(self.source, self.spec)
        self.assertFalse(before["simready_pass"])
        self.assertIn("collision_missing", {item["code"] for item in before["issues"]})
        ready, spec, report = self.prepared()
        self.assertTrue(require_ready(ready, spec, report)["simready_pass"])
        stage = Usd.Stage.Open(str(ready))
        mass = UsdPhysics.MassAPI(stage.GetDefaultPrim())
        self.assertEqual(mass.GetMassAttr().Get(), 12)
        np.testing.assert_allclose(mass.GetDiagonalInertiaAttr().Get(), [2,2,2])
        np.testing.assert_allclose(mass.GetCenterOfMassAttr().Get(), [0,0,0])
        raw = Usd.Stage.Open(str(self.source))
        self.assertFalse(raw.GetDefaultPrim().HasAPI(UsdPhysics.RigidBodyAPI))

    def test_geometry_edit_invalidates_saved_report(self):
        ready, spec, report = self.prepared()
        stage = Usd.Stage.Open(str(ready))
        UsdGeom.Xformable(stage.GetDefaultPrim()).AddTranslateOp().Set(Gf.Vec3d(1, 0, 0))
        stage.GetRootLayer().Save()
        with self.assertRaisesRegex(ValueError, "stale"):
            require_ready(ready, spec, report)

    def test_resource_edit_and_contract_change_invalidate_report(self):
        resource = self.folder/"native_resource.bin"
        resource.write_bytes(b"first")
        stage = Usd.Stage.Open(str(self.source))
        stage.GetDefaultPrim().CreateAttribute("test:resources", Sdf.ValueTypeNames.AssetArray).Set([Sdf.AssetPath(str(resource))])
        stage.GetRootLayer().Save()
        ready, spec, report = self.prepared()
        resource.write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "stale"):
            require_ready(ready, spec, report)
        resource.write_bytes(b"first")
        changed = dict(self.spec, required_movable_joints=1)
        spec.write_text(json.dumps(changed))
        with self.assertRaisesRegex(ValueError, "rejected"):
            require_ready(ready, spec, report)

    def test_cabinet_cannot_pass_without_required_joints(self):
        self.spec["required_movable_joints"] = 2
        report = convert(self.source, self.folder/"ready.usda", self.spec)
        self.assertFalse(report["simready_pass"])
        self.assertIn("articulation_missing", {item["code"] for item in report["issues"]})
        self.assertFalse(report["conversion"]["articulation_created"])

    def test_nonarticulated_native_root_can_be_fixed(self):
        stage = Usd.Stage.Open(str(self.source))
        root = stage.GetDefaultPrim()
        UsdPhysics.RigidBodyAPI.Apply(root)
        UsdPhysics.ArticulationRootAPI.Apply(root)
        stage.GetRootLayer().Save()
        self.spec["role"] = "fixed"
        ready, _, _ = self.prepared()
        result = Usd.Stage.Open(str(ready))
        self.assertFalse(result.GetDefaultPrim().HasAPI(UsdPhysics.ArticulationRootAPI))
        self.assertTrue(UsdPhysics.RigidBodyAPI(result.GetDefaultPrim()).GetKinematicEnabledAttr().Get())

    def test_existing_hinge_geometry_and_runtime_state_schema(self):
        stage = Usd.Stage.Open(str(self.source))
        stage.RemovePrim("/asset/mesh")
        for name in ["base", "door"]:
            link = UsdGeom.Xform.Define(stage, "/asset/"+name)
            UsdPhysics.RigidBodyAPI.Apply(link.GetPrim())
            shape = cube(stage, str(link.GetPath())+"/mesh")
            UsdPhysics.CollisionAPI.Apply(shape.GetPrim())
            UsdPhysics.MeshCollisionAPI.Apply(shape.GetPrim()).CreateApproximationAttr("convexHull")
        joint = UsdPhysics.RevoluteJoint.Define(stage, "/asset/hinge")
        joint.CreateBody0Rel().SetTargets(["/asset/base"])
        joint.CreateBody1Rel().SetTargets(["/asset/door"])
        joint.CreateAxisAttr("Z")
        joint.CreateLowerLimitAttr(0)
        joint.CreateUpperLimitAttr(110)
        UsdPhysics.DriveAPI.Apply(joint.GetPrim(), "angular").CreateMaxForceAttr(6)
        stage.GetRootLayer().Save()
        self.spec.update(required_movable_joints=1, collision_strategy="existing", role="fixed")
        ready, _, _ = self.prepared()
        result = Usd.Stage.Open(str(ready))
        hinge = UsdPhysics.RevoluteJoint(result.GetPrimAtPath("/asset/hinge"))
        self.assertEqual(hinge.GetUpperLimitAttr().Get(), 110)
        self.assertEqual(UsdPhysics.DriveAPI(hinge.GetPrim(), "angular").GetMaxForceAttr().Get(), 6)
        self.assertEqual(hinge.GetBody1Rel().GetTargets(), [Sdf.Path("/asset/door")])
        self.assertFalse(UsdPhysics.RigidBodyAPI(result.GetPrimAtPath("/asset/door")).GetKinematicEnabledAttr().Get())
        np.testing.assert_equal(UsdGeom.Mesh(result.GetPrimAtPath("/asset/door/mesh")).GetPointsAttr().Get(),
                                UsdGeom.Mesh(stage.GetPrimAtPath("/asset/door/mesh")).GetPointsAttr().Get())
        prim = hinge.GetPrim()
        prim.CreateAttribute("state:angular:physics:position", Sdf.ValueTypeNames.Float, custom=False).Set(45)
        prim.AddAppliedSchema("PhysxJointStateAPI:angular")
        result.GetRootLayer().Save()
        self.assertIn("joint_state_schema", {item["code"] for item in check(ready, self.spec)["issues"]})
        prim.RemoveAppliedSchema("PhysxJointStateAPI:angular")
        prim.AddAppliedSchema("PhysicsJointStateAPI:angular")
        result.GetRootLayer().Save()
        self.assertTrue(check(ready, self.spec)["simready_pass"])

    def test_missing_surface_and_unresolved_dependency_fail(self):
        stage = Usd.Stage.Open(str(self.source))
        stage.GetPrimAtPath("/asset/mesh").RemoveProperty("material:binding")
        stage.GetDefaultPrim().CreateAttribute("test:file", Sdf.ValueTypeNames.Asset).Set(Sdf.AssetPath("./missing.png"))
        stage.GetRootLayer().Save()
        report = convert(self.source, self.folder/"ready.usda", self.spec)
        self.assertFalse(report["simready_pass"])
        self.assertTrue({"visual_material_missing", "dependency_missing"} <= {item["code"] for item in report["issues"]})

    def test_cavity_sealing_collision_is_rejected(self):
        self.spec["preserve_cavities"] = True
        with self.assertRaisesRegex(ValueError, "seal cavities"):
            convert(self.source, self.folder/"ready.usda", self.spec)

    def test_explicit_material_donor_restores_unbound_geometry(self):
        donor = self.folder/"donor.usda"
        donor.write_bytes(self.source.read_bytes())
        stage = Usd.Stage.Open(str(self.source))
        stage.GetPrimAtPath("/asset/mesh").RemoveProperty("material:binding")
        stage.GetRootLayer().Save()
        self.spec["native_material"] = {"usd": str(donor), "prim": "/asset/Looks/test"}
        ready, _, report = self.prepared()
        result = json.loads(report.read_text())
        self.assertEqual(result["conversion"]["source"], str(self.source))
        reopened = Usd.Stage.Open(str(ready))
        material, _ = UsdShade.MaterialBindingAPI(reopened.GetPrimAtPath("/asset/mesh")).ComputeBoundMaterial()
        self.assertEqual(str(material.GetPath()), "/asset/Looks/SelectedNative")

    def test_scene_gate_requires_architecture_and_every_object(self):
        ready, spec_path, report_path = self.prepared()
        manifest = self.folder/"scene_manifest.json"
        entries = {"prop": {"usd": ready.name, "spec": spec_path.name, "report": report_path.name}}
        data = {"objects": [{"id": "prop"}], "simready": entries}
        manifest.write_text(json.dumps(data))
        with self.assertRaisesRegex(ValueError, "exactly cover"):
            preflight(manifest)
        architecture_spec = dict(self.spec, id="architecture", role="static")
        architecture = self.folder/"architecture.usda"
        report = convert(self.source, architecture, architecture_spec)
        (self.folder/"arch_spec.json").write_text(json.dumps(architecture_spec))
        (self.folder/"arch_report.json").write_text(json.dumps(report))
        entries["architecture"] = {"usd": architecture.name, "spec": "arch_spec.json", "report": "arch_report.json"}
        manifest.write_text(json.dumps(data))
        admitted = preflight(manifest)
        self.assertEqual(set(admitted), {"architecture", "prop"})
        self.assertEqual(Path(admitted["prop"]["usd"]), ready)

    def test_procurement_mapping_does_not_grant_admission(self):
        methods = ["native_search", "blender_scratch", "edit_native", "simready_conversion"]
        obj = {"id": "lamp", "category": "lamp", "measured_target_xyz_m": [.2,.2,.5], "required_movable_joints": 0,
               "sourcing_status": "needs_user_asset", "sourcing_description": "Desk lamp", "sourcing_reason": "Missing sculpted geometry",
               "paired_references": ["review/001.png"],
               "sourcing_attempts": [{"method": m, "result": "failed", "reason": "Recorded fixture failure"} for m in methods]}
        manifest = self.folder/"scene_manifest.json"
        manifest.write_text(json.dumps({"objects": [obj]}))
        output = self.folder/"procurement"
        result = build(manifest, output)
        self.assertFalse(result["items"][0]["simready_pass"])
        source = self.folder/"lamp.obj"
        source.write_text("# supplied geometry\n")
        subprocess.run([sys.executable, "-m", "ply_scene_reconstructor", "procurement", "bind", "--mapping", str(output/"procurement.json"),
                        "--id", "lamp", "--source", str(source), "--units-m", "1", "--up-axis", "Z"], check=True, capture_output=True)
        item = json.loads((output/"procurement.json").read_text())["items"][0]
        self.assertEqual(item["source_uri"], str(source))
        self.assertFalse(item["simready_pass"])
        self.assertEqual(item["status"], "supplied_pending_import_and_check")
        with self.assertRaises(FileExistsError):
            build(manifest, output)
        obj["sourcing_attempts"].pop()
        manifest.write_text(json.dumps({"objects": [obj]}))
        with self.assertRaisesRegex(ValueError, "before procurement"):
            build(manifest, self.folder/"new_procurement")


if __name__ == "__main__":
    unittest.main()
