# /// script
# requires-python = ">=3.10"
# dependencies = ["usd-core"]
# ///
"""Inspect native material slots and apply per-object numeric overrides without changing asset files or textures."""

import argparse
import json
import math
from pathlib import Path

from pxr import Gf, Sdf, Usd, UsdGeom, UsdShade


CONTROLS = {
    "OmniGibsonVRayMtl": {"diffuse_tint", "albedo_add"},
    "OmniPBR": {"diffuse_tint", "albedo_add", "roughness"},
}
MDL_FILES = {"OmniGibsonVRayMtl": "omnigibson_vray_mtl.mdl", "OmniPBR": "OmniPBR.mdl"}


def surface(material):
    shader, _, _ = material.ComputeSurfaceSource("mdl")
    if not shader:
        shader, _, _ = material.ComputeSurfaceSource()
    return shader


def shader_kind(shader):
    if not shader:
        return None
    name = shader.GetSourceAssetSubIdentifier("mdl")
    asset = shader.GetSourceAsset("mdl")
    return name if name in MDL_FILES and asset and Path(asset.path).name == MDL_FILES[name] else None


def bound_slots(stage):
    slots = {}
    for prim in stage.Traverse(Usd.TraverseInstanceProxies()):
        if not (prim.IsA(UsdGeom.Gprim) or prim.IsA(UsdGeom.Subset)):
            continue
        material, _ = UsdShade.MaterialBindingAPI(prim).ComputeBoundMaterial()
        if material:
            key = str(material.GetPath())
            slots.setdefault(key, {"material": material, "shader": surface(material), "consumers": []})
            slots[key]["consumers"].append(prim.GetPath())
    return slots


def numeric_value(value):
    if value is None or isinstance(value, (int, float)):
        return value
    return list(value)


def shader_consumers(slots, shader):
    return [p for slot in slots.values() if slot["shader"] and slot["shader"].GetPath() == shader.GetPath()
            for p in slot["consumers"]]


def inspect_materials(stage, objects):
    slots = bound_slots(stage)
    result = []
    for name, root_string in objects.items():
        root = Sdf.Path(root_string)
        if not stage.GetPrimAtPath(root):
            raise ValueError(f"Object {name} does not exist: {root}")
        materials = []
        for path, slot in slots.items():
            consumers = [str(p.MakeRelativePath(root)) for p in slot["consumers"] if p.HasPrefix(root)]
            if not consumers:
                continue
            shader = slot["shader"]
            kind = shader_kind(shader)
            users = shader_consumers(slots, shader) if shader else slot["consumers"]
            external = [str(p) for p in users if not p.HasPrefix(root)]
            local = Sdf.Path(path).HasPrefix(root) and shader and shader.GetPath().HasPrefix(root)
            materials.append({"material": str(Sdf.Path(path).MakeRelativePath(root)) if local else path,
                              "shader": str(shader.GetPath()) if shader else None, "shader_type": kind,
                              "controls": sorted(CONTROLS.get(kind, set())), "consumers": consumers,
                              "external_consumers": external, "object_local": bool(local),
                              "authored_parameters": {k: numeric_value(shader.GetInput(k).Get()) for k in
                                                      ("diffuse_tint", "albedo_add", "reflection_roughness_constant")}
                              if shader else {}})
        result.append({"object": name, "root": str(root), "materials": materials})
    return {"schema_version": 1, "objects": result,
            "note": "Null parameters use native MDL defaults. Consumers sharing a slot change together; inspect before tuning."}


def parameter_values(kind, settings):
    if not settings or set(settings) - CONTROLS[kind]:
        raise ValueError(f"Unsupported settings for {kind}: {sorted(settings)}; supported: {sorted(CONTROLS[kind])}")
    values = {}
    for name, value in settings.items():
        if name == "diffuse_tint":
            if not isinstance(value, list) or len(value) != 3 or any(not math.isfinite(v) or v < 0 for v in value):
                raise ValueError("diffuse_tint requires three finite, nonnegative linear RGB multipliers")
            values[name] = (Sdf.ValueTypeNames.Color3f, Gf.Vec3f(*value))
        else:
            low = -1 if name == "albedo_add" else 0
            if not isinstance(value, (int, float)) or not math.isfinite(value) or not low <= value <= 1:
                raise ValueError(f"{name} requires a finite number in [{low}, 1]")
            if name == "roughness":
                values["reflection_roughness_constant"] = (Sdf.ValueTypeNames.Float, float(value))
                values["reflection_roughness_texture_influence"] = (Sdf.ValueTypeNames.Float, 0.0)
            else:
                values[name] = (Sdf.ValueTypeNames.Float, float(value))
    return values


def apply_overrides(stage, objects, config):
    """Apply to the current scene edit target, never Save() asset layers. Call after OG object initialization.

    Runtime callers must use og.sim.editing_usd(). Native state effects remain free to change these same inputs later.
    All requests are checked before authoring. Reload the scene without this config to restore native appearance.
    """
    if config["schema_version"] != 1:
        raise ValueError("Expected material override schema_version 1")
    slots, plan, seen = bound_slots(stage), [], set()
    for entry in config["overrides"]:
        root = Sdf.Path(objects[entry["object"]])
        relative = Sdf.Path(entry["material"])
        if relative.IsAbsolutePath() or not relative.IsPrimPath() or ".." in str(relative).split("/"):
            raise ValueError("material must be a prim path relative to its object root")
        path = root.AppendPath(relative)
        if str(path) not in slots:
            raise ValueError(f"No bound material at {path}; inspect the loaded object first")
        slot = slots[str(path)]
        shader = slot["shader"]
        kind = shader_kind(shader)
        if kind not in CONTROLS:
            raise ValueError(f"Unsupported native surface shader at {path}")
        if not shader.GetPath().HasPrefix(root) or shader.GetPrim().IsInstanceProxy():
            raise ValueError(f"Shader is not an editable object-local instance: {shader.GetPath()}")
        consumers = shader_consumers(slots, shader)
        if any(not p.HasPrefix(root) for p in consumers):
            raise ValueError(f"Material/shader is shared outside {entry['object']}; give that object its own material first")
        values = parameter_values(kind, entry["parameters"])
        for name, (value_type, _) in values.items():
            key = (str(shader.GetPath()), name)
            if key in seen:
                raise ValueError(f"Duplicate material parameter override: {key}")
            seen.add(key)
            inp = shader.GetInput(name)
            if inp and (inp.HasConnectedSource() or inp.GetTypeName() != value_type):
                raise ValueError(f"Cannot replace a connected or incompatible input: {inp.GetAttr().GetPath()}")
        plan.append((entry, shader, values, consumers))
    changes = []
    for entry, shader, values, consumers in plan:
        before = {name: numeric_value(shader.GetInput(name).Get()) for name in values}
        for name, (value_type, value) in values.items():
            if not shader.CreateInput(name, value_type).Set(value):
                raise RuntimeError(f"Could not set {shader.GetPath()}:inputs:{name}")
        after = {name: numeric_value(shader.GetInput(name).Get()) for name in values}
        for name, (_, value) in values.items():
            expected = numeric_value(value)
            pairs = zip(after[name], expected) if isinstance(expected, list) else [(after[name], expected)]
            if not all(math.isclose(a, b, rel_tol=1e-6, abs_tol=1e-7) for a, b in pairs):
                raise RuntimeError(f"A stronger USD opinion masks material overrides at {shader.GetPath()}")
        changes.append({**entry, "shader_type": shader_kind(shader), "before": before, "after": after,
                        "affected_geometry": list(map(str, consumers))})
    return {"schema_version": 1, "changes": changes, "textures_changed": False, "geometry_or_physics_changed": False,
            "state_effects": "Native object-state effects may subsequently change tint/albedo; this tool does not replace them."}


def apply_omnigibson(env, config):
    """Use in a scene builder after creating the environment; preserves native material wrappers and state updates."""
    import omnigibson as og

    objects = {obj.name: obj.prim_path for obj in env.scene.objects}
    selected = {entry["object"] for entry in config["overrides"]}
    before = [obj for obj in inspect_materials(og.sim.stage, objects)["objects"] if obj["object"] not in selected]
    with og.sim.editing_usd():
        report = apply_overrides(og.sim.stage, objects, config)
    after = [obj for obj in inspect_materials(og.sim.stage, objects)["objects"] if obj["object"] not in selected]
    if before != after:
        raise RuntimeError("Material tuning affected an unselected object")
    report["isolation_check"] = {"pass": True, "unchanged_objects": [obj["object"] for obj in before]}
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["inspect", "apply"])
    parser.add_argument("--usd", type=Path, required=True, help="Decoded asset or saved scene, read only")
    parser.add_argument("--object", action="append", required=True, metavar="NAME=/ROOT_PRIM")
    parser.add_argument("--config", type=Path, help="Required for apply; stable object names and relative material paths")
    parser.add_argument("--output", type=Path, required=True, help="New JSON catalog or USD scene wrapper, never an asset overwrite")
    args = parser.parse_args()
    if args.output.exists():
        raise FileExistsError(args.output)
    if args.command == "apply" and args.config is None:
        parser.error("apply requires --config")
    if args.command == "apply" and args.output.with_suffix(".materials.json").exists():
        raise FileExistsError(args.output.with_suffix(".materials.json"))
    source = args.usd.resolve(strict=True)
    objects = dict(item.split("=", 1) for item in args.object)
    stage = Usd.Stage.CreateInMemory()
    stage.GetRootLayer().subLayerPaths = [str(source)]
    default_prim = Sdf.Layer.FindOrOpen(str(source)).defaultPrim
    if default_prim:
        stage.SetDefaultPrim(stage.GetPrimAtPath("/" + default_prim))
    if args.command == "inspect":
        report = inspect_materials(stage, objects)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, indent=2) + "\n")
    else:
        report = apply_overrides(stage, objects, json.loads(args.config.read_text()))
        args.output.parent.mkdir(parents=True, exist_ok=True)
        if not stage.GetRootLayer().Export(str(args.output)):
            raise RuntimeError(f"Could not export scene wrapper: {args.output}")
        args.output.with_suffix(".materials.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
