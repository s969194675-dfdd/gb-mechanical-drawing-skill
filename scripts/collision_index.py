"""General 2D CAD drawing collision detection primitive (paper mm)."""
from __future__ import annotations

from _common import finite
from fractions import Fraction
from numbers import Real
from typing import Any

import numpy as np
from shapely import GeometryCollection, LineString, MultiPoint, MultiPolygon, Point, Polygon, STRtree, box, get_coordinates

_POLY_KINDS = frozenset({"text", "zone"})
_ANNO_LINES = frozenset({"leader", "rail"})
_KINDS = _POLY_KINDS | _ANNO_LINES | {"outline"}

def _num(v,name):
    return finite(v,name,types=Real,reject=(bool,np.bool_))

def _seq(v: Any, name: str) -> list[Any]:
    if isinstance(v, (str, bytes, dict)):
        raise ValueError(f"invalid {name}")
    try:
        return list(v)
    except TypeError as exc:
        raise ValueError(f"invalid {name}") from exc

def _validate_geom(geom: Any, kind: str) -> Polygon | LineString:
    is_poly = kind in _POLY_KINDS
    if not isinstance(geom, Polygon if is_poly else LineString) or geom.is_empty:
        raise ValueError(f"invalid geometry for kind={kind!r}")
    coords = get_coordinates(geom, include_z=geom.has_z)
    if coords.size == 0 or not bool(np.isfinite(coords).all()) or not geom.is_valid or (geom.area if is_poly else geom.length) <= 0.0:
        raise ValueError("invalid, non-finite, or degenerate geometry")
    return geom

def _shrink(poly: Polygon, inset: float) -> Polygon | MultiPolygon:
    s = poly.buffer(-inset) if inset > 0.0 else poly
    return poly if (s.is_empty or not isinstance(s, (Polygon, MultiPolygon)) or not s.is_valid or s.area <= 0.0) else s

def _enters(line: LineString, poly: Polygon, inner: Polygon | MultiPolygon, inset: float) -> bool:
    """Distinguish a corner touch from penetration of an inset paper rectangle."""
    if inner is poly or len(line.coords) != 2 or not poly.equals(poly.envelope):
        return line.relate_pattern(inner, "1********")
    # Binary rounding of a decimal inset can turn exact tangency into a
    # microscopic crossing. Use the separating axes of the segment and
    # rectangle on the original decimal coordinates, with no extra tolerance.
    left, bottom, right, top = (Fraction(str(x)) for x in poly.bounds)
    pad = Fraction(str(inset))
    left, bottom, right, top = left + pad, bottom + pad, right - pad, top - pad
    if left >= right or bottom >= top:
        return line.relate_pattern(inner, "1********")
    x, y, u, v = (Fraction(str(x)) for point in line.coords for x in point[:2])
    if (max(x, u) <= left or min(x, u) >= right or
            max(y, v) <= bottom or min(y, v) >= top):
        return False
    sides = [(u - x) * (b - y) - (v - y) * (a - x)
             for a in (left, right) for b in (bottom, top)]
    return min(sides) < 0 < max(sides)

def _has_interior_pt(geom: Any, bnd_a: Any, bnd_b: Any) -> bool:
    if isinstance(geom, Point):
        return not (geom.intersects(bnd_a) or geom.intersects(bnd_b))
    if isinstance(geom, (MultiPoint, GeometryCollection)):
        return any(_has_interior_pt(g, bnd_a, bnd_b) for g in geom.geoms)
    return False

def conflicts(objects: Any, frame: Any, *, inset: float = 0.15) -> list[dict[str, str]]:
    """Return unique sorted collision records for CAD drawing objects."""
    ins = _num(inset, "inset")
    if ins < 0.0:
        raise ValueError("inset must be non-negative")
    fvals = [_num(v, "frame") for v in _seq(frame, "frame")]
    if len(fvals) != 4 or not (fvals[0] < fvals[2] and fvals[1] < fvals[3]):
        raise ValueError("invalid frame bounds")
    frame_poly = box(*fvals)

    seen: set[str] = set()
    found: set[tuple[str, str, str]] = set()
    texts, lines, outlines, zones = [], [], [], []

    def add(rule: str, a: str, b: str) -> None:
        found.add((rule, a, b) if a < b else (rule, b, a))

    for obj in _seq(objects, "objects"):
        if not isinstance(obj, dict):
            raise ValueError("each object must be a dict")
        oid, kind, owner = obj.get("id"), obj.get("kind"), obj.get("owner")
        if not isinstance(oid, str) or not oid.strip() or oid in seen:
            raise ValueError(f"invalid or duplicate id: {oid!r}")
        seen.add(oid)
        if not isinstance(kind, str) or kind not in _KINDS:
            raise ValueError(f"invalid kind: {kind!r}")
        if owner is not None and (not isinstance(owner, str) or not owner.strip()):
            raise ValueError(f"invalid owner: {owner!r}")
        geom = _validate_geom(obj.get("geom"), kind)
        if kind == "text":
            texts.append((oid, geom, _shrink(geom, ins)))
        elif kind in _ANNO_LINES:
            lines.append((oid, owner, geom))
        elif kind == "outline":
            outlines.append((oid, geom))
        else:
            zones.append((oid, _shrink(geom, ins), geom))
        if (kind == "text" or kind in _ANNO_LINES) and not frame_poly.covers(geom):
            found.add(("FRAME", oid, ""))

    if texts:
        t_in = [t[2] for t in texts]
        t_tree = STRtree(t_in)
        if len(texts) >= 2:
            for i, j in zip(*t_tree.query(t_in, predicate="intersects").tolist()):
                if i < j and t_in[i].relate_pattern(t_in[j], "2********"):
                    add("TEXT_TEXT", texts[i][0], texts[j][0])
        all_lines = [(o, g) for o, _, g in lines] + outlines
        if all_lines:
            for li, tj in zip(*t_tree.query([g for _, g in all_lines], predicate="intersects").tolist()):
                if _enters(all_lines[li][1], texts[tj][1], t_in[tj], ins):
                    add("TEXT_LINE", all_lines[li][0], texts[tj][0])

    if len(lines) >= 2:
        l_geoms = [l[2] for l in lines]
        for i, j in zip(*STRtree(l_geoms).query(l_geoms, predicate="intersects").tolist()):
            if i >= j or (lines[i][1] is not None and lines[i][1] == lines[j][1]):
                continue
            ga, gb = l_geoms[i], l_geoms[j]
            inter = ga.intersection(gb)
            if inter.length > ins:
                add("OVERLAP", lines[i][0], lines[j][0])
            if ga.crosses(gb) or _has_interior_pt(inter, ga.boundary, gb.boundary):
                add("CROSS", lines[i][0], lines[j][0])

    if zones and (texts or lines):
        z_in = [z[1] for z in zones]
        z_tree = STRtree(z_in)
        for src, pat in (([(t[0], t[1]) for t in texts], "2********"), ([(l[0], l[2]) for l in lines], "1********")):
            if src:
                for i, zj in zip(*z_tree.query([g for _, g in src], predicate="intersects").tolist()):
                    shape = src[i][1]
                    if (shape.relate_pattern(z_in[zj], pat) if pat == "2********"
                            else _enters(shape, zones[zj][2], z_in[zj], ins)):
                        add("ZONE", src[i][0], zones[zj][0])

    return [{"rule": r, "a": a, "b": b} for r, a, b in sorted(found)]
