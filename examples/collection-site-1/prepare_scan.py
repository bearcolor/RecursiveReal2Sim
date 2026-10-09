"""Prepare an explicitly partial static background and an evidenced camera-space map; no evaluation images are used."""

import argparse
import json
from pathlib import Path

import numpy as np
from PIL import Image
from plyfile import PlyData
from scipy import ndimage
from scipy.spatial import cKDTree
import trimesh
import xatlas


def subtract_box(mesh, lo, hi, floor_z):
    """Clip crossing triangles instead of deleting entire column/wall faces touched by the replacement box."""
    triangles = []
    planes = [(axis, bound, sign) for axis in range(3) for bound, sign in [(lo[axis], 1), (hi[axis], -1)]]
    for triangle in mesh.triangles:
        if triangle[:, 2].max() <= floor_z + 0.1 or np.any(triangle.max(axis=0) < lo) or np.any(triangle.min(axis=0) > hi):
            triangles.append(triangle)
            continue
        polygon = list(triangle)
        for axis, bound, sign in planes:
            if not polygon:
                break
            inside, outside = [], []
            for previous, current in zip(polygon[-1:] + polygon[:-1], polygon):
                a, b = sign * (previous[axis] - bound), sign * (current[axis] - bound)
                if (a >= 0) != (b >= 0):
                    intersection = previous + (current - previous) * a / (a - b)
                    inside.append(intersection)
                    outside.append(intersection)
                (inside if b >= 0 else outside).append(current)
            for i in range(1, len(outside) - 1):
                triangles.append([outside[0], outside[i], outside[i + 1]])
            polygon = inside
    triangles = np.asarray(triangles)
    area = np.linalg.norm(np.cross(triangles[:, 1] - triangles[:, 0], triangles[:, 2] - triangles[:, 0]), axis=1)
    triangles = triangles[area > 1e-10]
    return trimesh.Trimesh(vertices=triangles.reshape(-1, 3), faces=np.arange(len(triangles) * 3).reshape(-1, 3), process=True)


def bake_texture(vertices, faces, uv, points, rgb, size):
    """Sample source Gaussian colors on actual mesh surface points, without evaluation-camera projections."""
    tree = cKDTree(points)
    image = np.zeros((size, size, 3), dtype=np.float32)
    filled = np.zeros((size, size), dtype=bool)
    pixel_uv = uv * (size - 1)
    distances = []
    for start in range(0, len(faces), 512):
        sample_points, sample_pixels = [], []
        for face in faces[start:start + 512]:
            triangle = pixel_uv[face]
            lo, hi = np.floor(triangle.min(axis=0)).astype(int), np.ceil(triangle.max(axis=0)).astype(int)
            xx, yy = np.meshgrid(np.arange(lo[0], hi[0] + 1), np.arange(lo[1], hi[1] + 1))
            pixel = np.column_stack((xx.ravel(), yy.ravel()))
            a, b = triangle[1] - triangle[0], triangle[2] - triangle[0]
            determinant = a[0] * b[1] - a[1] * b[0]
            if abs(determinant) < 1e-10:  # UV slivers rasterize to zero pixels.
                continue
            delta = pixel - triangle[0]
            u = (delta[:, 0] * b[1] - delta[:, 1] * b[0]) / determinant
            v = (a[0] * delta[:, 1] - a[1] * delta[:, 0]) / determinant
            inside = (u >= 0) & (v >= 0) & (u + v <= 1)
            barycentric = np.column_stack((1 - u[inside] - v[inside], u[inside], v[inside]))
            sample_points.append(barycentric @ vertices[face])
            sample_pixels.append(pixel[inside])
        positions, pixels = np.concatenate(sample_points), np.concatenate(sample_pixels)
        distance, index = tree.query(positions, k=4, workers=4)
        weights = 1 / np.maximum(distance, 0.005)**2
        colors = (rgb[index] * weights[:, :, None]).sum(axis=1) / weights.sum(axis=1)[:, None]
        image[pixels[:, 1], pixels[:, 0]] = colors
        filled[pixels[:, 1], pixels[:, 0]] = True
        distances.extend(distance[::100, 0].tolist())
    # Extend only UV atlas gutters, never fill missing scene geometry or mask evaluation pixels.
    nearest = ndimage.distance_transform_edt(~filled, return_distances=False, return_indices=True)
    image[~filled] = image[nearest[0][~filled], nearest[1][~filled]]
    return image[::-1], np.percentile(distances, [50, 95]).tolist()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True, help="CollectionSite_1 directory")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--texture-size", type=int, default=4096)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    manifest = json.loads(Path(__file__).with_name("scene_manifest.json").read_text())
    data = PlyData.read(args.source / "3dgs/point_cloud.ply")["vertex"].data
    points = np.column_stack([data[n] for n in ("x", "y", "z")])
    rgb = np.clip(np.column_stack([data[f"f_dc_{i}"] for i in range(3)]) * 0.28209479177387814 + 0.5, 0, 1)
    lo, hi = np.array(manifest["bounds"])
    keep = np.all((points > lo) & (points < hi), axis=1) & (data["opacity"] > 0)
    points, rgb = points[keep], rgb[keep]
    resolution = 0.05
    width, height = np.ceil((hi[:2] - lo[:2]) / resolution).astype(int)
    ij = np.floor((points[:, :2] - lo[:2]) / resolution).astype(int)
    floor_z = manifest["source_contract"]["navigation_floor_z"]
    floor_points = (points[:, 2] > floor_z - 0.20) & (points[:, 2] < floor_z + 0.05)
    obstacle_points = (points[:, 2] > floor_z + 0.20) & (points[:, 2] < 2.2)
    floor_counts = np.zeros((height, width), dtype=np.int32)
    obstacle_counts = np.zeros_like(floor_counts)
    for mask, counts in [(floor_points, floor_counts), (obstacle_points, obstacle_counts)]:
        np.add.at(counts, (ij[mask, 1], ij[mask, 0]), 1)
    observed = ndimage.binary_closing(floor_counts >= 1, iterations=2)
    occupied = ndimage.binary_dilation(obstacle_counts >= 3, iterations=1)
    yy, xx = np.mgrid[:height, :width]
    xy = np.column_stack((lo[0] + (xx.ravel() + 0.5) * resolution, lo[1] + (yy.ravel() + 0.5) * resolution))
    from matplotlib.path import Path as Polygon

    interior = Polygon(manifest["room_polygon_xy"]).contains_points(xy).reshape(height, width)
    free = observed & ~occupied & interior
    Image.fromarray((free[::-1] * 255).astype(np.uint8)).save(args.output / "free_space.png")
    Image.fromarray((occupied[::-1] * 255).astype(np.uint8)).save(args.output / "obstacles.png")
    map_info = {"origin": lo[:2].tolist(), "resolution": resolution, "floor_z": floor_z,
                "free_area_m2": float(free.sum() * resolution**2), "row_zero": "maximum Y",
                "method": "observed floor +/- height band; close gaps <=0.1 m; reject >=3 obstacle samples per cell; dilate 0.05 m",
                "obstacle_height_range": [floor_z + 0.2, 2.2], "camera_clearance_applied_later": 0.30}
    (args.output / "map.json").write_text(json.dumps(map_info, indent=2) + "\n")
    mesh = trimesh.load(args.source / "mesh/shucai1.obj", force="mesh", process=False)
    centers = mesh.triangles_center
    keep = np.all((centers > lo) & (centers < hi), axis=1)
    cut_lo, cut_hi = np.array(manifest["replacement_cutout_world_aabb"])
    mesh.update_faces(keep)
    mesh.remove_unreferenced_vertices()
    mesh = subtract_box(mesh, cut_lo, cut_hi, floor_z)
    atlas = xatlas.Atlas()
    atlas.add_mesh(mesh.vertices.astype(np.float32), mesh.faces.astype(np.uint32))
    pack = xatlas.PackOptions()
    pack.resolution, pack.padding = args.texture_size, 4
    atlas.generate(pack_options=pack)
    mapping, faces, uv = atlas[0]
    vertices = mesh.vertices[mapping]
    texture, distance_percentiles = bake_texture(vertices, faces, uv, points, rgb, args.texture_size)
    Image.fromarray((texture * 255).round().astype(np.uint8)).save(args.output / "scan_color.png")
    np.savez_compressed(args.output / "scan.npz", vertices=vertices.astype(np.float32), faces=faces.astype(np.int32),
                        uv=uv.astype(np.float32), collision_vertices=mesh.vertices.astype(np.float32),
                        collision_faces=mesh.faces.astype(np.int32))
    report = {"vertices": len(vertices), "triangles": len(faces), "texture_size": args.texture_size,
              "color_transfer_distance_m_p50_p95": distance_percentiles,
              "replacement_cutout": manifest["replacement_cutout_world_aabb"],
              "limitations": ["coarse input geometry", "nearest Gaussian color transfer can cross surfaces",
                              "scan colors include captured lighting", "static furniture remains unsegmented"]}
    (args.output / "preparation.json").write_text(json.dumps(report, indent=2) + "\n")
    (args.output / "scene_manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    print(json.dumps({"map": map_info, "mesh": report}, indent=2))


if __name__ == "__main__":
    main()
