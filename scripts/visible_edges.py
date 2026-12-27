"""Compare independent OCC visible edges or plane sections with printed and editable thick lines."""
import math
from pathlib import Path

import fitz
import numpy as np
if __name__ == "__main__":
    from _common import require_ocp_cli
    require_ocp_cli()

from OCP.GCPnts import GCPnts_QuasiUniformDeflection
from shapely.geometry import LineString, box
from shapely.ops import unary_union

import sheet_scan as sc
import sheet_normalize as sn
from drawing_io import open_pdf
import ocp_core as sv
import drawing_profile as dp
from _common import require
from edge_coverage import compare, _clip, ink_check, PT

LAYER = "01_粗实线_轮廓"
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
    return projected_lines(sv.project(body, origin, normal, right), offset, k)


def projected_lines(raw, offset, k):
    visible, _, silhouette, _ = raw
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


def retained_section(body, offset, k, *, origin=XY, normal=(0, 0, 1), right=(1, 0, 0), intersection=None):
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
    if intersection is None:
        intersection = sv.BRepAlgoAPI_Section(body, plane, True).Shape()
    require(any(True for _ in sv.edges(intersection)),
            "plane misses solid")
    return projection(kept, offset, k, normal=normal, right=right)


def dxf_lines(tables, entities, *, profile=None):
    prof = dp.bind_profile(profile, tables, entities)
    ltab = dp.parse_layer_table(tables)
    if prof.entity_role_rules:
        result = []
        for e in entities:
            t = e["tags"]
            if int(sc.get(t, 67, 0)) or int(sc.get(t, 60, 0)):
                continue
            if not prof.entity_has_role(e, "contour", layer_table=ltab):
                continue
            require(ltab.get(sc.get(t, 8, "0"), {}).get("printable", True),
                    "contour layer not printable")
            line = sc.curve(e["kind"], t)
            require(line is not None and line.is_valid, "unsupported outline: " + e["kind"])
            result.append(line)
        require(result, "missing contour entities for profile " + prof.name)
        return result
    layers = [e["tags"] for e in tables["LAYER"] if prof.layer_has_role(sc.get(e["tags"], 2), "contour")]
    if prof.is_default_gb_skill:
        require(len(layers) == 1, "missing or duplicate contour layer")
    else:
        require(len(layers) >= 1, "missing contour layer for profile " + prof.name)
    by_name = {}
    for layer in layers:
        require(int(sc.get(layer, 62, 7)) > 0 and not int(sc.get(layer, 70, 0)) & 1
                and int(sc.get(layer, 290, 1)) == 1, "contour layer not printable")
        by_name[sc.get(layer, 2)] = layer
    result = []
    for e in entities:
        t = e["tags"]
        lname = sc.get(t, 8)
        if lname not in by_name or int(sc.get(t, 67, 0)):
            continue
        if int(sc.get(t, 60, 0)):
            continue
        layer = by_name[lname]
        weight = int(sc.get(t, 370, -1))
        if weight == -1:
            weight = int(sc.get(layer, 370, -3))
        style = sc.get(t, 6, "BYLAYER").upper()
        if style == "BYLAYER":
            style = sc.get(layer, 6, "").upper()
        require(weight in prof.dxf_contour_lineweights and style == "CONTINUOUS",
                "non-continuous or wrong lineweight")
        line = sc.curve(e["kind"], t)
        require(line is not None and line.is_valid, "unsupported outline: " + e["kind"])
        result.append(line)
    return result


def pdf_lines(page, *, profile=None, return_mode: bool = False):
    """Use the mapped outline layer only; explicitly fall back to stroke style when PDF has no OCG layers."""
    prof = dp.resolve_profile(profile)
    w_lo, w_hi = prof.pdf_contour_width_mm
    paths, pdf_mode, bands, unclassified = dp.pdf_vectors(page, prof)
    def paper(pt):
        pt = pt * page.rotation_matrix
        return (pt.x / PT, (page.rect.height - pt.y) / PT)
    result = []
    for path in paths:
        has_ocg = dp.pdf_uses_layer_mapping(path, prof)
        if not dp.pdf_path_matches_role(path, prof, "contour", has_ocg=has_ocg, stroke_bands=bands):
            continue
        w_raw = path.get("width")
        if has_ocg:
            require(path["type"] == "s" and w_raw is not None and path.get("dashes") in ("[] 0", "", None)
                    and w_lo <= (w_raw / PT) <= w_hi
                    and path["stroke_opacity"] >= .98, "unexpected outline stroke")
        else:
            if path["type"] != "s" or (path.get("stroke_opacity") or 0) < .98:
                continue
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
    return (result, pdf_mode) if return_mode else result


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


def standard_check(path, model, dxf, parsed, *, profile=None):
    return check_body(sv.shape(path), model, dxf, parsed, profile=profile)


def check_body(body, model, dxf, parsed, *, profile=None):
    prof = dp.resolve_profile(profile)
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
    editable = dxf_lines(*parsed, profile=prof)
    with fitz.open(dxf.with_suffix(".pdf")) as document:
        require(len(document) == 1, "one sheet required")
        page = document[0]
        printed, pdf_mode = pdf_lines(page, profile=prof, return_mode=True)
        results = {key: check_view(page, edges, editable, printed) for key, edges in views.items()}
    return dict(views=results, excluded=excluded, pdf_mode=pdf_mode,
                failed=[k for k,v in results.items() if not v["ok"]])


def inspect_projection(path, dxf, orientation, offset, scale, margin=1.0, cut_at=None, *, profile=None, layout_name=None, normalized=None, pdf_document=None, snapshot=None):
    """Read one external view or a full section using user-supplied paper coordinates of world zero."""
    require(len(offset) == 2 and all(math.isfinite(v) for v in offset), "view origin")
    require(math.isfinite(margin) and margin > 0, "view margin")
    normal, right = {
        "top": ((0, 0, 1), (1, 0, 0)),
        "front": ((0, -1, 0), (1, 0, 0)),
        "left": ((-1, 0, 0), (0, -1, 0)),
        "right": ((1, 0, 0), (0, 1, 0)),
    }[orientation]
    if snapshot is not None:
        snapshot.digest("step", path)
        snapshot.digest("dxf", dxf)
        snapshot.digest("pdf", Path(dxf).with_suffix(".pdf"))
        require(normalized is None or normalized is snapshot.normalized, "wrong normalized snapshot")
        require(profile is None or profile is snapshot.profile, "wrong snapshot profile")
        normalized, profile = snapshot.normalized, snapshot.profile
    body = sv.shape(path) if snapshot is None else snapshot.body
    if cut_at is None:
        edges = projection(body, offset, scale, normal=normal, right=right)
    else:
        require(math.isfinite(cut_at), "cut position")
        origin = tuple(cut_at * d for d in normal)
        edges = retained_section(body, offset, scale, origin=origin, normal=normal, right=right)
    dxf = Path(dxf)
    norm_dxf = normalized.checked() if normalized is not None else sn.prepare_dxf(dxf, layout_name=layout_name)
    tables, ents = norm_dxf.tables, norm_dxf.entities
    prof = dp.bind_profile(profile, tables, ents)
    editable = dxf_lines(tables, ents, profile=prof)
    pdf = dxf.with_suffix(".pdf")
    with open_pdf(pdf, pdf_document) as doc:
        require(len(doc) == 1, "expected a single page")
        page = doc[0]
        printed, pdf_mode = pdf_lines(page, profile=prof, return_mode=True)
        result = check_view(page, edges, editable, printed, margin=margin)
    def digest(key, source):
        return sv.sha(source) if snapshot is None else snapshot.digest(key, source)
    out = dict(view=orientation, offset=offset, scale=scale, cut_at=cut_at,
               profile=prof.name, profile_status=prof.profile_status, pdf_mode=pdf_mode,
               step_sha256=digest("step", path), dxf_sha256=digest("dxf", dxf), pdf_sha256=digest("pdf", pdf),
               status="PASS_SCOPED" if (result["ok"] and not prof.is_partial) else "REVIEW",
               result=result)
    if norm_dxf.normalized:
        out["normalization"] = norm_dxf.summary()
    return out


if __name__ == "__main__":
    try:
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
        dp.add_profile_args(cli)
        args = cli.parse_args()
        output = inspect_projection(
            args.step, args.dxf, args.view, args.offset, args.scale, args.margin, args.cut_at,
            profile=dp.profile_from_args(args), layout_name=args.layout_name,
        )
        print(json.dumps(output, ensure_ascii=False, indent=2, allow_nan=False))
        raise SystemExit(int(output["status"] != "PASS_SCOPED"))
    except (OSError, ValueError, RuntimeError, TypeError, KeyError, IndexError, ArithmeticError) as exc:
        print(json.dumps({"status": "UNVERIFIED", "reason": str(exc)}, ensure_ascii=False))
        raise SystemExit(2)
