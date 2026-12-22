"""Read full Z cylinder + horizontal plane snapshots. This is not a general BRep reader."""
from _common import read_json as _read_json
import argparse
import json
import math
from collections import Counter, defaultdict
from pathlib import Path

from axial_sections import axial_sections


def need(ok, message):
    if not ok:
        raise ValueError(message)


def _check_spacings(by_center):
    # One grid for the entire depth. Reject overlapping projected envelopes conservatively.
    width = 2 * max((r for r in by_center.values()), default=1)
    grid = defaultdict(list)
    for (x, y), r in by_center.items():
        i, j = math.floor(x/width), math.floor(y/width)
        for u in (i-1, i, i+1):
            for v in (j-1, j, j+1):
                for cx, cy, cr in grid.get((u, v), ()):
                    need(math.hypot(x-cx, y-cy) > r+cr+1e-7, "overlapping or tangent off-axis profiles")
        grid[i, j].append((x, y, r))


def _annuli(active):
    boundaries = sorted(r for _, x, y, r, _, _ in active if x == y == 0)
    need(boundaries, "missing centered stock or unsupported separate boss")
    if len(boundaries) % 2:
        boundaries.insert(0, 0.)
    return list(zip(boundaries[::2], boundaries[1::2]))


def recognize(snapshot, y):
    """Classify isolated off-axis holes by local material, independently of global stock depth."""
    need(isinstance(snapshot, dict), "requires a geometry snapshot")
    need(type(snapshot.get("bodies")) is int and snapshot["bodies"] == 1, "requires one body")
    cylinders = snapshot["cylinders"]
    sections = axial_sections(cylinders, y)
    raw, envelopes, planes = [], {}, defaultdict(float)
    for c in cylinders:
        x, cy = [round(u, 7) for u in c["origin_mm"][:2]]
        lo, hi = [round(u, 7) for u in c["box_mm"][2::3]]
        r = c["radius_mm"]
        raw.append((c["face"], x, cy, r, lo, hi))
        if x or cy:
            envelopes[x, cy] = max(r, envelopes.get((x, cy), 0))
    _check_spacings(envelopes)
    levels = sorted({t for row in raw for t in row[-2:]})
    for p in snapshot["planes"]:
        nx, ny, nz = p["parameters"][:3]
        lo, hi = p["box_mm"][2::3]
        need(all(type(t) in (int, float) and math.isfinite(t) for t in (nx,ny,nz,lo,hi,p["area_mm2"]))
             and type(p["body"]) is int and p["body"] == 0 and max(abs(nx), abs(ny), abs(abs(nz)-1), abs(lo-hi)) < 1e-7
             and math.isfinite(p["area_mm2"]) and p["area_mm2"] > 0, "unsupported or invalid planar face")
        planes[round(lo, 7)] += p["area_mm2"]
    need(set(levels) == set(planes), "plane / cylinder level mismatch")
    stock, holes, areas = [], defaultdict(dict), []
    for i, (a, b) in enumerate(zip(levels, levels[1:])):
        active = [v for v in raw if v[-2] <= a and b <= v[-1]]
        rings = _annuli(active)
        stock.append(rings)
        area = sum(math.pi*(o*o-i0*i0) for i0, o in rings)
        for face, x, cy, r, lo, hi in active:
            if x == cy == 0:
                continue
            need(i not in holes[x, cy], "nested off-axis walls not supported")
            holes[x, cy][i] = (r, face)
            area -= math.pi*r*r
        areas.append(area)
    # Net area change cannot exceed the areas of all faces at that level.
    # At either cap we also know the exact area, since the other side is air.
    for index, z in enumerate(levels):
        above = areas[index] if index < len(areas) else 0
        below = areas[index-1] if index else 0
        delta = abs(above-below)
        need(delta <= planes[z]+1e-4 and
             (index not in (0, len(areas)) or abs(delta-planes[z]) <= 1e-4),
             f"planar area inconsistent at z={z}")
    features = []
    for (x, cy), cuts in sorted(holes.items()):
        rho, r = math.hypot(x, cy), envelopes[x, cy]
        spans = []
        for i, rings in enumerate(stock):
            for inner, outer in rings:
                if rho-r > inner+1e-7 and rho+r < outer-1e-7:
                    spans.append(i)
                elif rho+r >= inner-1e-7 and rho-r <= outer+1e-7:
                    raise ValueError(f"off-axis profile crosses stock step at {(x, cy)}")
        need(spans and len(spans) == spans[-1]-spans[0]+1, "discontinuous stock")
        first, last = min(cuts), max(cuts)
        need(set(cuts) <= set(spans) and len(cuts) == last-first+1, "discontinuous or external wall")
        bottom, top = first == spans[0], last == spans[-1]
        need(bottom or top, "enclosed cavity is not a bore")
        mode = "through" if bottom and top else ("blind_from_top" if top else "blind_from_bottom")
        stages = []
        for k, (radius, face) in sorted(cuts.items()):
            if stages and stages[-1]["face"] == face:
                stages[-1]["z"][1] = levels[k+1]
            else:
                stages.append({"face": face, "diameter": round(radius*2, 7), "z": [levels[k], levels[k+1]]})
        features.append({"center": [x, cy], "type": mode, "stages": stages,
                         "stock_z": [levels[spans[0]], levels[spans[-1]+1]]})
    groups = Counter((p["type"], tuple((v["diameter"], *v["z"]) for v in p["stages"])) for p in features)
    return {"cut_y": y, "slabs": sections, "features": features,
            "groups": [{"type": k[0], "diameter_zmin_zmax": k[1], "count": n} for k, n in sorted(groups.items())]}


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("snapshot", type=Path)
    cli.add_argument("--y", type=float, required=True)
    cli.add_argument("--summary", action="store_true")
    args = cli.parse_args()
    try:
        data = _read_json(args.snapshot)
        report = recognize(data, args.y)
        if args.summary:
            report["feature_count"] = len(report.pop("features"))
            report["slab_count"] = len(report.pop("slabs"))
    except (OSError, ValueError, KeyError, TypeError, IndexError, OverflowError) as exc:
        cli.error(str(exc))
    print(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
