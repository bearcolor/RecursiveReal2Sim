"""Audit native solver poses against the actual Fabric hierarchy after capture.

This helper only reads the solver and renderer. It never writes body poses,
velocities, forces or sleeping state.
"""
import numpy as np
from pxr import UsdPhysics,Gf
import usdrt,omni.usd
class RigidRenderGuard:
 def __init__(self,stage,tensor):
  self.paths=[str(p.GetPath())for p in stage.Traverse()if p.HasAPI(UsdPhysics.RigidBodyAPI)and UsdPhysics.RigidBodyAPI(p).GetRigidBodyEnabledAttr().Get()is not False]
  self.view=tensor.create_rigid_body_view(self.paths);assert self.view.count==len(self.paths)
  self.rt=usdrt.Usd.Stage.Attach(omni.usd.get_context().get_stage_id())
 def state(self):
  return {'transforms':self.view.get_transforms().detach().cpu().numpy().copy(),'velocities':self.view.get_velocities().detach().cpu().numpy().copy()}
 def compare(self,before,after):
  return {key:float(np.max(np.abs(before[key]-after[key])))for key in before}
 def audit(self):
  poses=self.state()['transforms'];rows=[]
  for path,pose in zip(self.paths,poses):
   xf=usdrt.Rt.Xformable(self.rt.GetPrimAtPath(path));a=xf.GetFabricHierarchyWorldMatrixAttr();assert a,path;matrix=np.array(a.Get());q=Gf.Matrix4d(matrix.tolist()).RemoveScaleShear().ExtractRotationQuat();native=np.array(pose[3:],dtype=float);render=np.array([*q.GetImaginary(),q.GetReal()]);angle=float(np.degrees(2*np.arccos(np.clip(abs(native@render)/(np.linalg.norm(native)*np.linalg.norm(render)),0,1))));position=float(np.linalg.norm(matrix[3,:3]-pose[:3]));rows.append({'path':path,'position_error_m':position,'rotation_error_deg':angle,'pass':bool(position<=1e-5 and angle<=.01)})
  return {'scope':'Native rigid body frames versus rendered Fabric hierarchy','max_position_error_m':max(r['position_error_m']for r in rows),'max_rotation_error_deg':max(r['rotation_error_deg']for r in rows),'position_tolerance_m':1e-5,'rotation_tolerance_deg':.01,'bodies':rows,'pass':all(r['pass']for r in rows)}
 def close(self):self.view=None;self.rt=None
