"""Regression for Fabric pose export: PhysX must be able to write float orientations after reopening USD."""

from pathlib import Path
import sys
import unittest

import numpy as np
from pxr import Gf, Sdf, Usd, UsdGeom, UsdPhysics

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"skills/reconstruct-ply-scene/scripts"))
from export_isaac_scene import set_exported_joint_state, set_exported_pose


class PoseExportTests(unittest.TestCase):
    def test_nonzero_joint_states_survive_serialization_with_usd_units(self):
        stage = Usd.Stage.CreateInMemory()
        door = UsdPhysics.RevoluteJoint.Define(stage, "/door")
        door.CreateLowerLimitAttr(-110)
        door.CreateUpperLimitAttr(0)
        drawer = UsdPhysics.PrismaticJoint.Define(stage, "/drawer")
        drawer.CreateLowerLimitAttr(-.3)
        drawer.CreateUpperLimitAttr(0)
        door_report = set_exported_joint_state(door.GetPrim(), -np.pi / 3, .1)
        drawer_report = set_exported_joint_state(drawer.GetPrim(), -.12, .02)
        reopened = Usd.Stage.Open(stage.Flatten())
        for path, axis, position, velocity in [("/door", "angular", -60, np.degrees(.1)), ("/drawer", "linear", -.12, .02)]:
            prim = reopened.GetPrimAtPath(path)
            self.assertIn(f"PhysicsJointStateAPI:{axis}", prim.GetMetadata("apiSchemas").GetAppliedItems())
            self.assertAlmostEqual(prim.GetAttribute(f"state:{axis}:physics:position").Get(), position, places=5)
            self.assertAlmostEqual(prim.GetAttribute(f"state:{axis}:physics:velocity").Get(), velocity, places=5)
        self.assertEqual(door_report["units"], "degrees")
        self.assertAlmostEqual(door_report["settling_tolerance"], 2.2)
        self.assertEqual(drawer_report["units"], "meters")
        self.assertAlmostEqual(drawer_report["settling_tolerance"], .006)
        self.assertEqual(UsdPhysics.RevoluteJoint(reopened.GetPrimAtPath("/door")).GetLowerLimitAttr().Get(), -110)

    def test_replaces_stale_ops_preserving_link_pose_and_physics(self):
        stage = Usd.Stage.CreateInMemory()
        parent = UsdGeom.Xform.Define(stage, "/object")
        parent.AddTranslateOp().Set(Gf.Vec3d(2, 3, 4))
        link = UsdGeom.Xform.Define(stage, "/object/link")
        link.AddOrientOp(precision=UsdGeom.XformOp.PrecisionDouble).Set(Gf.Quatd(1))
        link.AddTranslateOp().Set(Gf.Vec3d(100, 100, 100))
        UsdPhysics.RigidBodyAPI.Apply(link.GetPrim())
        UsdPhysics.CollisionAPI.Apply(link.GetPrim())
        joint = UsdPhysics.RevoluteJoint.Define(stage, "/object/hinge")
        joint.CreateBody1Rel().SetTargets([link.GetPath()])
        joint.CreateUpperLimitAttr(90)
        pose = Gf.Transform()
        pose.SetTranslation(Gf.Vec3d(.2, -.5, 1.2))
        pose.SetRotation(Gf.Rotation(Gf.Vec3d(.3, .4, 1), 63))
        pose.SetScale(Gf.Vec3d(1.2))
        set_exported_pose(link.GetPrim(), pose.GetMatrix())
        reopened = Usd.Stage.Open(stage.Flatten())
        actual = UsdGeom.Xformable(reopened.GetPrimAtPath(link.GetPath())).GetLocalTransformation()
        np.testing.assert_allclose(np.asarray(actual), np.asarray(pose.GetMatrix()), atol=1e-6)
        prim = reopened.GetPrimAtPath(link.GetPath())
        self.assertEqual(prim.GetAttribute("xformOp:orient").GetTypeName(), Sdf.ValueTypeNames.Quatf)
        self.assertTrue(prim.GetAttribute("xformOp:orient").Set(Gf.Quatf(1)))
        self.assertTrue(prim.HasAPI(UsdPhysics.RigidBodyAPI))
        self.assertTrue(prim.HasAPI(UsdPhysics.CollisionAPI))
        self.assertEqual(UsdPhysics.RevoluteJoint(reopened.GetPrimAtPath(joint.GetPath())).GetUpperLimitAttr().Get(), 90)


if __name__ == "__main__":
    unittest.main()
