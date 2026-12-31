"""Check XZ section and XY plan independently from STEP, using the retained side at each cut."""
import json
from pathlib import Path

from shapely.affinity import translate
from shapely.geometry import Polygon, box, LineString
from shapely.ops import unary_union

from _common import require, sha
from drawing_io import open_pdf
from edge_coverage import compare
from offset_plate import analyze, route
from section_review import _print_check, section_gate
from solid_probe import hatch_region
import step_views as sv
import visible_edges as ve
import sheet_scan as scan


def step_geometry(body, data, plan):
    require(plan == route(data), "stale plan or transition through an opening")
    width, _, height = data["size"]
    xs = [0, *plan["breaks"], width]
    edges, material, cache = [], [], {}
    for a, b, depth in zip(xs[:-1], xs[1:], plan["depths"], strict=True):
        if depth not in cache:
            cache[depth] = sv.cut_y(body, (0, 0, 0), depth)
        raw = cache[depth]
        require(not raw["projection"]["circles"], "unsupported circular elevation")
        band = box(a, -1, b, height+1)
        # Intersect projected lines, never use the clipping rectangle as a contour.
        edges.extend(ve._clip([LineString(p) for p in raw["projection"]["lines"]], band))
        for shell, *holes in raw["loops"]:
            material.append(Polygon(shell, holes).intersection(band))
    fill = unary_union(material)
    for x in plan["breaks"]:
        require(fill.covers(box(x-1, 0, x+1, height)), "transition lacks solid bridge")
    return edges, fill, None


def plan_marks(data, plan):
    w = data["size"][0]
    y = plan["depths"]
    marks = [[(-10.5, y[0]), (-6, y[0])], [(w+6, y[-1]), (w+10.5, y[-1])]]
    for i, x in enumerate(plan["breaks"]):
        a, b = y[i:i+2]
        dy = max(-4, min(4, (b-a)/3))
        marks.extend([[(x-4, a), (x, a), (x, a+dy)], [(x, b-dy), (x, b), (x+4, b)]])
    return [LineString(line) for line in marks]


def check_fill(entities, expected, window):
    parts = []
    for e in entities:
        t = e["tags"]
        if e["kind"] != "HATCH" or int(scan.get(t, 67, 0)):
            continue
        region = hatch_region(t)
        if not region.intersects(window):
            continue
        require(scan.get(t, 8) == "06_剖面线" and not int(scan.get(t, 60, 0)), "bad hatch layer")
        require(window.covers(region), "hatch crosses view window")
        parts.append(region)
    merged = unary_union(parts)
    require(abs(sum(p.area for p in parts)-merged.area) < .001, "overlapping fill")
    require(expected.symmetric_difference(merged).area < .001, "fill crosses air or misses stock")
    return merged.area



def local_geometry(body, data, plan):
    from offset_plate import waves

    limits = [LineString(g) for g in waves(data, plan)]
    band = Polygon([*limits[0].coords, *reversed(limits[1].coords)])
    require(band.is_valid and all(g.is_simple for g in limits), "invalid wave boundary")
    section = sv.cut_y(body, (0, 0, 0), plan["depth"])
    exterior = sv.view(body, (0, 0, 0), (0, -1, 0))
    w, _, h = data["size"]
    mask = box(0, 0, w, h).difference(band)
    cut = [LineString(p) for p in section["projection"]["lines"]]
    raw = unary_union([Polygon(shell, holes) for shell, *holes in section["loops"]])
    require(all(raw.covers(line) for line in limits), "wave crosses air")
    lines = ve._clip(cut, band)
    lines += ve._clip([LineString(p) for p in exterior["lines"]], mask)
    hidden = ve._clip([LineString(p) for p in exterior["hidden"]], mask)
    # The two lips of a shoulder can project onto the same support.
    hidden = [g for i, g in enumerate(hidden) if not any(
        (h.length > g.length or (h.length == g.length and j < i)) and h.covers(g)
        for j, h in enumerate(hidden))]
    return lines, raw.intersection(band), (limits, hidden)


def _thin_curves(ents, layer):
    actual = []
    for ent in ents:
        t = ent["tags"]
        if scan.get(t, 8) == layer and not int(scan.get(t, 60, 0)) and not int(scan.get(t, 67, 0)):
            require(scan.get(t, 6, "BYLAYER").upper() == "BYLAYER", "line style override")
            line = scan.curve(ent["kind"], t)
            require(line is not None and line.is_valid and not line.is_empty,
                    f"unsupported thin entity: {ent['kind']} on {layer}")
            actual.append(line)
    return actual


def local_lines(table, ents, page, wave, offset, size):
    result = {}
    for key, layer, geometry in zip(("wave", "hidden"), ("02_细实线_一般", "03_细虚线_不可见"), wave):
        desired = [translate(g, *offset) for g in geometry]
        definition, = [e["tags"] for e in table["LAYER"] if scan.get(e["tags"], 2)==layer]
        expected_type = "CONTINUOUS" if key == "wave" else "HIDDEN2"
        require(scan.get(definition, 6).upper() == expected_type and
                int(scan.get(definition, 370)) == 25 and int(scan.get(definition, 62))>0 and
                int(scan.get(definition, 290, 1)) == 1, "wrong thin line layer")
        actual = _thin_curves(ents, layer)
        # Restrict to the elevation, including its open boundary at both ends.
        x, z = offset
        window = box(x-.5, z-.5, x+size[0]+.5, z+size[2]+.5)
        actual = ve._clip(actual, window)
        if desired:
            result[key] = compare(desired, actual, tolerance=.035, min_gap=.08)
        else:
            result[key] = dict(ok=not actual)
        printed = []
        for path in page.get_drawings():
            if path.get("layer") != layer or path["type"] != "s":
                continue
            require(.21 < path["width"]/ve.PT < .29 and path["stroke_opacity"] > .98,
                    "thin line weight/opacity")
            for cmd, *points in path["items"]:
                if cmd == "l":
                    printed.append(LineString([(p.x/ve.PT, (page.rect.height-p.y)/ve.PT)
                                               for p in points]))
        printed = ve._clip(printed, window)
        if key == "wave" and desired:
            result["printed_wave"] = compare(desired, printed, tolerance=.14, min_gap=.15)
            result["wave_ink"] = ve.ink_check(page, desired, window)
            result["wave_ink"]["ok"] = not result["wave_ink"]["missed"]
        elif desired:
            union = unary_union(printed)
            ratios = [union.intersection(line.buffer(.14, cap_style=2)).length/line.length
                      for line in desired]
            residual = union.difference(unary_union(desired).buffer(.14)).length
            ticks = ve.ink_check(page, printed, window)
            result["printed_dashes"] = dict(
                ok=(residual < .15 and not ticks["missed"] and all(.28 < v < .96 for v in ratios)
                    and all(seg.length <= 3 for seg in printed)),
                coverage=ratios, outside_mm=residual, ink=ticks)
        else:
            require(not printed, f"unexpected {key} lines")
    return result

def review(path, dxf, plan, offset=(78, 140), top=(78, 57), native=None):
    body = sv.shape(path)
    data = analyze(body)
    if plan["kind"] == "stepped":
        lines, fill, wave = step_geometry(body, data, plan)
        marks = plan_marks(data, plan)
    elif plan["kind"] == "local":
        lines, fill, wave = local_geometry(body, data, plan)
        marks = []
    else:
        raise ValueError("unsupported section type")
    footprint = ve.projection(body, top, 1) + [translate(g, *top) for g in marks]
    lines = [translate(g, *offset) for g in lines]
    fill = translate(fill, *offset)
    table, ents = scan.audit.parse_dxf(dxf)
    editable = ve.dxf_lines(table, ents)
    pdf = dxf.with_suffix(".pdf")
    views = {}
    with open_pdf(pdf) as doc:
        require(len(doc) == 1, "one sheet required")
        printed = ve.pdf_lines(doc[0])
        for key, expected in (("section", lines), ("plan", footprint)):
            views[key] = ve.check_view(doc[0], expected, editable, printed)
        if wave:
            views.update(local_lines(table, ents, doc[0], wave, offset, data["size"]))
    window = box(*views["section"]["window_mm"])
    area = check_fill(ents, fill, window)
    hits = _print_check(pdf, list(getattr(fill, "geoms", [fill])), window)
    if native:
        row, = native["sheets"]
        require(row["layout"]["plan"] == plan and row["layout"]["offset"] == list(offset)
                and row["layout"]["top"] == list(top), "mismatched drawing setup")
        require(row["readonly_reopen"] and row["source_sha256"] == sha(path), "source identity")
        for f in (pdf, dxf, dxf.with_suffix(".dwg")):
            require(row["sha256"][f.name] == sha(f), "changed output")
        require(abs(sum(a for handle, a in row["hatches"])-area)<.03, "native area mismatch")
        dims = sorted(d[2] for d in row["dims"])
        require(len(dims)==3 and all(abs(a-b)<.001 for a,b in zip(dims, sorted(data["size"]))),
                "stock dimensions")
    report = scan.inspect_sheet(dxf, native=native)
    strict = section_gate(dxf, (table, ents), caption=plan["kind"] == "stepped", paper="A4", template_shx=True)
    ok = (strict["ok"] and report["status"] == "CLEAR_SCOPED"
          and all(v["ok"] for v in views.values()))
    return dict(status="PASS_SCOPED" if ok else "REVIEW", plan=plan, views=views,
                area_mm2=area, printed_hatch_hits=hits, step_sha256=sha(path),
                dxf_sha256=sha(dxf), pdf_sha256=sha(pdf), native=bool(native), scan=report, strict_audit=strict)

def main():
    import argparse
    import re
    from _common import read_json
    from offset_plate import trial, local_plan

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("step", type=Path)
    parser.add_argument("--local", type=int, help="Index in X order, starting at zero. Omit for stepped.")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--dxf", type=Path, help="Read an existing drawing with its sibling PDF.")
    mode.add_argument("--draw", type=Path, help="New run directory, starts dedicated AutoCAD.")
    parser.add_argument("--code", default="N36")
    parser.add_argument("--native", type=Path, help="Optional read-only native receipt for --dxf.")
    args = parser.parse_args()
    path = args.step.resolve()
    datum = sha(path)
    choose = route if args.local is None else lambda data: local_plan(data, args.local)
    body = sv.shape(path)
    data = analyze(body)
    plan = choose(data)
    if args.local is None:
        step_geometry(body, data, plan)
    else:
        local_geometry(body, data, plan)
    if args.draw:
        out = args.draw.resolve()
        require(not args.native and re.fullmatch("run[0-9]{1,3}", out.name)
                and re.fullmatch("N[0-9]{2,3}", args.code), "new run and N code required")
        require(datum == sha(path), "source changed")
        trial(path, out, args.code, choose)
        native = read_json(out/"native_readback.json")
        dxf, = out.glob("*.dxf")
    else:
        native = read_json(args.native) if args.native else None
        dxf = args.dxf.resolve()
    require(datum == sha(path), "source changed")
    result = review(path, dxf, plan, native=native)
    print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
    return int(result["status"] != "PASS_SCOPED")


if __name__ == "__main__":
    raise SystemExit(main())
