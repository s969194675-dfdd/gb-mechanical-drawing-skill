"""Full occurrence HLR, display simplification and safe tagging for assembly overview sheets."""

from _common import drawing_no
from pathlib import Path
import math
from shapely.geometry import Point, LineString
from shapely.ops import linemerge
from shapely.strtree import STRtree
import group_step as gs
from step_views import require, bounds
from overview_fit import fit


def candidates(rows, table, rays, views, fitment):
    k = fitment["k"]
    probes = [(0, 0)] + [
        (0.77 * math.cos(j * math.pi / 4) / k, 0.77 * math.sin(j * math.pi / 4) / k)
        for j in range(8)
    ]
    choices = {q["item"]: [] for q in table}
    by_path = {p: q["item"] for q in table for p in q["paths"]}
    for kind, box in fitment["views"].items():
        x, y, X, Y = box
        edges = STRtree(list(views[kind].geoms))
        for i, (member, (_, a)) in enumerate(zip(rows, rays.items)):
            key = by_path[member["path"]]
            l, b, r, t = gs.window(a, rays.b, kind)
            if min(r - l, t - b) * k < 1.75:
                continue
            # Test the center first, then interior samples. Reserve a complete dot, not a single pixel.
            uv = [
                (l + (r - l) * p, b + (t - b) * q)
                for p in (0.5, 0.2, 0.8, 0.08, 0.92, 0.35, 0.65)
                for q in (0.5, 0.2, 0.8, 0.08, 0.92, 0.35, 0.65)
            ]
            for u, v in uv:
                pt = Point(u, v)
                clearance = pt.distance(edges.geometries[edges.nearest(pt)]) * k
                if clearance < 1.02:
                    continue
                if rays.first(kind, u, v) != i:
                    continue
                for sign, distance in [(-1, k * u), (1, X - x - k * u)]:
                    score = 0.07 * distance - min(clearance, 6)
                    choices[key].append((score, kind, sign, i, u, v, clearance))
    placed = []
    for item in sorted(choices, key=lambda i: len(choices[i])):
        valid = []
        seen = set()
        for score, kind, sign, i, u, v, clearance in sorted(choices[item]):
            x, y, X, Y = fitment["views"][kind]
            rail = x - 17 if sign < 0 else X + 17
            pt = (round(x + k * u, 5), round(y + k * v, 5))
            if (kind, sign, i, round(pt[1] / 6)) in seen:
                continue
            if not all(rays.first(kind, u + du, v + dv) == i for du, dv in probes):
                continue
            seen.add((kind, sign, i, round(pt[1] / 6)))
            for offset in (15, -15, 28, -28, 45, -45, 65, -65, 85, -85, 110, -110, 145, -145):
                sy = round(pt[1] + offset, 5)
                if not y + 2 <= sy <= Y - 8:
                    continue
                foot = (rail, sy)
                path = LineString([pt, foot])
                if any(
                    (abs(sy - g["foot"][1]) < 14 and abs(rail - g["foot"][0]) < 23)
                    or path.distance(LineString([g["anchor"], g["foot"]])) < 3
                    for g in placed
                ):
                    continue
                valid.append(
                    (
                        score + 0.075 * abs(offset),
                        dict(
                            item=item,
                            path=rows[i]["path"],
                            view=kind,
                            anchor=pt,
                            foot=foot,
                            sign=sign,
                            clearance=round(clearance, 5),
                        ),
                    )
                )
            if len(valid) > 75:
                break
        if valid:
            placed.append(min(valid, key=lambda v: v[0])[1])
    return sorted(placed, key=lambda q: q["item"])


def reduce_view(view, k):
    paths = []
    before = after = 0
    error = 0.0
    for curve in linemerge(view).geoms:
        line = curve.simplify(0.04 / k, preserve_topology=True)
        err = curve.hausdorff_distance(line) * k
        if err > 0.040001 or (curve.is_ring and not line.is_ring):
            line = curve
            err = 0
        error = max(err, error)
        before += len(curve.coords)
        after += len(line.coords)
        paths.append(list(line.coords))
    require(paths and after <= before, "missing view")
    return paths, dict(strokes=len(paths), before=before, after=after, max_mm=round(error, 6))


def analyze(path):
    rows, shapes, body = gs.scan(Path(path))
    table = gs.bom(rows)
    require(
        12 < len(rows) <= 300 and len(table) <= 40 and all(len(q["name"]) <= 23 for q in table),
        "overview envelope",
    )
    b = bounds(body)
    setting = fit(*[b[j + 3] - b[j] for j in range(3)])
    views = {kind: gs.projection(body, b, kind) for kind in setting["views"]}
    paths, stats = {}, {}
    for kind, view in views.items():
        paths[kind], stats[kind] = reduce_view(view, setting["k"])
    leaders = candidates(rows, table, gs.Rays(shapes, b), views, setting)
    items = {g["item"] for g in leaders}
    missing = [q["item"] for q in table if q["item"] not in items]
    return dict(
        source=path.name,
        bounds=b,
        layout=setting,
        rows=rows,
        table=table,
        paths=paths,
        leaders=leaders,
        stats=stats,
        missing=missing,
    )


def sheet(m):
    return m["layout"]["paper"], m["layout"]["k"]


def records(m):
    return [
        [
            str(t["item"]),
            t["definition"],
            t["name"],
            str(t["quantity"]),
            "待定",
            "仅列明细" if t["item"] in m["missing"] else "源模型",
        ]
        for t in m["table"]
    ]


def on_paper(m):
    k = m["layout"]["k"]
    return {
        kind: [[(x + k * u, y + k * v) for u, v in pts] for pts in m["paths"][kind]]
        for kind, (x, y, _, _) in m["layout"]["views"].items()
    }


def emit(draw, m, code):
    paper, k = sheet(m)
    width = 1189 if paper == "A0" else 841
    title = Path(m["source"]).stem.split("_")[-1]
    tb = draw.draw_frame_and_titleblock(title, drawing_no(code), "", f"1:{1 / k:g}", "装配概览")
    draw.bom_table_gb10609(tb, records(m))
    notes = [
        "装配投影复核",
        f"实例 {len(m['rows'])}    明细 {len(m['table'])}    已标引 {len(m['leaders'])}",
        "按全部实例消隐，省略不可见轮廓。",
        "代号为本次导入的定义编号。",
        "仅列明细的零件需补充局部视图。" if m["missing"] else "标引按可见实例抽取。",
        "仅供位置与数量复核。",
    ]
    for i, txt in enumerate(notes):
        draw.mtext(
            txt,
            (tb[0] + 7, tb[3] + 8 * len(m["table"]) + 87 - i * 12),
            height=5 if not i else 4,
            attach=4,
        )
    for paths in on_paper(m).values():
        for line in paths:
            if len(line) == 2:
                draw.line(*line)
            else:
                draw.poly(line)
    for g in m["leaders"]:
        draw.item_leader_gb4458(g["item"], g["anchor"], g["foot"], shelf_dir=g["sign"])
    return dict(scale=k, area=0, diameters=[], dims=[], bom_origin=(tb[0], tb[3]))


def audit(path, m, row, ents, dxf):
    from sheet_scan import get, xy, label, vertices
    from collections import Counter

    def tags(kind, prefix):
        return [
            e["tags"] for e in ents if e["kind"] == kind and get(e["tags"], 8).startswith(prefix)
        ]

    text = tags("MTEXT", "10")
    x, y = row["layout"]["bom_origin"]
    for i, cells in enumerate(records(m)):
        for offset, name in zip((5, 30, 74, 103, 122, 158), cells):
            pos = x + offset, y + 14 + i * 8
            hits = [label(t) for t in text if math.dist(xy(t), pos) < 0.01]
            require(hits == [name], "wrong BOM cell " + name + " " + str(hits))
    numbers = tags("MTEXT", "13")
    leads = tags("LINE", "13")
    dots = tags("CIRCLE", "13")
    require(
        len(numbers) == len(dots) == len(m["leaders"]) and len(leads) == 2 * len(numbers),
        "leader count",
    )
    rows, shapes, body = gs.scan(path)
    rays = gs.Rays(shapes, bounds(body))
    k = m["layout"]["k"]
    targets = []
    require(
        Counter(r["definition"] for r in rows)
        == {q["definition"]: q["quantity"] for q in m["table"]},
        "lost instances",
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
        view = g["view"]
        u, v = [(a - b) / k for a, b in zip(g["anchor"], m["layout"]["views"][view])]
        idx = next(i for i, r in enumerate(rows) if r["path"] == g["path"])
        require(g["path"] in m["table"][g["item"] - 1]["paths"], "wrong definition")
        for a, b in [(0, 0)] + [
            (0.75 * math.cos(j * math.pi / 4) / k, 0.75 * math.sin(j * math.pi / 4) / k)
            for j in range(8)
        ]:
            require(rays.first(view, u + a, v + b) == idx, "obscured leader " + g["path"])
        targets.append(
            dict(item=g["item"], path=g["path"], rays=9, first=rows[rays.first(view, u, v)]["path"])
        )

    def key(pts):
        return tuple((round(p[0], 5), round(p[1], 5)) for p in pts)

    actual = Counter(key([xy(t), xy(t, 11)]) for t in tags("LINE", "01"))
    actual.update(key(vertices(t)) for t in tags("LWPOLYLINE", "01"))
    expected = Counter(key(pts) for curves in on_paper(m).values() for pts in curves)
    require(actual == expected, "changed HLR strokes")
    return dict(
        occurrences=len(rows),
        definitions=len(m["table"]),
        leaders=targets,
        stats=m["stats"],
        gaps=m["missing"],
    )
