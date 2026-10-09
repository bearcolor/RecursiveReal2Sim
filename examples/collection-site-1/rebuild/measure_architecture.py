"""Fit structural parameters to the PLY; the output contains no scan mesh or baked appearance."""

import argparse
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from plyfile import PlyData


def line_fit(points, endpoints):
    a, b = np.asarray(endpoints)
    tangent = (b - a) / np.linalg.norm(b - a)
    normal = np.array([-tangent[1], tangent[0]])
    xy = points[:, :2]
    along = (xy - a) @ tangent
    mask = (abs((xy - a) @ normal) < 0.22) & (along > 0.4) & (along < np.linalg.norm(b - a) - 0.4)
    mask &= (points[:, 2] > 2.0) & (points[:, 2] < 2.35)
    q = xy[mask]
    for _ in range(3):
        center = np.median(q, axis=0)
        _, _, vectors = np.linalg.svd(q - center, full_matrices=False)
        normal = vectors[-1]
        q = q[abs((q - center) @ normal) < 0.07]
    offset = float(np.median(q @ normal))
    return {"normal_xy": normal.tolist(), "offset": offset, "observations": len(q),
            "p95_distance_m": float(np.quantile(abs(q @ normal - offset), 0.95))}


def horizontal_fit(points, zrange):
    q = points[(points[:, 2] > zrange[0]) & (points[:, 2] < zrange[1])]
    a = np.c_[q[:, :2], np.ones(len(q))]
    b = q[:, 2]
    for _ in range(5):
        coefficients = np.linalg.lstsq(a, b, rcond=None)[0]
        distances = abs(a @ coefficients - b)
        keep = distances < np.quantile(distances, 0.85)
        a, b = a[keep], b[keep]
    return {"z_equals_ax_by_c": coefficients.tolist(), "observations": len(b),
            "p95_distance_m": float(np.quantile(abs(a @ coefficients - b), 0.95))}


def intersection(a, b):
    return np.linalg.solve([a["normal_xy"], b["normal_xy"]], [a["offset"], b["offset"]]).tolist()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ply", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    data = PlyData.read(args.ply)["vertex"].data
    points = np.column_stack([data[a] for a in "xyz"])
    mask = (data["opacity"] > 1) & (points > [-8, -5, -0.6]).all(1) & (points < [11, 13, 4]).all(1)
    points = points[mask]
    colors = np.clip(0.5 + 0.28209479 * np.column_stack([data[f"f_dc_{i}"][mask] for i in range(3)]), 0, 1)
    seeds = {"west": [[-5.1, -4.6], [-6.15, 11.4]], "north": [[-6.15, 11.5], [7.55, 12.5]],
             "east_north": [[7.55, 12.5], [7.85, 4.5]], "east_south": [[9.1, 4.3], [10.7, -3.5]],
             "south": [[10.7, -3.55], [-5.1, -4.65]]}
    lines = {name: line_fit(points, ends) for name, ends in seeds.items()}
    # The east facade has a measured setback at y=4.5, not a single rectangular room boundary.
    notch = {"normal_xy": [0, 1], "offset": 4.5}
    pairs = [("south", "west"), ("west", "north"), ("north", "east_north")]
    polygon = [intersection(lines[a], lines[b]) for a, b in pairs]
    polygon += [intersection(lines["east_north"], notch), intersection(lines["east_south"], notch)]
    polygon += [intersection(lines["east_south"], lines["south"])]
    lights = []
    for row, y in enumerate([-3.0, -0.3, 2.4, 5.1, 7.8, 10.5]):
        for col, x in enumerate([-4.34, -1.56, 1.12, 3.87, 6.59, 8.45]):
            center = np.array([x - 0.077 * (y - 5.1), y + 0.077 * (x - 1.12)])
            if center[0] > 7.2 and center[1] > 4.3:
                continue
            m = (abs(points[:, 0] - center[0]) < 0.5) & (abs(points[:, 1] - center[1]) < 0.9)
            m &= (points[:, 2] > 1.9) & (points[:, 2] < 2.3) & (colors.min(1) > 0.85)
            q = points[m]
            if len(q) < 40:
                continue
            lo, hi = np.quantile(q, [0.05, 0.95], axis=0)
            lights.append({"id": f"strip_{row}_{col}", "position": ((lo + hi) / 2).tolist(),
                           "size": [0.12, 1.18, 0.04], "yaw_deg": 4.4, "observations": len(q)})
    report = {"units": "meters", "up_axis": "Z", "source": str(args.ply.resolve()),
              "method": "robust parametric plane fits; manually identified architectural seed regions",
              "walls": lines, "footprint_xy": polygon,
              "floor": horizontal_fit(points, [-0.45, -0.08]), "ceiling": horizontal_fit(points, [3.1, 3.55]),
              "lights": lights, "uncertainties": ["east setback height needs view verification",
              "glass reflections are not structural observations", "occluded rooms beyond west partition are incomplete"]}
    (args.output / "architecture.json").write_text(json.dumps(report, indent=2) + "\n")
    fig, ax = plt.subplots(figsize=(12, 12))
    m = (points[:, 2] > 1.9) & (points[:, 2] < 2.35)
    ax.scatter(points[m, 0][::3], points[m, 1][::3], c=colors[m][::3], s=0.5)
    poly = np.array(polygon + polygon[:1])
    ax.plot(poly[:, 0], poly[:, 1], "r-", lw=1.5, label="independently fitted structural envelope")
    for light in lights:
        x, y, _ = light["position"]
        ax.plot(x, y, "b+", ms=6)
    ax.set(xlim=(-8, 11), ylim=(-5, 13), aspect="equal", xlabel="X / m", ylabel="Y / m")
    ax.set_xticks(np.arange(-8, 12)); ax.set_yticks(np.arange(-5, 14)); ax.grid(alpha=0.25); ax.legend()
    fig.savefig(args.output / "architectural_measurements.png", dpi=140)
    print(json.dumps({"wall_fits": lines, "floor": report["floor"], "ceiling": report["ceiling"], "lights": len(lights)}, indent=2))


if __name__ == "__main__":
    main()
