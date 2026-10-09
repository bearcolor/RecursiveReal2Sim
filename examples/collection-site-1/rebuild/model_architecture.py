"""Build architectural components in Blender from measurements, without loading scan geometry."""

import argparse
import json
import math
from pathlib import Path
import sys

import bpy
from mathutils import Vector


PARTS = []


def record(obj, material, collision=True):
    obj["material_key"] = material
    obj["collision"] = collision
    PARTS.append(obj)
    return obj


def box(name, center, size, material, yaw=0, collision=True):
    bpy.ops.mesh.primitive_cube_add(size=1, location=center, rotation=(0, 0, math.radians(yaw)))
    obj = bpy.context.object
    obj.name = name
    obj.dimensions = size
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    return record(obj, material, collision)


def bar(name, a, b, width, height, material, collision=True):
    a, b = Vector(a), Vector(b)
    delta = b - a
    return box(name, (a + b) / 2, (delta.length, width, height), material, math.degrees(math.atan2(delta.y, delta.x)), collision)


def pipe(name, a, b, radius, material):
    a, b = Vector(a), Vector(b)
    delta = b - a
    bpy.ops.mesh.primitive_cylinder_add(vertices=16, radius=radius, depth=delta.length, location=(a + b) / 2)
    obj = bpy.context.object
    obj.name = name
    obj.rotation_mode = "QUATERNION"
    obj.rotation_quaternion = delta.to_track_quat("Z", "Y")
    return record(obj, material, False)


def slab(name, polygon, plane, thickness, material):
    vertices = [(x, y, plane[0] * x + plane[1] * y + plane[2] - dz) for dz in [0, thickness] for x, y in polygon]
    n = len(polygon)
    faces = [tuple(reversed(range(n))), tuple(range(n, 2 * n))]
    faces += [(i, (i + 1) % n, (i + 1) % n + n, i + n) for i in range(n)]
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(vertices, [], faces)
    mesh.update()
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.collection.objects.link(obj)
    return record(obj, material)


def facade(name, a, b, kind, floor=-0.21, glass_top=None, blinds=True, seam_width=.055):
    a, b = Vector((*a, 0)), Vector((*b, 0))
    length = (b - a).length
    direction = (b - a).normalized()
    top = 2.78 if kind == "partition" else 3.36
    if kind == "wall":
        bar(name, a + Vector((0, 0, (floor + top) / 2)), b + Vector((0, 0, (floor + top) / 2)), 0.16, top - floor, "wall")
        bar(name + "_skirting", a + Vector((0, 0, floor + 0.045)), b + Vector((0, 0, floor + 0.045)), 0.18, 0.09, "wood")
        return
    glass_top = glass_top if glass_top is not None else (2.3 if kind == "partition" else 2.95)
    bar(name + "_header", a + Vector((0, 0, (glass_top + top) / 2)), b + Vector((0, 0, (glass_top + top) / 2)),
        0.2, top - glass_top, "wall")
    if kind == "partition":
        bar(name + "_upper_infill", a + Vector((0,0,(top+3.42)/2)), b + Vector((0,0,(top+3.42)/2)),
            .16,3.42-top,"ceiling")
    count = round(length / (1.55 if kind == "partition" else 1.4))
    for i in range(count + 1):
        p = a + direction * (length * i / count)
        bar(f"{name}_mullion_{i}", p + Vector((0, 0, (floor + glass_top) / 2)),
            p + direction * seam_width + Vector((0, 0, (floor + glass_top) / 2)),
            .012 if seam_width < .02 else .065, glass_top - floor, "metal")
        if i == count:
            continue
        q = a + direction * (length * (i + 1) / count)
        spans = [(p, q)]
        if name == "facade_0" and p.y < 3.70 and q.y > 2.82:
            spans = []
            if p.y < 2.82:
                spans.append((p, p.lerp(q, (2.82 - p.y) / (q.y - p.y))))
            if q.y > 3.70:
                spans.append((p.lerp(q, (3.70 - p.y) / (q.y - p.y)), q))
        for j, (first, last) in enumerate(spans):
            bar(f"{name}_glass_{i}_{j}", first + Vector((0, 0, (floor + glass_top) / 2)),
                last + Vector((0, 0, (floor + glass_top) / 2)), 0.008, glass_top - floor, "glass")
        if kind == "window" and blinds:
            for j in range(18):
                z = 1.96 + j * 0.05
                bar(f"{name}_blind_{i}_{j}", p + Vector((0, 0, z)), q + Vector((0, 0, z)), 0.05, 0.035, "blind", False)
        elif kind == "partition":
            for j, (first, last) in enumerate(spans):
                for z in [0.22, 0.52, 0.92]:
                    bar(f"{name}_stripe_{i}_{j}_{int(z*100)}", first + Vector((0, 0, z)),
                        last + Vector((0, 0, z)), 0.011, 0.025, "frost", False)
    for z in [floor, 1.85 if kind == "window" else glass_top]:
        spans = [(a,b)]
        if name == "facade_0" and z == floor:
            # The glazed partition has a real doorway; a continuous bottom rail blocks the moving glass leaf.
            spans = [(a,a.lerp(b,(2.82-a.y)/(b.y-a.y))),(a.lerp(b,(3.70-a.y)/(b.y-a.y)),b)]
        for i,(first,last) in enumerate(spans):
            bar(name + f"_horizontal_{int(z*100)}_{i}",first+Vector((0,0,z)),last+Vector((0,0,z)),.075,.065,"metal")
    if kind == "window" and floor < 0:
        inward = Vector((direction.y, -direction.x, 0)) * 0.15
        for z in [0.03, 0.92]:
            pipe(name + f"_rail_{int(z*100)}", a + inward + Vector((0, 0, z)), b + inward + Vector((0, 0, z)), 0.023, "metal")
        for i in range(round(length / 0.16)):
            p = a + direction * (i * 0.16) + inward
            pipe(name + f"_rail_post_{i}", p + Vector((0, 0, 0.03)), p + Vector((0, 0, 0.92)), 0.011, "metal")


def measured_west_rooms(data):
    """Build separate walls and observed openings from fitted planes; rear-window details remain provisional."""
    west = data["west_rooms"]
    angle = math.radians(west["aligned_yaw_deg"])
    c,s = math.cos(angle),math.sin(angle)
    planes = {name:value["slope_intercept"] for name,value in west["planes"].items()}

    def world(x,y,z=0):
        return [c*x-s*y,s*x+c*y,z]

    def cross(vertical,horizontal):
        a,b = planes[vertical]
        d,e = planes[horizontal]
        x = (a*e+b)/(1-a*d)
        return [x,d*x+e]

    def along(vertical,y,z=0):
        a,b = planes[vertical]
        return world(a*y+b,y,z)

    def wall(name,a,b,low=-.21,high=2.85):
        center = (low+high)/2
        bar(name,[*a[:2],center],[*b[:2],center],.15,high-low,"wall")

    near = data["footprint_xy"][:2]
    inner_low,inner_high = cross("inner","south"),cross("inner","north")
    inner = [world(*inner_low)[:2],world(*inner_high)[:2]]
    slab("corridor_floor",[near[0],near[1],inner[1],inner[0]],data["floor"]["z_equals_ax_by_c"],.08,"wall")
    slab("corridor_ceiling",[near[0],near[1],inner[1],inner[0]],[0,0,2.65],-.08,"wall")
    facade("corridor_inner",inner[0],inner[1],"partition")
    for name,lower,upper in [("south","south","divider_south"),("middle","divider_south","divider_north"),
                             ("north","divider_north","north")]:
        rear = "rear_"+name
        corners = [cross("inner",lower),cross("inner",upper),cross(rear,upper),cross(rear,lower)]
        polygon = [world(*point)[:2] for point in corners]
        slab(f"west_{name}_floor",polygon,data["floor"]["z_equals_ax_by_c"],.08,"wood")
        slab(f"west_{name}_ceiling",polygon,[0,0,2.85],-.08,"ceiling")
        wall(f"west_{name}_side",polygon[0],polygon[3])
        if name == "north":
            wall("west_north_end",polygon[1],polygon[2])
        opening = next(item for item in west["openings"] if item["room"]==name)
        y0,y1 = opening["aligned_y_range"]
        bottom,top = opening["bottom"],opening["top"]
        wall(f"west_{name}_rear_left",along(rear,corners[3][1]),along(rear,y0))
        wall(f"west_{name}_rear_right",along(rear,y1),along(rear,corners[2][1]))
        wall(f"west_{name}_lintel",along(rear,y0),along(rear,y1),top,2.85)
        if bottom > -.19:
            wall(f"west_{name}_sill_wall",along(rear,y0),along(rear,y1),-.21,bottom)
        bar(f"west_{name}_glass",along(rear,y0,(bottom+top)/2),along(rear,y1,(bottom+top)/2),.008,top-bottom,"glass")
        for y in [y0,(y0+y1)/2,y1]:
            box(f"west_{name}_window_vertical_{y}",along(rear,y,(bottom+top)/2),(.07,.05,top-bottom),"metal",4.4)
        for z in [bottom,top,1.65 if name=="south" else 1.95]:
            bar(f"west_{name}_window_horizontal_{z}",along(rear,y0,z),along(rear,y1,z),.07,.05,"metal")
        if name == "south":
            a,b = planes[rear]
            for y in [y0+(y1-y0)*i/15 for i in range(16)]:
                pipe(f"west_south_rail_{y}",world(a*y+b+.12,y,-.14),world(a*y+b+.12,y,.90),.011,"metal")
            pipe("west_south_rail_top",world(a*y0+b+.12,y0,.90),world(a*y1+b+.12,y1,.90),.022,"metal")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--measurements", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(sys.argv[sys.argv.index("--") + 1:])
    args.output.mkdir(parents=True, exist_ok=False)
    data = json.loads(args.measurements.read_text())
    bpy.ops.object.select_all(action="SELECT")
    bpy.ops.object.delete(use_global=False)
    polygon = data["footprint_xy"]
    slab("floor", polygon, data["floor"]["z_equals_ax_by_c"], 0.08, "wood")
    slab("ceiling", polygon, data["ceiling"]["z_equals_ax_by_c"], -0.08, "ceiling")
    # Native wood grain is repeated on independently modeled boards, not baked from scan colors.
    from mathutils.geometry import intersect_point_tri_2d, tessellate_polygon
    footprint = [Vector((x, y, 0)) for x, y in polygon]
    triangles = tessellate_polygon([footprint])
    vertices, faces = [], []
    for i in range(138):
        x = -6.7 + i * 0.13
        for j in range(20):
            y = -5 + j * 0.92 + (i % 3) * 0.306
            corners = [(x, y), (x + 0.128, y), (x + 0.128, y + 0.918), (x, y + 0.918)]
            corners = [(a * 0.997 - b * 0.077, a * 0.077 + b * 0.997) for a, b in corners]
            if not all(any(intersect_point_tri_2d(Vector(c), *(footprint[k].xy for k in t)) for t in triangles) for c in corners):
                continue
            start = len(vertices)
            plane = data["floor"]["z_equals_ax_by_c"]
            vertices.extend((a, b, plane[0] * a + plane[1] * b + plane[2] + 0.0015) for a, b in corners)
            faces.append(tuple(range(start, start + 4)))
    mesh = bpy.data.meshes.new("floor_boards"); mesh.from_pydata(vertices, [], faces); mesh.update()
    obj = bpy.data.objects.new("floor_boards", mesh); bpy.context.collection.objects.link(obj); record(obj, "wood", False)
    for i, kind in [(0, "partition"), (3, "wall"), (4, "window"), (5, "wall")]:
        facade(f"facade_{i}", polygon[i], polygon[(i + 1) % len(polygon)], kind, blinds=(i != 4),
               seam_width=.008 if i==0 and "west_rooms" in data else .055)
    north_a, north_b = Vector(polygon[1]), Vector(polygon[2])
    split = north_a.lerp(north_b, (2.25 - north_a.x) / (north_b.x - north_a.x))
    facade("north_window", north_a, split, "window")
    facade("north_wall", split, north_b, "wall")
    east_a, east_b = Vector(polygon[2]), Vector(polygon[3])
    top = east_a.lerp(east_b, (10.3 - east_a.y) / (east_b.y - east_a.y))
    bottom = east_a.lerp(east_b, (7.0 - east_a.y) / (east_b.y - east_a.y))
    facade("east_north_wall", east_a, top, "wall")
    facade("east_window", top, bottom, "window", floor=0.8, glass_top=2.9)
    bar("east_window_spandrel", [*top, 0.3], [*bottom, 0.3], 0.16, 1.0, "wall")
    facade("east_middle_wall", bottom, east_b, "wall")
    if "west_rooms" in data:
        measured_west_rooms(data)
    else:
        # Historical prototype retained for reproducibility; later measurements replace these approximate rooms.
        p0, p1 = polygon[:2]
        back = [[p0[0] - 2.3, p0[1]], [p1[0] - 2.3, p1[1]]]
        slab("corridor_floor", [p0, p1, back[1], back[0]], data["floor"]["z_equals_ax_by_c"], 0.08, "wall")
        slab("corridor_ceiling", [p0, p1, back[1], back[0]], [0, 0, 2.65], -0.08, "wall")
        facade("corridor_inner", back[0], back[1], "partition")
        outer = [[back[0][0] - 4.5, back[0][1]], [back[1][0] - 4.5, back[1][1]]]
        slab("west_rooms_floor", [back[0], back[1], outer[1], outer[0]], data["floor"]["z_equals_ax_by_c"], 0.08, "wood")
        slab("west_rooms_ceiling", [back[0], back[1], outer[1], outer[0]], [0, 0, 2.85], -0.08, "ceiling")
        facade("west_rooms_outer", outer[0], outer[1], "window", blinds=False)
        for i, y in enumerate([0.45, 6.05, 11.2]):
            bar(f"west_room_divider_{i}", [-12.6, y - 0.25, 1.25], [-7.6, y + 0.13, 1.25], 0.15, 2.9, "wall")
    for i, (x, y, sx, sy) in enumerate([(0.0, 3.8, 0.8, 0.82), (0.4, -4.0, 0.75, 0.65),
                                      (-0.8, 11.8, 0.76, 0.74), (8.0, -3.5, 0.74, 0.72), (7.9, 4.3, 0.65, 0.7)]):
        box(f"column_{i}", [x, y, 1.38], [sx, sy, 3.18], "wall", 4.4)
    for i, x in enumerate([-4.4, -0.35, 3.5, 7.7]):
        bar(f"beam_y_{i}", [x + 0.63, -4, 2.98], [x - 0.6, 12, 2.98], 0.32, 0.6, "ceiling")
    for i, y in enumerate([-0.4, 3.7, 7.65]):
        bar(f"beam_x_{i}", [-5.5, y - 0.45, 3.01], [9.0 if i < 2 else 7.4, y + 0.65, 3.01], 0.35, 0.55, "ceiling")
    for i, y in enumerate([-3.4, -1, 1.5, 4.5, 6.8, 9.5]):
        pipe(f"service_pipe_x_{i}", [-5.3, y - 0.4, 2.58], [7.7, y + 0.6, 2.58], 0.026, "ceiling")
    for i, x in enumerate([-2.0, 2.2, 6.7]):
        pipe(f"service_pipe_y_{i}", [x + 0.55, -3.7, 2.6], [x - 0.65, 11.7, 2.6], 0.07, "ceiling")
    duct = [[9.7, -3.4, 2.58], [9.5, -2, 2.58], [7.1, 0.3, 2.58], [6.95, 4, 2.58],
            [6.6, 8.9, 2.58], [1.25, 8.6, 2.58], [1.05, 12, 2.58]]
    for i, (a, b) in enumerate(zip(duct, duct[1:])):
        pipe(f"ventilation_duct_{i}", a, b, 0.22, "ceiling")
    for light in data["lights"]:
        x, y, z = light["position"]
        box(light["id"] + "_housing", [x, y, z + 0.028], [0.17, 1.22, 0.065], "ceiling", light["yaw_deg"], False)
        box(light["id"], [x, y, z - 0.008], light["size"], "light", light["yaw_deg"], False)
        for dy in [-0.4, 0.4]:
            pipe(light["id"] + f"_suspension_{dy}", [x, y + dy, z + 0.05], [x, y + dy, 2.75], 0.008, "metal")
    for i, (x, y) in enumerate([[-2.1, -0.5], [4.2, 0.0], [-2.7, 7.5], [3.8, 8.0]]):
        box(f"air_conditioner_{i}", [x, y, 2.37], [0.9, 0.9, 0.12], "cream", 4.4, False)
        box(f"air_conditioner_{i}_grille", [x, y, 2.302], [0.67, 0.67, 0.02], "blind", 4.4, False)
        for j in range(20):
            box(f"ac_{i}_slat_{j}", [x - 0.3 + j * 0.03, y, 2.285], [0.008, 0.62, 0.008], "cream", 4.4, False)
    bpy.context.view_layer.update()
    output = []
    for obj in PARTS:
        matrix = obj.matrix_world
        output.append({"name": obj.name, "material": obj["material_key"], "collision": bool(obj["collision"]),
                       "vertices": [list(matrix @ v.co) for v in obj.data.vertices],
                       "faces": [list(p.vertices) for p in obj.data.polygons]})
    bpy.ops.wm.save_as_mainfile(filepath=str((args.output / "architecture.blend").resolve()))
    (args.output / "architecture_geometry.json").write_text(json.dumps(output, separators=(",", ":")) + "\n")
    (args.output / "architecture.json").write_text(json.dumps(data, indent=2) + "\n")
    print(f"Built {len(output)} independent architectural parts; no source mesh imported")


if __name__ == "__main__":
    main()
