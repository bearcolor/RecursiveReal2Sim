"""Measure floor safety-tape line segments from PLY evidence; output analytic lines, never scan geometry or textures."""

import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
from plyfile import PlyData
from scipy.signal import find_peaks


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ply", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        raise FileExistsError(args.output)
    data = PlyData.read(args.ply)["vertex"].data
    xyz = np.column_stack([data[name] for name in ["x","y","z"]])
    colors = np.column_stack([data[f"f_dc_{i}"] for i in range(3)])*.28209479177387814+.5
    floor = .0037074823408252866*xyz[:,0]-.000402485640066709*xyz[:,1]-.20282369736096764
    red,green,blue = colors.T
    selected = ((abs(xyz[:,2]-floor)<.035)&(data["opacity"]>0)&(red>.35)&(green>.32)&(blue<.25)
                &(green>.70*red)&(green>2*blue))
    angle = np.deg2rad(4.4)
    rotation = np.array([[np.cos(angle),np.sin(angle)],[-np.sin(angle),np.cos(angle)]])
    xy = xyz[selected,:2]@rotation.T
    lines = []
    for axis in range(2):
        bins = np.arange(xy[:,axis].min()-.05,xy[:,axis].max()+.05,.015)
        counts, edges = np.histogram(xy[:,axis],bins)
        peaks,_ = find_peaks(counts,prominence=50,distance=12)
        for peak in peaks:
            center = (edges[peak]+edges[peak+1])/2
            points = xy[abs(xy[:,axis]-center)<.033]
            order = np.argsort(points[:,1-axis])
            points = points[order]
            along = points[:,1-axis]
            starts = np.r_[0,np.where(np.diff(along)>.18)[0]+1]
            for start,end in zip(starts,np.r_[starts[1:],len(along)]):
                if end-start<20 or along[end-1]-along[start]<.45:
                    continue
                lines.append({"axis": axis, "cross": float(np.median(points[start:end,axis])),
                              "start": float(along[start]), "end": float(along[end-1]), "width": .045,
                              "evidence_points": int(end-start)})
    result = {"source": str(args.ply.resolve()), "sha256": hashlib.sha256(args.ply.read_bytes()).hexdigest(),
              "yaw_deg": 4.4, "floor_plane": [.0037074823408252866,-.000402485640066709,-.20282369736096764],
              "color_use": "Identify yellow tape for line measurement only; reconstructed surfaces use native materials",
              "uncertainty": "Ends may be occluded; 18 cm gap threshold, 3.3 cm transverse selection. Paired review required.",
              "selected_points": int(selected.sum()), "segments": lines}
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(result,indent=2)+"\n")
    print(f"Measured {len(lines)} analytic line segments from {selected.sum()} floor evidence points")


if __name__ == "__main__":
    main()
