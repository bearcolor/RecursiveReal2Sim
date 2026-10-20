"""Save measured native state; restore it once, before live playback starts."""
from pathlib import Path
import hashlib
import json
import numpy as np


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def require_soft_coverage(authored_paths, bound_paths):
    """Do not silently omit a native body because a legacy loader omitted it."""
    missing = sorted(set(authored_paths) - set(bound_paths))
    extra = sorted(set(bound_paths) - set(authored_paths))
    if missing or extra or len(bound_paths) != len(set(bound_paths)):
        raise ValueError({"reason": "Incomplete native deformable state/display coverage",
                          "missing_physical_paths": missing,
                          "unexpected_binding_paths": extra})


def checkpoint_readback_errors(saved, actual, independent, articulated):
    """Check canonical state; report redundant link-velocity caches separately.

    Articulation root and generalized velocities are authoritative. PhysX's
    update_articulations_kinematic refreshes link transforms, but cached link
    velocities can still describe the state before generalized initialization.
    """
    errors = {}
    for key, value in saved.items():
        rows = independent if key == "rigid_velocities" else slice(None)
        errors[key] = float(np.max(np.abs(actual[key][rows] - value[rows]), initial=0))
    derived = float(np.max(np.abs(actual["rigid_velocities"][articulated]
                                 - saved["rigid_velocities"][articulated]), initial=0))
    return errors, derived


class NativeSceneState:
    def __init__(self, room, guard, scene_file):
        from pxr import UsdPhysics
        self.room, self.guard = room, guard
        self.scene_sha256 = digest(scene_file)
        self.restored = False
        self.articulations = {}
        # Some legacy loaders only bind the most recently repaired blanket,
        # although other pillows or cushions still have active FEM bodies.
        # Native physics inventory, not the loader's short list, is authoritative.
        descriptions = {}
        job = Path(scene_file).parent / "runtime/job_template.json"
        if job.is_file():
            descriptions.update({e["id"]: e["path"] for e in json.loads(job.read_text()).get("soft", [])})
        manifest = getattr(room, "m", {})
        for field in ("runtime_bindings", "runtime_volume_bindings"):
            descriptions.update({e["id"]: e["simulation_mesh"] for e in manifest.get(field, [])})
        bound_paths = [descriptions[oid] for oid in room.views]
        authored_paths = []
        for prim in room.stage.Traverse():
            schemas = prim.GetAppliedSchemas()
            if ("PhysxParticleClothAPI" in schemas
                and prim.GetAttribute("physxParticle:particleEnabled").Get() is not False):
                authored_paths.append(str(prim.GetPath()))
            elif ("PhysxDeformableBodyAPI" in schemas
                  and prim.GetAttribute("physxDeformable:deformableEnabled").Get() is not False):
                authored_paths.append(str(prim.GetPath()))
        require_soft_coverage(authored_paths, bound_paths)
        roots = [p for p in room.stage.Traverse()
                 if p.HasAPI(UsdPhysics.ArticulationRootAPI)
                 and p.GetAttribute("physxArticulation:articulationEnabled").Get() is not False]
        for i, root in enumerate(roots):
            # Keep different asset mechanisms in separate views. PhysX 5.1's
            # path metadata accessors crash for heterogeneous articulation sets.
            view = room.tensor.create_articulation_view(str(root.GetPath()))
            if view.count != 1:
                raise RuntimeError(("Native articulation coverage mismatch", str(root.GetPath())))
            self.articulations[f"articulation_{i:04d}"] = view
        cooked = {}
        for prim in room.stage.Traverse():
            for name in ("physxParticle:restPoints", "physxParticle:weldedVerticesRemapToWeld",
                         "physxParticle:weldedVerticesRemapToOrig",
                         "physxDeformable:simulationRestPoints", "physxDeformable:simulationIndices",
                         "physxDeformable:collisionRestPoints", "physxDeformable:collisionIndices"):
                attr = prim.GetAttribute(name)
                if attr and attr.Get() is not None:
                    array = np.asarray(attr.Get())
                    cooked[str(prim.GetPath()) + "." + name] = {
                        "shape": list(array.shape), "dtype": str(array.dtype),
                        "sha256": hashlib.sha256(array.tobytes()).hexdigest(),
                    }
        self.layout = {
            "rigid_paths": list(guard.paths),
            "soft_modes": {oid: kind for oid, (kind, _) in room.views.items()},
            "soft_paths": {oid: descriptions[oid] for oid in room.views},
            "cooked_rest_and_topology": cooked,
            "articulations": {
                key: {"paths": list(view.prim_paths),
                      "link_paths": view.link_paths,
                      "dof_names": list(view.get_metatype(0).dof_names),
                      "dof_count": view.max_dofs}
                for key, view in self.articulations.items()
            },
        }

    @staticmethod
    def array(value):
        return value.detach().cpu().numpy().copy()

    def read(self):
        state = self.guard.state()
        values = {"rigid_transforms": state["transforms"], "rigid_velocities": state["velocities"]}
        for oid, (kind, view) in self.room.views.items():
            if kind == "cloth":
                values[oid + "__positions"] = self.array(view.get_positions())
                values[oid + "__velocities"] = self.array(view.get_velocities())
                values[oid + "__masses"] = self.array(view.get_masses())
            else:
                values[oid + "__positions"] = self.array(view.get_sim_nodal_positions())
                values[oid + "__velocities"] = self.array(view.get_sim_nodal_velocities())
        for key, view in self.articulations.items():
            fields = ["root_transforms", "root_velocities"]
            if view.max_dofs:
                fields += ["dof_positions", "dof_velocities", "dof_position_targets", "dof_velocity_targets"]
            for field in fields:
                values[key + "__" + field] = self.array(getattr(view, "get_" + field)())
        if any(not np.isfinite(value).all() for value in values.values()):
            raise RuntimeError("Cannot save a nonfinite physical state")
        return values

    def save(self, directory, *, simulated_seconds, physics_steps):
        directory = Path(directory)
        directory.mkdir(parents=True, exist_ok=False)
        arrays = directory / "state.npz"
        np.savez_compressed(arrays, **self.read())
        metadata = {
            "schema_version": 1, "scene_sha256": self.scene_sha256,
            "state_sha256": digest(arrays), "layout": self.layout,
            "simulated_seconds": simulated_seconds, "physics_steps": physics_steps,
            "status": "measured_state_pending_support_stability_and_reload_acceptance",
            "rest_configuration_unchanged": True,
            "settled_delivery_pass": False,
        }
        (directory / "checkpoint.json").write_text(json.dumps(metadata, indent=2) + "\n")
        return metadata

    def restore_once(self, directory):
        """Initialization only. No callbacks or playback-time corrections."""
        import torch
        if self.restored:
            raise RuntimeError("A saved state may be restored only once per fresh initialization")
        directory = Path(directory)
        meta = json.loads((directory / "checkpoint.json").read_text())
        if meta["scene_sha256"] != self.scene_sha256 or meta["layout"] != self.layout:
            raise ValueError("Checkpoint physics source, native body order or cooked topology changed")
        if digest(directory / "state.npz") != meta["state_sha256"]:
            raise ValueError("Checkpoint array fingerprint mismatch")
        with np.load(directory / "state.npz", allow_pickle=False) as archive:
            saved = {key: archive[key] for key in archive.files}
        current = self.read()
        if set(saved) != set(current) or any(saved[k].shape != current[k].shape for k in saved):
            raise ValueError("Checkpoint state coverage or tensor dimensions changed")
        if any(not np.isfinite(v).all() for v in saved.values()):
            raise ValueError("Nonfinite checkpoint")
        device = self.guard.view.get_transforms().device
        tensor = lambda value: torch.as_tensor(value, dtype=torch.float32, device=device)
        indices = lambda values: torch.as_tensor(values, dtype=torch.int32, device=device)
        # Articulated links are initialized through generalized coordinates.
        links = {p for item in self.layout["articulations"].values()
                 for row in item["link_paths"] for p in row}
        independent = [i for i, p in enumerate(self.guard.paths) if p not in links]
        if independent:
            # A mixed rigid-body view includes non-root articulation links,
            # which PhysX prohibits setting directly. Use an independent view.
            view = self.room.tensor.create_rigid_body_view([self.guard.paths[i] for i in independent])
            order = [self.guard.paths.index(p) for p in view.prim_paths]
            if set(order) != set(independent):
                raise ValueError("Independent rigid restoration coverage mismatch")
            ids = indices(list(range(len(order))))
            view.set_transforms(tensor(saved["rigid_transforms"][order]), ids)
            view.set_velocities(tensor(saved["rigid_velocities"][order]), ids)
        for key, view in self.articulations.items():
            ids = indices([0])
            fields = ["root_transforms", "root_velocities"]
            if view.max_dofs:
                fields += ["dof_positions", "dof_velocities", "dof_position_targets", "dof_velocity_targets"]
            for field in fields:
                getattr(view, "set_" + field)(tensor(saved[key + "__" + field]), ids)
        if self.articulations:
            self.room.tensor.update_articulations_kinematic()
        for oid, (kind, view) in self.room.views.items():
            ids = indices([0])
            if kind == "cloth":
                if not np.array_equal(current[oid + "__masses"], saved[oid + "__masses"]):
                    raise ValueError("Cloth masses differ; do not alter physics to restore a pose")
                view.set_positions(tensor(saved[oid + "__positions"]), ids)
                view.set_velocities(tensor(saved[oid + "__velocities"]), ids)
            else:
                view.set_sim_nodal_positions(tensor(saved[oid + "__positions"]), ids)
                view.set_sim_nodal_velocities(tensor(saved[oid + "__velocities"]), ids)
        self.restored = True
        actual = self.read()
        for key in saved:
            if key.endswith("transforms"):
                # q and -q describe the same orientation. Native kinematic
                # reconstruction may canonicalize the quaternion sign.
                flip = (actual[key][..., 3:] * saved[key][..., 3:]).sum(-1) < 0
                actual[key][flip, 3:] *= -1
        articulated = [i for i, p in enumerate(self.guard.paths) if p in links]
        errors, derived_link_velocity_error = checkpoint_readback_errors(
            saved, actual, independent, articulated)
        # The exact archive remains authoritative; larger readback differences
        # stop initialization rather than being silently repaired every frame.
        if any(error > 1e-4 for error in errors.values()):
            raise RuntimeError(("Saved-state readback mismatch", errors))
        return {"state_sha256": meta["state_sha256"], "source_simulated_seconds": meta["simulated_seconds"],
                "initialization_restores": 1, "per_frame_state_setters": False,
                "canonical_velocity_readback": "Independent rigid velocities, articulation root velocities and generalized joint velocities",
                "derived_link_velocity_cache_max_error": derived_link_velocity_error,
                "derived_link_velocity_cache_is_independent_state": False,
                "maximum_readback_errors": errors, "restoration_readback_pass": True}

    def close(self):
        self.articulations.clear()
