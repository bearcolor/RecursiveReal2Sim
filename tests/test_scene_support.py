import itertools
import unittest
import numpy as np
from ply_scene_reconstructor.check_scene_support import check, directional_gap


def box(name, low, high):
    return {'id':name,'prim_path':'/World/'+name,'pieces':[{'id':name+'/shape','vertices_world_m':list(itertools.product(*zip(low,high)))}]}

def run(objects,entries):
    return check({'units':'meters','up_axis':'Z','objects':objects,'coverage_issues':[]}, {'objects':entries})

def foundation():return {'id':'floor','kind':'architecture','reason':'Static structural floor'}
def prop(name,support='floor'):return {'id':name,'kind':'resting','support_id':support,'normal':[0,0,1]}

class SupportTests(unittest.TestCase):
    def test_oblique_projected_gap_with_overlapping_axis_bounds(self):
        # Two diagonal prisms have overlapping X/Y bounds but no shared vertical line.
        xy = np.array([[0, 0], [1, 1], [1.01, .99], [.01, -.01]])
        a = np.array([[x, y, z] for x, y in xy for z in [.2, .3]])
        b = a + [-.03, .03, -.2]
        self.assertTrue(np.all(np.minimum(a.max(0), b.max(0))[:2] > np.maximum(a.min(0), b.min(0))[:2]))
        self.assertIsNone(directional_gap({'vertices': a}, {'vertices': b}, [0, 0, 1]))
    def test_floating_prop_fails_and_reports_gap(self):
        r=run([box('floor',[-1,-1,-.1],[1,1,0]),box('cup',[0,0,.02],[.1,.1,.12])],[foundation(),prop('cup')])
        self.assertFalse(r['geometric_contact_pass'])
        self.assertAlmostEqual(r['objects'][1]['nearest_directional_gap']['gap_m'],.02)
    def test_supported_stack_and_visual_review_pending(self):
        r=run([box('floor',[-1,-1,-.1],[1,1,0]),box('table',[0,0,0],[.5,.5,.5]),box('cup',[.1,.1,.5],[.2,.2,.6])],[foundation(),prop('table'),prop('cup','table')])
        self.assertTrue(r['geometric_contact_pass']);self.assertTrue(r['objects'][2]['anchored_support_chain']);self.assertFalse(r['support_audit_pass'])
    def test_hollow_container_does_not_fill_air_gap(self):
        cup=box('cup',[-.1,-.1,0],[.1,.1,.01])
        for i,(low,high) in enumerate([([-.1,-.1,.01],[-.09,.1,.2]),([.09,-.1,.01],[.1,.1,.2])]):
            p=box('part'+str(i),low,high)['pieces'][0];cup['pieces'].append(p)
        r=run([box('floor',[-1,-1,-.1],[1,1,0]),cup,box('brush',[-.01,-.01,.08],[.01,.01,.3])],[foundation(),prop('cup'),prop('brush','cup')])
        self.assertFalse(r['objects'][2]['geometric_contact']);self.assertAlmostEqual(r['objects'][2]['nearest_directional_gap']['gap_m'],.07)
    def test_wall_contact_without_attachment_fails(self):
        r=run([box('floor',[-1,-1,-.1],[1,1,0]),box('cabinet',[0,0,.2],[.2,.2,.4])],[foundation(),dict(id='cabinet',kind='mounted',support_id='floor',normal=[0,0,1])])
        self.assertFalse(r['objects'][1]['attachment_valid']);self.assertFalse(r['support_audit_pass'])
    def test_no_projection_overlap_is_not_support(self):
        r=run([box('floor',[-1,-1,-.1],[1,1,0]),box('cup',[2,2,0],[2.1,2.1,.2])],[foundation(),prop('cup')])
        self.assertFalse(r['objects'][1]['geometric_contact']);self.assertIsNone(r['objects'][1]['nearest_directional_gap'])
    def test_usd_world_lock_is_not_a_mount_but_named_joint_is(self):
        import tempfile
        from pathlib import Path
        from pxr import Usd, UsdGeom, UsdPhysics, Gf
        from ply_scene_reconstructor.check_scene_support import attachments_from_usd
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'scene.usda';stage=Usd.Stage.CreateNew(str(path))
            UsdGeom.SetStageMetersPerUnit(stage,1);UsdGeom.SetStageUpAxis(stage,'Z')
            wall=UsdGeom.Xform.Define(stage,'/World/wall/body').GetPrim()
            cabinet=UsdGeom.Xform.Define(stage,'/World/cabinet/body').GetPrim()
            for prim in [wall,cabinet]:UsdPhysics.RigidBodyAPI.Apply(prim)
            joint=UsdPhysics.FixedJoint.Define(stage,'/World/cabinet/mount')
            joint.CreateBody1Rel().SetTargets([cabinet.GetPath()])
            for i in [0,1]:
                joint.GetPrim().CreateAttribute(f'physics:localPos{i}',__import__('pxr').Sdf.ValueTypeNames.Point3f).Set(Gf.Vec3f(0))
                joint.GetPrim().CreateAttribute(f'physics:localRot{i}',__import__('pxr').Sdf.ValueTypeNames.Quatf).Set(Gf.Quatf(1))
            stage.GetRootLayer().Save()
            objects=[dict(id=x,prim_path='/World/'+x) for x in ['wall','cabinet']]
            self.assertEqual(attachments_from_usd(path,objects,.003),[])
            joint.CreateBody0Rel().SetTargets([wall.GetPath()]);stage.GetRootLayer().Save()
            self.assertTrue(attachments_from_usd(path,objects,.003)[0]['valid'])
            joint.GetLocalPos0Attr().Set(Gf.Vec3f(.02,0,0));stage.GetRootLayer().Save()
            self.assertFalse(attachments_from_usd(path,objects,.003)[0]['valid'])

    def test_missing_object_contract_fails_coverage(self):
        r=run([box('floor',[-1,-1,-.1],[1,1,0]),box('cup',[0,0,0],[.1,.1,.2])],[foundation()])
        self.assertEqual(r['missing_contract_ids'],['cup']);self.assertFalse(r['geometric_contact_pass'])

if __name__=='__main__':unittest.main()
