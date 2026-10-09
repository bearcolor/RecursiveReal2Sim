"""Build measured safety-tape lines and geometric diagonal stripes in Blender, without scan textures."""

import argparse
import json
import math
from pathlib import Path
import sys

import bpy


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--measurements", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(sys.argv[sys.argv.index("--")+1:])
    data = json.loads(args.measurements.read_text())
    args.output.mkdir(parents=True,exist_ok=False)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    angle = math.radians(data["yaw_deg"])
    c,s = math.cos(angle),math.sin(angle)
    a,b,offset = data["floor_plane"]
    parts = []
    black_vertices,black_faces = [],[]
    for index,line in enumerate(data["segments"]):
        length,width = line["end"]-line["start"],line["width"]

        def point(along,across,height):
            x,y = (line["cross"]+across,line["start"]+along) if line["axis"]==0 else (line["start"]+along,line["cross"]+across)
            x,y = c*x-s*y,s*x+c*y
            return [x,y,a*x+b*y+offset+height]

        corners = [(0,-width/2),(length,-width/2),(length,width/2),(0,width/2)]
        vertices = [point(x,y,h) for h in [.0001,.0015] for x,y in corners]
        faces = [[3,2,1,0],[4,5,6,7],[0,1,5,4],[1,2,6,5],[2,3,7,6],[3,0,4,7]]
        if line["axis"] == 0:
            faces = [face[::-1] for face in faces]
        parts.append({"name": f"tape_{index}", "material": "yellow", "collision": True, "vertices": vertices, "faces": faces})
        for stripe in range(int((length-.08-width)/.14)+1):
            start = stripe*.14+.005
            count = len(black_vertices)
            black_vertices.extend([point(start,-width/2,.0017),point(start+.07,-width/2,.0017),
                                   point(start+.07+width,width/2,.0017),point(start+width,width/2,.0017)])
            face = [count,count+1,count+2,count+3]
            black_faces.append(face[::-1] if line["axis"] == 0 else face)
    parts.append({"name": "diagonal_stripes", "material": "black", "collision": False,
                  "vertices": black_vertices, "faces": black_faces})
    for part in parts:
        mesh = bpy.data.meshes.new(part["name"])
        mesh.from_pydata(part["vertices"],[],part["faces"])
        mesh.update()
        obj = bpy.data.objects.new(part["name"],mesh)
        bpy.context.collection.objects.link(obj)
        obj["material_key"] = part["material"]
    (args.output/"geometry.json").write_text(json.dumps(parts)+"\n")
    (args.output/"measurement_provenance.json").write_text(json.dumps(data,indent=2)+"\n")
    bpy.ops.wm.save_as_mainfile(filepath=str(args.output/"model.blend"))
    print(f"Modeled {len(data['segments'])} tape segments and {len(black_faces)} geometric stripes")


if __name__ == "__main__":
    main()
