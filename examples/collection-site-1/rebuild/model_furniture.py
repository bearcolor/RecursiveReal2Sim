"""Independently model furniture after reviewing native candidates; no scan geometry or images are imported."""

import argparse
import json
import math
from pathlib import Path
import sys

import bpy
from mathutils import Vector


def finish(obj, name, material, bevel=0):
    obj.name = name
    obj["material_key"] = material
    if bevel:
        modifier = obj.modifiers.new("manufactured_edge", "BEVEL")
        modifier.width, modifier.segments = bevel, 3
        bpy.context.view_layer.objects.active = obj
        bpy.ops.object.modifier_apply(modifier=modifier.name)
    return obj


def box(name, center, size, material, bevel=.005):
    bpy.ops.mesh.primitive_cube_add(size=1, location=center)
    obj = bpy.context.object
    obj.dimensions = size
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    return finish(obj, name, material, bevel)


def tube(name, a, b, radius, material):
    a, b = Vector(a), Vector(b)
    bpy.ops.mesh.primitive_cylinder_add(vertices=20, radius=radius, depth=(b-a).length, location=(a+b)/2)
    obj = bpy.context.object
    obj.rotation_mode = "QUATERNION"
    obj.rotation_quaternion = (b-a).to_track_quat("Z", "Y")
    return finish(obj, name, material, .003)


def crest(name, x, width, lower, upper, material):
    # An arched board with physical thickness; the outline is independently designed.
    outline = [(-width/2, lower), (width/2, lower)]
    outline += [(width/2-width*i/24, upper+.06*math.sin(math.pi*i/24)) for i in range(25)]
    vertices = [(x+dx, y, z) for dx in [-.025, .025] for y, z in outline]
    count = len(outline)
    faces = [tuple(reversed(range(count))), tuple(range(count, count*2))]
    faces += [(i, (i+1)%count, (i+1)%count+count, i+count) for i in range(count)]
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(vertices, [], faces)
    mesh.update()
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.collection.objects.link(obj)
    finish(obj, name, material)


def bunk():
    for x in [-1.05, 1.05]:
        for y in [-.66, .66]:
            suffix = f"{x}_{y}"
            box("post_"+suffix, (x,y,.94), (.095,.095,1.88), "paint_white")
            box("post_cap_"+suffix, (x,y,1.88), (.12,.12,.04), "trim")
            bpy.ops.mesh.primitive_uv_sphere_add(segments=20, ring_count=12, radius=.047, location=(x,y,1.926))
            finish(bpy.context.object, "finial_"+suffix, "trim")
    for level, z in enumerate([.36, 1.43]):
        box(f"deck_{level}", (0,0,z-.04), (2.04,1.29,.055), "paint_white")
        box(f"mattress_{level}", (0,0,z+.025), (2.00,1.25,.085), "bedding", .035)
        for side in [-1,1]:
            y = side*.665
            box(f"side_rail_{level}_{side}", (0,y,z-.055), (2.03,.065,.14), "paint_white")
            if level == 1:
                box(f"guard_panel_{side}", (0,y,1.64), (2.02,.035,.24), "paint_blue")
                box(f"guard_border_{side}", (0,y,1.78), (2.02,.055,.042), "paint_white")
                box(f"guard_trim_{side}", (0,y,1.845), (2.04,.052,.027), "trim")
    for x in [-1.05,1.05]:
        box(f"lower_end_{x}", (x,0,.52), (.035,1.23,.26), "paint_blue")
        for z in [.36,.68]:
            box(f"lower_border_{x}_{z}", (x,0,z), (.06,1.24,.055), "paint_white")
        box(f"lower_trim_{x}", (x,0,.717), (.075,1.27,.025), "trim")
        crest(f"upper_end_{x}", x, 1.23, 1.44, 1.78, "paint_blue")
        crest(f"upper_crest_{x}", x, 1.25, 1.78, 1.81, "trim")
        box(f"upper_border_{x}", (x,0,1.44), (.065,1.24,.055), "paint_white")
    # Fixed ladder on the west side, with distinct rungs and open space beneath.
    for x in [-.83,-.43]:
        tube(f"ladder_stringer_{x}", (x,-.90,.02), (x,-.68,1.43), .025, "paint_white")
    for z in [.24,.49,.74,.99,1.24]:
        y = -.90+.22*z/1.43
        box(f"ladder_rung_{z}", (-.63,y,z), (.42,.075,.035), "trim")
    box("lower_pillow", (-.70,0,.465), (.40,.62,.105), "bedding", .05)


def clothes_rail():
    for x in [-.61,.61]:
        tube(f"foot_{x}", (x,-.26,.045), (x,.26,.045), .022, "metal_black")
        tube(f"upright_{x}", (x,0,.045), (x,0,1.59), .019, "metal_black")
        for y in [-.26,.26]:
            box(f"foot_cap_{x}_{y}", (x,y,.035), (.07,.07,.055), "metal_black")
        for z in [1.34,1.50]:
            outward = .11 if x > 0 else -.11
            tube(f"hook_{x}_{z}", (x,0,z), (x+outward,0,z+.045), .009, "metal_black")
    tube("hanging_bar", (-.61,0,1.54), (.61,0,1.54), .018, "metal_black")
    tube("lower_tie", (-.61,0,.13), (.61,0,.13), .012, "metal_black")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--kind", choices=["bunk", "clothes_rail"], required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(sys.argv[sys.argv.index("--")+1:])
    args.output.mkdir(parents=True, exist_ok=False)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    {"bunk": bunk, "clothes_rail": clothes_rail}[args.kind]()
    parts = []
    for obj in bpy.context.scene.objects:
        if obj.type != "MESH":
            continue
        parts.append({"name": obj.name, "material": obj["material_key"], "collision": True,
                      "vertices": [list(obj.matrix_world @ v.co) for v in obj.data.vertices],
                      "faces": [list(p.vertices) for p in obj.data.polygons]})
    (args.output/"geometry.json").write_text(json.dumps(parts)+"\n")
    bpy.ops.wm.save_as_mainfile(filepath=str(args.output/"model.blend"))
    print(f"Created {len(parts)} independent {args.kind} components")


if __name__ == "__main__":
    main()
