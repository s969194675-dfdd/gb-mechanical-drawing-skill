"""Generic read-only B-Rep summary for any valid single-solid STEP part (mm / degrees).

Fills the gap between narrow template extractors (step_views / turned_step) and
arbitrary engineering brackets/housings by reporting planes, coordinate stations,
all cylindrical features (full bores, outer bosses/arcs, and partial walls with
explicit radius_mm / diameter_mm / sweep_deg), and suggested first-angle scale.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import json
import math
from pathlib import Path
from typing import Any

if __name__ == "__main__":
    from _common import require_ocp_cli
    require_ocp_cli()

from OCP.BRepAdaptor import BRepAdaptor_Surface
from OCP.BRepGProp import BRepGProp
from OCP.GeomAbs import (
    GeomAbs_BSplineSurface,
    GeomAbs_Cone,
    GeomAbs_Cylinder,
    GeomAbs_Plane,
    GeomAbs_Sphere,
    GeomAbs_Torus,
)
from OCP.GProp import GProp_GProps
from OCP.TopAbs import TopAbs_FACE, TopAbs_REVERSED
from OCP.TopoDS import TopoDS

from _common import sha
import bore_probe
import ocp_core as sv

_SURF_NAMES = {
    GeomAbs_Plane: "plane",
    GeomAbs_Cylinder: "cylinder",
    GeomAbs_Cone: "cone",
    GeomAbs_Torus: "torus",
    GeomAbs_Sphere: "sphere",
    GeomAbs_BSplineSurface: "bspline",
}


def _canon_dir(vec: tuple[float, float, float]) -> tuple[float, float, float]:
    norm = math.hypot(*vec) or 1.0
    x, y, z = (v / norm for v in vec)
    for c in (x, y, z):
        if abs(c) > 1e-6:
            if c < 0:
                x, y, z = -x, -y, -z
            break
    return (round(x, 6), round(y, 6), round(z, 6))


def _axis_label(vec: tuple[float, float, float]) -> str:
    for idx, name in enumerate(("X", "Y", "Z")):
        if abs(vec[idx]) >= 1.0 - 1e-6:
            return name
    return "inclined"


def _suggest_sheet(size_mm: list[float]) -> dict[str, Any]:
    w, d, h = size_mm
    papers = (
        ("A4", 240.0, 155.0),
        ("A3", 360.0, 235.0),
        ("A2", 520.0, 340.0),
        ("A1", 740.0, 500.0),
        ("A0", 1080.0, 740.0),
    )
    # Engineering preference: keep 1:1 on A4/A3 before scaling down; allow 2:1 only for small parts (<35 mm)
    candidates: list[tuple[str, float, float, float, str]] = []
    if max(w, d, h) < 35.0:
        for p in papers[:2]:
            candidates.append((*p, 2.0, "2:1"))
    for p in papers[:2]:
        candidates.append((*p, 1.0, "1:1"))
    for p in papers[:3]:
        candidates.append((*p, 0.5, "1:2"))
    for k, label in ((1.0, "1:1"), (0.4, "1:2.5"), (0.2, "1:5"), (0.1, "1:10"), (0.05, "1:20")):
        for p in papers:
            candidates.append((*p, k, label))
    for paper, usable_w, usable_h, k, label in candidates:
        # Conservative 3-view footprint (front + left horizontally, front + top vertically)
        if (w + d) * k + 55.0 <= usable_w and (h + d) * k + 55.0 <= usable_h:
            return {"paper": paper, "scale": k, "scale_str": label}
    return {"paper": "A0", "scale": 0.05, "scale_str": "1:20"}


def summarize(path: Path | str, *, snapshot=None) -> dict[str, Any]:
    path = Path(path)
    digest = sha(path) if snapshot is None else snapshot.digest("step", path)
    body = sv.shape(path) if snapshot is None else snapshot.body
    b = sv.bounds(body)
    size = [round(b[i + 3] - b[i], 6) for i in range(3)]

    vprop = GProp_GProps()
    BRepGProp.VolumeProperties_s(body, vprop)
    sprop = GProp_GProps()
    BRepGProp.SurfaceProperties_s(body, sprop)
    com = [round(v, 6) for v in vprop.CentreOfMass().Coord()]

    face_counts: Counter[str] = Counter()
    plane_groups: dict[tuple[tuple[float, float, float], float], dict[str, Any]] = {}
    axis_stations: dict[str, set[float]] = {"X": set(), "Y": set(), "Z": set()}
    cyl_groups: dict[tuple[Any, ...], dict[str, Any]] = {}

    for raw_face in sv.walk(body, TopAbs_FACE):
        face = TopoDS.Face_s(raw_face)
        surf = BRepAdaptor_Surface(face)
        stype = surf.GetType()
        sname = _SURF_NAMES.get(stype, "other")
        face_counts[sname] += 1
        fb = sv.bounds(face)
        fprop = GProp_GProps()
        BRepGProp.SurfaceProperties_s(face, fprop)
        farea = fprop.Mass()

        if stype == GeomAbs_Plane:
            pln = surf.Plane()
            n_raw = pln.Axis().Direction().Coord()
            n_dir = _canon_dir(n_raw)
            loc = pln.Location().Coord()
            offset = round(loc[0] * n_dir[0] + loc[1] * n_dir[1] + loc[2] * n_dir[2], 4)
            ax = _axis_label(n_dir)
            if ax in axis_stations:
                axis_stations[ax].add(offset)
            pkey = (n_dir, offset)
            grp = plane_groups.get(pkey)
            if grp is None:
                plane_groups[pkey] = {
                    "axis_name": ax,
                    "normal": list(n_dir),
                    "coord_mm": offset,
                    "face_count": 1,
                    "area_mm2": farea,
                    "bounds_mm": list(fb),
                }
            else:
                grp["face_count"] += 1
                grp["area_mm2"] += farea
                grp["bounds_mm"] = [
                    min(grp["bounds_mm"][0], fb[0]),
                    min(grp["bounds_mm"][1], fb[1]),
                    min(grp["bounds_mm"][2], fb[2]),
                    max(grp["bounds_mm"][3], fb[3]),
                    max(grp["bounds_mm"][4], fb[4]),
                    max(grp["bounds_mm"][5], fb[5]),
                ]
        elif stype == GeomAbs_Cylinder:
            cyl = surf.Cylinder()
            ax_obj = cyl.Axis()
            raw_dir = ax_obj.Direction().Coord()
            a_dir = _canon_dir(raw_dir)
            ax_name = _axis_label(a_dir)
            r = round(cyl.Radius(), 6)
            loc = ax_obj.Location().Coord()
            # Project origin onto plane perpendicular to a_dir so coaxial segments share one key
            dot_l = loc[0] * a_dir[0] + loc[1] * a_dir[1] + loc[2] * a_dir[2]
            perp_o = tuple(round(loc[i] - dot_l * a_dir[i], 4) for i in range(3))
            inside = raw_face.Orientation() == TopAbs_REVERSED
            sweep_rad = abs(surf.LastUParameter() - surf.FirstUParameter())
            # Exact axial span from surface V parameters along canonical axis direction (accurate even on inclined cylinders)
            v0, v1 = surf.FirstVParameter(), surf.LastVParameter()
            sign = 1.0 if (raw_dir[0] * a_dir[0] + raw_dir[1] * a_dir[1] + raw_dir[2] * a_dir[2]) >= 0 else -1.0
            p_a, p_b = dot_l + sign * v0, dot_l + sign * v1
            alo, ahi = round(min(p_a, p_b), 5), round(max(p_a, p_b), 5)
            ckey = (a_dir, perp_o, round(r, 4), inside, round(alo, 3), round(ahi, 3))
            cgrp = cyl_groups.get(ckey)
            if cgrp is None:
                cyl_groups[ckey] = {
                    "axis_name": ax_name,
                    "axis_dir": list(a_dir),
                    "origin_mm": [round(v, 6) for v in loc],
                    "axis_perp_origin_mm": list(perp_o),
                    "radius_mm": r,
                    "diameter_mm": round(2.0 * r, 6),
                    "inside": inside,
                    "role_hint": "bore_or_concave" if inside else "boss_or_convex",
                    "sweep_rad": sweep_rad,
                    "axial_range_mm": [alo, ahi],
                    "axial_length_mm": round(ahi - alo, 5),
                    "face_count": 1,
                    "bounds_mm": list(fb),
                }
            else:
                cgrp["sweep_rad"] += sweep_rad
                cgrp["face_count"] += 1
                cgrp["bounds_mm"] = [
                    min(cgrp["bounds_mm"][0], fb[0]),
                    min(cgrp["bounds_mm"][1], fb[1]),
                    min(cgrp["bounds_mm"][2], fb[2]),
                    max(cgrp["bounds_mm"][3], fb[3]),
                    max(cgrp["bounds_mm"][4], fb[4]),
                    max(cgrp["bounds_mm"][5], fb[5]),
                ]

    planes_out = []
    for grp in sorted(plane_groups.values(), key=lambda g: (g["axis_name"], g["coord_mm"])):
        grp["area_mm2"] = round(grp["area_mm2"], 4)
        grp["bounds_mm"] = [round(v, 5) for v in grp["bounds_mm"]]
        planes_out.append(grp)

    cyls_out = []
    for cgrp in sorted(
        cyl_groups.values(),
        key=lambda g: (g["axis_name"], not g["inside"], -g["diameter_mm"], g["axis_perp_origin_mm"]),
    ):
        sweep_deg = round(math.degrees(cgrp.pop("sweep_rad")), 3)
        cgrp["sweep_deg"] = sweep_deg
        cgrp["is_full_circle"] = abs(sweep_deg - 360.0) <= 0.1
        cgrp["bounds_mm"] = [round(v, 5) for v in cgrp["bounds_mm"]]
        cyls_out.append(cgrp)

    stations_out = {}
    for ax in ("X", "Y", "Z"):
        vals = sorted(axis_stations[ax])
        deltas = [round(vals[i + 1] - vals[i], 4) for i in range(len(vals) - 1)]
        stations_out[ax] = {"coords_mm": vals, "deltas_mm": deltas}

    bore_info = bore_probe.inspect(body)
    w, d, h = size
    return {
        "status": "OK",
        "file": path.name,
        "sha256": digest,
        "bounds_mm": [round(v, 6) for v in b],
        "size_mm": size,
        "volume_mm3": round(vprop.Mass(), 4),
        "surface_area_mm2": round(sprop.Mass(), 4),
        "center_of_mass_mm": com,
        "face_counts": dict(sorted(face_counts.items())),
        "axis_stations_mm": stations_out,
        "planes": planes_out,
        "cylinders": cyls_out,
        "bores": bore_info["bores"],
        "bore_review": bore_info["review"],
        "bore_connections": bore_info["connections"],
        "standard_views_mm": {
            "front": {"normal": [0, -1, 0], "right": [1, 0, 0], "up": [0, 0, 1], "extent_mm": [w, h]},
            "top": {"normal": [0, 0, 1], "right": [1, 0, 0], "up": [0, 1, 0], "extent_mm": [w, d]},
            "left": {"normal": [-1, 0, 0], "right": [0, -1, 0], "up": [0, 0, 1], "extent_mm": [d, h]},
            "right": {"normal": [1, 0, 0], "right": [0, 1, 0], "up": [0, 0, 1], "extent_mm": [d, h]},
        },
        "suggested_sheet": _suggest_sheet(size),
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("step", type=Path, help="Input single-solid STEP file (.step/.stp)")
    ap.add_argument("--out", type=Path, default=None, help="Optional output JSON file path")
    args = ap.parse_args(argv)
    try:
        res = summarize(args.step)
    except (ValueError, RuntimeError, OSError, bore_probe.Standard_Failure) as exc:
        err = {"status": "ERROR", "file": args.step.name, "reason": str(exc) or type(exc).__name__}
        print(json.dumps(err, ensure_ascii=False, indent=2))
        return 1
    text = json.dumps(res, ensure_ascii=False, indent=2, allow_nan=False)
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text + "\n", encoding="utf-8")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
