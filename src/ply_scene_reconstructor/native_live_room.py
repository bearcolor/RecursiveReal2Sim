"""Native live adapter for legacy standalone packages without a visible loader."""
from pathlib import Path
import json
import os
import sys


def native_tet_correspondence(world, tets, visible):
    """Find exact skin coordinates without extrapolating outside native cells."""
    import numpy as np
    from scipy.spatial import cKDTree
    tetra = world[tets]
    inverse_edges = np.linalg.inv(tetra[:, 1:] - tetra[:, :1])
    _, neighbors = cKDTree(tetra.mean(1)).query(visible, k=min(40, len(tetra)))
    if neighbors.ndim == 1:
        neighbors = neighbors[:, None]
    delta = visible[:, None] - tetra[neighbors, 0]
    bc = np.einsum("nki,nkij->nkj", delta, inverse_edges[neighbors])
    weights = np.concatenate([1 - bc.sum(-1, keepdims=True), bc], -1)
    best = np.maximum(-weights, 0).sum(-1).argmin(1)
    ids = neighbors[np.arange(len(best)), best]
    weights = weights[np.arange(len(best)), best]
    fallback = np.flatnonzero(weights.min(1) < -1e-4)
    for vertex in fallback:
        bc_all = np.einsum("ni,nij->nj", visible[vertex] - tetra[:, 0], inverse_edges)
        w_all = np.c_[1 - bc_all.sum(1), bc_all]
        choice = np.maximum(-w_all, 0).sum(1).argmin()
        ids[vertex], weights[vertex] = choice, w_all[choice]
    error = np.linalg.norm((tetra[ids] * weights[..., None]).sum(1) - visible, axis=1).max()
    report = {"native_vertices": len(ids), "rest_max_error_m": float(error),
              "minimum_barycentric_weight": float(weights.min()),
              "exhaustive_cell_search_vertices": len(fallback)}
    return ids, weights, inverse_edges, report


def bind_native_skin(world, tets, visible):
    """Attach a detailed render skin to native cells, with a bounded shell.

    A cooked FEM mesh can omit submillimeter surface detail. Keep that detail as
    a rest-space render offset transported by the cell's deformation gradient;
    never move physical nodes or pretend the offset is collision geometry.
    """
    import numpy as np
    ids, weights, inverse_edges, report = native_tet_correspondence(world, tets, visible)
    anchor_weights = np.maximum(weights, 0)
    anchor_weights /= anchor_weights.sum(1)[:, None]
    anchor = (world[tets[ids]] * anchor_weights[..., None]).sum(1)
    offsets = visible - anchor
    maximum_offset = float(np.linalg.norm(offsets, axis=1).max())
    # Same 3 mm render-surface envelope used by existing native skin bindings.
    # This is a visual correspondence bound, not a contact/SimReady pass.
    if maximum_offset > .003:
        raise ValueError(("Native FEM render skin exceeds 3 mm envelope", maximum_offset, report))
    error = float(np.linalg.norm(anchor + offsets - visible, axis=1).max())
    assert error < 1e-7 and anchor_weights.min() >= 0
    report.update(mode="native_tet_skin_with_offset", node_domain="simulation",
                  maximum_render_offset_m=maximum_offset,
                  nonnegative_anchor_weights=True, reconstructed_rest_error_m=error,
                  physics_changed=False)
    return ids, anchor_weights, inverse_edges, offsets, report


def create_room(package, cameras, output, headless):
    import numpy as np
    os.environ["MDL_USER_PATH"] = str(package / "materials")
    sys.argv = [sys.argv[0]]
    from isaacsim import SimulationApp
    app = SimulationApp({"headless": headless, "multi_gpu": False,
        "renderer": "RayTracedLighting", "fast_shutdown": True,
        "extra_args": ["--/app/useFabricSceneDelegate=true", "--enable", "omni.physx.fabric"]})
    import carb
    import torch
    import omni.usd
    import omni.physx
    import omni.physics.tensors
    from isaacsim.core.simulation_manager import SimulationManager
    from pxr import Usd, UsdGeom, UsdUtils, Vt, Gf, Sdf
    from scipy.spatial import cKDTree
    from live_render import LiveRender
    from cloth_cooked_correspondence005 import apply_from_cooked_metadata

    SimulationManager.enable_warm_start_callback(False)
    SimulationManager.enable_post_warm_start_callback(False)
    settings = carb.settings.get_settings()
    settings.set_bool("/app/player/playSimulations", False)
    for key, value in {"suppressReadback": True, "updateToUsd": False,
                       "updateParticlesToUsd": False, "updateVelocitiesToUsd": False}.items():
        settings.set_bool("/physics/" + key, value)
    settings.set_int("/physics/cudaDevice", 0)
    SimulationManager.enable_fabric(True)
    array = lambda t: t.detach().cpu().numpy().copy()

    class HostCloth:
        def __init__(self, view): self.view = view
        @property
        def count(self): return self.view.count
        @property
        def max_particles_per_cloth(self): return self.view.max_particles_per_cloth
        def get_positions(self): return array(self.view.get_positions())
        def get_velocities(self): return array(self.view.get_velocities())
        def get_masses(self): return array(self.view.get_masses())
        def set_masses(self, values, indices):
            self.view.set_masses(torch.as_tensor(values, dtype=torch.float32, device="cuda:0"),
                                torch.as_tensor(indices.astype(np.int32), device="cuda:0"))

    class Room:
        def __init__(self):
            self.job = json.loads((package / "runtime/job_template.json").read_text())
            self.dt = 1 / self.job["physics_hz"]
            self.time, self.steps, self.views, self.bindings = 0., [0], {}, {}
            assert omni.usd.get_context().open_stage(str(package / "scene.usdc"))
            for _ in range(45): app.update()
            self.stage = omni.usd.get_context().get_stage()
            self.interface = omni.physx.get_physx_interface()
            self.api = omni.physx.get_physx_simulation_interface()
            self.subscription = self.interface.subscribe_physics_step_events(self.count_step)
            assert UsdGeom.GetStageMetersPerUnit(self.stage) == 1
            assert UsdGeom.GetStageUpAxis(self.stage) == "Z"
            self.references = {}
            cache = UsdGeom.XformCache()
            for obj in self.job["soft"]:
                prim = self.stage.GetPrimAtPath(obj["path"])
                mesh = UsdGeom.Mesh(prim)
                local = np.asarray(mesh.GetPointsAttr().Get(), float)
                transform = np.asarray(cache.GetLocalToWorldTransform(prim))
                # Rendering must not edit a prim that PhysX can recook. Keep a
                # separate, geometry-identical visual skin with no physics API.
                UsdGeom.Xform.Define(self.stage, "/World/LiveDeformableDisplay")
                path = Sdf.Path("/World/LiveDeformableDisplay").AppendChild(obj["id"])
                assert not self.stage.GetPrimAtPath(path), path
                layer = self.stage.GetRootLayer()
                assert Sdf.CopySpec(layer, prim.GetPath(), layer, path)
                visual = self.stage.GetPrimAtPath(path)
                for child in Usd.PrimRange(visual):
                    child.SetMetadata("apiSchemas", Sdf.TokenListOp.CreateExplicit([
                        api for api in child.GetAppliedSchemas()
                        if not api.lower().startswith(("physics", "physx"))
                    ]))
                    for prop in list(child.GetProperties()):
                        if prop.GetName().startswith(("physics:", "physx", "physx:")):
                            child.RemoveProperty(prop.GetName())
                UsdGeom.Imageable(visual).MakeVisible()
                UsdGeom.Imageable(prim).MakeInvisible()
                xf = UsdGeom.Xformable(visual)
                xf.ClearXformOpOrder()
                xf.AddTransformOp(opSuffix="nativeSkinWorld").Set(Gf.Matrix4d(transform.tolist()))
                self.references[obj["id"]] = {
                    "mesh": UsdGeom.Mesh(visual), "simulation_mesh": mesh,
                    "transform": transform, "inverse": np.linalg.inv(transform),
                    "world": (np.c_[local, np.ones(len(local))] @ transform)[:, :3],
                    "normals": np.asarray(mesh.GetNormalsAttr().Get() or [], float),
                    "simulation_points": local.copy(),
                    "normal_interpolation": mesh.GetNormalsInterpolation(),
                    "faces": np.asarray(mesh.GetFaceVertexIndicesAttr().Get(), int),
                }
            self.render = LiveRender(self.stage, self.interface, cameras, settings, package)
            self.render.capture(None, 0., self.steps)
            self.interface.reset_simulation()
            self.interface.force_load_physics_from_usd()
            self.interface.start_simulation()
            self.step(1)
            stage_id = UsdUtils.StageCache.Get().GetId(self.stage).ToLongInt()
            self.tensor = omni.physics.tensors.create_simulation_view("torch", stage_id=stage_id)
            self.tensor.set_subspace_roots("/")
            assert self.tensor.device_ordinal == 0
            self.binding_reports = {}
            for obj in self.job["soft"]:
                oid, ref = obj["id"], self.references[obj["id"]]
                if obj["mode"] == "cloth":
                    view = self.tensor.create_particle_cloth_view(obj["path"])
                    data = dict(np.load(package / obj["reference"]))
                    perm, report = apply_from_cooked_metadata(
                        HostCloth(view), ref["simulation_mesh"], data["vertices"], data["masses"],
                        data["local_to_world"], step_count=self.steps[0], dt=self.dt)
                    expected = (np.c_[data["vertices"], np.ones(len(data["vertices"]))] @ data["local_to_world"])[:, :3]
                    distance, ids = cKDTree(expected).query(ref["world"])
                    assert distance.max() < 1e-7, ("Missing exact cloth skin correspondence", oid)
                    ref["solver_ids"] = perm[ids]
                    self.binding_reports[oid] = report
                else:
                    view = self.tensor.create_soft_body_view(obj["path"])
                    tets = array(view.get_sim_element_indices())[0]
                    prim = ref["simulation_mesh"].GetPrim()
                    r = np.asarray(prim.GetAttribute("physxDeformable:simulationRestPoints").Get(), float)
                    world = (np.c_[r, np.ones(len(r))] @ ref["transform"])[:, :3]
                    try:
                        ids, weights, inverse_edges, offsets, report = bind_native_skin(world, tets, ref["world"])
                    except ValueError:
                        np.savez_compressed(output / (oid + "_embedding_failure.npz"),
                            simulation_rest_world=world, tetrahedra=tets, visible_world=ref["world"])
                        raise
                    ref.update(tets=tets, tet_ids=ids, weights=weights,
                               inverse_edges=inverse_edges, render_offsets=offsets)
                    self.binding_reports[oid] = report
                assert view.count == 1
                self.views[oid] = (obj["mode"], view)
            (output / "binding_reports.json").write_text(json.dumps(self.binding_reports, indent=2) + "\n")
            self.update_visuals()

        def count_step(self, dt):
            assert np.isclose(dt, self.dt)
            self.steps[0] += 1

        def step(self, count=1):
            for _ in range(count):
                self.interface.update_simulation(self.dt, self.time)
                self.api.fetch_results()
                self.time += self.dt

        def update_visuals(self):
            for oid, (mode, view) in self.views.items():
                ref = self.references[oid]
                assert np.array_equal(
                    np.asarray(ref["simulation_mesh"].GetPointsAttr().Get(), float),
                    ref["simulation_points"]), ("Live display mutated the physical mesh", oid)
                if mode == "cloth":
                    world = array(view.get_positions()).reshape(-1, 3)[ref["solver_ids"]]
                else:
                    nodes = array(view.get_sim_nodal_positions())[0]
                    tetra = nodes[ref["tets"]]
                    world = (tetra[ref["tet_ids"]] * ref["weights"][..., None]).sum(1)
                    F = ref["inverse_edges"] @ (tetra[:, 1:] - tetra[:, :1])
                    world += np.einsum("ni,nij->nj", ref["render_offsets"], F[ref["tet_ids"]])
                assert np.isfinite(world).all() and np.abs(world).max() < 100, oid
                local = (np.c_[world, np.ones(len(world))] @ ref["inverse"])[:, :3]
                mesh = ref["mesh"]
                mesh.GetPointsAttr().Set(Vt.Vec3fArray.FromNumpy(local.astype(np.float32)))
                mesh.GetExtentAttr().Set([Gf.Vec3f(*local.min(0)), Gf.Vec3f(*local.max(0))])
                if mode == "volume" and ref["normals"].size:
                    ids = ref["tet_ids"][ref["faces"]] if ref["normal_interpolation"] == "faceVarying" else ref["tet_ids"]
                    normals = ref["normals"] @ np.linalg.inv(ref["transform"][:3, :3]).T
                    normals = np.einsum("ni,nji->nj", normals, np.linalg.inv(F)[ids])
                    normals = normals @ ref["transform"][:3, :3].T
                    normals /= np.linalg.norm(normals, axis=1)[:, None]
                    mesh.GetNormalsAttr().Set(Vt.Vec3fArray.FromNumpy(normals.astype(np.float32)))
            self.render.fabric.force_update(self.dt, self.time)

        def capture(self, folder):
            self.render.capture(folder, self.time, self.steps, readback=False, warmup=8)

        def close(self):
            self.tensor.invalidate()
            self.views.clear()
            self.tensor = None
            omni.physics.tensors.reset()
            self.interface.reset_simulation()
            self.subscription = None
            self.api.detach_stage()
            self.render.rgb.detach([self.render.product.path])
            self.render.product.destroy()
            omni.usd.get_context().close_stage()

    try:
        return Room(), app, np
    except Exception:
        import traceback
        import omni.kit.app
        (output / "initialization_failure.txt").write_text(traceback.format_exc())
        omni.kit.app.get_app().post_quit(1)
        app.close()
        raise
