"""One-way native rigid pose -> Fabric renderer binding.
No USD transform writes, native pose setters, kinematic flags, or force changes.
Uses the public Fabric hierarchy API, preserving authored scale and descendants.
"""
import numpy as np
from pxr import Gf,UsdGeom
from usdrt import hierarchy,Sdf,Gf as RtGf
class RigidVisualBinding:
 def __init__(self,stage,guard):
  self.guard=guard;self.rt=guard.rt
  self.hierarchy=hierarchy.IFabricHierarchy().get_fabric_hierarchy(self.rt.GetFabricId(),self.rt.GetStageIdAsStageId())
  cache=UsdGeom.XformCache();self.residual=[]
  for path in guard.paths:
   world=cache.GetLocalToWorldTransform(stage.GetPrimAtPath(path));rigid=world.RemoveScaleShear()
   self.residual.append(world*rigid.GetInverse())
 def sync(self):
  poses=self.guard.state()['transforms']
  for path,residual,pose in zip(self.guard.paths,self.residual,poses):
   p=[float(x)for x in pose];rigid=Gf.Matrix4d(1);rigid.SetRotate(Gf.Quatd(p[6],Gf.Vec3d(*p[3:6])));rigid.SetTranslateOnly(Gf.Vec3d(*p[:3]));world=residual*rigid
   self.hierarchy.set_world_xform(Sdf.Path(path),RtGf.Matrix4d(*np.array(world).ravel().tolist()))
  self.hierarchy.update_world_xforms()
 def close(self):self.hierarchy=None;self.guard=None;self.rt=None
