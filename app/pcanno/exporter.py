"""Export 3D-box instances into point files.

Rule decisions (confirmed with the user):
  - boxes are OBBs rotated only around the vertical Z axis
  - a point belongs to the *first created* box that contains it
  - only points that fall inside some box are exported

Output (default under <data>/exports/<timestamp>/):
  instances.ply   binary little endian, +RGB, only in-box points
                  extra fields: uint32 instance_index (1-based into instances.json,
                  matching list order = creation order), uint16 class_id
  instances.json  the box list used for this export, with 1-based index
"""

from __future__ import annotations

import json
import math
import time
from pathlib import Path

import numpy as np


def _rotation_z(yaw: float) -> np.ndarray:
    c, s = math.cos(yaw), math.sin(yaw)
    return np.array([[c, -s], [s, c]], dtype=np.float64)


def points_in_box_mask(
    xyz: np.ndarray, center: list[float], size: list[float], yaw: float, pad: float = 0.0
) -> np.ndarray:
    """Boolean mask of points inside one yaw-rotated box.

    The box is centred at ``center`` with full extents ``size`` (metres), rotated
    by ``yaw`` radians around Z. Points are pushed back into the box frame and
    compared against +-size/2.
    """
    cx, cy, cz = center
    sx, sy, sz = size
    dx = xyz[:, 0] - cx
    dy = xyz[:, 1] - cy
    dz = xyz[:, 2] - cz
    c, s = math.cos(-yaw), math.sin(-yaw)
    lx = dx * c - dy * s
    ly = dx * s + dy * c
    lz = dz
    half_x, half_y, half_z = sx / 2 + pad, sy / 2 + pad, sz / 2 + pad
    return (np.abs(lx) <= half_x) & (np.abs(ly) <= half_y) & (np.abs(lz) <= half_z)


def assign_instances(
    xyz: np.ndarray, instances: list[dict], pad: float = 0.0
) -> tuple[np.ndarray, np.ndarray]:
    """Return (instance_index, class_id) per point; 0 means "not in any box".

    ``instances`` must be in creation order. First box to claim a point wins.
    """
    n = xyz.shape[0]
    inst_idx = np.zeros(n, dtype=np.uint32)
    class_id = np.zeros(n, dtype=np.uint16)
    unassigned = np.ones(n, dtype=bool)
    for order, inst in enumerate(instances, start=1):
        if not unassigned.any():
            break
        mask = points_in_box_mask(xyz, inst["center"], inst["size"], float(inst.get("yaw", 0.0)), pad)
        hit = mask & unassigned
        inst_idx[hit] = order
        class_id[hit] = int(inst.get("classId", 0))
        unassigned &= ~hit
    return inst_idx, class_id


def write_ply(
    path: Path, xyz: np.ndarray, rgb: np.ndarray, inst_idx: np.ndarray, class_id: np.ndarray
) -> None:
    pe = np.dtype(
        [
            ("x", "<f4"),
            ("y", "<f4"),
            ("z", "<f4"),
            ("red", "u1"),
            ("green", "u1"),
            ("blue", "u1"),
            ("instance_index", "<u4"),
            ("class_id", "<u2"),
        ]
    )
    n = xyz.shape[0]
    arr = np.empty(n, dtype=pe)
    arr["x"] = xyz[:, 0]
    arr["y"] = xyz[:, 1]
    arr["z"] = xyz[:, 2]
    arr["red"] = rgb[:, 0]
    arr["green"] = rgb[:, 1]
    arr["blue"] = rgb[:, 2]
    arr["instance_index"] = inst_idx
    arr["class_id"] = class_id
    header = "\n".join(
        [
            "ply",
            "format binary_little_endian 1.0",
            "comment exported by pointcloud-annotation",
            f"element vertex {n}",
            "property float x",
            "property float y",
            "property float z",
            "property uchar red",
            "property uchar green",
            "property uchar blue",
            "property uint instance_index",
            "property ushort class_id",
            "end_header",
            "",
        ]
    )
    with open(path, "wb") as fp:
        fp.write(header.encode("ascii"))
        arr.tofile(fp)


def run_export(
    source_ply: Path,
    instances: list[dict],
    classes: list[dict],
    out_dir: Path,
    pad: float = 0.0,
) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    t0 = time.time()

    # Source PLY is the CloudCompare 23-byte layout used throughout this project.
    src_dtype = np.dtype(
        [
            ("x", "<f4"),
            ("y", "<f4"),
            ("z", "<f4"),
            ("red", "u1"),
            ("green", "u1"),
            ("blue", "u1"),
            ("_c1", "<f4"),
            ("_c2", "<f4"),
        ]
    )
    with open(source_ply, "rb") as fp:
        assert fp.readline().strip() == b"ply"
        while True:
            line = fp.readline()
            if line.strip() == b"end_header":
                break
        arr = np.fromfile(fp, dtype=src_dtype)
    if arr.size == 0:
        raise ValueError("source PLY parsed to zero points")

    xyz = np.stack([arr["x"], arr["y"], arr["z"]], axis=1).astype(np.float64)
    inst_idx, class_id = assign_instances(xyz, instances, pad)
    sel = inst_idx > 0

    n_sel = int(sel.sum())
    rgb = np.stack([arr["red"], arr["green"], arr["blue"]], axis=1)[sel]
    write_ply(out_dir / "instances.ply", xyz[sel], rgb, inst_idx[sel], class_id[sel])

    manifest_instances = []
    counts = {}
    for v in inst_idx[sel]:
        counts[int(v)] = counts.get(int(v), 0) + 1
    for i, inst in enumerate(instances, start=1):
        rec = dict(inst)
        rec["index"] = i
        rec["pointCount"] = counts.get(i, 0)
        manifest_instances.append(rec)

    manifest = {
        "exportedAt": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "sourcePly": str(source_ply),
        "sourcePointCount": int(arr.size),
        "exportedPointCount": n_sel,
        "rule": "first-created box wins; only in-box points are exported",
        "paddingMetres": pad,
        "classes": classes,
        "instances": manifest_instances,
    }
    (out_dir / "instances.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

    return {
        "outDir": str(out_dir),
        "exportedPointCount": n_sel,
        "sourcePointCount": int(arr.size),
        "boxCount": len(instances),
        "emptyBoxCount": sum(1 for r in manifest_instances if r["pointCount"] == 0),
        "seconds": round(time.time() - t0, 2),
        "files": ["instances.ply", "instances.json"],
    }
