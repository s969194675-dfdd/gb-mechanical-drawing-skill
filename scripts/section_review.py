"""Section template gates and axial cut verification. Coordinates in paper millimetres."""
import math

import fitz

from audit_gb_drawing import get_tag
import drawing_profile as dp
from recognize_bores import need, recognize

HATCH, EDGE = "06_剖面线", "01_粗实线_轮廓"
DXF_EPS, PRINT_EPS = 1e-5, .12


def section_gate(dxf, parsed, *, caption, paper):
    """Apply the strict part audit and the A—A convention of the training templates."""
    from audit_gb_drawing import audit_pair

    audit = audit_pair(dxf, dxf.with_suffix(".pdf"), expected_paper=paper, mode="part",
                       caxa_compat=True, parsed_dxf=parsed)
    issues = list(audit["issues"])
    if caption:
        labels = []
        for entity in parsed[1]:
            tags = entity["tags"]
            if (entity["kind"] == "MTEXT" and get_tag(tags, 8) == "10_文字与技术要求"
                    and not int(get_tag(tags, 60, 0)) and not int(get_tag(tags, 67, 0))):
                labels.append((get_tag(tags, 1, ""), float(get_tag(tags, 40, 0))))
        ends = [h for text, h in labels if text == "A"]
        titles = [(t.replace(" ", ""), h) for t, h in labels
                  if t.startswith(("A—A", "A-A", "A–A"))]
        allowed = {"A—A", "A—A展开"} if caption == "combined" else {"A—A"}
        if len(ends) != 2 or any(h not in (2.5, 3.5) for h in ends):
            issues.append("expected two section letters A at 2.5 or 3.5 mm")
        if len(titles) != 1 or titles[0][0] not in allowed or titles[0][1] not in (3.5, 5.0):
            issues.append("expected one section title A—A at 3.5 or 5 mm")
    return dict(ok=not issues, issues=issues, issues_count=len(issues))


def prepare(snapshot, registration):
    """Build axial cut expectations from a geometry snapshot and explicit registration dict.

    Required registration keys:
      cut_y (float), origin_xz ([x0, z0]), paper_origin ([u, v]),
      x_window ([left, right]), hole_centers (list[float]).
    Optional keys:
      scale (float, default 2.0).
    """
    code = snapshot["drawing_no"]
    if not isinstance(registration, dict):
        raise ValueError("registration must be a dict")
    y = float(registration["cut_y"])
    x0, z0 = map(float, registration["origin_xz"])
    u, v = map(float, registration["paper_origin"])
    left, right = map(float, registration["x_window"])
    scale = float(registration.get("scale", 2.0))
    centers = tuple(float(c) for c in registration["hole_centers"])
    if not (scale > 0 and left < right):
        raise ValueError("invalid axial view registration")
    result = recognize(snapshot, y)

    def point(x, z):
        return (round(u + scale * (x - x0), 6), round(v + scale * (z - z0), 6))

    regions, rear = [], []
    for slab in result["slabs"]:
        a, b = slab["z"]
        for lo, hi in slab["material"]:
            if lo < right and hi > left:
                regions.append((*point(max(lo, left), a), *point(min(hi, right), b)))
    for cx in centers:
        hits = [f for f in result["features"] if math.dist(f["center"], (cx, y)) < 1e-6]
        need(len(hits) == 1 and hits[0]["type"] == "through" and len(hits[0]["stages"]) == 1,
             f"{code}: missing selected through hole at {cx}")
        hole = hits[0]["stages"][0]
        for z in hole["z"]:
            r = hole["diameter"]/2
            rear.append((point(cx-r, z), point(cx+r, z)))
    need(regions, "no material in cut window")
    return {"drawing_no": code, "cut_y_mm": y, "x_window_mm": [left, right],
            "paper_x": [point(left, 0)[0], point(right, 0)[0]],
            "depth_slabs": len(result["slabs"]), "material": regions, "rear": rear,
            "recognized": result["groups"]}


def _one(tags, code, default=None):
    vals = [v for k, v in tags if k == code]
    need(len(vals) <= 1, f"ambiguous DXF code {code}")
    return vals[0] if vals else default


def _point(tags, offset):
    vals = [float(_one(tags, k+offset, "nan")) for k in (10, 20)]
    need(all(map(math.isfinite, vals)), "invalid vertex")
    return vals


def _linear_loop(tags):
    """Match DXF HATCH using one closed external path with straight edge records."""
    need(int(_one(tags, 91, 0)) == 1 and int(_one(tags, 92, 0)) == 1
         and get_tag(tags, 2) == "ANSI31" and int(_one(tags, 70, 1)) == 0
         and float(_one(tags, 41, 0)) > 0, "unsupported hatch loop or pattern")
    n = int(_one(tags, 93, 0))
    i = next(k for k, (key, _) in enumerate(tags) if key == 93)+1
    starts, ends = [], []
    for _ in range(n):
        edge = tags[i:i+5]
        need([k for k, _ in edge] == [72,10,20,11,21] and int(edge[0][1]) == 1, "nonlinear hatch boundary")
        starts.append(_point(edge, 0))
        ends.append(_point(edge, 1))
        i += 5
    need(n >= 3 and tags[i][0] == 97 and all(math.dist(a, b) < DXF_EPS for a, b in
         zip(ends, starts[1:]+starts[:1])), "open or malformed hatch boundary")
    return starts


def _poly(tags):
    points = [float(v) for k, v in tags if k in (10,20)]
    n = int(_one(tags, 90, 0))
    need(n >= 2 and [k for k, _ in tags if k in (10,20)] == [10,20]*n
         and all(map(math.isfinite, points)) and not any(float(v) for k, v in tags if k == 42),
         "unsupported polyline")
    pairs = list(zip(points[::2], points[1::2]))
    if int(_one(tags, 70, 0)) & 1:
        pairs.append(pairs[0])
    return pairs


def _print_check(pdf, parts, window, *, profile=None):
    from shapely.geometry import LineString
    prof = dp.resolve_profile(profile)
    mm = 25.4/72
    outer = [g.buffer(PRINT_EPS) for g in parts]
    hits = [0]*len(parts)
    with fitz.open(pdf) as doc:
        page = doc[0]
        display = page.get_displaylist(annots=False)
        has_ocg = dp.pdf_has_ocg_layers(page)
        pdf_mode = "ocg_layers" if has_ocg else "stroke_style_fallback"
        bands = None if has_ocg else dp.pdf_stroke_width_bands(page, prof)
        for path in page.get_drawings():
            if (not dp.pdf_path_matches_role(path, prof, "hatch", has_ocg=has_ocg, stroke_bands=bands)
                    or path["type"] not in ("s", "fs")
                    or not path.get("color") or max(path["color"]) > .6
                    or not (path.get("stroke_opacity") or 0) > 0):
                continue
            for item in path["items"]:
                if item[0] != "l":
                    continue
                pts = [p*page.rotation_matrix for p in item[1:]]
                line = LineString([(p.x*mm, (page.rect.height-p.y)*mm) for p in pts]).intersection(window)
                if line.is_empty or line.length < .3:
                    continue
                if not has_ocg:
                    # In non-OCG fallback, only sample diagonal hatch strokes inside material lands
                    (x0, y0), (x1, y1) = list(line.coords)[0], list(line.coords)[-1]
                    ang = abs(math.degrees(math.atan2(y1 - y0, x1 - x0))) % 90.0
                    if not (15.0 <= ang <= 75.0):
                        continue
                owners = [i for i, g in enumerate(outer) if g.covers(line)]
                if not has_ocg and len(owners) != 1:
                    continue
                need(len(owners) == 1, f"PDF hatch outside material near {line.bounds}")
                for t in (.25, .5, .75):
                    q = line.interpolate(t, normalized=True)
                    x, y = q.x/mm, page.rect.height-q.y/mm
                    pix = display.get_pixmap(matrix=fitz.Matrix(5, 5), colorspace=fitz.csGRAY,
                        clip=fitz.Rect(x-.25, y-.25, x+.25, y+.25), alpha=False)
                    need(any(v < 160 for v in pix.samples), f"covered PDF hatch at {(round(q.x,2),round(q.y,2))}")
                hits[owners[0]] += 1
    need(all(hits), "PDF missing printed hatch in one or more lands")
    return hits, pdf_mode


def review_section(entities, plan, pdf, *, profile=None):
    """Match DXF fill area + visible boundaries, then sample independent PDF hatch strokes."""
    prof = dp.resolve_profile(profile)
    try:
        from shapely.geometry import Polygon, LineString, box
        from shapely.ops import unary_union
    except ImportError as exc:
        raise ValueError("Shapely 2 is required for the D4 section cross-check") from exc
    material = unary_union([box(*rect) for rect in plan["material"]])
    parts = list(material.geoms)
    need(len(parts) == 3, "expected three separate material regions")
    left, right = plan["paper_x"]
    _, low, _, high = material.bounds
    window = box(left, low-1, right, high+1)
    hatches, outlines = [], []
    for e in entities:
        t = e["tags"]
        layer, kind = get_tag(t, 8, ""), e["kind"]
        is_hatch = prof.layer_has_role(layer, "hatch")
        is_edge = prof.layer_has_role(layer, "contour")
        if not (is_hatch or is_edge) or kind not in ("HATCH", "LWPOLYLINE", "LINE"):
            continue
        if int(get_tag(t, 60, 0)) or int(get_tag(t, 67, 0)):
            continue
        need(all(float(get_tag(t, c, default)) == default for c, default in ((210,0),(220,0),(230,1))),
             "unsupported section extrusion")
        if is_hatch and kind == "HATCH":
            poly = Polygon(_linear_loop(t))
            need(poly.is_valid and poly.area > 0, "invalid section hatch polygon")
            hatches.append(poly.intersection(window))
        if is_edge and kind in ("LWPOLYLINE","LINE"):
            points = _poly(t) if kind == "LWPOLYLINE" else [_point(t, k) for k in (0, 1)]
            outlines.append(LineString(points).intersection(window))
    fill = unary_union(hatches)
    need(len(hatches) == 3 and abs(sum(p.area for p in hatches)-fill.area) < DXF_EPS,
         "missing, duplicate or overlapping section hatch")
    difference = fill.symmetric_difference(material)
    need(difference.area < DXF_EPS, f"hatch/material mismatch {difference.area:.5f} mm2 at {difference.bounds}")
    # Window sides are clip boundaries, not real edges. Rear projections
    # across each through-hole at the two exposed surfaces are verified too.
    expected = unary_union([material.boundary]+[LineString(p) for p in plan["rear"]])
    mask = window.buffer(-DXF_EPS*2)
    actual = unary_union(outlines)
    for a, b, label in ((expected, actual, "missing"), (actual, expected, "unexpected")):
        diff = a.intersection(mask).difference(b.buffer(DXF_EPS))
        need(diff.length < DXF_EPS, f"{label} cut outline near {diff.bounds}")
    hits, pdf_mode = _print_check(pdf, parts, window, profile=prof)
    return {"status": "PASS_SCOPED", "scope": "A-A material, DXF edges and sampled PDF hatching",
            "pdf_mode": pdf_mode,
            "depth_slabs": plan["depth_slabs"], "source_x_mm": plan["x_window_mm"],
            "paper_material_mm2": round(material.area, 5), "pdf_strokes_per_land": hits,
            "off_axis_groups": plan["recognized"]}
