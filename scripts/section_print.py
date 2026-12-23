"""Independent DXF and plotted-sheet checks for the 1:1 section templates."""
from collections import Counter
from math import ceil, cos, floor, hypot, radians, sin, sqrt

from shapely import LineString, Point, box
from shapely.ops import unary_union

from _common import DRAWING_NO_RE, require
from edge_coverage import PT, _clip, compare, ink_check
import sheet_scan as scan

CENTER = "04_细点画线_中心"
THIN = "02_细实线_一般"
HATCH = "06_剖面线"
DIM = "07_尺寸标注"
TEXT = "10_文字与技术要求"


def entities_on(ents, layer):
    for e in ents:
        t = e["tags"]
        if scan.get(t, 8) == layer and not int(scan.get(t, 67, 0)):
            require(not int(scan.get(t, 60, 0)) and scan.get(t, 6, "BYLAYER").upper() == "BYLAYER"
                    and int(scan.get(t, 370, -1)) in (-1, 25)
                    and int(scan.get(t, 62, 256)) == 256, f"hidden or overridden {layer}")
            yield e


def paths_on(page, layer):
    require(not page.rotation, "unexpected page rotation")
    for path in page.get_drawings():
        if path.get("layer") != layer:
            continue
        require(path["type"] in ("s", "fs") and path.get("stroke_opacity", 0) >= .98
                and path.get("color") and max(path["color"]) < .4
                and (.21 < path["width"]/PT < .29 or
                     (path["type"] == "fs" and layer in (DIM, THIN) and path["width"] == 0)), f"invalid plotted stroke on {layer}")
        if path["type"] == "fs":
            require(path.get("fill") and max(path["fill"]) < .4
                    and path["fill_opacity"] >= .98, f"invalid plotted fill on {layer}")
        for op, *pts in path["items"]:
            coords = [(p.x/PT, (page.rect.height-p.y)/PT) for p in pts]
            if op == "c" and layer in (DIM, TEXT):
                def at(t):
                    return tuple((1-t)**3*a+3*(1-t)**2*t*b+3*(1-t)*t*t*c+t**3*d
                                 for a, b, c, d in zip(*coords))
                coords = [at(i/12) for i in range(13)]
            else:
                require(op == "l", f"unexpected path on {layer}")
            g = LineString(coords)
            if g.length > .0001:
                yield path["type"], g


def ink(page, lines, name):
    require(lines, f"no printed {name}")
    bounds = box(*unary_union(lines).bounds).buffer(.6)
    result = ink_check(page, lines, bounds)
    require(not result["missed"], f"covered {name} at {result['first_mm']}")
    return result["samples"]


def hatch_pattern(ents):
    hatches = list(entities_on(ents, HATCH))
    require(hatches, "missing ANSI31 hatch")
    for e in hatches:
        t = e["tags"]
        require(e["kind"] == "HATCH" and scan.get(t, 2) == "ANSI31", "unexpected hatch entity")
        # One continuous family at 45 degrees, 1:1 ISO template, origin (0,0).
        pitch = 3.175/sqrt(2)
        for code, value in ((52, 0), (41, 1), (77, 0), (78, 1), (53, 45), (43, 0), (44, 0),
                            (45, -pitch), (46, pitch), (79, 0)):
            vals = [float(v) for k, v in t if k == code]
            require(len(vals) == 1 and abs(vals[0]-value) < 1e-5, f"invalid ANSI31 code {code}")


def hatch_grid(material):
    # Constant x-y gives the full family. Clip lines to the STEP lands including all islands.
    x, y, X, Y = material.bounds
    step = 3.175*sqrt(2)
    lines = []
    for k in range(floor((x-Y)/step), ceil((X-y)/step)+1):
        ray = LineString([(x-1, x-1-k*step), (X+1, X+1-k*step)])
        lines.extend(_clip([ray], material))
    return [g for g in lines if g.length > .01]


def check_hatching(page, material, ents):
    hatch_pattern(ents)
    actual = [g for _, g in paths_on(page, HATCH)]
    expected = hatch_grid(material)
    result = compare(expected, actual, tolerance=.14, min_gap=.18)
    require(result["ok"] and abs(sum(g.length for g in actual)-sum(g.length for g in expected))
            < .12*len(expected)+.1, "printed ANSI31 coverage or pitch mismatch")
    result["ink_samples"] = ink(page, actual, "hatch")
    return result


def check_outlines(expected, editable, printed):
    result = {}
    for label, lines, tol, gap in (("dxf", editable, .035, .08), ("pdf", printed, .14, .15)):
        result[label] = compare(expected, lines, tolerance=tol, min_gap=gap)
    result["ok"] = all(r["ok"] for r in result.values())
    return result


def runs_on(axis, strokes):
    """Project collinear print segments onto one finite axis, ignoring crossings."""
    (x, y), (u, v) = axis.coords
    length = axis.length
    require(length > 0, "empty axis")
    dx, dy = (u-x)/length, (v-y)/length
    spans = []
    for stroke in strokes:
        (a,b), (c,d) = stroke.coords
        if max(abs((a-x)*dy-(b-y)*dx), abs((c-x)*dy-(d-y)*dx)) > .12:
            continue
        lo, hi = sorted(((a-x)*dx+(b-y)*dy, (c-x)*dx+(d-y)*dy))
        lo, hi = max(lo, 0), min(hi, length)
        if hi-lo > .01:
            spans.append((lo,hi))
    merged = []
    for lo, hi in sorted(spans):
        if merged and lo <= merged[-1][1]+.06:
            merged[-1][1] = max(hi, merged[-1][1])
        else:
            merged.append([lo,hi])
    return merged


def center_pattern(axis, strokes, scale):
    # Use the drawing length to bound the scale, even when the DXF and PDF
    # agree with each other. Bore cross strokes cap at .40, other axes at .42.
    nominal = max(.09, axis.length/36)
    require(any(abs(scale-min(cap, nominal)) <= .00051 for cap in (.4,.42)),
            "CENTER2 scale inconsistent with length")
    spans = runs_on(axis, strokes)
    require(len(spans) >= 3 and len(spans) % 2 and spans[0][0] < .16
            and spans[-1][1] > axis.length-.16, "incomplete CENTER2 sequence")
    for i, (lo, hi) in enumerate(spans):
        delta = hi-lo
        if i:
            require(abs(lo-spans[i-1][1]-3.175*scale) < .15, "wrong CENTER2 gap")
        if i in (0, len(spans)-1):
            require(9.525*scale-.16 < delta < 24*scale+.16, "wrong CENTER2 end dash")
        else:
            require(abs(delta-(3.175 if i % 2 else 19.05)*scale) < .16,
                    "wrong CENTER2 long/short sequence")


def check_local_layers(page, ents, model, setup):
    """Check both views together before per-view clipping can discard evidence."""
    from shapely.affinity import translate
    hidden = "03_细虚线_不可见"
    plan = [translate(LineString(p), *setup["top"]) for p in model["data"]["top"]["hidden"]]
    for layer, key in ((THIN, "limits"), (hidden, "hidden")):
        expected = [translate(g, *setup["front"]) for g in model[key]]
        if layer == hidden:
            expected += plan
        editable = []
        for e in entities_on(ents, layer):
            t = e["tags"]
            g = scan.curve(e["kind"], t)
            require(g is not None and g.is_valid and g.length > 0, "invalid local thin geometry")
            editable.append(g)
        printed = [g for _, g in paths_on(page, layer)]
        if not expected:
            require(not editable and not printed, "extra local thin strokes")
            continue
        support = unary_union(expected)
        require(editable and printed and all(support.buffer(.035).covers(g) for g in editable)
                and unary_union(printed).difference(support.buffer(.14)).length < .15,
                "unmatched thin geometry outside local views")
        if layer == hidden:
            require(sum(g.length for g in editable)-unary_union(editable).length < .01,
                    "overlapping hidden edges")
            for g in editable:
                for a, b in zip(g.coords, list(g.coords)[1:]):
                    axis = LineString([a,b])
                    runs = runs_on(axis, printed)
                    require(runs and max(hi-lo for lo, hi in runs) <= 3,
                            "solid run on HIDDEN2 edge")
    return dict(ok=True)


def pattern_fraction(axis, painted, scale=.42):
    coverage = axis.intersection(painted.buffer(.12, cap_style=2))
    portion = coverage.length / axis.length
    require(.45 < portion < .967, "missing or continuous CENTER2 pattern")
    require(all(painted.distance(Point(p)) < .16 for p in axis.coords), "short centerline")
    # AutoCAD distributes residual pitch over the two end dashes. Check the
    # continuous runs, not individual PDF operators (one run may be split).
    runs = [g.length for g in getattr(coverage, "geoms", [coverage])]
    require(max(runs) <= 24*scale+.35, "excessive solid run on CENTER2 axis")
    return portion


def expected_axes(model, setup):
    """Reconstruct center segments from stock, STEP bores and section directions."""
    x, z = setup["front"]
    cx, cy = setup["top"]
    w, _, h = model["data"]["size"]
    disk = "bands" in model
    if disk:
        r = w/2
        yield LineString([(cx, cy-r-3), (cx, cy+r+3)])
        yield LineString([(cx, cy), (cx+r+3, cy)])
        yield LineString([(cx, z-3), (cx, z+h+3)])
        holes = model["data"]["holes"]
        u, v = model["bands"][-1][-2:]
        for dx, dy in ((-1, 0), (u, v)):
            radii = sorted(hypot(a, b) for a, b, _ in holes
                           if a*dx+b*dy > 0 and abs(a*dy-b*dx) < 2e-5)
            stations = [3.5 if radii and radii[0] < 9 else 5, *radii, r+3]
            for lo, hi in zip(stations, stations[1:]):
                yield LineString([(cx+t*dx, cy+t*dy) for t in (lo, hi)])
    else:
        holes = model["centers"]
    for a, b, levels in holes:
        span = max(radius for radius, _ in levels)+3
        directions = [(1, 0), (0, 1)]
        if disk and a > 0:
            directions = [(-v, u)]
        elif disk and b == 0:
            directions = [(0, 1)]
        for dx, dy in directions:
            for s in (-span, span):
                yield LineString([(cx+a, cy+b), (cx+a+s*dx, cy+b+s*dy)])

    groups = []
    for a, _, levels in sorted(model["centers"]):
        if not groups or a-groups[-1][0] > .001:
            groups.append((a, []))
        groups[-1][1].extend(low for _, low in levels)
    for a, depths in groups:
        low = min(depths)
        bottom = -3 if low == 0 else max(low-3, min(.5, low))
        yield LineString([(x+a, z+bottom), (x+a, z+h+3)])


def verify_axes(expected, actual):
    remaining = list(actual)
    require(len(expected) == len(remaining), "wrong number of centerlines")
    for axis in expected:
        match = next((i for i, g in enumerate(remaining)
                      if axis.hausdorff_distance(g) < .001), None)
        require(match is not None, "missing or misplaced STEP centerline")
        remaining.pop(match)


def check_centers(table, ents, page, model, setup):
    layers = [e["tags"] for e in table["LAYER"] if scan.get(e["tags"], 2) == CENTER]
    require(len(layers) == 1 and scan.get(layers[0], 6).upper() == "CENTER2"
            and int(scan.get(layers[0], 370)) == 25 and int(scan.get(layers[0], 62)) > 0
            and int(scan.get(layers[0], 290, 1)) == 1 and not int(scan.get(layers[0], 70, 0)) & 1,
            "invalid centerline layer")
    title = box(235, 5, 415, 61) if "bands" in model else box(112, 5, 292, 37)
    axes, scales = [], []
    for e in entities_on(ents, CENTER):
        t = e["tags"]
        scale = float(scan.get(t, 48, 1))
        require(e["kind"] == "LINE" and .08 <= scale <= .421,
                "invalid CENTER2 primitive or scale")
        g = LineString([scan.xy(t), scan.xy(t, 11)])
        if not title.covers(g):
            axes.append(g)
            scales.append(scale)
    require(sum(1 for _ in entities_on(ents, CENTER)) == len(axes)+2,
            "unexpected projection symbol axes")
    verify_axes(list(expected_axes(model, setup)), axes)
    strokes = [g for _, g in paths_on(page, CENTER) if not title.covers(g)]
    if not axes:
        require(not strokes, "unexpected center strokes")
        return dict(ok=True, count=0)
    require(strokes, "no printed axes")
    painted = unary_union(strokes)
    require(painted.difference(unary_union(axes).buffer(.15)).length < .15,
            "unmatched printed centerlines")
    for axis, scale in zip(axes, scales):
        pattern_fraction(axis, painted, scale)
        center_pattern(axis, strokes, scale)
    return dict(ok=True, count=len(axes), ink_samples=ink(page, strokes, "centers"))


def check_clearance(marks, holes, radius):
    distances = []
    for i, g in enumerate(marks):
        require(g.is_simple and not g.is_ring and g.length > 0, "invalid cutting mark")
        # A connected stroke spans every radius between these extrema.
        inner = g.distance(Point(0, 0))
        outer = max(hypot(*p) for p in g.coords)
        distances.append(max(0, inner-radius, radius-outer))
        distances.extend(g.distance(Point(x, y))-rows[0][0] for x, y, rows in holes)
        distances.extend(g.distance(other) for other in marks[:i])
    require(distances and min(distances) >= 1.49, "cut marks too close to each other, rim or bore")
    return min(distances)-.5


def printed_marks(ents, setup, nominal):
    from shapely import line_merge, MultiLineString

    cx, cy = setup["top"]
    lines = []
    for e in ents:
        t = e["tags"]
        if (e["kind"] not in ("LINE", "LWPOLYLINE") or scan.get(t, 8) != "01_粗实线_轮廓"
                or int(scan.get(t, 67, 0)) or scan.xy(t)[1] >= setup["front"][1]-5):
            continue
        path = scan.curve(e["kind"], t)
        require(path is not None and not (e["kind"] == "LWPOLYLINE" and int(scan.get(t, 70, 0)) & 1),
                "invalid cutting mark geometry")
        lines.append(LineString([(x-cx, y-cy) for x, y in path.coords]))
    merged = line_merge(MultiLineString(lines))
    actual = list(getattr(merged, "geoms", [merged]))
    require(len(actual) == len(nominal) and
            abs(sum(g.length for g in lines)-sum(g.length for g in nominal)) < .01 and
            compare(nominal, actual, tolerance=.01, min_gap=.02)["ok"], "unexpected cutting marks")
    return actual


def arrow_targets(job, setup):
    t = radians(job["angle"])
    cx, cy = setup["top"]
    r = setup["dims"][1]/2
    for s, u, v in ((-1, 1, 0), (1, cos(t), sin(t))):
        x, y = cx+s*(r+8.75)*u, cy+s*(r+8.75)*v
        a, b = x+3*v, y-3*u
        yield ((x, y), (x+6*v, y-6*u), (a+.5*u, b+.5*v), (a-.5*u, b-.5*v),
               (x+s*2*u+8*v, y+s*2*v-8*u))


def check_printed_arrows(page, job, setup):
    paths = list(paths_on(page, THIN))
    heads = [g for kind, g in paths if kind == "fs"]
    shafts = [g for kind, g in paths if kind == "s"]
    targets = list(arrow_targets(job, setup))
    sides = [LineString([tip, a, b, tip]) for tip, _, a, b, _ in targets]
    lines = [LineString([tip, tail]) for tip, tail, *_ in targets]
    require(len(shafts) == 2 and len(heads) == 6 and
            compare(sides, heads, tolerance=.14, min_gap=.15)["ok"] and
            compare(lines, shafts, tolerance=.14, min_gap=.15)["ok"], "printed arrow mismatch")
    return dict(ok=True, ink_samples=ink(page, heads+shafts, "arrows"))


def check_letter(lines, x, y, h):
    """Match the sloping legs and crossbar of the template's single-stroke SHX A."""
    def point(u, v):
        return x+u*h, y+v*h
    expected = [LineString([point(-.175, -.46), point(0, .29), point(.175, -.46)]),
                LineString([point(-.125, -.26), point(.125, -.26)])]
    actual = _clip(lines, box(x-.23*h, y-.55*h, x+.23*h, y+.42*h))
    require(actual and compare(expected, actual, tolerance=.16, min_gap=.19)["ok"],
            "expected printed letter A")


def check_labels(page, ents, job, setup):
    disk = job["kind"] != "local"
    title = box(235, 5, 415, 61) if disk else box(112, 5, 292, 37)
    labels, fields = [], []
    for e in entities_on(ents, TEXT):
        tags = e["tags"]
        require(e["kind"] == "MTEXT", "unexpected text primitive")
        pos = scan.xy(tags)
        if title.covers(Point(pos)):
            fields.append(scan.get(tags, 1))
        else:
            labels.append((pos, scan.get(tags, 1), float(scan.get(tags, 40))))
    require(len(labels) == (4 if disk else 1), "extra or missing sheet text")
    # This gate is scoped to the generated training sheets with fixed fields.
    expected = ["设计", "校对", "审核", "批准", "工艺", "标准化", "制图", "材料标记", "待定",
                "重量", "比例", "1:1", "共 1 张", "第 1 张", "结构复核"]
    if disk:
        expected.extend(["标记", "处数", "分区", "更改文件号", "签名", "年月日", "阶段标记"])
    expected.append({"local": "自由边界局部剖", "rotated": "孔盘旋转剖", "combined": "孔盘组合剖"}[job["kind"]])
    codes = [field for field in fields if DRAWING_NO_RE.fullmatch(field)]
    require(len(codes) == 1 and Counter(fields) == Counter(expected+codes), "unexpected title block text")
    require(any(p == (35, 23) and t == "训练样件   仅供复核" for p, t, _ in labels),
            "missing training notice")
    if not disk:
        return 0
    strokes = [g for _, g in paths_on(page, TEXT)]
    samples = 0
    for *_, (x, y) in arrow_targets(job, setup):
        require(any(t == "A" and h == 3.5 and hypot(a-x, b-y) < .01
                    for (a, b), t, h in labels), "wrong DXF section letter")
        check_letter(strokes, x, y, 3.5)
        samples += ink(page, _clip(strokes, box(x-1.6, y-2.1, x+1.6, y+2.1)), "section text")
    x, y = setup["top"][0], setup["front"][1]+setup["dims"][0]+17
    captions = [(t.replace(" ", ""), h) for (a, b), t, h in labels if hypot(a-x, b-y) < .01]
    require(len(captions) == 1, "missing DXF title at view center")
    text, h = captions[0]
    expanded = text == "A—A展开" and job["kind"] == "combined"
    require((text == "A—A" or expanded) and h in (3.5, 5), "wrong section caption")
    width = (2.4 if expanded else 1)*h
    glyphs = _clip(strokes, box(x-width, y-.65*h, x+width, y+.65*h))
    require(glyphs, "empty caption")
    left, _, right, _ = unary_union(glyphs).bounds
    center = left+.69*h if expanded else x
    for sign in (-1, 1):
        check_letter(glyphs, center+sign*.515*h, y, h)
    dash = _clip(glyphs, box(center-.27*h, y-.14*h, center+.27*h, y+.02*h))
    require(sum(g.length for g in dash) > .4*h, "missing title dash")
    if expanded:
        # The extra characters shift the centered MTEXT to the left. Require
        # separate groups of strokes to the right, even without native readback.
        gap = center+.75*h
        require(right-gap > 1.1*h and center < x-.5*h, "missing expansion annotation")
        for lo, hi in ((gap, (gap+right)/2), ((gap+right)/2, right+.01)):
            extra = _clip(glyphs, box(lo, y-.65*h, hi, y+.65*h))
            require(sum(g.length for g in extra) > 1.5*h, "missing expansion glyph")
    return samples+ink(page, glyphs, "section title")


def dimension_origins(setup, size):
    w, d, h = size
    x, y = setup["front"]
    if setup["paper"] == "A3":
        return [(x, y, x+w, y), (x, y, x, y+h)]
    a, b = setup["top"]
    return [(a, b, a+w, b), (a, b, a, b+d), (x, y, x, y+h)]


def check_diameter_strokes(marks, height):
    # The leftmost SHX diameter sign has a slash through a closed oval.
    left, bottom, _, top = unary_union(marks).bounds
    require(top-bottom < .82*height, "out-of-band diameter text")
    slash = LineString([(left+.08*height, bottom), (left+.26*height, bottom+.75*height)])
    require(any(slash.hausdorff_distance(g) < .14 for g in marks), "missing diameter slash")
    ring = _clip(marks, box(left-.01, bottom-.01, left+.38*height, top+.01))
    require(sum(g.length for g in ring) > 1.8*height, "missing diameter oval")


def check_annotations(page, ents, job, setup, size):
    samples = check_labels(page, ents, job, setup)
    origins = dimension_origins(setup, size)
    dims = [g for kind, g in paths_on(page, DIM) if kind == "s"]
    values = []
    for e in entities_on(ents, DIM):
        require(e["kind"] == "DIMENSION", "unexpected dimension layer entity")
        t = e["tags"]
        x, y = scan.xy(t, 11)
        value = float(scan.get(t, 42, "nan"))
        values.append(value)
        diameter = job["kind"] != "local" and abs(value-setup["dims"][1]) < .001
        require(scan.get(t, 1, "") == ("%%c<>" if diameter else ""), "dimension text override")
        angle = float(scan.get(t, 50, 0))
        tall = abs(angle-90) < .01
        require(tall or abs(angle) < .01, "unexpected dimension direction")
        a, b = scan.xy(t, 13)
        c, d = scan.xy(t, 14)
        span = abs(d-b) if tall else abs(c-a)
        require(abs(span-value) < .001, "inconsistent dimension definition points")
        match = next((i for i, points in enumerate(origins)
                      if all(abs(p-q) < .001 for p, q in zip((a,b,c,d), points))), None)
        require(match is not None, "wrong stock dimension origin")
        origins.pop(match)
        size = 3.5 if setup["paper"] == "A3" else 2.5
        dx, dy = (.51*size, 2.5*size) if tall else (2.5*size, .51*size)
        marks = _clip(dims, box(x-dx, y-dy, x+dx, y+dy))
        require(marks and sum(g.length for g in marks) > 1.3*size, "missing printed dimension text")
        if diameter:
            check_diameter_strokes(marks, size)
        require(max(g.length for g in marks) < .95*size, "non-glyph line through dimension")
        a, b, c, d = unary_union(marks).bounds
        require((c-a if tall else d-b) > .6*size and (d-b if tall else c-a) > .35*size,
                "insufficient printed dimension strokes")
        samples += ink(page, marks, "dimension text")
    require(len(values) == len(setup["dims"]) and all(abs(a-b) < .001 for a, b in
            zip(sorted(values), setup["dims"])), "wrong DXF stock dimensions")
    return dict(ok=True, ink_samples=samples)
