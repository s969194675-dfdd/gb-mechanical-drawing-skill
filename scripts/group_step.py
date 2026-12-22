"""First-angle STEP assembly previews with occurrence-level anchors."""

from _common import drawing_no
import math
from pathlib import Path
from shapely.geometry import Point, LineString
from shapely.ops import unary_union, linemerge
from OCP.gp import gp_Lin
from OCP.IntCurvesFace import IntCurvesFace_ShapeIntersector
from OCP.GCPnts import GCPnts_QuasiUniformDeflection
import step_views as sv
from step_views import require
from product_tree import scan
from instance_bom import bom, check


def frame(b, kind):
    x, y, z, X, Y, Z = b
    if kind == "F":
        return (x, y, z), (0, -1, 0), (1, 0, 0), X - x, Z - z
    if kind == "L":
        return (x, Y, z), (-1, 0, 0), (0, -1, 0), Y - y, Z - z
    return (x, y, z), (0, 0, 1), (1, 0, 0), X - x, Y - y


def window(a, b, kind):
    x, y, z, X, Y, Z = a
    if kind == "F":
        return x - b[0], z - b[2], X - b[0], Z - b[2]
    if kind == "L":
        return b[4] - Y, z - b[2], b[4] - y, Z - b[2]
    return x - b[0], y - b[1], X - b[0], Y - b[1]


def projection(body, b, kind):
    o, n, r, w, h = frame(b, kind)
    v, hidden, sil, behind = sv.project(body, o, n, r)
    strokes = []
    for obj in (v, sil):
        for c, l, t in sv.edges(obj):
            if c.GetType() == sv.GeomAbs_Line:
                points = [sv.uv(c.Value(j)) for j in (l, t)]
            else:
                sample = GCPnts_QuasiUniformDeflection(c, 0.002, l, t)
                require(sample.IsDone(), "edge sampling")
                points = [sv.uv(sample.Value(j)) for j in range(1, sample.NbPoints() + 1)]
            if len(set(points)) > 1:
                strokes.append(LineString(points))
    seen = unary_union(strokes)
    require(
        not seen.is_empty and max(abs(x - y) for x, y in zip(seen.bounds, (0, 0, w, h))) < 0.01,
        "HLR extent",
    )
    return seen


class Rays:
    def __init__(self, shapes, b):
        self.b = b
        self.items = []
        for s in shapes:
            test = IntCurvesFace_ShapeIntersector()
            test.Load(s, 1e-7)
            self.items.append((test, sv.bounds(s)))

    def order(self, kind, u, v):
        o, n, r, _, _ = frame(self.b, kind)
        up = (0, 1, 0) if kind == "T" else (0, 0, 1)
        xyz = [o[i] + r[i] * u + up[i] * v + 10 * n[i] for i in range(3)]
        ray = gp_Lin(sv.gp_Pnt(*xyz), sv.gp_Dir(*[-x for x in n]))
        out = []
        for i, (test, a) in enumerate(self.items):
            x, y, X, Y = window(a, self.b, kind)
            if not (x <= u <= X and y <= v <= Y):
                continue
            test.Perform(ray, 0, 1e5)
            require(test.IsDone(), "ray failed")
            if test.NbPnt():
                out.append((min(test.WParameter(j) for j in range(1, test.NbPnt() + 1)), i))
        return sorted(out)

    def first(self, kind, u, v):
        hits = self.order(kind, u, v)
        if not hits or (len(hits) > 1 and hits[1][0] - hits[0][0] < 0.0001):
            return -1
        return hits[0][1]


def layout(b):
    w, d, h = [b[t + 3] - b[t] for t in range(3)]
    if w <= 52 and d <= 130 and h <= 168:
        return "A1", 2, {"F": (177, 146), "L": (402, 146)}
    if w <= 215 and d <= 76 and h <= 165:
        return "A1", 2, {"F": (103, 219), "L": (602, 219), "T": (103, 40)}
    raise ValueError("no suitable assembly layout")


def anchors(rows, table, rays, views, k, places):
    b = rays.b
    choices = {}
    for group in table:
        cand = []
        for i, member in enumerate(rows):
            if member["path"] not in group["paths"]:
                continue
            for kind in ("F", "L"):
                x, y, X, Y = window(rays.items[i][1], b, kind)
                edge = views[kind]
                W = frame(b, kind)[3]
                for u in (x + (X - x) * (j + 0.51) / 13 for j in range(13)):
                    for v in (y + (Y - y) * (j + 0.47) / 17 for j in range(17)):
                        clearance = Point(u, v).distance(edge) * k
                        if clearance < 1.05:
                            continue
                        if rays.first(kind, u, v) != i:
                            continue
                        for sign in (-1, 1):
                            cost = k * (u if sign < 0 else W - u) * 0.20 - min(clearance, 6) * 1.5
                            # The two middle shelves occupy the gap. Reserve independent lanes.
                            cand.append((cost, kind, sign, i, u, v, clearance))
        require(cand, "no exposed representative for " + group["name"])
        choices[group["item"]] = sorted(cand)
    placed = []
    for item in sorted(choices, key=lambda i: len(choices[i])):
        valid = []
        seen = set()
        for cost, kind, sign, i, u, v, clearance in choices[item]:
            x, y = places[kind]
            width = frame(b, kind)[3] * k
            a = (round(x + k * u, 5), round(y + k * v, 5))
            rail = (x if sign < 0 else x + width) + sign * (19 if k == 1 else 27)
            for dy in (12, -12, 23, -23, 36, -36, 51, -51):
                sy = round(a[1] + dy, 5)
                if not (y + 1 <= sy <= y + k * frame(b, kind)[4] - 4):
                    continue
                key = (kind, sign, round(sy / 4), i)
                if key in seen:
                    continue
                foot = (rail, sy)
                path = LineString([a, foot])
                if any(
                    (abs(sy - g["foot"][1]) < 14 and abs(rail - g["foot"][0]) < 21)
                    or path.distance(LineString([g["anchor"], g["foot"]])) < 3
                    for g in placed
                ):
                    continue
                seen.add(key)
                s = cost + abs(dy) * 0.19
                valid.append(
                    (
                        s,
                        dict(
                            item=item,
                            path=rows[i]["path"],
                            view=kind,
                            anchor=a,
                            foot=foot,
                            sign=sign,
                            clearance=round(clearance, 5),
                        ),
                    )
                )
            if len(valid) > 90:
                break
        require(valid, "no clear shelf for " + str(item))
        placed.append(min(valid, key=lambda q: q[0])[1])
    return sorted(placed, key=lambda q: q["item"])


def analyze(path):
    rows, shapes, body = scan(Path(path))
    table = bom(rows)
    require(len(rows) <= 12, "full assembly requires dedicated layout")
    from interface_probe import interfaces

    pairs = interfaces(rows, shapes)
    require(all(q["common_mm3"] <= 0.001 for q in pairs), "positive common volume")
    b = sv.bounds(body)
    paper, k, places = layout(b)
    require(len(table) <= 7 and all(len(t["name"]) <= 23 for t in table), "BOM envelope")
    rays = Rays(shapes, b)
    views = {kind: projection(body, b, kind) for kind in places}
    leaders = anchors(rows, table, rays, views, k, places)
    check(rows, table, [[g["item"], g["path"]] for g in leaders])
    paths = {}
    for kind, v in views.items():
        lines = linemerge(v) if v.geom_type == "MultiLineString" else v
        paths[kind] = [
            list(p.coords) for p in getattr(lines, "geoms", [lines]) if p.length > 0.000001
        ]
    return dict(
        bounds=b,
        rows=rows,
        table=table,
        leaders=leaders,
        paths=paths,
        interfaces=pairs,
        source=path.name,
    )


def sheet(m):
    return layout(m["bounds"])[:2]


def records(m):
    return [
        [str(t["item"]), t["definition"], t["name"], str(t["quantity"]), "待定", "源模型"]
        for t in m["table"]
    ]


def on_paper(m):
    paper, k, places = layout(m["bounds"])
    return {
        kind: [[(x + k * u, y + k * v) for u, v in pts] for pts in m["paths"][kind]]
        for kind, (x, y) in places.items()
    }


def as_circle(pts):
    if len(pts) < 24 or math.dist(pts[0], pts[-1]) > 0.00001:
        return None
    import numpy as np

    p = np.asarray(pts)
    matrix = np.column_stack((2 * p, np.ones(len(p))))
    (x, y, _), _, rank, _ = np.linalg.lstsq(matrix, (p * p).sum(axis=1), rcond=None)
    if rank < 3:
        return None
    ctr = (round(float(x), 5), round(float(y), 5))
    rad = round(math.dist(ctr, pts[0]), 5)
    if rad < 1:
        return None
    if max(abs(math.dist(p, ctr) - rad) for p in pts) > 0.001:
        return None
    if abs(LineString(pts).length - math.tau * rad) > 0.02:
        return None
    return ctr, rad


def emit(draw, m, code):
    paper, k = sheet(m)
    title = Path(m["source"]).stem.split("_")[-1]
    tb = draw.draw_frame_and_titleblock(title, drawing_no(code), "", f"{k}:1", "装配复核")
    draw.bom_table_gb10609(tb, records(m))
    draw.mtext("代号为本次导入的定义编号。仅核对装配几何。", (577, 52), height=3.5, attach=4)
    views = on_paper(m)
    for paths in views.values():
        for line in paths:
            circle = as_circle(line)
            if circle:
                draw.circle(*circle)
                draw.circle_centerlines(*circle)
            elif len(line) == 2:
                draw.line(*line)
            elif math.dist(line[0], line[-1]) < 1e-7:
                draw.poly(line[:-1], True)
            else:
                draw.poly(line, False)
    for g in m["leaders"]:
        draw.item_leader_gb4458(g["item"], g["anchor"], g["foot"], shelf_dir=g["sign"])
    dims = []

    def dim(key, kind, axis, rail, prefer):
        pts = [p for path in views[kind] for p in path]
        a = min(pts, key=lambda p: (p[axis], prefer * p[1 - axis]))
        b = min(pts, key=lambda p: (-p[axis], prefer * p[1 - axis]))
        mid = (a[axis] + b[axis]) / 2
        loc = (rail, mid) if axis else (mid, rail)
        obj = draw.dim_linear(a, b, loc, 1 / k, vertical=bool(axis))
        dims.append([str(obj.Handle), key, (b[axis] - a[axis]) / k, False, 1, a, b, bool(axis)])

    dim("height", "F", 1, 132 if "T" not in views else 48, 1)
    if "T" in views:
        dim("width", "T", 0, 24, 1)
        dim("depth", "T", 1, 545, -1)
    else:
        dim("width", "F", 0, 510, -1)
        dim("depth", "L", 0, 122, 1)
    return dict(scale=k, area=0, diameters=[], dims=dims, bom_origin=(tb[0], tb[3]))


def verify(m, row, ents, table, filled):
    from sheet_scan import get, xy, label, vertices

    paper, k, places = layout(m["bounds"])
    w, d, h = [m["bounds"][i + 3] - m["bounds"][i] for i in range(3)]
    expected = dict(height=h, width=w)
    if k == 2:
        expected["depth"] = d
    require(
        table.keys() == expected.keys()
        and all(abs(table[t] - v) < 0.005 for t, v in expected.items()),
        "assembly size",
    )

    def tags(kind, prefix):
        return [
            e["tags"] for e in ents if e["kind"] == kind and get(e["tags"], 8).startswith(prefix)
        ]

    text = tags("MTEXT", "10")
    x, y = row["layout"]["bom_origin"]
    for i, cells in enumerate(records(m)):
        for offset, name in zip((5, 30, 74, 103, 122, 158), cells):
            p = x + offset, y + 14 + i * 8
            hits = [label(t) for t in text if math.dist(xy(t), p) < 0.01]
            require(hits == [name], "wrong BOM cell " + name + " " + str(hits))
    numbers = tags("MTEXT", "13")
    leads = tags("LINE", "13")
    dots = tags("CIRCLE", "13")
    require(
        len(numbers) == len(dots) == len(m["table"]) and len(leads) == 2 * len(numbers),
        "leader count",
    )
    for g in m["leaders"]:
        foot = g["foot"]
        end = (foot[0] + 10 * g["sign"], foot[1])
        for a, b in [(g["anchor"], foot), (foot, end)]:
            require(
                sum(math.dist(xy(t), a) < 0.001 and math.dist(xy(t, 11), b) < 0.001 for t in leads)
                == 1,
                "leader moved",
            )
        require(
            sum(
                math.dist(xy(t), g["anchor"]) < 0.001 and abs(float(get(t, 40)) - 0.75) < 0.001
                for t in dots
            )
            == 1,
            "no dot",
        )
        pos = foot[0] + 5 * g["sign"], foot[1] + 3.4
        require(
            [label(t) for t in numbers if math.dist(xy(t), pos) < 0.001] == [str(g["item"])],
            "item number",
        )
    planned_circles = [
        as_circle(line) for paths in on_paper(m).values() for line in paths if as_circle(line)
    ]
    actual_circles = tags("CIRCLE", "01")
    require(len(planned_circles) == len(actual_circles), "missing circle")
    for center, radius in planned_circles:
        require(
            sum(
                math.dist(center, xy(t)) < 0.001 and abs(radius - float(get(t, 40))) < 0.001
                for t in actual_circles
            )
            == 1,
            "rim mismatch",
        )
    drawing = unary_union(
        [LineString([xy(t), xy(t, 11)]) for t in tags("LINE", "01")]
        + [LineString(vertices(t)) for t in tags("LWPOLYLINE", "01")]
    )
    planned = unary_union(
        [LineString(q) for lines in on_paper(m).values() for q in lines if not as_circle(q)]
    )
    require(
        drawing.hausdorff_distance(planned) < 0.01 and abs(drawing.length - planned.length) < 0.01,
        "HLR mismatch",
    )
    return dict(
        items=len(numbers),
        occurrences=len(m["rows"]),
        min_clearance=min(g["clearance"] for g in m["leaders"]),
        pairs_checked=len(m["rows"]) * (len(m["rows"]) - 1) // 2,
    )


def review_targets(path, m):
    rows, shapes, body = scan(Path(path))
    rays = Rays(shapes, sv.bounds(body))
    _, k, places = layout(m["bounds"])
    results = []
    for g in m["leaders"]:
        kind = g["view"]
        u, v = [(a - b) / k for a, b in zip(g["anchor"], places[kind])]
        hits = rays.order(kind, u, v)
        idx = next(i for i, r in enumerate(rows) if r["path"] == g["path"])
        for a, b in [(0, 0)] + [
            (0.74 * math.cos(j * math.pi / 4) / k, 0.74 * math.sin(j * math.pi / 4) / k)
            for j in range(8)
        ]:
            require(rays.first(kind, u + a, v + b) == idx, "obscured leader " + g["path"])
        results.append(
            dict(
                item=g["item"],
                path=g["path"],
                rays=9,
                depth_order=[rows[i]["path"] for t, i in hits],
            )
        )
    return results
