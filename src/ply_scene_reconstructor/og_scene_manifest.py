"""Plan and apply manifest deltas to a live OG scene, retaining unchanged object instances and their state."""

import hashlib
import json
import math
from pathlib import Path

import numpy as np


def read_manifest(path):
    from .simready.admission import preflight

    path = Path(path).resolve()
    manifest = json.loads(path.read_text())
    admitted = preflight(path)
    prototypes = manifest.get("visual_prototypes", [])
    items = manifest["objects"] + prototypes
    if len({item["id"] for item in items} | {"architecture"}) != len(items) + 1:
        raise ValueError("Formal assets and visual prototypes must have unique IDs")
    if any(item["simready_status"] != "pending" for item in prototypes):
        raise ValueError("Validated assets must use formal admission; prototypes must explicitly remain pending")
    entries = {}
    for item in [{"id": "architecture", "category": "structure", "yaw_deg": 0, "position": [0, 0, 0]}, *items]:
        name = item["id"]
        asset = admitted.get(name)
        usd = Path(asset["usd"]) if asset else (path.parent / item["usd_path"]).resolve()
        angle = math.radians(item["yaw_deg"])
        orientation = item.get("orientation_xyzw", [0, 0, math.sin(angle / 2), math.cos(angle / 2)])
        x, y, z, w = orientation
        rotation = np.array([[1-2*(y*y+z*z), 2*(x*y-z*w), 2*(x*z+y*w)],
                             [2*(x*y+z*w), 1-2*(x*x+z*z), 2*(y*z-x*w)],
                             [2*(x*z-y*w), 2*(y*z+x*w), 1-2*(x*x+y*y)]])
        if "position" in item:
            position = item["position"]
        else:
            center = asset["report"]["bbox_center_local"] if asset else item["scaled_bbox_center_local"]
            position = (np.asarray(item["bbox_center"]) - rotation @ center).tolist()
        config = {"name": name, "category": item["category"], "usd_path": str(usd),
                  "fixed_base": asset["spec"]["role"] != "dynamic" if asset else True,
                  "abilities": {}, "include_default_states": False}
        if not asset:
            scale = item["uniform_scale"]
            if not isinstance(scale, (int, float)) or not math.isfinite(scale) or scale <= 0:
                raise ValueError(f"Prototype {name} requires a positive uniform scale")
            config["scale"] = scale
        entries[name] = {"config": config, "position": position, "orientation": orientation,
                         "usd_sha256": hashlib.sha256(usd.read_bytes()).hexdigest(),
                         "joint_positions": item.get("joint_positions"), "joint_position_rad": item.get("joint_position_rad"),
                         "preserve_admitted_center_of_mass": item.get("preserve_admitted_center_of_mass", [])}
    materials = json.loads((path.parent / manifest["material_overrides"]).read_text()) if "material_overrides" in manifest else {
        "schema_version": 1, "overrides": []}
    return {"manifest_path": str(path), "manifest_sha256": hashlib.sha256(path.read_bytes()).hexdigest(), "entries": entries,
            "materials": materials, "current_stage": manifest["current_stage"],
            "visual_prototypes_pending_simready": [item["id"] for item in prototypes]}


def plan_update(before, after):
    old, new = before["entries"], after["entries"]
    common = old.keys() & new.keys()
    # USD's layer cache is shared. In-place edits could change other instances without updating their physics.
    old_sources = {entry["config"]["usd_path"]: entry["usd_sha256"] for entry in old.values()}
    for entry in new.values():
        source = entry["config"]["usd_path"]
        if source in old_sources and old_sources[source] != entry["usd_sha256"]:
            raise ValueError(f"Loaded USD was modified in place; write a new versioned asset path: {source}")
    replace = {name for name in common if old[name]["config"] != new[name]["config"]
               or old[name]["preserve_admitted_center_of_mass"] != new[name]["preserve_admitted_center_of_mass"]}
    new_overrides = {(entry["object"], entry["material"]): entry["parameters"] for entry in after["materials"]["overrides"]}
    # Removing a parameter requires restoring its native opinion; reload only the affected object.
    for entry in before["materials"]["overrides"]:
        name = entry["object"]
        if name in common and entry["parameters"].keys() - new_overrides.get((name, entry["material"]), {}).keys():
            replace.add(name)
    move = {name for name in common - replace if any(old[name][key] != new[name][key] for key in
            ("position", "orientation", "joint_positions", "joint_position_rad"))}
    return {"added": sorted(new.keys() - old.keys()), "removed": sorted(old.keys() - new.keys()), "replaced": sorted(replace),
            "reposed": sorted(move), "retained": sorted(common - replace - move), "materials_changed": before["materials"] != after["materials"]}


def set_object_state(obj, entry):
    import torch

    obj.set_position_orientation(position=torch.tensor(entry["position"], dtype=torch.float32),
                                 orientation=torch.tensor(entry["orientation"], dtype=torch.float32))
    if entry["joint_position_rad"] is not None:
        obj.set_joint_positions(torch.tensor([entry["joint_position_rad"]], dtype=torch.float32))
    if entry["joint_positions"] is not None:
        obj.set_joint_positions(torch.tensor([entry["joint_positions"][name] for name in obj.joints], dtype=torch.float32))
    if obj.n_dof:
        obj.set_joint_velocities(torch.zeros(obj.n_dof))


def restore_centers_of_mass(obj, entry):
    import torch
    import omnigibson as og
    from pxr import Gf, Usd, UsdPhysics

    if not entry["preserve_admitted_center_of_mass"]:
        return
    source = Usd.Stage.Open(entry["config"]["usd_path"])
    for name in entry["preserve_admitted_center_of_mass"]:
        link = obj.links[name]
        prim = source.GetPrimAtPath(str(source.GetDefaultPrim().GetPath()) + "/" + name)
        expected = torch.tensor(list(UsdPhysics.MassAPI(prim).GetCenterOfMassAttr().Get()), dtype=torch.float32)
        link.center_of_mass = expected
        with og.sim.editing_usd():
            UsdPhysics.MassAPI(og.sim.stage.GetPrimAtPath(link.prim_path)).GetCenterOfMassAttr().Set(Gf.Vec3f(*expected.tolist()))
        if not torch.allclose(link.center_of_mass, expected, atol=1e-6):
            raise RuntimeError(f"Could not restore admitted center of mass for {obj.name}/{name}")


def apply_update(env, before, after):
    import torch
    import omnigibson as og
    from omnigibson.objects import USDObject
    from .tune_materials import apply_omnigibson

    plan = plan_update(before, after)
    # Sensor/render-product changes can invalidate Isaac Sim's tensor views without changing scene state.
    og.sim.update_handles()
    lookup = {obj.name: obj for obj in env.scene.objects}
    remove = plan["removed"] + plan["replaced"]
    add = plan["added"] + plan["replaced"]
    # Some articulated assets remove/rebuild colliders while loading. Live tensor views then become invalid mid-load.
    # Stop only the physics timeline for structural edits; keep the environment, stage and surviving objects in memory.
    states = {name: obj.dump_state() for name, obj in lookup.items() if name not in remove} if remove or add else {}
    if remove or add:
        og.sim.stop()
    if remove:
        og.sim.batch_remove_objects([lookup[name] for name in remove])
    if add:
        objects = [USDObject(**after["entries"][name]["config"]) for name in add]
        og.sim.batch_add_objects(objects, [env.scene] * len(objects))
        for obj in objects:
            entry = after["entries"][obj.name]
            obj.set_position_orientation(position=torch.tensor(entry["position"], dtype=torch.float32),
                                         orientation=torch.tensor(entry["orientation"], dtype=torch.float32))
    if remove or add:
        og.sim.play()
        if add:
            with og.sim.render_on_step(False):
                og.sim.step()
    for name, state in states.items():
        env.scene.object_registry("name", name).load_state(state)
    for name in add + plan["reposed"]:
        obj = env.scene.object_registry("name", name)
        set_object_state(obj, after["entries"][name])
        if name in add:
            restore_centers_of_mass(obj, after["entries"][name])
    if plan["materials_changed"] or add:
        apply_omnigibson(env, after["materials"])
    for name in plan["retained"] + plan["reposed"]:
        if env.scene.object_registry("name", name) is not lookup[name]:
            raise RuntimeError(f"Unexpected reload of retained object: {name}")
    plan["physics_initialization_performed"] = bool(remove or add)
    plan["physics_timeline_restarted"] = bool(remove or add)
    plan["runtime_physics_pass"] = False
    return plan
