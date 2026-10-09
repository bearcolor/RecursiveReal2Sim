"""Measure the previously clipped western rooms; output analytic planes, never scan surfaces or appearance."""

import argparse
import json
from pathlib import Path

import numpy as np
from plyfile import PlyData


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ply",type=Path,required=True)
    parser.add_argument("--base",type=Path,required=True)
    parser.add_argument("--output",type=Path,required=True)
    args = parser.parse_args()
    source = PlyData.read(args.ply)["vertex"].data
    angle = np.deg2rad(4.4)
    rotation = np.array([[np.cos(angle),-np.sin(angle)],[np.sin(angle),np.cos(angle)]])
    xy = np.c_[source["x"],source["y"]]@rotation
    # Through-glass observations have lower opacity than the main room; retain explicit filter provenance.
    valid = (source["opacity"]>-3)&(source["z"]>1.5)&(source["z"]<2.45)
    seeds = [("inner",0,-7.36,(-3.5,11.5),.13),
             ("rear_south",0,-16.05,(-3.6,.85),.35),("rear_middle",0,-16.05,(1.45,6.3),.35),
             ("rear_north",0,-15.65,(6.9,11.7),.35),
             ("south",1,-3.86,(-15.5,-7.8),.35),("divider_south",1,1.20,(-15.5,-7.8),.35),
             ("divider_north",1,6.65,(-15.5,-7.8),.35),("north",1,12.05,(-15.5,-8.0),.35)]
    planes = {}
    for label,axis,value,span,radius in seeds:
        mask = valid&(abs(xy[:,axis]-value)<radius)&(xy[:,1-axis]>span[0])&(xy[:,1-axis]<span[1])
        points = xy[mask]
        coeff = np.polyfit(points[:,1-axis],points[:,axis],1)
        for _ in range(4):
            distance = abs(points[:,axis]-np.polyval(coeff,points[:,1-axis]))
            points = points[distance<np.quantile(distance,.85)]
            coeff = np.polyfit(points[:,1-axis],points[:,axis],1)
        planes[label] = {"dependent_axis":axis,"slope_intercept":coeff.tolist(),"observations":len(points),
                         "p95_residual_m":float(np.quantile(abs(points[:,axis]-np.polyval(coeff,points[:,1-axis])),.95))}
    data = json.loads(args.base.read_text())
    data["west_rooms"] = {"aligned_yaw_deg":4.4,"planes":planes,
        "filter":{"opacity_logit_min":-3,"z_range_m":[1.5,2.45]},
        "openings":[{"room":"south","aligned_y_range":[-1.40,.85],"bottom":-.20,"top":2.65},
                    {"room":"middle","aligned_y_range":[4.25,6.00],"bottom":.85,"top":2.60},
                    {"room":"north","aligned_y_range":[7.35,10.15],"bottom":-.20,"top":2.40}],
        "opening_evidence":"Manual bounds from rear-plane Y/Z point elevation; compare seed 6106 western views after opening",
        "uncertainties":["Rear plane residuals about 9-12 cm; through-glass observations may be biased",
                         "North rear opening type and exact sash/curtain layout not verified",
                         "Ceiling heights, inner doorway segmentation and equipment remain incomplete"]}
    args.output.parent.mkdir(parents=True,exist_ok=True)
    if args.output.exists():
        raise FileExistsError(args.output)
    args.output.write_text(json.dumps(data,indent=2)+"\n")
    print(json.dumps(planes,indent=2))


if __name__ == "__main__":
    main()
