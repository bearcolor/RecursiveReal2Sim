"""Resolve solver order from pinned PhysX cooked rest and welding metadata.

Unlike nearest-neighbor matching of a moving cloth, this uses immutable rest
coordinates and explicit original/welded index maps. Preserve and report the
actual first-step deformation, including contact-driven motion. Acceptance of
that motion is separate from particle indexing and parameter application.
"""
import numpy as np
from scipy.spatial import cKDTree
from cloth_area_mass import matched_masses

def resolve_cooked_order(rest_local, original_to_weld, weld_to_original,
                         mesh_to_world, reference_local, reference_masses, reference_to_world):
    rest = np.asarray(rest_local, float)
    matrix = np.asarray(mesh_to_world, float)
    if rest.ndim != 2 or rest.shape[1] != 3 or matrix.shape != (4,4):
        raise ValueError('Invalid cooked rest data')
    if not np.isfinite(rest).all() or not np.isfinite(matrix).all():
        raise ValueError('Nonfinite cooked rest data')
    has_welding = original_to_weld is not None or weld_to_original is not None
    if has_welding:
        if original_to_weld is None or weld_to_original is None:
            raise ValueError('Incomplete native welding maps')
        original_to_weld = np.asarray(original_to_weld)
        weld_to_original = np.asarray(weld_to_original)
        if original_to_weld.dtype.kind not in 'iu' or weld_to_original.dtype.kind not in 'iu':
            raise ValueError('Welding indices must be integers')
        if original_to_weld.shape != (len(rest),) or weld_to_original.ndim != 1 or not len(weld_to_original):
            raise ValueError('Unexpected welding map shape')
        if (weld_to_original.min()<0 or weld_to_original.max()>=len(rest)
                or original_to_weld.min()<0 or original_to_weld.max()>=len(weld_to_original)):
            raise ValueError('Welding indices out of range')
        if not np.array_equal(original_to_weld[weld_to_original], np.arange(len(weld_to_original))):
            raise ValueError('Native welding map roundtrip failed')
        solver_rest = rest[weld_to_original]
        error = np.linalg.norm(rest-solver_rest[original_to_weld],axis=1)
        if error.max()>1e-5:
            raise ValueError('Native welding merged distinct rest points beyond10micrometers')
    else:
        solver_rest = rest
    world = (np.c_[solver_rest,np.ones(len(solver_rest))]@matrix)[:,:3]
    values, report = matched_masses(world, reference_local, reference_masses,
                                     reference_to_world, tolerance_m=1e-5)
    reference = np.asarray(reference_local,float)
    reference_world = (np.c_[reference,np.ones(len(reference))]@np.asarray(reference_to_world,float))[:,:3]
    _, reference_to_solver = cKDTree(world).query(reference_world)
    assert len(np.unique(reference_to_solver)) == len(reference)
    report.update(method='Native cooked restPoints and inverse welding maps; strict10micrometer rest correspondence. Live deformed coordinates do not select particle identity.',
                  original_vertices=len(rest), native_welding_applied=has_welding)
    return reference_to_solver, values, world, report

def apply_from_cooked_metadata(view, mesh, reference_local, reference_masses,
                               reference_to_world, *, step_count, dt):
    from pxr import UsdGeom
    if step_count!=1 or not any(np.isclose(dt,1/hz,rtol=0,atol=1e-12) for hz in [120,240,480,960]):
        raise ValueError('Requires one recorded initialization step')
    prim=mesh.GetPrim()
    def attr(name):
        a=prim.GetAttribute('physxParticle:'+name)
        return a.Get() if a else None
    rest=attr('restPoints')
    if rest is None:
        raise ValueError('Missing cooked restPoints; do not infer particle identity from moved geometry')
    permutation, values, world, report=resolve_cooked_order(rest,attr('weldedVerticesRemapToWeld'),
        attr('weldedVerticesRemapToOrig'),np.asarray(UsdGeom.XformCache().GetLocalToWorldTransform(prim)),
        reference_local,reference_masses,reference_to_world)
    if view.count!=1 or view.max_particles_per_cloth!=len(values):
        raise ValueError('Cooked metadata and tensor topology differ')
    x=np.asarray(view.get_positions()).copy();v=np.asarray(view.get_velocities()).copy();old=np.asarray(view.get_masses()).copy()
    if x.shape!=(1,len(values)*3) or v.shape!=x.shape or old.shape!=(1,len(values)):
        raise ValueError('Unexpected live tensor shapes')
    if not all(np.isfinite(a).all() for a in [x,v,old]) or np.any(old<=0):
        raise ValueError('Invalid observed physical state')
    displacement=np.linalg.norm(x.reshape(-1,3)-world,axis=1)
    report.update(first_step_displacement_quantiles_m=np.quantile(displacement,[0,.5,.9,.99,1]).tolist(),
                  first_step_physics_acceptance='Not inferred from successful indexing; inspect actual contact, deformation and source fidelity.')
    view.set_masses(values.reshape(1,-1),np.array([0],dtype=np.uint32))
    actual=np.asarray(view.get_masses())
    if not np.allclose(actual,values.reshape(1,-1),rtol=2e-6,atol=1e-12):
        raise RuntimeError('Mass readback mismatch')
    if not np.array_equal(x,view.get_positions()) or not np.array_equal(v,view.get_velocities()):
        raise RuntimeError('Mass setter changed state')
    report.update(previous_total_mass_kg=float(old.sum(dtype=float)),readback_total_mass_kg=float(actual.sum(dtype=float)),
                  positions_and_velocities_unchanged=True,application_step=1,
                  first_step_mass_distribution='Native uniform mass; area masses only after this recorded step.')
    return permutation, report
