"""Capture actual physics readback and live bound surfaces without advancing physics."""
import json
import numpy as np
from PIL import Image
from pxr import Gf,UsdGeom
import omni.replicator.core as rep
import omni.kit.app

class LiveRender:
    def __init__(self,stage,interface,cameras,settings,package):
        from omni.physxfabric import get_physx_fabric_interface
        self.fabric=get_physx_fabric_interface()
        self.interface=interface;self.stage=stage;self.cameras=json.loads(cameras.read_text())
        for key,val in json.loads((package/'scene_package.json').read_text()).get('render_settings',{}).items():settings.set(key,val)
        self.cam=UsdGeom.Camera.Define(stage,'/World/bed_cloth_review_camera')
        self.t=self.cam.AddTranslateOp();self.q=self.cam.AddOrientOp();self.cam.GetFocalLengthAttr().Set(50)
        self.cam.GetClippingRangeAttr().Set(Gf.Vec2f(.05,100))
        w,h=self.cameras['width'],self.cameras['height'];k=np.asarray(self.cameras['intrinsics'])
        self.cam.GetHorizontalApertureAttr().Set(w*50/k[0,0]);self.cam.GetVerticalApertureAttr().Set(h*50/k[1,1])
        self.product=rep.create.render_product(self.cam.GetPath(),(w,h));self.rgb=rep.AnnotatorRegistry.get_annotator('rgb');self.rgb.attach([self.product.path])
        self.move(self.cameras['views'][0])
        self.count=0
    def move(self,view):
        q=view['orientation_xyzw_opengl'];self.t.Set(Gf.Vec3d(*view['position']));self.q.Set(Gf.Quatf(q[3],*q[:3]))
    def capture(self,folder,t,steps,readback=True,warmup=None):
        before=steps[0]
        if readback:self.fabric.force_update(1/120,t)
        for _ in range(warmup if warmup is not None else (4 if self.count else 40)):rep.orchestrator.step(delta_time=0,rt_subframes=1,pause_timeline=False)
        assert steps[0]==before,('Renderer advanced physics',before,steps[0])
        a=self.rgb.get_data()[:,:,:3];assert a.dtype==np.uint8 and np.std(a)>3
        if folder is not None:
            folder.mkdir(exist_ok=True);name=f'frame_{self.count:05d}.png';Image.fromarray(a).save(folder/name)
            with (folder/'frames.jsonl').open('a')as f:f.write(json.dumps({'frame':name,'seconds':t,'physics_steps':before})+'\n')
        self.count+=1
