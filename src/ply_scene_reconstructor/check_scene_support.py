"""Audit declared support chains using collision pieces and real USD attachments (no physics stepping)."""
import argparse
import hashlib
import json
from pathlib import Path
import numpy as np
from scipy.optimize import linprog
from scipy.spatial import ConvexHull, QhullError
from .check_scene_placement import convex, convex_contact


def directional_gap(a, b, normal):
    """Minimum signed separation along normal with equal tangential coordinates; convex pieces only."""
    n = np.asarray(normal, float)
    # Construct two orthonormal tangents to the support normal.
    seed = np.eye(3)[np.argmin(abs(n))]
    u = np.cross(n, seed); u /= np.linalg.norm(u)
    v = np.cross(n, u)
    for t in (u, v):
        pa, pb = a['vertices'] @ t, b['vertices'] @ t
        if min(pa.max(), pb.max()) < max(pa.min(), pb.min()) - 1e-9:
            return None
    # Axis-aligned intervals can overlap although the projected polygons are disjoint.
    # Reject those pairs geometrically before solving a numerically fragile, infeasible LP.
    pa, pb = a['vertices'] @ np.stack([u, v], axis=1), b['vertices'] @ np.stack([u, v], axis=1)
    axes = np.r_[ConvexHull(pa).equations[:, :2], ConvexHull(pb).equations[:, :2]]
    qa, qb = pa @ axes.T, pb @ axes.T
    if np.any(np.minimum(qa.max(0), qb.max(0)) < np.maximum(qa.min(0), qb.min(0)) - 1e-9):
        return None
    ea, eb = ConvexHull(a['vertices']).equations, ConvexHull(b['vertices']).equations
    matrix = np.zeros((len(ea)+len(eb), 6))
    matrix[:len(ea), :3], matrix[len(ea):, 3:] = ea[:, :3], eb[:, :3]
    result = linprog(np.r_[n, -n], A_ub=matrix, b_ub=-np.r_[ea[:, 3], eb[:, 3]],
                     A_eq=np.array([np.r_[u, -u], np.r_[v, -v]]), b_eq=[0,0],
                     bounds=[(None, None)]*6, method='highs')
    if result.status == 2:
        return None
    if not result.success:
        raise RuntimeError(result.message)
    return dict(gap_m=float(result.fun), object_point=result.x[:3].tolist(), support_point=result.x[3:].tolist())


def attachments_from_usd(path, objects, tolerance):
    from pxr import Usd, UsdGeom, UsdPhysics
    stage = Usd.Stage.Open(str(path))
    if not stage or UsdGeom.GetStageMetersPerUnit(stage) != 1 or UsdGeom.GetStageUpAxis(stage) != 'Z':
        raise ValueError('Expected loadable metric Z-up runtime USD')
    cache = UsdGeom.XformCache()
    def owner(target):
        return next((o['id'] for o in objects if str(target).startswith(o['prim_path']+'/')), None)
    evidence=[]
    for prim in stage.Traverse():
        if not prim.IsA(UsdPhysics.FixedJoint): continue
        joint=UsdPhysics.FixedJoint(prim)
        if joint.GetJointEnabledAttr().Get() is False: continue
        targets=[joint.GetBody0Rel().GetTargets(), joint.GetBody1Rel().GetTargets()]
        if any(len(t)!=1 for t in targets): continue  # world locks are not support-specific mounts
        ids=[owner(t[0]) for t in targets]
        if None in ids or ids[0]==ids[1]: continue
        bodies=[stage.GetPrimAtPath(t[0]) for t in targets]
        rigid=[body.HasAPI(UsdPhysics.RigidBodyAPI) and UsdPhysics.RigidBodyAPI(body).GetRigidBodyEnabledAttr().Get() is not False for body in bodies]
        static=[any(p.HasAPI(UsdPhysics.CollisionAPI) and UsdPhysics.CollisionAPI(p).GetCollisionEnabledAttr().Get()
                    for p in Usd.PrimRange(body)) for body in bodies]
        if not any(rigid) or not all(r or c for r,c in zip(rigid,static)):
            continue
        frames=[]
        for i,t in enumerate(targets):
            body=stage.GetPrimAtPath(t[0]); matrix=np.asarray(cache.GetLocalToWorldTransform(body))
            pos=prim.GetAttribute(f'physics:localPos{i}').Get()
            rot=prim.GetAttribute(f'physics:localRot{i}').Get()
            if pos is None or rot is None: break
            from pxr import Gf
            local=np.asarray(Gf.Matrix4d().SetRotate(Gf.Rotation(Gf.Quatd(rot))))
            local[3,:3]=pos
            world=local@matrix
            parent_rotation=matrix[:3,:3]/np.linalg.norm(matrix[:3,:3],axis=1)[:,None]
            world[:3,:3]=local[:3,:3]@parent_rotation
            frames.append(world)
        if len(frames)!=2: continue
        gap=float(np.linalg.norm(frames[0][3,:3]-frames[1][3,:3]))
        cosine=np.clip((np.trace(frames[0][:3,:3]@frames[1][:3,:3].T)-1)/2,-1,1)
        angle=float(np.degrees(np.arccos(cosine)))
        evidence.append(dict(objects=ids,joint=str(prim.GetPath()),frame_gap_m=gap,frame_angle_deg=angle,
                             valid=gap<=tolerance and angle<=.1))
    return evidence


def check(snapshot, contract, usd=None):
    tolerance=float(contract.get('tolerance_m',.003))
    if not np.isfinite(tolerance) or tolerance<0: raise ValueError('Invalid tolerance')
    if snapshot['units']!='meters' or snapshot['up_axis']!='Z': raise ValueError('Expected metric Z-up snapshot')
    objects={o['id']:o for o in snapshot['objects']}
    entries={o['id']:o for o in contract['objects']}
    if len(entries)!=len(contract['objects']): raise ValueError('Duplicate contract IDs')
    excluded={e['id']:e['reason'] for e in contract.get('excluded',[])}
    if any(not r.strip() for r in excluded.values()) or set(entries)&set(excluded): raise ValueError('Invalid exclusions')
    unknown=(set(entries)|set(excluded))-objects.keys()
    if unknown: raise ValueError(f'Unknown IDs: {unknown}')
    missing=sorted(objects.keys()-entries.keys()-excluded.keys())
    attachments=attachments_from_usd(usd,list(objects.values()),tolerance) if usd else []
    geometry={}
    coverage=[i for i in snapshot.get('coverage_issues',[]) if i.get('object') not in excluded]
    for name in entries:
        geometry[name]=[]
        for piece in objects[name]['pieces']:
            try:
                geometry[name].append((piece,convex(piece['vertices_world_m'])))
            except QhullError:
                coverage.append(dict(object=name,piece=piece['id'],reason='degenerate_collision_piece'))
    results=[]
    for name,entry in entries.items():
        kind=entry['kind']; row=dict(id=name,kind=kind,issues=[])
        if kind=='architecture':
            if not entry.get('reason','').strip(): raise ValueError('Architecture needs anchoring evidence')
            row.update(geometric_contact=bool(geometry[name]),attachment_valid=True,reason=entry['reason'])
        elif kind in {'resting','mounted','hanging'}:
            support=entry['support_id']; n=np.asarray(entry['normal'],float)
            if support not in entries or support==name or n.shape!=(3,) or not np.isfinite(n).all() or not np.isclose(np.linalg.norm(n),1):
                raise ValueError(f'Invalid support/normal for {name}')
            if kind=='resting' and n[2]<.5: raise ValueError('Resting support normal must face upward')
            contacts=[]; nearest=None
            seed=np.eye(3)[np.argmin(abs(n))]; u=np.cross(n,seed); u/=np.linalg.norm(u)
            tangents=np.stack([u,np.cross(n,u)],axis=1)
            support_parts=geometry[support]
            projected=[b['vertices']@tangents for _,b in support_parts]
            lows=np.array([p.min(0) for p in projected]).reshape(-1,2)
            highs=np.array([p.max(0) for p in projected]).reshape(-1,2)
            for piece,a in geometry[name]:
                projected_a=a['vertices']@tangents
                candidates=np.flatnonzero(np.all(np.minimum(projected_a.max(0),highs)-np.maximum(projected_a.min(0),lows)>=-tolerance,axis=1))
                for index in candidates:
                    part,b=support_parts[index]
                    contact=convex_contact(a,b,tolerance)
                    if contact and abs(contact['signed_depth_m'])<=tolerance and (kind=='hanging' or np.dot(contact['move_first_out_direction'],n)>=.5):
                        contacts.append(dict(pieces=[piece['id'],part['id']],**contact))
                    gap=directional_gap(a,b,n)
                    # Deep overlaps are penetration evidence, not a near support surface.
                    if gap is not None and gap['gap_m']>=-tolerance and (nearest is None or gap['gap_m']<nearest['gap_m']):
                        nearest=dict(pieces=[piece['id'],part['id']],**gap)
            mount=[a for a in attachments if set(a['objects'])=={name,support}]
            row.update(support_id=support,normal=n.tolist(),geometric_contact=bool(contacts),contacts=contacts,
                       nearest_directional_gap=nearest,attachment_evidence=mount,
                       attachment_valid=kind=='resting' or any(a['valid'] for a in mount))
        else: raise ValueError(f'Unknown support kind: {kind}')
        if not geometry[name]:row['issues'].append('missing_collision_geometry')
        if not row['geometric_contact']:row['issues'].append('no_verified_contact_to_declared_support')
        if not row['attachment_valid']:row['issues'].append('missing_or_misaligned_support_attachment')
        # Explicit review may corroborate collider support; never manufacture a visual pass from an AABB.
        review=entry.get('visual_contact_review',{})
        row['visible_contact_verified']=review.get('pass') is True and bool(review.get('evidence'))
        if not row['visible_contact_verified']:row['issues'].append('visible_surface_contact_review_pending')
        results.append(row)
    byid={r['id']:r for r in results}
    def anchored(name,seen):
        if name in seen:return False
        r=byid[name]
        if not r['geometric_contact'] or not r['attachment_valid']:return False
        return r['kind']=='architecture' or anchored(r['support_id'],seen|{name})
    for row in results:
        row['anchored_support_chain']=anchored(row['id'],set())
        if not row['anchored_support_chain']:row['issues'].append('support_chain_not_anchored')
    return dict(schema_version=1,tolerance_m=tolerance,object_count=len(results),excluded=excluded,
                missing_contract_ids=missing,coverage_issues=coverage,objects=results,
                geometric_contact_pass=not missing and not coverage and all(r['geometric_contact'] for r in results),
                support_audit_pass=not missing and not coverage and all(not r['issues'] for r in results),
                full_scene_physics_pass=False,physics_stepped=False,
                limitations=['Convex proxy contact and explicit joint frames do not establish dynamic stability or contact forces.',
                             'Visible mesh contact requires separately recorded review; self-collision and articulated motion are not tested.',
                             'Structural SimReady admission, gravity settling, navigation and standalone-runtime validation remain separate.'])


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--snapshot',type=Path,required=True);p.add_argument('--contract',type=Path,required=True)
    p.add_argument('--usd',type=Path);p.add_argument('--output',type=Path,required=True)
    a=p.parse_args()
    if a.output.exists():raise FileExistsError(a.output)
    snapshot=json.loads(a.snapshot.read_text())
    export_source=a.usd.parent/'resident_source.json' if a.usd else None
    if export_source and export_source.exists() and snapshot.get('source'):
        source=json.loads(export_source.read_text())
        for key in ['session_id','revision','manifest_sha256']:
            if source.get(key)!=snapshot['source'].get(key):
                raise ValueError(f'Collision snapshot and exported USD have different {key}')
    result=check(snapshot,json.loads(a.contract.read_text()),a.usd)
    result['provenance']={k:dict(path=str(v.resolve()),sha256=hashlib.sha256(v.read_bytes()).hexdigest()) for k,v in
                          [('snapshot',a.snapshot),('contract',a.contract),('usd',a.usd),('tool',Path(__file__))] if v is not None}
    a.output.parent.mkdir(parents=True,exist_ok=True);a.output.write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps({k:result[k] for k in ['object_count','geometric_contact_pass','support_audit_pass','full_scene_physics_pass']}))
    raise SystemExit(0 if result['support_audit_pass'] else 1)

if __name__=='__main__':main()
