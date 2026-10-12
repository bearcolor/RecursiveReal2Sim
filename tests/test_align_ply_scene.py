"""Validate rigid frame normalization, Gaussian appearance, camera projection and raw-input preservation."""

from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest

import numpy as np
from plyfile import PlyData, PlyElement
from scipy.spatial.transform import Rotation

from ply_scene_reconstructor import align_ply_scene as alignment


class AlignmentTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.rotation = Rotation.from_euler('xyz', [6, -4, 23], degrees=True).as_matrix()
        self.translation = np.array([2., -1., .8])

    def write_ply(self, points, gaussian_degree=None):
        dtype = [(key, 'f4') for key in ('x','y','z','nx','ny','nz')] + [('red','u1'), ('label','i4')]
        if gaussian_degree is not None:
            dtype += [(key, 'f4') for key in ['opacity', *(f'f_dc_{i}' for i in range(3)),
                      *(f'scale_{i}' for i in range(3)), *(f'rot_{i}' for i in range(4)),
                      *(f'f_rest_{i}' for i in range(3*((gaussian_degree + 1)**2 - 1)))]]
        vertices = np.zeros(len(points), dtype=dtype)
        for i,key in enumerate('xyz'):
            vertices[key] = points[:,i]
        vertices['nz'] = 1
        vertices['red'] = np.arange(len(points)) % 255
        vertices['label'] = np.arange(len(points))
        if gaussian_degree is not None:
            rng = np.random.default_rng(25)
            quats = Rotation.random(len(points), random_state=rng).as_quat()[:,[3,0,1,2]]
            for i in range(4):
                vertices[f'rot_{i}'] = quats[:,i]
            for i in range(3):
                vertices[f'scale_{i}'] = np.log(.03 + .01*i)
                vertices[f'f_dc_{i}'] = .1 + .05*i
            vertices['opacity'] = 2
            for i in range(3*((gaussian_degree + 1)**2-1)):
                vertices[f'f_rest_{i}'] = rng.normal(0,.2,len(points))
        faces = np.array([([0,1,2],)],dtype=[('vertex_indices','i4',(3,))])
        path = self.root / 'source.ply'
        PlyData([PlyElement.describe(vertices,'vertex'),PlyElement.describe(faces,'face')], text=False,
                comments=['preserve source labels and vertex order']).write(path)
        return path

    def room(self):
        x,y = np.meshgrid(np.arange(0,4.001,.05), np.arange(0,3.001,.05))
        floor = np.column_stack([x.ravel(),y.ravel(),np.zeros(x.size)])
        ceiling = floor + [0,0,2.5]
        u,z = np.meshgrid(np.arange(0,4.001,.05),np.arange(0,2.501,.05))
        v,zv = np.meshgrid(np.arange(0,3.001,.05),np.arange(0,2.501,.05))
        walls = [np.column_stack([u.ravel(),np.full(u.size,side),z.ravel()]) for side in (0,3)]
        walls += [np.column_stack([np.full(v.size,side),v.ravel(),zv.ravel()]) for side in (0,4)]
        canonical = np.concatenate([floor,ceiling,*walls])
        source = self.write_ply(canonical @ self.rotation.T + self.translation)
        floor_point = np.array([2.,1.5,0.]) @ self.rotation.T + self.translation
        query = {'ply':source.name,'frame':{'units':'meters','scale_evidence':'synthetic metric fixture',
                 'up_hint_source':(self.rotation @ [0,0,1]).tolist(),'floor_point_source':floor_point.tolist(),
                 'floor_point_evidence':'known synthetic floor'},'parameters':{'plane_trials':256,'seed':42}}
        path = self.root/'query.json'
        path.write_text(json.dumps(query))
        return source,path,canonical,len(floor)

    def cameras(self):
        pose = np.eye(4)
        pose[:3,3] = [1,2,-3]
        return {'units':'meters','up_axis':'Z','width':640,'height':480,'intrinsics':[[400,0,320],[0,400,240],[0,0,1]],
                'views':[{'id':'front','camera_to_world_opencv':pose.tolist(),'position':[1,2,-3],
                          'orientation_xyzw_opengl':[1,0,0,0]}]}

    def test_detect_tilt_yaw_floor_offset_and_preserve_source(self):
        source,query,canonical,n = self.room()
        original = source.read_bytes()
        report = alignment.inspect(query,self.root/'proposal.json')
        self.assertFalse(report['already_aligned'])
        T = np.array(report['source_to_aligned'])
        np.testing.assert_allclose(T[:3,:3] @ self.rotation,np.eye(3),atol=.003)
        result = alignment.apply(self.root/'proposal.json',self.root/'aligned')
        out = PlyData.read(self.root/'aligned/aligned.ply')['vertex'].data
        np.testing.assert_allclose(out['z'][:n],0,atol=.003)
        xyz = np.column_stack([out[k] for k in 'xyz'])
        np.testing.assert_allclose(xyz[1]-xyz[0],canonical[1]-canonical[0],atol=1e-5)
        self.assertEqual(source.read_bytes(),original)
        self.assertTrue(result['ply']['vertex_order_preserved'])
        self.assertTrue((self.root/'aligned/alignment.json').exists())
        with self.assertRaises(FileExistsError):
            alignment.apply(self.root/'proposal.json',self.root/'aligned')

    def test_camera_projection_and_redundant_fields_transform_together(self):
        data = self.cameras()
        T = np.eye(4);T[:3,:3]=self.rotation;T[:3,3]=self.translation
        changed = alignment.transform_cameras(data,T)
        before = np.array(data['views'][0]['camera_to_world_opencv'])
        after = np.array(changed['views'][0]['camera_to_world_opencv'])
        p = np.array([2,2,1,1.])
        np.testing.assert_allclose(np.linalg.inv(after) @ T @ p,np.linalg.inv(before) @ p,atol=1e-12)
        self.assertEqual(changed['intrinsics'],data['intrinsics'])
        np.testing.assert_allclose(changed['views'][0]['position'],after[:3,3])
        np.testing.assert_allclose(Rotation.from_quat(changed['views'][0]['orientation_xyzw_opengl']).as_matrix(),
                                   after[:3,:3] @ np.diag([1,-1,-1]),atol=1e-12)
        with self.assertRaisesRegex(ValueError,'already aligned'):
            alignment.transform_cameras(changed,T)
        invalid=deepcopy(data);invalid['views'][0]['position']=[0,0,0]
        with self.assertRaisesRegex(ValueError,'position disagrees'):
            alignment.transform_cameras(invalid,T)

    def test_training_camera_conventions_and_test_split_are_preserved_without_stale_bounds(self):
        pose=np.eye(4);pose[:3,3]=[1,2,3]
        base={'w':640,'h':480,'fl_x':400,'fl_y':400,'cx':320,'cy':240,'aabb_range':[[0,0,0],[9,9,9]],
              'frames':[{'file_path':'a.jpg','transform_matrix':pose.tolist()}],
              'test_frames':[{'file_path':'b.jpg','transform_matrix':pose.tolist(),'is_bad':True}]}
        gl=deepcopy(base)
        for split in ('frames','test_frames'):
            gl[split][0]['transform_matrix']=(pose @ np.diag([1,-1,-1,1])).tolist()
        a=alignment.transform_cameras(base,np.eye(4),'opencv')
        b=alignment.transform_cameras(gl,np.eye(4),'opengl')
        self.assertEqual(a,b)
        self.assertEqual(len(a['views']),2)
        self.assertTrue(a['views'][1]['is_bad'])
        self.assertNotIn('aabb_range',a)
        with self.assertRaisesRegex(ValueError,'explicit'):
            alignment.transform_cameras(base,np.eye(4))

    def test_rgb_normals_faces_and_labels_are_preserved_by_rigid_conversion(self):
        source=self.write_ply(np.array([[0.,0,0],[1,0,0],[0,1,0]]))
        original=PlyData.read(source)
        T=np.eye(4);T[:3,:3]=self.rotation;T[:3,3]=self.translation
        alignment.transform_ply(source,self.root/'out.ply',T)
        out=PlyData.read(self.root/'out.ply')
        for field in ('red','label'):
            np.testing.assert_array_equal(out['vertex'][field],original['vertex'][field])
        np.testing.assert_array_equal(out['face']['vertex_indices'][0],original['face']['vertex_indices'][0])
        normals=np.column_stack([out['vertex'][k] for k in ('nx','ny','nz')])
        np.testing.assert_allclose(normals,np.tile(self.rotation @ [0,0,1],(3,1)),atol=1e-7)
        self.assertEqual(out.comments,original.comments)

    def test_gaussian_covariance_and_directional_radiance_are_invariant_through_degree_four(self):
        rng=np.random.default_rng(60)
        directions=rng.normal(size=(150,3));directions/=np.linalg.norm(directions,axis=1,keepdims=True)
        for degree in range(5):
            with self.subTest(degree=degree):
                source=self.write_ply(rng.normal(size=(3,3)),degree)
                before=PlyData.read(source)['vertex'].data.copy()
                T=np.eye(4);T[:3,:3]=self.rotation;T[:3,3]=self.translation
                output=self.root/f'out_{degree}.ply'
                alignment.transform_ply(source,output,T)
                after=PlyData.read(output)['vertex'].data
                for field in ['opacity',*(f'scale_{i}' for i in range(3)),*(f'f_dc_{i}' for i in range(3))]:
                    np.testing.assert_array_equal(after[field],before[field])
                covariances=[]
                radiances=[]
                for data,dirs in [(before,directions),(after,directions @ self.rotation.T)]:
                    q=np.column_stack([data[f'rot_{i}'] for i in (1,2,3,0)])
                    r=Rotation.from_quat(q).as_matrix()
                    scale=np.exp(np.column_stack([data[f'scale_{i}'] for i in range(3)]))
                    covariances.append(r[0] @ np.diag(scale[0]**2) @ r[0].T)
                    dc=np.column_stack([data[f'f_dc_{i}'] for i in range(3)])[:,:,None]
                    rest=np.column_stack([data[f'f_rest_{i}'] for i in range(3*((degree+1)**2-1))]).reshape(3,3,-1) if degree else np.empty((3,3,0))
                    coeff=np.concatenate([dc,rest],axis=2)
                    radiances.append(np.einsum('dk,nck->ndc',alignment.sh_basis(dirs,degree),coeff))
                np.testing.assert_allclose(covariances[1],self.rotation @ covariances[0] @ self.rotation.T,atol=1e-9)
                np.testing.assert_allclose(radiances[0],radiances[1],atol=1e-7)

    def test_sh_basis_has_standard_gaussian_signs_and_channel_order(self):
        directions=np.array([[1.,0,0],[0,1,0],[0,0,1]])
        basis=alignment.sh_basis(directions,2)
        c=np.sqrt(3/(4*np.pi))
        np.testing.assert_allclose(basis[:,1:4],[[0,0,-c],[-c,0,0],[0,c,0]],atol=1e-15)
        np.testing.assert_allclose(basis[:,6],[-.31539156525252005,-.31539156525252005,.6307831305050401],atol=1e-15)

    def test_missing_floor_evidence_and_unsupported_scale_fail(self):
        _,query,_,_=self.room()
        data=json.loads(query.read_text());data['frame']['floor_point_source']=[100,100,100]
        query.write_text(json.dumps(data))
        with self.assertRaisesRegex(ValueError,'No supported floor'):
            alignment.inspect(query,self.root/'missing.json')
        data['frame']['units']='unknown';query.write_text(json.dumps(data))
        with self.assertRaisesRegex(ValueError,'metric scale'):
            alignment.inspect(query,self.root/'units.json')

    def test_reflections_and_scaling_are_rejected(self):
        source=self.write_ply(np.array([[0.,0,0],[1,0,0],[0,1,0]]))
        for value in (-1,2):
            T=np.eye(4);T[0,0]=value
            with self.assertRaisesRegex(ValueError,'proper rotation'):
                alignment.transform_ply(source,self.root/'bad.ply',T)
        self.assertFalse((self.root/'bad.ply').exists())

    def test_old_camera_sampling_is_provenance_only(self):
        data=self.cameras();data['sampling']={'floor_z':.9,'free_space_map':'old.png'}
        result=alignment.transform_cameras(data,np.eye(4))
        self.assertNotIn('sampling',result)
        self.assertEqual(result['source_sampling_provenance'],data['sampling'])

    def test_already_aligned_room_is_recognized_without_rewriting_source(self):
        self.rotation=np.eye(3);self.translation=np.zeros(3)
        source,query,_,_=self.room()
        original=source.read_bytes()
        report=alignment.inspect(query,self.root/'proposal.json')
        self.assertTrue(report['already_aligned'])
        self.assertEqual(source.read_bytes(),original)

    def test_floor_without_walls_does_not_invent_a_heading(self):
        _,query,canonical,n=self.room()
        self.write_ply(canonical[:n] @ self.rotation.T + self.translation)
        with self.assertRaisesRegex(ValueError,'No supported wall'):
            alignment.inspect(query,self.root/'no_walls.json')

    def test_incomplete_sh_band_is_rejected_without_an_output(self):
        source=self.write_ply(np.array([[0.,0,0],[1,0,0],[0,1,0]]),1)
        data=PlyData.read(source)['vertex'].data
        fields=[key for key in data.dtype.names if key!='f_rest_8']
        partial=np.zeros(len(data),dtype=[(key,data.dtype[key]) for key in fields])
        for key in fields:
            partial[key]=data[key]
        PlyData([PlyElement.describe(partial,'vertex')]).write(source)
        with self.assertRaisesRegex(ValueError,'complete 3DGS SH bands'):
            alignment.transform_ply(source,self.root/'bad.ply',np.eye(4))
        self.assertFalse((self.root/'bad.ply').exists())

    def test_apply_binds_source_query_and_transforms_all_camera_inputs(self):
        source,query,_,_=self.room()
        camera=self.root/'cameras.json';camera.write_text(json.dumps(self.cameras()))
        data=json.loads(query.read_text());data['cameras']=[{'path':camera.name}];query.write_text(json.dumps(data))
        report=alignment.inspect(query,self.root/'proposal.json')
        result=alignment.apply(self.root/'proposal.json',self.root/'applied')
        self.assertEqual(len(result['cameras']),1)
        self.assertTrue((self.root/'applied/cameras_000.json').exists())
        source.write_bytes(source.read_bytes()+b'changed')
        with self.assertRaisesRegex(ValueError,'Source PLY changed'):
            alignment.apply(self.root/'proposal.json',self.root/'stale')
        self.assertFalse((self.root/'stale').exists())


if __name__=='__main__':
    unittest.main()
