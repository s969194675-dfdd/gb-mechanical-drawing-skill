"""Compare independent OCC visible edges or plane sections with printed and editable thick lines."""
import math

import fitz
import numpy as np
from OCP.GCPnts import GCPnts_QuasiUniformDeflection
from shapely.geometry import LineString, box
from shapely.ops import unary_union

import sheet_scan as sc
import step_views as sv
from _common import require
from edge_coverage import compare

LAYER = "01_粗实线_轮廓"
PT = 72 / 25.4
XY = (0, 0, 0)


def _sample(shape, project, k, offset):
    """Discretize lines, circular arcs and splines, including edge-on circles reported as splines."""
    out = []
    for curve, start, stop in sv.edges(shape):
        if curve.GetType() == sv.GeomAbs_Line:
            points = [curve.Value(u) for u in (start, stop)]
        else:
            sampling = GCPnts_QuasiUniformDeflection(curve, .002 / k, start, stop)
            require(sampling.IsDone() and 2 <= sampling.NbPoints() <= 50000, "edge sampling")
            points = [sampling.Value(i) for i in range(1, sampling.NbPoints() + 1)]
        xy = [(offset[0] + k * u, offset[1] + k * v) for u, v in map(project, points)]
        if len(set(xy)) > 1:
            out.append(LineString(xy))
    return out


def projection(body, offset, k, *, origin=XY, normal=(0, 0, 1), right=(1, 0, 0)):
    """Return only visible sharp edges and silhouettes in paper mm, at a fixed view transform."""
    require(type(k) in (int, float) and math.isfinite(k) and k > 0, "scale")
    visible, _, silhouette, _ = sv.project(body, origin, normal, right)
    lines = _sample(visible, sv.uv, k, offset) + _sample(silhouette, sv.uv, k, offset)
    require(lines, "empty projection")
    return lines


def section(body, origin, normal, axes, k, offset):
    """Intersect the actual solid. The removed section is not an exterior view."""
    plane = sv.gp_Pln(sv.gp_Pnt(*origin), sv.gp_Dir(*normal))
    result = sv.BRepAlgoAPI_Section(body, plane, True)
    require(result.IsDone(), "section failed")
    lines = _sample(result.Shape(), lambda p: tuple(p.Coord()[i] for i in axes), k, offset)
    require(lines, "empty section")
    return lines


def retained_section(body, offset, k, *, origin=XY, normal=(0, 0, 1), right=(1, 0, 0)):
    """Full section viewed from +normal. Project all material on the far side of the cut."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeHalfSpace

    n = sv.gp_Dir(*normal)
    plane = sv.gp_Pln(sv.gp_Pnt(*origin), n)
    face = BRepBuilderAPI_MakeFace(plane).Face()
    far = sv.gp_Pnt(*(p - d for p, d in zip(origin, n.Coord(), strict=True)))
    halfspace = BRepPrimAPI_MakeHalfSpace(face, far)
    require(halfspace.IsDone(), "failed to construct cutting half-space")
    cut = sv.BRepAlgoAPI_Common(body, halfspace.Solid())
    require(cut.IsDone(), "failed to retain material behind cutting plane")
    kept = cut.Shape()
    require(not kept.IsNull() and sv.BRepCheck_Analyzer(kept).IsValid(), "invalid cut body")
    require(any(True for _ in sv.walk(kept, sv.TopAbs_SOLID)), "empty section")
    require(any(True for _ in sv.edges(sv.BRepAlgoAPI_Section(body, plane, True).Shape())),
            "plane misses solid")
    return projection(kept, offset, k, normal=normal, right=right)


def dxf_lines(tables, entities):
    layers = [e["tags"] for e in tables["LAYER"] if sc.get(e["tags"], 2) == LAYER]
    require(len(layers) == 1, "missing or duplicate contour layer")
    layer = layers[0]
    require(int(sc.get(layer, 62, 7)) > 0 and not int(sc.get(layer, 70, 0)) & 1
            and int(sc.get(layer, 290, 1)) == 1, "contour layer not printable")
    result = []
    for e in entities:
        t = e["tags"]
        if sc.get(t, 8) != LAYER or int(sc.get(t, 67, 0)):
            continue
        if int(sc.get(t, 60, 0)):
            continue
        weight = int(sc.get(t, 370, -1))
        if weight == -1:
            weight = int(sc.get(layer, 370, -1))
        style = sc.get(t, 6, "BYLAYER").upper()
        if style == "BYLAYER":
            style = sc.get(layer, 6, "").upper()
        require(weight == 50 and style == "CONTINUOUS", "non-continuous or wrong lineweight")
        line = sc.curve(e["kind"], t)
        require(line is not None and line.is_valid, "unsupported outline: " + e["kind"])
        result.append(line)
    return result


def pdf_lines(page):
    """Use the AutoCAD outline layer only. An extension, hatch or centerline cannot fill a gap."""
    require(not page.rotation, "rotated PDF needs explicit mapping")
    def paper(pt):
        return (pt.x / PT, (page.rect.height - pt.y) / PT)
    result = []
    for path in page.get_drawings():
        if path.get("layer") != LAYER:
            continue
        require(path["type"] == "s" and path.get("dashes") in ("[] 0", None)
                and abs(path["width"] / PT - .50) < .035
                and path["stroke_opacity"] >= .98, "unexpected outline stroke")
        for cmd, *pts in path["items"]:
            if cmd == "l":
                xy = list(map(paper, pts))
            elif cmd == "c":
                controls = np.asarray(list(map(paper, pts)))
                u = np.linspace(0, 1, 129)
                v = 1 - u
                xy = np.column_stack((v**3, 3*v*v*u, 3*v*u*u, u**3)) @ controls
            elif cmd == "qu":
                q = pts[0]
                xy = list(map(paper, (q.ul, q.ur, q.lr, q.ll, q.ul)))
            elif cmd == "re":
                r = pts[0]
                xy = list(map(paper, (r.tl, r.tr, r.br, r.bl, r.tl)))
            else:
                raise ValueError("unsupported PDF outline command " + cmd)
            line = LineString(xy)
            if line.length > 0:
                result.append(line)
    require(result, "no vector outline layer in print")
    return result


def _clip(lines, window):
    out = []
    def add(g):
        if g.is_empty:
            return
        if g.geom_type == "LineString" and g.length > 0:
            out.append(g)
        elif hasattr(g, "geoms"):
            for child in g.geoms:
                add(child)
    for line in lines:
        add(line.intersection(window))
    return out


def ink_check(page, lines, window):
    """Find white masks even when contour paths remain present in PDF content."""
    x, y, X, Y = window.bounds
    rect = fitz.Rect(x*PT, page.rect.height-Y*PT, X*PT, page.rect.height-y*PT)
    dpi = 360
    pix = page.get_pixmap(dpi=dpi, clip=rect, colorspace=fitz.csGRAY, annots=False)
    raster = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width)
    count = missed = 0
    first = None
    for line in lines:
        n = max(1, math.ceil(line.length / .10))
        for j in range(n+1):
            pt = line.interpolate(j/n, normalized=True)
            u = math.floor(pt.x * dpi / 25.4) - pix.x
            v = math.floor((page.rect.height - pt.y * PT) * dpi / 72) - pix.y
            count += 1
            if not (1 <= u < pix.width-1 and 1 <= v < pix.height-1
                    and raster[v-1:v+2, u-1:u+2].min() < 100):
                missed += 1
                first = first or [round(pt.x, 3), round(pt.y, 3)]
    return dict(samples=count, missed=missed, first_mm=first)


def check_view(page, expected, editable, printed, *, margin=1.0):
    """Use an independent view datum and scale. Never best-fit a faulty drawing."""
    x, y, X, Y = unary_union(expected).bounds
    window = box(x-margin, y-margin, X+margin, Y+margin)
    require(0 <= x < X <= page.rect.width/PT and 0 <= y < Y <= page.rect.height/PT,
            "predicted view outside paper or degenerate")
    dxf = compare(expected, _clip(editable, window), tolerance=.035, min_gap=.08)
    pdf = compare(expected, _clip(printed, window), tolerance=.14, min_gap=.15)
    ink = ink_check(page, expected, window)
    return dict(ok=dxf["ok"] and pdf["ok"] and not ink["missed"], window_mm=list(window.bounds),
                dxf=dxf, pdf=pdf, ink=ink)


def standard_check(path, model, dxf, parsed):
    return check_body(sv.shape(path), model, dxf, parsed)


def check_body(body, model, dxf, parsed):
    if model["measured"]["surface"] == "shaft":
        left, right = model["key"][:2]
        station = (left + right) / 2
        views = {
            "main_HLR": projection(body, (126,184), 2),
            "key_section": section(body, (station,0,0), (1,0,0), (2,1), 2,
                                   (126+2*station,74)),
        }
        # The conventional thread end omits the chamfer rim; do not compare it with raw HLR.
        excluded = ["conventional_thread_end"]
    else:
        views = {
            "end_HLR": projection(body, (87,118), 2, normal=(-1,0,0), right=(0,0,1)),
            "axial_section": retained_section(body, (166,118), 2),
        }
        excluded = []
    editable = dxf_lines(*parsed)
    with fitz.open(dxf.with_suffix(".pdf")) as document:
        require(len(document) == 1, "one sheet required")
        page = document[0]
        printed = pdf_lines(page)
        results = {key: check_view(page, edges, editable, printed) for key, edges in views.items()}
    return dict(views=results, excluded=excluded, failed=[k for k,v in results.items() if not v["ok"]])


def inspect_projection(path, dxf, orientation, offset, scale, margin=1.0, cut_at=None):
    """Read one external view or a full section using user-supplied paper coordinates of world zero."""
    require(len(offset) == 2 and all(math.isfinite(v) for v in offset), "view origin")
    require(math.isfinite(margin) and margin > 0, "view margin")
    normal, right = {
        "top": ((0, 0, 1), (1, 0, 0)),
        "front": ((0, -1, 0), (1, 0, 0)),
        "left": ((-1, 0, 0), (0, -1, 0)),
        "right": ((1, 0, 0), (0, 1, 0)),
    }[orientation]
    body = sv.shape(path)
    if cut_at is None:
        edges = projection(body, offset, scale, normal=normal, right=right)
    else:
        require(math.isfinite(cut_at), "cut position")
        origin = tuple(cut_at * d for d in normal)
        edges = retained_section(body, offset, scale, origin=origin, normal=normal, right=right)
    editable = dxf_lines(*sc.audit.parse_dxf(dxf))
    pdf = dxf.with_suffix(".pdf")
    with fitz.open(pdf) as doc:
        require(len(doc) == 1, "expected a single page")
        page = doc[0]
        result = check_view(page, edges, editable, pdf_lines(page), margin=margin)
    return dict(view=orientation, offset=offset, scale=scale, cut_at=cut_at,
                step_sha256=sv.sha(path), dxf_sha256=sv.sha(dxf), pdf_sha256=sv.sha(pdf),
                status="PASS_SCOPED" if result["ok"] else "REVIEW", result=result)


if __name__ == "__main__":
    import argparse
    import json
    from pathlib import Path

    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("step", type=Path)
    cli.add_argument("dxf", type=Path)
    cli.add_argument("--view", choices=["top", "front", "left", "right"], required=True)
    cli.add_argument("--offset", type=float, nargs=2, required=True, metavar=("X", "Y"))
    cli.add_argument("--scale", type=float, required=True)
    cli.add_argument("--margin", type=float, default=1.0)
    cli.add_argument("--cut-at", type=float, help="Signed plane location along the selected view normal, in model mm")
    args = cli.parse_args()
    output = inspect_projection(args.step, args.dxf, args.view, args.offset, args.scale, args.margin, args.cut_at)
    print(json.dumps(output, ensure_ascii=False, indent=2, allow_nan=False))
    raise SystemExit(int(output["status"] != "PASS_SCOPED"))
