"""Apply declared area masses at reset through the inspected PhysX107.3 cloth API.

This parameter adapter never changes particle positions or velocities. It deliberately
rejects different cooking/welding topology rather than guessing a particle mapping.
Saved USD packages need the delivery loader to call this at each reset; a successful
CPU mapping check is not proof of runtime application or serialization.
"""
import numpy as np
from scipy.spatial import cKDTree


def matched_masses(live_world, reference_local, reference_masses, local_to_world, tolerance_m=1e-5):
    live=np.asarray(live_world,dtype=np.float64);reference=np.asarray(reference_local,dtype=np.float64);masses=np.asarray(reference_masses,dtype=np.float64);matrix=np.asarray(local_to_world,dtype=np.float64)
    if live.ndim!=2 or reference.ndim!=2 or live.shape[1:]!=(3,) or live.shape!=reference.shape:raise ValueError('Cooking/welding particle count or shape differs from the reference')
    if not len(live) or masses.shape!=(len(reference),) or matrix.shape!=(4,4):raise ValueError('Invalid reference mass or transform shape')
    if not all(np.isfinite(a).all() for a in [live,reference,masses,matrix]) or not np.all(masses>0):raise ValueError('All reference particles must have finite positive mass; pins require a separate physical attachment')
    if not np.allclose(matrix[:3,:3]@matrix[:3,:3].T,np.eye(3),atol=1e-6) or not np.isclose(np.linalg.det(matrix[:3,:3]),1,atol=1e-6) or not np.allclose(matrix[:,3],[0,0,0,1],atol=1e-8):raise ValueError('Reference geometry must already contain physical scale; only a rigid USD row-vector placement is accepted')
    if not 0<tolerance_m<=1e-4:raise ValueError('Declare a positive submillimeter mapping tolerance')
    world=(np.c_[reference,np.ones(len(reference))]@matrix)[:,:3];tree=cKDTree(world);distance,index=tree.query(live,k=1)
    if distance.max()>tolerance_m:raise ValueError('Live particles do not match the declared reset geometry')
    if len(np.unique(index))!=len(reference):raise ValueError('Particle correspondence is ambiguous or not bijective')
    assigned=masses[index].astype(np.float32)
    if not np.isfinite(assigned).all() or not np.all(assigned>0):raise ValueError('Mass conversion to float32 overflowed or underflowed')
    if not np.isclose(assigned.sum(dtype=np.float64),masses.sum(),rtol=2e-7,atol=1e-10):raise ValueError('Mass conservation failed')
    return assigned,{'particles':len(assigned),'max_correspondence_error_m':float(distance.max()),'total_mass_kg':float(assigned.sum(dtype=np.float64)),'mapping_tolerance_m':tolerance_m}


def apply_at_reset(view, reference_local, reference_masses, local_to_world, *, before_first_step):
    if before_first_step is not True:raise ValueError('Mass parameters must be applied after reset and before the first physics step')
    if view.count!=1:raise ValueError('Use one explicitly selected cloth per view; batch padding is not accepted')
    positions=np.asarray(view.get_positions()).copy();velocities=np.asarray(view.get_velocities()).copy();old=np.asarray(view.get_masses()).copy()
    if positions.shape!=(1,view.max_particles_per_cloth*3) or old.shape!=(1,view.max_particles_per_cloth):raise ValueError('Unexpected PhysX tensor shape')
    values,report=matched_masses(positions.reshape(-1,3),reference_local,reference_masses,local_to_world)
    view.set_masses(values.reshape(1,-1),np.array([0],dtype=np.uint32));readback=np.asarray(view.get_masses()).copy()
    if not np.allclose(readback,values.reshape(1,-1),rtol=2e-6,atol=1e-12):raise RuntimeError('Live solver did not retain the requested area masses')
    if not np.array_equal(positions,np.asarray(view.get_positions())) or not np.array_equal(velocities,np.asarray(view.get_velocities())):raise RuntimeError('Particle state changed during reset parameter application; do not continue this trial')
    return {**report,'previous_total_mass_kg':float(old.sum(dtype=np.float64)),'readback_total_mass_kg':float(readback.sum(dtype=np.float64)),'positions_and_velocities_unchanged':True,'application_phase':'after reset, before first physics step','full_scene_simready_pass':False}
