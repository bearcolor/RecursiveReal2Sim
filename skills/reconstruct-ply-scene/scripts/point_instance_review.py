"""Build a self-contained paired-image editor; exports hash-bound operations for the CPU instance tool."""

import argparse
import base64
import io
import json
from pathlib import Path

import numpy as np
from PIL import Image

from inspect_object_geometry import provenance
from make_review_pairs import make_pairs


def data_url(value):
    return "data:image/png;base64," + base64.b64encode(value).decode()


def label_image(labels, projection, width, height):
    """Original pixels only; competing visible labels in the same pixel remain ambiguous."""
    ids, xy = projection["indices"], projection["pixels"]
    values = labels[ids]
    keep = values != 0
    pixels = xy[keep, 1] * width + xy[keep, 0]
    values = np.where(values[keep] < 0, 0xffffff, values[keep])
    if np.any(values > 0xffffff):
        raise ValueError("Editor supports fewer than 16 million labels")
    low, high = np.full(width * height, 0xffffff, np.int32), np.zeros(width * height, np.int32)
    np.minimum.at(low, pixels, values)
    np.maximum.at(high, pixels, values)
    raster = np.where((high > 0) & (low != high), 0xffffff, high).reshape(height, width)
    rgb = np.stack((raster & 255, (raster >> 8) & 255, (raster >> 16) & 255), axis=-1).astype(np.uint8)
    stream = io.BytesIO()
    Image.fromarray(rgb).save(stream, format="PNG")
    return data_url(stream.getvalue())


def write_review(output, state, labels, projections):
    review_dir = output / "review"
    review_dir.mkdir()
    views = []
    for source in state["sources"]:
        pairs = review_dir / source["id"]
        make_pairs(argparse.Namespace(cameras=Path(source["cameras"]), reference=Path(source["reference"]),
                                      candidate=Path(source["candidate"]), output=pairs))
        camera = source["camera_data"]
        for view in camera["views"]:
            views.append({"source": source["id"], "id": view["id"], "width": camera["width"], "height": camera["height"],
                          "candidate_manifest_sha256": source["candidate_manifest_sha256"],
                          "pair": data_url((pairs / f"{view['id']}_pair.png").read_bytes()),
                          "labels": label_image(labels, projections[(source["id"], view["id"])], camera["width"], camera["height"])})
    payload = {"base_sha256": provenance(output / "instances.json")["sha256"], "views": views,
               "objects": [item for item in state["objects"].values() if item["status"] == "active"],
               "summary": state["summary"], "scene_manifest": state.get("scene_manifest")}
    template = Path(__file__).resolve().parents[1] / "assets/point_instance_editor.html"
    # Escape '<' so user-supplied categories or review notes cannot terminate the JSON script element.
    document = template.read_text().replace("__INSTANCE_DATA__", json.dumps(payload, ensure_ascii=False).replace("<", "\\u003c"))
    (review_dir / "index.html").write_text(document)
