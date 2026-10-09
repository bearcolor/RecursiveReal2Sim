"""Create the partial scan background and a measured, editable two-link front-load appliance in Blender."""

import argparse
import json
import math
from pathlib import Path
import sys

import bpy
import numpy as np


def material(name, color):
    mat = bpy.data.materials.new(name)
    mat.diffuse_color = (*color, 1)
    mat.use_nodes = True
    nodes = mat.node_tree.nodes
    shader = nodes.get("Principled BSDF")
    shader.inputs["Base Color"].default_value = (*color, 1)
    shader.inputs["Roughness"].default_value = 0.35
    return mat


def part(name, location, dimensions, mat, parent, kind="cube", rotation=(0, 0, 0), collision=False):
    if kind == "cube":
        bpy.ops.mesh.primitive_cube_add()
    elif kind == "cylinder":
        bpy.ops.mesh.primitive_cylinder_add(vertices=64, radius=1, depth=2)
    elif kind == "torus":
        bpy.ops.mesh.primitive_torus_add(major_radius=0.235, minor_radius=0.021, major_segments=64, minor_segments=12)
    obj = bpy.context.object
    obj.name = name
    obj.dimensions = dimensions
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    obj.rotation_euler = rotation
    obj.location = location
    obj.parent = parent
    obj.data.materials.append(mat)
    obj["collision"] = collision
    return obj


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--prepared", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(sys.argv[sys.argv.index("--") + 1:])
    args.output.mkdir(parents=True, exist_ok=False)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scan = np.load(args.prepared / "scan.npz")
    mesh = bpy.data.meshes.new("scan_surface")
    mesh.from_pydata(scan["vertices"], [], scan["faces"])
    mesh.update()
    obj = bpy.data.objects.new("static_scan_background", mesh)
    bpy.context.collection.objects.link(obj)
    uv = mesh.uv_layers.new(name="st")
    uv.data.foreach_set("uv", scan["uv"][scan["faces"].ravel()].ravel())
    captured = material("captured_radiance", (0, 0, 0))
    texture = captured.node_tree.nodes.new("ShaderNodeTexImage")
    texture.image = bpy.data.images.load(str(args.prepared / "scan_color.png"))
    texture.image.pack()
    shader = captured.node_tree.nodes.get("Principled BSDF")
    captured.node_tree.links.new(texture.outputs["Color"], shader.inputs["Emission Color"])
    shader.inputs["Emission Strength"].default_value = 1
    mesh.materials.append(captured)
    body = material("charcoal_enamel", (0.07, 0.075, 0.09))
    black = material("door_black", (0.007, 0.009, 0.015))
    glass = material("tinted_glass_approximation", (0.016, 0.025, 0.035))
    silver = material("brushed_metal", (0.30, 0.32, 0.35))
    label = material("label", (0.55, 0.58, 0.65))
    root = bpy.data.objects.new("washer", None)
    base = bpy.data.objects.new("base_link", None)
    door = bpy.data.objects.new("door", None)
    for item in [root, base, door]:
        bpy.context.collection.objects.link(item)
    base.parent = root
    door.parent = root
    hinge = [0.25, 0.32, -0.02]
    door.location = hinge
    # Walls keep a real cavity; no solid box or full convex hull seals the front aperture.
    shell = [("left_wall", (-0.305, 0, 0), (0.03, 0.60, 0.86)),
             ("right_wall", (0.305, 0, 0), (0.03, 0.60, 0.86)),
             ("back", (0, -0.295, 0), (0.58, 0.03, 0.86)),
             ("top", (0, 0, 0.415), (0.58, 0.60, 0.03)),
             ("bottom", (0, 0, -0.415), (0.58, 0.60, 0.03)),
             ("control_panel", (0, 0.288, 0.34), (0.58, 0.025, 0.15)),
             ("bottom_panel", (0, 0.288, -0.355), (0.58, 0.025, 0.12)),
             ("front_left", (-0.278, 0.288, -0.01), (0.05, 0.025, 0.57)),
             ("front_right", (0.278, 0.288, -0.01), (0.05, 0.025, 0.57))]
    for name, position, size in shell:
        part(name, position, size, body, base, collision=True)
    # Drum walls are separate segments so their collisions retain an open interior.
    for i in range(32):
        angle = 2 * math.pi * i / 32
        part(f"drum_wall_{i:02}", (0.236 * math.cos(angle), 0.01, -0.02 + 0.236 * math.sin(angle)),
             (0.048, 0.49, 0.018), silver, base, rotation=(0, math.pi / 2 - angle, 0), collision=True)
    part("drum_back", (0, -0.225, -0.02), (0.47, 0.47, 0.014), silver, base,
         kind="cylinder", rotation=(math.pi / 2, 0, 0), collision=True)
    part("door_rim", (-0.25, 0, 0), (0.512, 0.512, 0.052), black, door, kind="torus", rotation=(math.pi / 2, 0, 0))
    part("door_window", (-0.25, 0, 0), (0.44, 0.44, 0.035), glass, door,
         kind="cylinder", rotation=(math.pi / 2, 0, 0), collision=True)
    part("door_handle", (-0.465, 0.024, 0), (0.025, 0.035, 0.13), black, door, collision=True)
    part("display", (0.16, 0.306, 0.34), (0.12, 0.008, 0.055), black, base)
    part("dial", (-0.04, 0.31, 0.34), (0.045, 0.045, 0.018), silver, base, kind="cylinder", rotation=(math.pi / 2, 0, 0))
    for i in range(3):
        part(f"button_{i}", (-0.13 - i * 0.04, 0.306, 0.34), (0.014, 0.008, 0.014), silver, base)
    part("small_label", (0.27, 0.306, 0.23), (0.035, 0.008, 0.04), label, base)
    geometry = {"hinge": hinge, "joint_reference": "washer/mrgspe:/mrgspe/joints/j_link_0", "links": {}}
    bpy.context.view_layer.update()
    for link in [base, door]:
        geometry["links"][link.name] = []
        for item in link.children:
            geometry["links"][link.name].append({"name": item.name,
                "vertices": [list(item.matrix_local @ vertex.co) for vertex in item.data.vertices],
                "faces": [list(p.vertices) for p in item.data.polygons],
                "color": list(item.data.materials[0].diffuse_color)[:3], "collision": item["collision"]})
    (args.output / "washer_geometry.json").write_text(json.dumps(geometry))
    manifest = json.loads((args.prepared / "scene_manifest.json").read_text())
    (args.output / "scene_manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    root.location = manifest["objects"][1]["position_xyz_m"]
    root.rotation_euler.z = math.radians(manifest["objects"][1]["yaw_deg"])
    second = root.copy()
    bpy.context.collection.objects.link(second)
    second.name = "washer_upper"
    second.location = manifest["objects"][2]["position_xyz_m"]
    for link in [base, door]:
        copy = link.copy()
        bpy.context.collection.objects.link(copy)
        copy.parent = second
        for item in link.children:
            child = item.copy()
            bpy.context.collection.objects.link(child)
            child.parent = copy
    scene = bpy.context.scene
    scene.world = bpy.data.worlds.new("World")
    scene.world.use_nodes = True
    scene.world.node_tree.nodes["Background"].inputs[0].default_value = (0.7, 0.7, 0.7, 1)
    scene.view_settings.view_transform = "Standard"
    bpy.ops.wm.save_as_mainfile(filepath=str(args.output / "collection_site.blend"))
    print("Saved editable Blender scene and two-link appliance geometry")


if __name__ == "__main__":
    main()
