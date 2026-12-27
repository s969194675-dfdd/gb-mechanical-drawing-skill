"""Generic read-only HLR & single-plane full-section primitive extractor for any single-solid STEP part.

Outputs analytical 2D primitives (native ``line``, ``circle``, ``arc``, and tight-chord ``polyline``)
plus verified boolean section hatch loops in the exact right-handed first-angle coordinate frame
used by ``visible_edges.py``, eliminating coarse-chord arc residuals and handedness errors.
"""
from __future__ import annotations

import argparse
from collections import defaultdict
import json
import math
from pathlib import Path
from typing import Any

if __name__ == "__main__":
    from _common import require_ocp_cli
    require_ocp_cli()

from OCP.BRepAdaptor import BRepAdaptor_Curve, BRepAdaptor_Surface
from OCP.BRepAlgoAPI import BRepAlgoAPI_Common
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace
from OCP.BRepCheck import BRepCheck_Analyzer
from OCP.BRepClass3d import BRepClass3d_SolidClassifier
from OCP.BRepGProp import BRepGProp
from OCP.BRepPrimAPI import BRepPrimAPI_MakeHalfSpace
from OCP.BRepTools import BRepTools, BRepTools_WireExplorer
from OCP.GCPnts import GCPnts_QuasiUniformDeflection
from OCP.GeomAbs import GeomAbs_Circle, GeomAbs_Line, GeomAbs_Plane
from OCP.GProp import GProp_GProps
from OCP.TopAbs import TopAbs_FACE, TopAbs_IN, TopAbs_REVERSED, TopAbs_SOLID, TopAbs_WIRE
from OCP.TopoDS import TopoDS
from OCP.gp import gp_Dir, gp_Pln, gp_Pnt
from shapely.geometry import LineString, Point, Polygon
from shapely.ops import linemerge, unary_union

from _common import require, sha
import ocp_core as sv

VIEW_FRAMES: dict[str, tuple[tuple[int, int, int], tuple[int, int, int], tuple[int, int, int]]] = {
    "front": ((0, -1, 0), (1, 0, 0), (0, 0, 1)),
    "top": ((0, 0, 1), (1, 0, 0), (0, 1, 0)),
    "left": ((-1, 0, 0), (0, -1, 0), (0, 0, 1)),
    "right": ((1, 0, 0), (0, 1, 0), (0, 0, 1)),
}


def _cross(a: tuple[float, float, float], b: tuple[float, float, float]) -> tuple[float, float, float]:
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _dot(a: tuple[float, float, float], b: tuple[float, float, float]) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _verify_frame(normal, right, up) -> None:
    c = _cross(normal, right)
    require(abs(_dot(c, up) - 1.0) < 1e-9, "non-right-handed view frame")


def _circle_or_arc_2d(curve, a: float, b: float) -> dict[str, Any] | None:
    """Convert an HLR GeomAbs_Circle in the 2D projection plane into an exact CCW circle or arc."""
    circ = curve.Circle()
    nz = abs(circ.Axis().Direction().Z())
    if nz < 1.0 - 1e-5:
        return None
    cx, cy = circ.Location().X(), circ.Location().Y()
    r = round(circ.Radius(), 6)
    if r <= 1e-6:
        return None
    span_rad = abs(b - a)
    if span_rad <= 1e-12:
        return None
    if abs(span_rad - math.tau) <= 1e-10:
        return {"kind": "circle", "center": [cx, cy], "radius": r, "diameter": round(2.0 * r, 6)}
    p0 = curve.Value(a).Coord()[:2]
    pm = curve.Value(0.5 * (a + b)).Coord()[:2]
    p1 = curve.Value(b).Coord()[:2]
    a0 = math.degrees(math.atan2(p0[1] - cy, p0[0] - cx)) % 360.0
    am = math.degrees(math.atan2(pm[1] - cy, pm[0] - cx)) % 360.0
    a1 = math.degrees(math.atan2(p1[1] - cy, p1[0] - cx)) % 360.0
    # Choose CCW start -> end so midpoint lies inside the CCW sweep
    ccw_span = (a1 - a0) % 360.0
    ccw_mid = (am - a0) % 360.0
    if ccw_mid <= ccw_span + 1e-9:
        start_deg, end_deg = a0, a1
    else:
        start_deg, end_deg = a1, a0
    if round(start_deg, 10) % 360 == round(end_deg, 10) % 360:
        return None
    return {
        "kind": "arc",
        "center": [cx, cy],
        "radius": r,
        "start_deg": round(start_deg, 10),
        "end_deg": round(end_deg, 10),
    }


def _merge_arcs_to_circles(prims: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Merge contiguous coaxial arcs of equal (center, radius) into clean arcs or full circles."""
    out: list[dict[str, Any]] = []
    arc_buckets: dict[tuple[float, float, float], list[tuple[float, float]]] = defaultdict(list)
    fragments = defaultdict(int)
    seen_circles: set[tuple[float, float, float]] = set()
    for p in prims:
        if p["kind"] == "circle":
            key = (round(p["center"][0], 6), round(p["center"][1], 6), round(p["radius"], 6))
            if key not in seen_circles:
                seen_circles.add(key)
                out.append(p)
        elif p["kind"] == "arc":
            key = (round(p["center"][0], 6), round(p["center"][1], 6), round(p["radius"], 6))
            s = p["start_deg"] % 360.0
            e = p["end_deg"] % 360.0
            if p["end_deg"] == p["start_deg"]:
                continue
            fragments[key] += 1
            if e <= s:
                arc_buckets[key].append((s, 360.0))
                if e > 0:
                    arc_buckets[key].append((0.0, e))
            else:
                arc_buckets[key].append((s, e))
        else:
            out.append(p)

    for (cx, cy, r), ivs in sorted(arc_buckets.items()):
        if (cx, cy, r) in seen_circles:
            continue
        require(math.isfinite(r) and r > 0, "invalid projected arc radius")
        # Join neighbouring fragments within one legacy angular quantum,
        # additionally bounded by 10 nm in model space. Do not close a lone arc.
        tol = min(.00001001, math.degrees(.00001/r)) if fragments[(cx, cy, r)] > 1 else 1e-10
        merged: list[list[float]] = []
        for lo, hi in sorted(ivs):
            if not merged or lo > merged[-1][1] + tol:
                merged.append([lo, hi])
            else:
                merged[-1][1] = max(merged[-1][1], hi)
        if len(merged) > 1 and merged[0][0]+360-merged[-1][1] <= tol:
            lo_wrap = merged[-1][0]
            hi_wrap = merged[0][1]
            merged = merged[1:-1]
            merged.append([lo_wrap, hi_wrap + 360.0])
        total_sweep = sum(hi - lo for lo, hi in merged)
        if len(merged) == 1 and total_sweep >= 360-tol:
            out.append({"kind": "circle", "center": [cx, cy], "radius": r, "diameter": round(2.0 * r, 6)})
        else:
            for lo, hi in merged:
                out.append(
                    {
                        "kind": "arc",
                        "center": [cx, cy],
                        "radius": r,
                        "start_deg": round(lo % 360.0, 10),
                        "end_deg": round(hi % 360.0, 10),
                    }
                )
    return out


def _extract_primitives(compounds, chord: float, analytic=None) -> tuple[list[dict[str, Any]], list[LineString]]:
    prims: list[dict[str, Any]] = []
    shapes: list[LineString] = []
    seen_lines: set[tuple[tuple[float, float], tuple[float, float]]] = set()
    for comp in compounds:
        for curve, a, b in sv.edges(comp):
            ctype = curve.GetType()
            if ctype == GeomAbs_Line:
                p0 = tuple(round(v, 6) for v in curve.Value(a).Coord()[:2])
                p1 = tuple(round(v, 6) for v in curve.Value(b).Coord()[:2])
                if p0 == p1:
                    continue
                key = (p0, p1) if p0 <= p1 else (p1, p0)
                if key not in seen_lines:
                    seen_lines.add(key)
                    prims.append({"kind": "line", "p1": list(p0), "p2": list(p1)})
                    shapes.append(LineString([p0, p1]))
                continue
            if ctype == GeomAbs_Circle:
                ca = _circle_or_arc_2d(curve, a, b)
                if ca is not None:
                    prims.append(ca)
                    samp = GCPnts_QuasiUniformDeflection(curve, chord, a, b)
                    if samp.IsDone() and samp.NbPoints() >= 2:
                        pts = [tuple(round(v, 6) for v in samp.Value(i).Coord()[:2]) for i in range(1, samp.NbPoints() + 1)]
                        if len(set(pts)) > 1:
                            shapes.append(LineString(pts))
                            if analytic is not None:
                                analytic.append((ca, shapes[-1]))
                    continue
            samp = GCPnts_QuasiUniformDeflection(curve, chord, a, b)
            require(samp.IsDone() and 2 <= samp.NbPoints() <= 50000, "curve discretization failed")
            pts = [tuple(round(v, 6) for v in samp.Value(i).Coord()[:2]) for i in range(1, samp.NbPoints() + 1)]
            if len(set(pts)) <= 1:
                continue
            ls = LineString(pts)
            # Collapse straight splines (e.g. edge-on circles) to exact lines
            if len(pts) >= 2 and pts[0] != pts[-1]:
                chord_seg = LineString([pts[0], pts[-1]])
                if all(chord_seg.distance(Point(pt)) < 1e-4 for pt in pts[1:-1]):
                    p0, p1 = pts[0], pts[-1]
                    key = (p0, p1) if p0 <= p1 else (p1, p0)
                    if key not in seen_lines:
                        seen_lines.add(key)
                        prims.append({"kind": "line", "p1": list(p0), "p2": list(p1)})
                        shapes.append(chord_seg)
                    continue
            prims.append({"kind": "polyline", "points": [list(pt) for pt in pts]})
            shapes.append(ls)
    return _merge_arcs_to_circles(prims), shapes


def _trim_hidden(hidden_prims: list[dict[str, Any]], hidden_shapes: list[LineString], vis_shapes: list[LineString], tol: float, analytic=()) -> list[dict[str, Any]]:
    if not hidden_shapes:
        return []
    if not vis_shapes:
        return hidden_prims
    vis_mask = unary_union(vis_shapes).buffer(max(tol * 2.0, 0.005), quad_segs=2)
    # Retain exact circles and arcs only where the visible mask cannot
    # affect them. Masked curves still use the certified chord tolerance.
    clear = {id(line): prim for prim, line in analytic if line.disjoint(vis_mask)}
    result = _merge_arcs_to_circles(list(clear.values()))
    remaining = [line for line in hidden_shapes if id(line) not in clear]
    merged_hid = unary_union(remaining).difference(vis_mask)
    if merged_hid.is_empty:
        return result
    if merged_hid.geom_type == "MultiLineString":
        merged_hid = linemerge(merged_hid)
    out: list[dict[str, Any]] = []
    for geom in getattr(merged_hid, "geoms", [merged_hid]):
        if geom.is_empty or geom.length <= 1e-4:
            continue
        coords = [[round(x, 6), round(y, 6)] for x, y in geom.coords]
        if len(coords) == 2:
            out.append({"kind": "line", "p1": coords[0], "p2": coords[1]})
        elif len(coords) > 2:
            out.append({"kind": "polyline", "points": coords})
    return result + out


def _wire_to_2d_ring(wire, face, right, up, chord: float) -> list[tuple[float, float]]:
    """Sample one topological wire of a planar face into an ordered 2D point ring."""
    pts: list[tuple[float, float]] = []
    wexp = BRepTools_WireExplorer(wire, face)
    while wexp.More():
        edge = wexp.Current()
        curve = BRepAdaptor_Curve(edge)
        a, b = curve.FirstParameter(), curve.LastParameter()
        if curve.GetType() == GeomAbs_Line:
            epts = [curve.Value(a).Coord(), curve.Value(b).Coord()]
        else:
            samp = GCPnts_QuasiUniformDeflection(curve, chord, a, b)
            require(samp.IsDone() and samp.NbPoints() >= 2, "section wire discretization failed")
            epts = [samp.Value(i).Coord() for i in range(1, samp.NbPoints() + 1)]
        if edge.Orientation() == TopAbs_REVERSED:
            epts.reverse()
        for c in epts:
            p2 = (round(_dot(c, right), 6), round(_dot(c, up), 6))
            if not pts or math.hypot(p2[0] - pts[-1][0], p2[1] - pts[-1][1]) > 1e-7:
                pts.append(p2)
        wexp.Next()
    if len(pts) >= 2 and math.hypot(pts[0][0] - pts[-1][0], pts[0][1] - pts[-1][1]) <= 1e-5:
        pts.pop()
    return pts


def _coplanar_faces_2d(solid, d_plane: float, normal, right, up, chord: float):
    """Extract all planar faces of ``solid`` lying on ``dot(x, normal) == d_plane`` as 2D polygons."""
    polys: list[Polygon] = []
    for raw_face in sv.walk(solid, TopAbs_FACE):
        face = TopoDS.Face_s(raw_face)
        surf = BRepAdaptor_Surface(face)
        if surf.GetType() != GeomAbs_Plane:
            continue
        pln = surf.Plane()
        fn = pln.Axis().Direction().Coord()
        if abs(_dot(fn, normal)) < 1.0 - 1e-6:
            continue
        loc = pln.Location().Coord()
        if abs(_dot(loc, normal) - d_plane) > 1e-4:
            continue
        outer_w = BRepTools.OuterWire_s(face)
        outer_pts = _wire_to_2d_ring(outer_w, face, right, up, chord)
        if len(outer_pts) < 3:
            continue
        hole_rings: list[list[tuple[float, float]]] = []
        for raw_w in sv.walk(face, TopAbs_WIRE):
            w = TopoDS.Wire_s(raw_w)
            if w.IsSame(outer_w):
                continue
            hpts = _wire_to_2d_ring(w, face, right, up, chord)
            if len(hpts) >= 3:
                hole_rings.append(hpts)
        poly = Polygon(outer_pts, hole_rings)
        if not poly.is_valid:
            poly = poly.buffer(0)
        if not poly.is_empty and poly.area > 1e-5:
            polys.append(poly)
    return unary_union(polys) if polys else Polygon()


def _iter_polygons(geom):
    if geom.is_empty:
        return
    if geom.geom_type == "Polygon":
        if geom.area > 1e-5:
            yield geom
    elif hasattr(geom, "geoms"):
        for g in geom.geoms:
            yield from _iter_polygons(g)


def _section_loops(body, kept, discarded, origin, normal, right, up, chord: float) -> dict[str, Any]:
    """Compute exact cut-plane material loops (outer + interior holes) excluding uncut coplanar faces.

    A point on the cutting plane is cut material iff it belongs to planar cut faces of BOTH
    half-space solids (``kept`` behind the plane AND ``discarded`` in front of the plane).
    This naturally preserves interior holes, concentric rings, and nested material islands,
    while rejecting any uncut exterior step/flange face merely coplanar with the cutting plane.
    """
    d_n = _dot(origin, normal)
    kept_2d = _coplanar_faces_2d(kept, d_n, normal, right, up, chord)
    disc_2d = _coplanar_faces_2d(discarded, d_n, normal, right, up, chord)
    require(not kept_2d.is_empty and not disc_2d.is_empty, "cutting plane misses solid")
    cut_geom = kept_2d.intersection(disc_2d)

    # Verify every resulting material polygon has solid material strictly on BOTH sides of the plane
    classifier = BRepClass3d_SolidClassifier(body)
    verified: list[Polygon] = []
    for poly in _iter_polygons(cut_geom):
        require(poly.is_valid and poly.area > 0, "invalid section polygon")
        # Keep the topology of the Boolean intersection. Sample distributed
        # interior points, reducing the offset for thin walls and nearby voids.
        x0, y0, x1, y1 = poly.bounds
        # Circular holes are polygonized as chords. A sample inside the
        # chord error band may be in air on the analytic solid.
        margin = max(2.5 * chord, 1e-5)
        samples = []
        rp = poly.representative_point()
        if rp.distance(poly.boundary) > margin:
            samples.append(rp)
        for u in (.2, .5, .8):
            for v in (.2, .5, .8):
                p = Point(x0+(x1-x0)*u, y0+(y1-y0)*v)
                if poly.contains(p) and p.distance(poly.boundary) > margin:
                    samples.append(p)

        if not samples:
            core = poly.buffer(-margin)
            require(not core.is_empty, "section interior below chord resolution; reduce chord")
            samples.append(core.representative_point())

        def inside(p, eps):
            coords = [(d_n+eps)*normal[i] + p.x*right[i] + p.y*up[i] for i in range(3)]
            classifier.Perform(gp_Pnt(*coords), 1e-7)
            return classifier.State() == TopAbs_IN

        for p in samples:
            require(any(inside(p, eps) and inside(p, -eps) for eps in (1e-3, 5e-5, 2e-6)),
                    "unverified section region: ambiguous material on cutting plane")
        verified.append(poly)
    require(verified, "no closed material loops on cutting plane")

    regions = []
    for poly in sorted(verified, key=lambda p: (-p.area, p.bounds)):
        regions.append(
            {
                "area_mm2": round(poly.area, 4),
                "outer": [[round(x, 6), round(y, 6)] for x, y in list(poly.exterior.coords)[:-1]],
                "holes": [
                    [[round(x, 6), round(y, 6)] for x, y in list(ring.coords)[:-1]]
                    for ring in poly.interiors
                ],
            }
        )
    return {
        "regions": regions,
        "hole_count": sum(len(r["holes"]) for r in regions),
        "total_area_mm2": round(sum(r["area_mm2"] for r in regions), 4),
    }


def manual_hatch_plan(view, ribs, *, confirmed=False):
    """Create a separate longitudinal-rib hatch plan in this view's local mm.

    Caller confirms both the rib identity and the cutting direction. Never
    rewrite model contours or use this plan as evidence of material removal.
    """
    section = view.get("section")
    require(confirmed is True and section and ribs and isinstance(ribs, (list, tuple)),
            "confirmed longitudinal ribs and section required")
    material = unary_union([Polygon(r["outer"], r["holes"]) for r in section["regions"]])
    require(material.is_valid and not material.is_empty, "invalid material")
    excludes = []
    for loop in ribs:
        require(isinstance(loop, (list, tuple)) and len(loop) >= 3 and all(
            isinstance(p, (list, tuple)) and len(p) == 2 and all(
                type(v) in (float, int) and math.isfinite(v) for v in p) for p in loop),
            "expected finite rib points in view mm")
        poly = Polygon(loop)
        require(poly.is_valid and poly.area > 1e-5 and material.covers(poly),
                "invalid rib or outside material")
        require(all(poly.intersection(prev).area == 0 for prev in excludes),
                "overlapping rib boundaries")
        excludes.append(poly)
    remaining = material.difference(unary_union(excludes))
    require(remaining.is_valid and remaining.area > 1e-5, "empty or invalid hatch")
    regions = [dict(outer=[list(p) for p in poly.exterior.coords[:-1]],
                    holes=[[list(p) for p in ring.coords[:-1]] for ring in poly.interiors],
                    area_mm2=poly.area) for poly in _iter_polygons(remaining)]
    require(abs(sum(r["area_mm2"] for r in regions) - remaining.area) < 1e-8,
            "unresolved hatch fragments")
    return dict(scope="MANUAL_HATCH_ONLY", sha256=view["sha256"], view=view["view"],
                cut_at_mm=section["cut_at_mm"], material_area_mm2=material.area,
                hatch_area_mm2=remaining.area, regions=regions,
                excluded=[list(map(list, poly.exterior.coords[:-1])) for poly in excludes])


def extract_view(
    path: Path | str,
    orientation: str,
    *,
    cut_at: float | None = None,
    chord: float = 0.002,
    trim_hidden: bool = True,
) -> dict[str, Any]:
    require(orientation in VIEW_FRAMES, f"unsupported view {orientation!r}")
    require(math.isfinite(chord) and chord > 0, "chord must be positive")
    path = Path(path)
    digest = sha(path)
    body = sv.shape(path)
    normal, right, up = VIEW_FRAMES[orientation]
    _verify_frame(normal, right, up)
    model_bounds = sv.bounds(body)

    vprop = GProp_GProps()
    BRepGProp.VolumeProperties_s(body, vprop)
    total_vol = vprop.Mass()

    target_body = body
    section_info: dict[str, Any] | None = None
    if cut_at is not None:
        require(math.isfinite(cut_at), "cut_at must be finite")
        origin = tuple(cut_at * d for d in normal)
        plane = gp_Pln(gp_Pnt(*origin), gp_Dir(*normal))
        face = BRepBuilderAPI_MakeFace(plane).Face()
        far_kept = gp_Pnt(*(o - d for o, d in zip(origin, normal, strict=True)))
        hs_kept = BRepPrimAPI_MakeHalfSpace(face, far_kept)
        require(hs_kept.IsDone(), "failed to construct cutting half-space")
        cut_kept = BRepAlgoAPI_Common(body, hs_kept.Solid())
        require(cut_kept.IsDone(), "failed to retain material behind cutting plane")
        kept = cut_kept.Shape()
        require(not kept.IsNull() and BRepCheck_Analyzer(kept).IsValid(), "invalid cut solid")
        require(any(True for _ in sv.walk(kept, TopAbs_SOLID)), "cutting plane leaves empty solid")
        rprop = GProp_GProps()
        BRepGProp.VolumeProperties_s(kept, rprop)
        retained_vol = rprop.Mass()
        require(0.0 < retained_vol < total_vol, "cutting plane does not divide solid")

        far_disc = gp_Pnt(*(o + d for o, d in zip(origin, normal, strict=True)))
        hs_disc = BRepPrimAPI_MakeHalfSpace(face, far_disc)
        require(hs_disc.IsDone(), "failed to construct complementary half-space")
        cut_disc = BRepAlgoAPI_Common(body, hs_disc.Solid())
        require(cut_disc.IsDone(), "failed to compute complementary cut solid")
        discarded = cut_disc.Shape()
        require(not discarded.IsNull() and BRepCheck_Analyzer(discarded).IsValid(), "invalid complementary solid")

        section_info = _section_loops(body, kept, discarded, origin, normal, right, up, chord)
        section_info["cut_at_mm"] = cut_at
        section_info["retained_volume_mm3"] = round(retained_vol, 4)
        section_info["total_volume_mm3"] = round(total_vol, 4)
        section_info["retained_volume_ratio"] = round(retained_vol / total_vol, 5)
        target_body = kept

    vis_c, hid_c, out_v, out_h = sv.project(target_body, (0, 0, 0), normal, right)
    vis_prims, vis_shapes = _extract_primitives((vis_c, out_v), chord)
    analytic = []
    hid_prims_raw, hid_shapes = _extract_primitives((hid_c, out_h), chord, analytic)
    require(vis_shapes, "empty HLR projection")
    hid_prims = _trim_hidden(hid_prims_raw, hid_shapes, vis_shapes, chord, analytic) if trim_hidden else hid_prims_raw

    vb = unary_union(vis_shapes).bounds
    vis_counts: dict[str, int] = defaultdict(int)
    for p in vis_prims:
        vis_counts[p["kind"]] += 1

    return {
        "status": "OK",
        "file": path.name,
        "sha256": digest,
        "view": orientation,
        "frame": {"normal": list(normal), "right": list(right), "up": list(up)},
        "model_bounds_mm": [round(v, 6) for v in model_bounds],
        "view_bounds_2d_mm": [round(v, 6) for v in vb],
        "extent_2d_mm": [round(vb[2] - vb[0], 6), round(vb[3] - vb[1], 6)],
        "chord_mm": chord,
        "visible_counts": dict(sorted(vis_counts.items())),
        "visible": vis_prims,
        "hidden_count": len(hid_prims),
        "hidden": hid_prims,
        "section": section_info,
        "paper_mapping_note": (
            "Map each 2D point (u, v) to paper via (offset_x + scale*u, offset_y + scale*v); "
            "pass the same --view, --offset, --scale (and --cut-at) directly to visible_edges.py."
        ),
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("step", type=Path, help="Input single-solid STEP file")
    ap.add_argument("--view", choices=sorted(VIEW_FRAMES), required=True)
    ap.add_argument("--cut-at", type=float, default=None,
                    help="Signed cutting plane position along view normal (same convention as visible_edges.py)")
    ap.add_argument("--chord", type=float, default=0.002, help="Max chord deflection in mm for non-analytic curves")
    ap.add_argument("--keep-overlapped-hidden", action="store_true", help="Do not trim hidden segments under visible edges")
    ap.add_argument("--out", type=Path, default=None, help="Optional output JSON file path")
    args = ap.parse_args(argv)
    try:
        res = extract_view(
            args.step,
            args.view,
            cut_at=args.cut_at,
            chord=args.chord,
            trim_hidden=not args.keep_overlapped_hidden,
        )
    except (ValueError, RuntimeError, OSError) as exc:
        err = {"status": "ERROR", "file": args.step.name, "view": args.view, "reason": str(exc) or type(exc).__name__}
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
