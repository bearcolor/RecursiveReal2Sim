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


def metal_counter(sink=False):
    # Local X is the long edge, -Y is the operating side. Back panels are fixed, not drawers.
    width, depth, height = 1.64, .48, .80
    for x in [-width/2+.016, width/2-.016]:
        for y in [-depth/2+.02, depth/2-.02]:
            tube(f"leg_{x}_{y}", (x,y,.015), (x,y,height-.03), .012, "steel")
        box(f"end_{x}", (x,0,.44), (.018,depth-.04,.68), "gray")
    box("bottom", (0,0,.095), (width-.04,depth-.04,.018), "gray")
    box("kickplate", (0,-depth/2+.04,.052), (width-.04,.016,.075), "steel")
    for index in range(3):
        box(f"back_panel_{index}", (0,depth/2-.008,.21+index*.22), (width-.04,.014,.214), "gray")
    box("back_wood_edge", (0,depth/2,.765), (width,.022,.038), "trim")
    if not sink:
        box("steel_worktop", (0,0,.785), (width+.012,depth+.016,.03), "steel")
    else:
        # Open basin at +X. Four rim strips leave a true opening; separate walls preserve the cavity.
        cx, opening_w, opening_d = .51, .48, .34
        left = cx-opening_w/2
        box("worktop_left", ((-width/2+left)/2,0,.785), (left+width/2,depth+.016,.03), "steel")
        right = cx+opening_w/2
        box("worktop_right", ((right+width/2)/2,0,.785), (width/2-right,depth+.016,.03), "steel")
        for side in [-1,1]:
            box(f"rim_{side}", (cx,side*(depth+opening_d)/4,.785), (opening_w,(depth-opening_d)/2+.008,.03), "steel")
            box(f"basin_x_{side}", (cx+side*(opening_w/2-.009),0,.70), (.018,opening_d,.17), "steel", .008)
            box(f"basin_y_{side}", (cx,side*(opening_d/2-.009),.70), (opening_w-.035,.018,.17), "steel", .008)
        box("basin_bottom", (cx,0,.622), (opening_w-.035,opening_d-.035,.018), "steel", .008)
        tube("tap_riser", (cx,.211,.8), (cx,.211,1.04), .013, "steel")
        tube("tap_spout", (cx,.211,1.04), (cx,.075,1.04), .013, "steel")
        tube("tap_nozzle", (cx,.075,1.04), (cx,.075,1.008), .014, "steel")
    joints = []
    door_width = (width-.04)/4
    for index in range(4):
        center = -width/2+.02+(index+.5)*door_width
        hinge_left = index % 2 == 0
        origin = [center+(-1 if hinge_left else 1)*(door_width/2-.003), -depth/2-.006, .43]
        link = f"door_{index}"
        door = box(link, (center,-depth/2-.006,.435), (door_width-.008,.018,.652), "blue" if sink else "gray", .003)
        grip = box(f"grip_{index}", (center,-depth/2-.019,.753), (door_width-.035,.025,.016), "metal_black", .003)
        for obj in [door, grip]:
            obj["link"] = link
            obj["link_origin"] = origin
        joints.append({"name": f"hinge_{index}", "body0": "base_link", "body1": link, "origin": origin, "axis": "Z",
                       "type": "revolute", "limits": [-100,0] if hinge_left else [0,100],
                       "reference": "metal_bottom_cabinet/bbjuqu:j_leftdoor,j_rightdoor; vertical hinge, frames resized"})
    return joints


def office_desk(reception=False):
    width, depth, height = (1.58,.58,.80) if reception else (1.42,.48,.70)
    box("top", (0,0,height-.016), (width,depth,.032), "dark_wood")
    for side in [-1,1]:
        box(f"side_{side}", (side*(width/2-.024),0,(height-.032)/2), (.034,depth-.02,height-.032), "dark_wood")
    if reception:
        box("modesty_panel", (0,depth/2-.026,.365), (width-.065,.028,.69), "dark_wood")
    else:
        box("back_stretcher", (0,depth/2-.026,.50), (width-.065,.025,.18), "dark_wood")


def shower_cabin():
    # Quarter-round enclosure: the two curved leaves rotate around the curved track's center.
    # This is an equivalent one-DOF track mechanism, with separate inner/outer radii to retain clearance.
    corner = Vector((-.45,.45,0))

    def point(radius, angle, z):
        angle = math.radians(angle)
        return corner+Vector((radius*math.cos(angle),radius*math.sin(angle),z))

    def panel(name, start, end, radius, link=None):
        for index in range(8):
            a, b = start+(end-start)*index/8, start+(end-start)*(index+1)/8
            vertices = [point(r,t,z) for r in [radius-.003,radius+.003] for t in [a,b] for z in [.15,1.98]]
            faces = [(1,3,2,0),(6,7,5,4),(4,5,1,0),(3,7,6,2),(2,6,4,0),(5,7,3,1)]
            mesh = bpy.data.meshes.new(name)
            mesh.from_pydata(vertices,[],faces)
            mesh.update()
            obj = bpy.data.objects.new(f"{name}_{index}",mesh)
            bpy.context.collection.objects.link(obj)
            finish(obj,obj.name,"glass")
            if link:
                obj["link"], obj["link_origin"] = link, list(corner)

    # Independent tray mesh, not an enclosure-sized convex collider.
    outline = [corner]+[point(.91,-90+90*i/32,0) for i in range(33)]
    vertices = [list(p+Vector((0,0,z))) for z in [.015,.14] for p in outline]
    count = len(outline)
    faces = [tuple(reversed(range(count))),tuple(range(count,count*2))]
    faces += [(i,(i+1)%count,(i+1)%count+count,i+count) for i in range(count)]
    mesh = bpy.data.meshes.new("tray"); mesh.from_pydata(vertices,[],faces); mesh.update()
    obj = bpy.data.objects.new("tray",mesh); bpy.context.collection.objects.link(obj); finish(obj,"tray","paint_white")
    for z in [.15,2.0]:
        for i in range(24):
            tube(f"curved_track_{z}_{i}",point(.90,-90+90*i/24,z),point(.90,-90+90*(i+1)/24,z),.015,"steel")
    for angle in [-90,0]:
        tube(f"corner_post_{angle}",point(.90,angle,.14),point(.90,angle,2.0),.018,"steel")
    box("rear_wall",(0,.438,1.06),(.90,.012,1.84),"panel_pale")
    box("side_wall",(-.438,0,1.06),(.012,.90,1.84),"panel_pale")
    panel("fixed_left",-90,-63,.90)
    panel("fixed_right",-27,0,.90)
    joints = []
    for name,start,end,limits in [("sliding_left",-65,-45,[-24,0]),("sliding_right",-45,-25,[0,24])]:
        panel(name,start,end,.875,name)
        angle = end-2 if name.endswith("left") else start+2
        handle = tube(name+"_handle",point(.84,angle,.91),point(.84,angle,1.20),.009,"steel")
        handle["link"], handle["link_origin"] = name,list(corner)
        joints.append({"name": name+"_track", "body0": "base_link", "body1": name, "origin": list(corner), "axis": "Z",
                       "type": "revolute", "limits": limits,
                       "reference": "shower_stall/gqxmqf:j_door; vertical revolute API, redesigned as curved-track equivalent"})
    tube("shower_bar",(-.41,.35,.65),(-.41,.35,1.76),.012,"steel")
    tube("shower_head",(-.41,.35,1.76),(-.27,.21,1.76),.04,"steel")
    return joints


def rectangular_shower():
    """North enclosure is rectangular; its sliding leaf uses the native tprpvb prismatic joint structure."""
    box("tray",(0,0,.075),(1.08,.90,.15),"paint_white",.012)
    box("rear_panel",(0,.442,1.10),(1.05,.014,1.90),"panel_pale",.002)
    box("left_panel",(-.532,0,1.10),(.014,.88,1.90),"panel_pale",.002)
    box("right_panel",(.532,0,1.10),(.012,.88,1.90),"glass",.002)
    for x in [-.535,.535]:
        for y in [-.445,.445]:
            box(f"post_{x}_{y}",(x,y,1.10),(.022,.022,1.94),"metal_black",.003)
    for z in [.15,2.06]:
        for y in [-.445,.445]:
            box(f"rail_{z}_{y}",(0,y,z),(1.09,.025,.026),"metal_black",.003)
        for x in [-.535,.535]:
            box(f"side_rail_{z}_{x}",(x,0,z),(.025,.91,.026),"metal_black",.003)
    box("fixed_front_glass",(.283,-.422,1.10),(.49,.006,1.88),"glass",.001)
    origin = [-.23,-.452,1.10]
    door = box("sliding_frosted_glass",origin,(.60,.006,1.88),"frosted_glass",.001)
    door["link"],door["link_origin"] = "sliding_leaf",origin
    for x in [-.526,.066]:
        frame = box(f"door_edge_{x}",(x,-.452,1.10),(.015,.014,1.91),"metal_black",.002)
        frame["link"],frame["link_origin"] = "sliding_leaf",origin
    handle = tube("door_handle",(.033,-.48,.84),(.033,-.48,1.06),.008,"metal_black")
    handle["link"],handle["link_origin"] = "sliding_leaf",origin
    tube("shower_bar",(.22,.418,1.04),(.22,.418,1.70),.012,"metal_black")
    tube("hand_shower",(.22,.385,1.64),(.22,.34,1.74),.035,"metal_black")
    for i in range(20):
        a,b = math.pi*i/20,math.pi*(i+1)/20
        tube(f"hose_{i}",(.07+.15*math.cos(a),.39,1.04-.40*math.sin(a)),
             (.07+.15*math.cos(b),.39,1.04-.40*math.sin(b)),.006,"metal_black")
    tube("hose_rise",(-.08,.39,1.04),(-.08,.39,1.57),.006,"metal_black")
    return [{"name":"door_slide","body0":"base_link","body1":"sliding_leaf","origin":origin,"axis":"X",
             "type":"prismatic","limits":[0,.43],
             "reference":"sliding_door/tprpvb:j_movingpart; linear joint, frames/axis/travel resized; mechanism inferred from overlap"}]


def upholstered_bed(width=1.04):
    """Measured narrow blue bed: independent padded frame and geometric folds, no scan-derived surface."""
    for x in [-.88,.88]:
        for y in [-width/2+.09,width/2-.09]:
            box(f"foot_{x}_{y}",(x,y,.07),(.07,.07,.14),"dark_wood",.008)
    box("padded_base",(0,0,.255),(1.98,width,.27),"blue_fabric",.045)
    box("mattress",(0,0,.425),(1.96,width-.03,.15),"white_fabric",.045)
    outline = [(-.52,.22),(.52,.22),(.52,.91),(.48,1.015),(.30,1.055),(.15,1.13),(0,1.15),
               (-.15,1.13),(-.30,1.055),(-.48,1.015),(-.52,.91)]
    for name,x,thickness,scale,material in [("head_border",-1.01,.11,1,"blue_fabric"),
                                          ("head_padding",-.95,.04,.90,"white_fabric")]:
        points = [(y*scale*width/1.04,.22+(z-.22)*scale) for y,z in outline]
        vertices = [(x+dx,y,z) for dx in [-thickness/2,thickness/2] for y,z in points]
        count = len(points)
        faces = [tuple(reversed(range(count))),tuple(range(count,count*2))]
        faces += [(i,(i+1)%count,(i+1)%count+count,i+count) for i in range(count)]
        mesh = bpy.data.meshes.new(name); mesh.from_pydata(vertices,[],faces); mesh.update()
        obj = bpy.data.objects.new(name,mesh); bpy.context.collection.objects.link(obj); finish(obj,name,material,.022)
    # Blanket is a rigid bedding approximation for stage 2; cloth manipulation remains unimplemented.
    vertices, faces = [],[]
    nx,ny = 64,48
    for i in range(nx+1):
        x = -.77+1.9*i/nx
        for j in range(ny+1):
            y = -(width/2+.13)+(width+.26)*j/ny
            z = .515-max(abs(y)-(width/2-.025),0)*1.5-max(x-.99,0)*1.65
            z += .010*math.sin(27*x+4*math.sin(8*y))+.005*math.cos(40*y-7*x)
            vertices.append((x,y,z))
    for i in range(nx):
        for j in range(ny):
            a = i*(ny+1)+j
            faces.append((a,a+ny+1,a+ny+2,a+1))
    mesh = bpy.data.meshes.new("blanket"); mesh.from_pydata(vertices,[],faces); mesh.update()
    obj = bpy.data.objects.new("blanket",mesh); bpy.context.collection.objects.link(obj); finish(obj,"blanket","quilt")
    bpy.context.view_layer.objects.active = obj
    modifier = obj.modifiers.new("cloth_thickness","SOLIDIFY"); modifier.thickness = .008
    bpy.ops.object.modifier_apply(modifier=modifier.name)
    box("pillow",(-.70,0,.55),(.34,.60,.105),"white_fabric",.045)


def curved_trim(name, points, radius, material):
    curve = bpy.data.curves.new(name,"CURVE")
    curve.dimensions,curve.bevel_depth,curve.bevel_resolution = "3D",radius,3
    spline = curve.splines.new("POLY")
    spline.points.add(len(points)-1)
    for point,xyz in zip(spline.points,points):
        point.co = (*xyz,1)
    obj = bpy.data.objects.new(name,curve)
    bpy.context.collection.objects.link(obj)
    bpy.context.view_layer.objects.active = obj
    obj.select_set(True)
    bpy.ops.object.convert(target="MESH")
    finish(bpy.context.object,name,material)
    obj.select_set(False)


def ornate_bed():
    """Cream king bed measured in seeds 6105/6106; independently designed tufting and curved metal trim."""
    width = 1.82
    for x in [-.91,.92]:
        for y in [-.79,.79]:
            box(f"foot_{x}_{y}",(x,y,.09),(.085,.085,.18),"cream",.02)
    box("base",(0,0,.26),(2.06,width,.27),"cream",.045)
    box("mattress",(0,0,.443),(2.0,width-.06,.16),"white_fabric",.055)
    # Real surface depressions around staggered buttons, not an image of upholstery.
    buttons = [(row,col*.225+(row%2)*.1125,.62+row*.155) for row in range(4) for col in range(-3,4)]
    vertices,faces = [],[]
    ny,nz = 96,60
    for i in range(ny+1):
        y = -.87+1.74*i/ny
        top = 1.27+.09*math.cos(math.pi*y/.87)+.025*math.cos(3*math.pi*y/.87)
        for j in range(nz+1):
            z = .40+(top-.40)*j/nz
            depression = sum(.027*math.exp(-((y-by)**2+(z-bz)**2)/.0009) for _,by,bz in buttons)
            x = -.978+.025*math.sin(math.pi*j/nz)-depression
            vertices.append((x,y,z))
    for i in range(ny):
        for j in range(nz):
            a = i*(nz+1)+j
            faces.append((a,a+nz+1,a+nz+2,a+1))
    mesh = bpy.data.meshes.new("tufted_head"); mesh.from_pydata(vertices,[],faces); mesh.update()
    obj = bpy.data.objects.new("tufted_head",mesh); bpy.context.collection.objects.link(obj)
    finish(obj,"tufted_head","cream_fabric")
    bpy.context.view_layer.objects.active = obj
    mod = obj.modifiers.new("padding_thickness","SOLIDIFY"); mod.thickness,mod.offset = .085,-1
    bpy.ops.object.modifier_apply(modifier=mod.name)
    for row,y,z in buttons:
        bpy.ops.mesh.primitive_uv_sphere_add(segments=12,ring_count=8,radius=.010,location=(-.966,y,z))
        finish(bpy.context.object,f"tuft_button_{row}_{y}","cream")
    for offset,label in [(0,"inner"),(.105,"outer")]:
        points = []
        for i in range(97):
            y = -.89+1.78*i/96
            z = 1.27+.09*math.cos(math.pi*y/.87)+.025*math.cos(3*math.pi*y/.87)
            z += offset*math.sin(math.pi*i/96)**.6
            points.append((-1.01,y,z))
        curved_trim(f"head_{label}_trim",points,.018,"gold")
    for side in [-1,1]:
        tube(f"head_post_{side}",(-1.02,side*.89,.08),(-1.01,side*.89,1.195),.025,"gold")
    box("low_footboard",(1.015,0,.235),(.095,width,.34),"cream",.04)
    curved_trim("foot_top",[(1.067,-.88+1.76*i/64,.41+.045*math.cos(math.pi*(-1+2*i/64))) for i in range(65)],.012,"gold")
    vertices,faces = [],[]
    nx,ny = 80,72
    for i in range(nx+1):
        x = -.70+1.82*i/nx
        for j in range(ny+1):
            y = -1.02+2.04*j/ny
            z = .54-max(abs(y)-.86,0)*1.15-max(x-.96,0)*1.7
            z += .009*math.sin(23*x+5*math.sin(7*y))+.006*math.cos(32*y-8*x)
            vertices.append((x,y,z))
    for i in range(nx):
        for j in range(ny):
            a = i*(ny+1)+j
            faces.append((a,a+ny+1,a+ny+2,a+1))
    mesh = bpy.data.meshes.new("duvet"); mesh.from_pydata(vertices,[],faces); mesh.update()
    obj = bpy.data.objects.new("duvet",mesh); bpy.context.collection.objects.link(obj); finish(obj,"duvet","quilt")
    bpy.context.view_layer.objects.active = obj
    mod = obj.modifiers.new("cloth_thickness","SOLIDIFY"); mod.thickness = .008
    bpy.ops.object.modifier_apply(modifier=mod.name)
    for y in [-.43,.43]:
        pillow = box(f"pillow_{y}",(-.68,y,.605),(.37,.68,.135),"quilt",.06)
        pillow.rotation_euler[1] = -.12


def drawer_vanity():
    """Measured 1 m floating basin with two working drawers; local -Y faces the room."""
    width,depth = 1.0,.48
    for s in [-1,1]:
        box(f"side_{s}",(s*.486,0,.22),(.022,depth,.44),"gray")
    box("back",(0,.23,.22),(.95,.02,.44),"gray")
    box("bottom",(0,0,.015),(.95,.44,.025),"gray")
    for s in [-1,1]:
        box(f"rim_x_{s}",(s*.43,0,.495),(.14,depth,.07),"paint_white",.012)
        box(f"rim_y_{s}",(0,s*.196,.495),(.74,.088,.07),"paint_white",.012)
        box(f"basin_x_{s}",(s*.356,0,.43),(.021,.32,.11),"paint_white",.009)
        box(f"basin_y_{s}",(0,s*.146,.43),(.70,.02,.11),"paint_white",.009)
    box("basin_bottom",(0,0,.382),(.70,.28,.019),"paint_white",.009)
    tube("tap_riser",(0,.199,.53),(0,.199,.71),.016,"steel")
    tube("tap_spout",(0,.199,.70),(0,.08,.70),.016,"steel")
    joints = []
    for i,z in enumerate([.112,.315]):
        origin = [0,0,z]
        parts = [box(f"drawer_front_{i}",(0,-.249,z),(.955,.024,.184),"gray",.004),
                 box(f"drawer_bottom_{i}",(0,-.008,z-.08),(.89,.42,.016),"gray",.003),
                 box(f"drawer_back_{i}",(0,.193,z-.033),(.89,.016,.11),"gray",.003),
                 box(f"grip_{i}",(0,-.266,z+.086),(.91,.025,.012),"metal_black",.002)]
        for side in [-1,1]:
            parts.append(box(f"drawer_side_{i}_{side}",(side*.44,-.008,z-.033),(.016,.39,.11),"gray",.003))
        for part in parts:
            part["link"],part["link_origin"] = f"drawer_{i}",origin
        joints.append({"name":f"drawer_slide_{i}","body0":"base_link","body1":f"drawer_{i}","origin":origin,
                       "type":"prismatic","axis":"Y","limits":[-.31,0],
                       "reference":"furniture_sink/xiybkb:j_drawer0,j_drawer1, native +X travel .277 m; local -Y travel resized"})
    return joints


def floating_vanity():
    width,depth = .70,.43
    for side in [-1,1]:
        box(f"side_{side}",(side*(width/2-.009),0,.18),(.018,depth,.36),"gray")
    box("back",(0,depth/2-.009,.18),(width-.035,.018,.36),"gray")
    box("bottom",(0,0,.009),(width-.035,depth-.018,.018),"gray")
    for side in [-1,1]:
        box(f"basin_rim_x_{side}",(side*.30,0,.395),(.10,depth+.01,.05),"paint_white")
        box(f"basin_rim_y_{side}",(0,side*.177,.395),(.50,.085,.05),"paint_white")
        box(f"basin_wall_x_{side}",(side*.241,0,.344),(.018,.27,.10),"paint_white")
        box(f"basin_wall_y_{side}",(0,side*.126,.344),(.47,.018,.10),"paint_white")
    box("basin_bottom",(0,0,.301),(.47,.24,.016),"paint_white",.008)
    tube("faucet",(0,.185,.42),(0,.185,.57),.015,"steel")
    tube("spout",(0,.185,.555),(0,.06,.555),.013,"steel")
    joints = []
    for i,side in enumerate([-1,1]):
        origin = [side*(width/2-.023),-depth/2-.009,.18]
        link = f"door_{i}"
        door = box(link,(side*width/4,-depth/2-.009,.18),(width/2-.025,.018,.342),"gray",.003)
        grip = box(f"grip_{i}",(side*width/4,-depth/2-.02,.355),(width/2-.065,.017,.013),"metal_black",.002)
        for obj in [door,grip]:
            obj["link"], obj["link_origin"] = link,origin
        joints.append({"name": f"hinge_{i}", "body0": "base_link", "body1": link, "origin": origin, "axis": "Z",
                       "type": "revolute", "limits": [-100,0] if side<0 else [0,100],
                       "reference": "metal_bottom_cabinet/bbjuqu: paired vertical hinges, resized for measured vanity"})
    return joints


def wire_shelf():
    """Open five-tier rack measured in seed 6103 view_005; individual wire colliders preserve the openings."""
    for x in [-.44,.44]:
        for y in [-.15,.15]:
            tube(f"upright_{x}_{y}",(x,y,.02),(x,y,1.65),.011,"metal_black")
            box(f"foot_{x}_{y}",(x,y,.012),(.032,.032,.024),"metal_black",.004)
    for level,z in enumerate([.10,.46,.82,1.18,1.57]):
        for y in [-.15,.15]:
            tube(f"shelf_{level}_edge_{y}",(-.44,y,z),(.44,y,z),.010,"metal_black")
            tube(f"shelf_{level}_lip_{y}",(-.44,y,z+.035),(.44,y,z+.035),.005,"metal_black")
        for x in [-.44,.44]:
            tube(f"shelf_{level}_end_{x}",(x,-.15,z),(x,.15,z),.010,"metal_black")
        for index in range(23):
            x = -.42+.84*index/22
            tube(f"shelf_{level}_wire_{index}",(x,-.15,z),(x,.15,z),.0025,"metal_black")
    for low,high in [(.46,1.18),(1.18,1.57)]:
        tube(f"rear_brace_{low}",(-.44,.15,low),(.44,.15,high),.004,"metal_black")


def annulus_segments(name, radius, outer, y_front, y_back, z_center, material, square=False, link=None, origin=None):
    for index in range(32):
        angles = [2*math.pi*index/32,2*math.pi*(index+1)/32]
        vertices = []
        for y in [y_front,y_back]:
            for r in [radius,outer]:
                for angle in angles:
                    length = r/max(abs(math.cos(angle)),abs(math.sin(angle))) if square and r==outer else r
                    vertices.append((length*math.cos(angle),y,z_center+length*math.sin(angle)))
        faces = [(0,2,3,1),(4,5,7,6),(0,1,5,4),(2,6,7,3),(0,4,6,2),(1,3,7,5)]
        mesh = bpy.data.meshes.new(name);mesh.from_pydata(vertices,[],faces);mesh.update()
        obj = bpy.data.objects.new(f"{name}_{index}",mesh);bpy.context.collection.objects.link(obj);finish(obj,obj.name,material)
        if link:
            obj["link"],obj["link_origin"] = link,origin


def mini_washer():
    """Small appliance measured below the east sink; real front opening and hinged glass door."""
    for x in [-.22,.22]:
        box(f"side_{x}",(x,0,.31),(.02,.47,.62),"paint_white",.009)
    box("rear",(0,.228,.31),(.44,.018,.62),"paint_white",.008)
    box("base",(0,0,.022),(.44,.46,.044),"paint_white",.008)
    box("top",(0,0,.608),(.45,.47,.024),"paint_white",.010)
    annulus_segments("front_opening",.183,.23,-.25,-.224,.29,"paint_white",square=True)
    box("control_panel",(0,-.237,.568),(.46,.032,.10),"paint_white",.008)
    box("bottom_front",(0,-.236,.035),(.46,.03,.045),"paint_white",.008)
    annulus_segments("drum",.177,.181,-.22,.14,.29,"steel")
    tube("drum_back",(0,.14,.29),(0,.15,.29),.179,"steel")
    origin = [-.198,-.268,.29]
    annulus_segments("door_frame",.17,.195,-.278,-.256,.29,"metal_black",link="door",origin=origin)
    glass = tube("door_glass",(0,-.270,.29),(0,-.276,.29),.174,"dark_glass")
    glass["link"],glass["link_origin"] = "door",origin
    handle = box("door_handle",(.185,-.292,.30),(.035,.03,.12),"paint_white",.012)
    handle["link"],handle["link_origin"] = "door",origin
    tube("control_dial",(.155,-.251,.57),(.155,-.262,.57),.027,"paint_white")
    box("display",(-.03,-.257,.568),(.080,.005,.027),"metal_black",.002)
    return [{"name":"door_hinge","body0":"base_link","body1":"door","origin":origin,"axis":"Z",
             "type":"revolute","limits":[-115,0],"reference":"washer/ynwamu:j_door; native vertical hinge, front/local frames resized"}]


def top_washer():
    for x in [-.268,.268]:
        box(f"side_{x}",(x,0,.435),(.022,.53,.85),"appliance_gray",.012)
    box("front",(0,-.255,.42),(.54,.024,.82),"appliance_gray",.024)
    box("rear",(0,.255,.43),(.54,.024,.84),"appliance_gray",.01)
    box("bottom",(0,0,.032),(.54,.53,.064),"appliance_gray",.01)
    for x in [-.247,.247]:
        box(f"top_side_{x}",(x,0,.845),(.048,.53,.025),"appliance_gray",.012)
    box("control_strip",(0,-.235,.853),(.46,.060,.027),"metal_black",.008)
    for index in range(6):
        tube(f"button_{index}",(-.04+index*.042,-.235,.867),(-.04+index*.042,-.235,.871),.008,"paint_white")
    origin = [0,.236,.862]
    lid = box("glass_lid",(0,.016,.862),(.44,.435,.006),"blue_glass",.002)
    lid["link"],lid["link_origin"] = "lid",origin
    for x in [-.224,.224]:
        edge = box(f"lid_edge_{x}",(x,.018,.862),(.014,.445,.014),"appliance_gray",.004)
        edge["link"],edge["link_origin"] = "lid",origin
    for y in [-.205,.239]:
        edge = box(f"lid_end_{y}",(0,y,.862),(.45,.014,.014),"appliance_gray",.004)
        edge["link"],edge["link_origin"] = "lid",origin
    return [{"name":"lid_hinge","body0":"base_link","body1":"lid","origin":origin,"axis":"X",
             "type":"revolute","limits":[-85,0],"reference":"washer/zgzvcv:j_link_0; horizontal lid hinge, local axis/frame resized"}]


def laundry_sink():
    for x in [-.588,0,.588]:
        box(f"support_panel_{x}",(x,0,.445),(.024,.58,.85),"appliance_gray",.004)
    box("cabinet_back",(-.30,.278,.445),(.58,.025,.85),"appliance_gray",.004)
    box("cabinet_bottom",(-.30,0,.047),(.58,.56,.035),"appliance_gray",.004)
    for y in [-.276,.276]:
        box(f"counter_rim_{y}",(0,y,.888),(1.20,.05,.025),"steel",.006)
    box("counter_left",(-.575,0,.888),(.05,.52,.025),"steel",.005)
    box("counter_worktop",(.305,0,.888),(.59,.52,.025),"steel",.006)
    box("counter_bridge",(-.022,0,.888),(.065,.52,.025),"steel",.005)
    box("sink_bottom",(-.295,0,.713),(.49,.48,.02),"steel",.025)
    for x in [-.538,-.052]:
        box(f"basin_side_{x}",(x,0,.80),(.014,.48,.18),"steel",.005)
    for y in [-.239,.239]:
        box(f"basin_end_{y}",(-.295,y,.80),(.49,.014,.18),"steel",.005)
    box("apron",(-.30,-.291,.735),(.57,.022,.26),"appliance_gray",.004)
    tube("faucet_upright",(-.30,.255,.90),(-.30,.255,1.16),.015,"steel")
    tube("faucet_spout",(-.30,.255,1.16),(-.30,.10,1.16),.014,"steel")
    tube("faucet_outlet",(-.30,.10,1.16),(-.30,.10,1.13),.014,"steel")
    joints = []
    for i,x in enumerate([-.445,-.152]):
        origin = [x+(-.136 if i==0 else .136),-.296,.33]
        door = box(f"cabinet_door_{i}",(x,-.296,.33),(.285,.02,.55),"appliance_gray",.004)
        door["link"],door["link_origin"] = f"door_{i}",origin
        handle = box(f"door_pull_{i}",(x,-.312,.58),(.20,.014,.013),"steel",.004)
        handle["link"],handle["link_origin"] = f"door_{i}",origin
        joints.append({"name":f"hinge_{i}","body0":"base_link","body1":f"door_{i}","origin":origin,"axis":"Z",
                       "type":"revolute","limits":[-105,0] if i==0 else [0,105],
                       "reference":"metal_bottom_cabinet/bbjuqu: paired vertical hinges, resized for laundry cabinet"})
    return joints


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    kinds = ["bunk", "clothes_rail", "metal_counter", "sink_counter", "reception_desk", "return_desk", "shower_cabin",
             "upholstered_bed", "wide_blue_bed", "ornate_bed", "drawer_vanity", "floating_vanity", "wire_shelf",
             "rectangular_shower", "mini_washer", "top_washer", "laundry_sink"]
    parser.add_argument("--kind", choices=kinds, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(sys.argv[sys.argv.index("--")+1:])
    args.output.mkdir(parents=True, exist_ok=False)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    joints = {"bunk": bunk, "clothes_rail": clothes_rail, "metal_counter": metal_counter,
              "sink_counter": lambda: metal_counter(True), "reception_desk": lambda: office_desk(True),
              "return_desk": office_desk, "shower_cabin": shower_cabin, "upholstered_bed": upholstered_bed,
              "wide_blue_bed":lambda: upholstered_bed(1.24), "ornate_bed":ornate_bed, "drawer_vanity":drawer_vanity,
              "floating_vanity": floating_vanity, "wire_shelf": wire_shelf, "rectangular_shower": rectangular_shower,
              "mini_washer":mini_washer,"top_washer":top_washer,"laundry_sink":laundry_sink}[args.kind]()
    parts = []
    for obj in bpy.context.scene.objects:
        if obj.type != "MESH":
            continue
        parts.append({"name": obj.name, "material": obj["material_key"], "collision": True,
                      "link": obj.get("link", "base_link"), "link_origin": list(obj.get("link_origin", [0,0,0])),
                      "vertices": [list(obj.matrix_world @ v.co) for v in obj.data.vertices],
                      "faces": [list(p.vertices) for p in obj.data.polygons]})
    (args.output/"geometry.json").write_text(json.dumps(parts)+"\n")
    if joints:
        (args.output/"joints.json").write_text(json.dumps(joints, indent=2)+"\n")
    bpy.ops.wm.save_as_mainfile(filepath=str(args.output/"model.blend"))
    print(f"Created {len(parts)} independent {args.kind} components")


if __name__ == "__main__":
    main()
