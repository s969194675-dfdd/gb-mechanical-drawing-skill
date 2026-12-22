"""Recognize two constrained STEP families, with separate design intent evidence."""

from _common import drawing_no
import json, math
import step_views as sv
import form_solids
from thread_evidence import validate, validate_envelope, metric_check
from step_views import require, sha
from sheet_scan import get, xy, blocks


def volume(shape):
    m = sv.GProp_GProps()
    sv.BRepGProp.VolumeProperties_s(shape, m, 1e-8)
    return m.Mass()


def analyze(path):
    evidence = path.with_suffix(".json")
    record = json.loads(evidence.read_text("utf8"))
    require(set(record) == {"step", "thread"} and record["step"] == sha(path), "unbound intent")
    body = sv.shape(path)
    cs = sv.cylinders(body)
    axis = sorted((c for c in cs if abs(c["axis"][0]) == 1), key=lambda c: c["bounds"][0])
    length = sv.bounds(body)[3]
    model = dict(length=length, evidence=sha(evidence), thread=record["thread"])
    if len(axis) == len(cs) == 2 and sum(c["inside"] for c in axis) == 1:
        bore, outer = sorted(axis, key=lambda c: c["r"])
        R, r = outer["r"], bore["r"]
        require(bore["inside"] and 0 < r < R, "not a bore")
        ref = form_solids.sleeve(length, R, r)
        surface = dict(
            surface="bore", diameter=2 * r, start=bore["bounds"][0], end=bore["bounds"][3]
        )
    else:
        require(
            len(axis) == 4 and len(cs) == 6 and not any(c["inside"] for c in axis),
            "unsupported form",
        )
        rim, neck, groove, stem = axis
        left, right = sorted((c for c in cs if c["inside"]), key=lambda c: c["origin"][0])
        R, r, g = rim["r"], stem["r"], groove["r"]
        x = rim["bounds"][3]
        u = groove["bounds"][0]
        a = stem["bounds"][0]
        f = neck["bounds"][0] - x
        h = length - stem["bounds"][3]
        l, b, t, z = left["origin"][0], right["origin"][0], left["r"], left["bounds"][2]
        require(
            0 < g < r < R
            and 0 < f < R - r
            and 0 < h < r
            and 0 < l - t < l < b < b + t < x < x + f < u < a < length - h
            and 0 < z < math.sqrt(R * R - t * t),
            "bad fillet, groove or seat",
        )
        ref = form_solids.shaft(length, x, R, r, g, a, a - u, f, h, (l, b, t, R - z))
        surface = dict(surface="shaft", diameter=2 * r, start=a, end=length)
        model.update(shoulder=x, groove=u, root=g, fillet=f, chamfer=h, key=[l, b, t, z])
    model["label"] = validate_envelope(record["thread"], surface)
    require(record["thread"]["major"] < 2 * R, "thread breaks shoulder")
    common = sv.BRepAlgoAPI_Common(body, ref)
    require(common.IsDone(), "intersection failed")
    difference = abs(volume(body) - volume(common.Shape())) + abs(
        volume(ref) - volume(common.Shape())
    )
    require(difference < 0.003, "unexplained geometry")
    model.update(R=R, r=r, measured=surface, delta_mm3=round(difference, 6))
    sheet(model)
    return model


def sheet(m):
    if m["measured"]["surface"] == "bore":
        require(12 <= m["R"] <= 19 and 20 <= m["length"] <= 42 and m["r"] >= 5, "bore sheet limits")
        return "A4", 2
    require(10 <= m["R"] <= 14 and 84 <= m["length"] <= 104 and m["r"] >= 6, "shaft sheet limits")
    return "A3", 2


def _printed_thread(label):
    # Keep the full design value in JSON. Omit coarse pitch only on the drawing.
    return {"M16×2": "M16", "M18×2.5": "M18"}.get(label, label)


def emit(draw, m, code):
    paper, k = sheet(m)
    internal = paper == "A4"
    spec = m["thread"]
    require(validate(spec, m["measured"]) == m["label"], "invalid metric thread")
    M, N = spec["major"] * k / 2, spec["minor"] * k / 2
    R, r, L = m["R"] * k, m["r"] * k, m["length"] * k
    x, y = (166, 118) if internal else (126, 184)
    c = (87 if internal else 68, y)
    end = x + L
    thin = "02_细实线_一般"
    draw.draw_frame_and_titleblock(
        "内螺纹套" if internal else "带键槽阶梯轴", drawing_no(code), "待定", "2:1", "结构复核"
    )
    draw.mtext("训练样件   仅供复核", (35, 23), attach=4)
    dims = []

    def dim(key, p, q, loc, vertical=False, dia=False):
        d = draw.dim_linear(
            p,
            q,
            loc,
            1 / k,
            vertical=vertical,
            text_override="%%c<>" if dia else None,
            text_pos=(loc[0], y + 7) if key == "land" else None,
        )
        dims.append(
            [
                str(d.Handle),
                key,
                abs(p[int(vertical)] - q[int(vertical)]) / k,
                dia,
                1,
                p,
                q,
                vertical,
            ]
        )

    draw.circle(c, R)
    draw.draw_thread_plan(c, M, N, internal, False)
    draw.circle_centerlines(c, R)
    draw.centerline((x, y), (end, y))
    draw.dim_diametric(c, R, 32, 0, 1 / k)
    meta = dict(dims=dims, diameters=[[*c, 2 * R / k]], scale=k)
    if internal:
        draw.section_cut((c[0], y - R - 6), (c[0], y + R + 6), (1, 0), "A")
        draw.draw_view_title("A—A", ((x + end) / 2, y + R + 20), height=5.0)
        for sign in (-1, 1):
            a, b = y + sign * r, y + sign * R
            pts = [(x, a), (end, a), (end, b), (x, b)]
            # The lands bound the hatching. The rear halves of the mouths remain visible.
            draw.line((x, a), (end, a))
            draw.line((x, b), (end, b))
            draw.hatch_polygon(pts, scale=0.95)
            draw.line((x, y + sign * M), (end, y + sign * M), thin)
        for rim in (x, end):
            draw.line((rim, y - R), (rim, y + R))
        dim("length", (x, y - R), (end, y - R), (x + L / 2, y - R - 14))
        edge = end
        meta.update(area=2 * L * (R - r))
    else:
        l, b, t, z = [v * k for v in m["key"]]
        f = k * m["fillet"]
        h = k * m["chamfer"]
        p = x + k * m["shoulder"]
        a = x + k * m["groove"]
        u = x + k * m["measured"]["start"]
        g = k * m["root"]
        for sign in (-1, 1):
            v = y + sign * r
            draw.line((x, y + sign * R), (p, y + sign * R))
            draw.arc((p + f, v + sign * f), f, 180 if sign == 1 else 90, 270 if sign == 1 else 180)
            draw.line((p + f, v), (a, v))
            draw.line((a, y + sign * g), (u, y + sign * g))
            draw.line((u, v), (end - h, v))
            draw.line((end - h, v), (end, v - sign * h))
            draw.line((u, y + sign * N), (end - min(h, M - N), y + sign * N), thin)
        # The outer shoulder rim projects over the full diameter, including the fillet span.
        for ab, rad in [(x, R), (p, R), (a, r), (u, r), (end - h, r), (end, r - h)]:
            draw.line((ab, y - rad), (ab, y + rad))
        draw.slot((x + (l + b) / 2, y), (b - l) / 2, t, draw_cl=False)
        mid = x + (l + b) / 2
        draw.section_cut((mid, y - R - 3), (mid, y + R + 3), (1, 0), "A")
        draw.dim_chamfer((end - h / 2, y + r - h / 2), (end + 12, y + r + 12), h / k)
        draw.callout(
            (p + f - f / math.sqrt(2), y + r + f - f / math.sqrt(2)),
            (p + 18, y + 37),
            f"R{f / k:g}",
        )
        draw.callout(((u + a) / 2, y - g), (a - 12, y - 38), f"%%c{2 * g / k:g}", tail_dir=-1)
        dim("offset", (x, y + R), (x + l - t, y + t), (x, y + R + 21))
        dim("seat", (x + l - t, y + t), (x + b + t, y + t), (mid, y + R + 21))
        dim("shoulder", (x, y + R), (p, y + R), (mid, y + R + 35))
        dim("relief", (a, y + r), (u, y + r), (a, y + 38))
        dim("thread_length", (u, y + r), (end, y + r - h), (u, y + 53))
        for rim in (x, end):
            draw.line((rim, y - R), (rim, y + R))
        dim("length", (x, y - R), (end, y - r + h), (x, y - 57))
        dim("land", (p + f, y - r), (p + f, y + r), (p + 31, y), True, True)
        # Facing +X, Z is to the right. Intersect the seat sides with the circular boundary.
        cx, cy = mid, 74
        j = math.sqrt(R * R - t * t)
        angle = math.asin(t / R)
        draw.arc((cx, cy), R, math.degrees(angle), 360 - math.degrees(angle))
        pts = [(cx + j, cy - t), (cx + z, cy - t), (cx + z, cy + t), (cx + j, cy + t)]
        draw.poly(pts)
        draw.circle_centerlines((cx, cy), R)
        arc = [angle + (2 * math.pi - 2 * angle) * i / 720 for i in range(1, 720)]
        draw.hatch_polygon(
            pts + [(cx + R * math.cos(v), cy + R * math.sin(v)) for v in arc], scale=1.1
        )
        draw.draw_view_title("A—A", (cx, cy + R + 9), height=5.0)
        dim("width", (cx + j, cy - t), (cx + j, cy + t), (cx + R + 16, cy), True)
        dim("remaining", (cx - R, cy), (cx + z, cy - t), (cx, cy - R - 12))
        meta.update(area=R * R * (math.pi - angle) + 2 * t * z - j * t)
        edge = end - h
    d = draw.dim_thread_section(
        (edge, y - M), (edge, y + M), (end + 23, y), 1 / k, _printed_thread(m["label"]), True
    )
    meta.update(thread_handle=str(d.Handle), major_edge=edge)
    return meta


def audit(path, m, row, ents, dxf):
    from feature_review import dimensions
    from direct_diameter import heads, graphic
    from solid_probe import hatch_region

    layout = row["layout"]
    h = layout["thread_handle"]
    spec = m["thread"]
    k = 2
    bore = m["measured"]["surface"] == "bore"
    cx, y, x = (87, 118, 166) if bore else (68, 184, 126)
    end = x + k * m["length"]
    edge = end - k * m.get("chamfer", 0)
    a, b = spec["major"], spec["minor"]
    (thread,) = [e["tags"] for e in ents if e["kind"] == "DIMENSION" and get(e["tags"], 5) == h]
    (
        _,
        name,
        val,
        scale,
        label,
    ) = [d for d in row["dims"] if d[0] == h][0]
    design = validate_envelope(spec, m["measured"])
    # Historical drawings with explicit pitch must still reach the strict audit.
    target = design if label == design else _printed_thread(design)
    require(
        name == "AcDbRotatedDimension"
        and abs(val - a) < 0.001
        and scale == 0.5
        and label == target,
        "thread label",
    )
    require(
        math.dist(xy(thread, 13), (edge, y - a)) < 0.01
        and math.dist(xy(thread, 14), (edge, y + a)) < 0.01,
        "wrong major anchors",
    )
    block = blocks(dxf)[get(thread, 2)]
    require(
        [get(e["tags"], 1) for e in block if e["kind"] == "MTEXT"] == [target],
        "printed thread text",
    )
    points = [(end + 23, y - a), (end + 23, y + a)]
    arrows = heads(graphic(dxf.with_suffix(".pdf"))[0], *points, 0.2)
    require(arrows == [1, 1], "thread arrows")

    def select(kind, layer):
        return [
            e["tags"] for e in ents if e["kind"] == kind and get(e["tags"], 8).startswith(layer)
        ]

    require(
        sum(
            math.dist(xy(t), (cx, y)) < 0.01 and abs(float(get(t, 40)) - (b if bore else a)) < 0.01
            for t in select("CIRCLE", "01")
        )
        == 1,
        "thick thread",
    )
    thin = a if bore else b
    (arc,) = [t for t in select("ARC", "02") if math.dist(xy(t), (cx, y)) < 0.01]
    require(
        abs((float(get(arc, 51)) - float(get(arc, 50))) % 360 - 270) < 0.01
        and abs(float(get(arc, 40)) - thin) < 0.01,
        "thread arc",
    )
    for sign in [-1, 1]:
        p = (x + 2 * m["measured"]["start"], y + sign * thin)
        q = (end if bore else end - min(2 * m["chamfer"], a - b), p[1])
        require(
            sum(
                math.dist(xy(t), p) < 0.01 and math.dist(xy(t, 11), q) < 0.01
                for t in select("LINE", "02")
            )
            == 1,
            "axial thread",
        )
    table, plot = dimensions(
        dxf,
        dict(row, dims=[d for d in row["dims"] if d[0] != h]),
        [e for e in ents if e["kind"] != "DIMENSION" or get(e["tags"], 5) != h],
    )
    expect = dict(length=m["length"], direct_0=2 * m["R"])
    if not bore:
        l, r, t, z = m["key"]
        expect.update(
            width=t * 2,
            remaining=m["R"] + z,
            seat=r - l + 2 * t,
            offset=l - t,
            shoulder=m["shoulder"],
            land=2 * m["r"],
            thread_length=m["length"] - m["measured"]["start"],
            relief=m["measured"]["start"] - m["groove"],
        )
    require(
        table.keys() == expect.keys() and all(abs(table[i] - v) < 0.001 for i, v in expect.items()),
        "dimension set",
    )
    filled = [hatch_region(e["tags"]) for e in ents if e["kind"] == "HATCH"]
    area = sum(g.area for g in filled)
    require(
        len(filled) == (2 if bore else 1)
        and abs(area - layout["area"]) < 0.05
        and abs(area - sum(v for _, v in row["hatches"])) < 0.03,
        "section area",
    )
    if bore:
        from shapely.geometry import box
        from shapely.ops import unary_union
        inner, outer = m["r"] * k, m["R"] * k
        lands = unary_union([box(x, y-outer, end, y-inner), box(x, y+inner, end, y+outer)])
        require(lands.symmetric_difference(unary_union(filled)).area < .03,
                "hatching must reach the internal thread crest")
    metric = metric_check(spec, m["measured"])
    return dict(
        metric=metric, gaps=list(metric["issues"]),
        measured=table, thread=target, thread_heads=arrows, arc=270, direct=plot, section_area=area
    )
