"""An independently authored door must keep its world geometry and coincident hinge frames after conversion."""

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import numpy as np
from pxr import Gf, Sdf, Usd, UsdGeom, UsdPhysics, UsdShade

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/"skills/reconstruct-ply-scene/scripts"))
from simready import convert


class FurnitureAuthoringTests(unittest.TestCase):
    def test_offset_links_retain_geometry_and_hinge_frames(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            donor = folder/"donor.usda"
            stage = Usd.Stage.CreateNew(str(donor))
            material = UsdShade.Material.Define(stage, "/material")
            shader = UsdShade.Shader.Define(stage, "/material/Shader")
            shader.CreateIdAttr("UsdPreviewSurface")
            shader.CreateOutput("surface", Sdf.ValueTypeNames.Token)
            material.CreateSurfaceOutput().ConnectToSource(shader.ConnectableAPI(), "surface")
            stage.GetRootLayer().Save()
            vertices = np.array([[x,y,z] for x in [0,1] for y in [0,1] for z in [0,1]], dtype=float)
            faces = [[0,2,6,4], [1,5,7,3], [0,4,5,1], [2,3,7,6], [0,1,3,2], [4,6,7,5]]
            parts = []
            for name, origin in [("base_link", [2,0,0]), ("door", [3,0,0])]:
                parts.append({"name": name, "link": name, "link_origin": origin, "vertices": (vertices+origin).tolist(),
                              "faces": faces, "material": "native", "collision": True})
            (folder/"geometry.json").write_text(json.dumps(parts))
            (folder/"joints.json").write_text(json.dumps([{"name": "hinge", "body0": "base_link", "body1": "door",
                "origin": [3,0,0], "axis": "Z", "type": "revolute", "limits": [-90,0]}]))
            materials = {"native": {"source_usd": str(donor), "source_material": "/material", "diffuse_tint": [1,1,1],
                                     "albedo_add": 0, "uv_patch_center": [.5,.5], "uv_patch_half_extent": [.4,.4]}}
            (folder/"materials.json").write_text(json.dumps(materials))
            subprocess.run([sys.executable, str(ROOT/"examples/collection-site-1/rebuild/author_furniture.py"),
                            "--model", str(folder), "--materials", str(folder/"materials.json")], check=True)
            spec = {"id": "fixture", "category": "cabinet", "role": "fixed", "mass_kg": 10,
                    "required_movable_joints": 1, "static_friction": .6, "dynamic_friction": .5, "restitution": .05,
                    "collision_strategy": "existing", "preserve_cavities": True}
            report = convert(folder/"asset.usd", folder/"ready.usd", spec)
            self.assertTrue(report["simready_pass"], report["issues"])
            stage = Usd.Stage.Open(str(folder/"ready.usd"))
            joint = UsdPhysics.RevoluteJoint(stage.GetPrimAtPath("/furniture/joints/hinge"))
            cache = UsdGeom.XformCache()
            for body, local in [(joint.GetBody0Rel(), joint.GetLocalPos0Attr()), (joint.GetBody1Rel(), joint.GetLocalPos1Attr())]:
                transform = cache.GetLocalToWorldTransform(stage.GetPrimAtPath(body.GetTargets()[0]))
                np.testing.assert_allclose(transform.Transform(Gf.Vec3d(local.Get())), [3,0,0])
            visual = UsdGeom.Mesh(stage.GetPrimAtPath("/furniture/door/visuals/door"))
            transform = cache.GetLocalToWorldTransform(visual.GetPrim())
            actual = [transform.Transform(Gf.Vec3d(point)) for point in visual.GetPointsAttr().Get()]
            np.testing.assert_allclose(actual, vertices+[3,0,0])
            self.assertEqual(joint.GetLowerLimitAttr().Get(), -90)
            self.assertFalse(UsdPhysics.RigidBodyAPI(stage.GetPrimAtPath("/furniture/door")).GetKinematicEnabledAttr().Get())


if __name__ == "__main__":
    unittest.main()
