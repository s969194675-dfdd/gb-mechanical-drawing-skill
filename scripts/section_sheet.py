"""Draw and verify developed or bounded sections from a STEP and adjacent JSON."""
import argparse
import json
import re
from pathlib import Path

from shapely import LineString, box
from shapely.affinity import translate

from _common import DRAWING_NO_RE, drawing_no, read_json, require, sha
from drawing_io import open_pdf
from offset_review import check_fill, local_lines
from section_review import _print_check, section_gate
import folded_sections as fs
import section_print as checks
import sheet_scan as scan
import step_views as sv
import visible_edges as ve


def layout(model, job):
    w, d, h = model["data"]["size"]
    if job["kind"] == "local":
        require(100 <= w <= 148 and 44 <= d <= 58 and 20 <= h <= 32, "A4 stock limits")
        return dict(paper="A4", front=[78, 140], top=[78, 57], dims=sorted([w, d, h]))
    require(90 <= w <= 140 and 18 <= h <= 38, "A3 disk limits")
    # Enclose both arrows and the horizontal letters at any permitted angle.
    from math import hypot
    cx, cy = (165 if w > 126 else 177), 120
    envelope = hypot(w/2+10.75, 8)+3
    require(envelope+2 < min(cx-25, 415-cx, cy-5, 207-cy, hypot(235-cx, cy-61)),
            "arrow envelope too close to frame, diameter or title block")
    require(222+h+21 < 292, "section caption outside frame")
    return dict(paper="A3", front=[cx-w/2, 222], top=[cx, cy], dims=[h, w])


def pivot_length(model, side):
    # Leave at least 4 mm to fit a long dash on either side of a small bore.
    near = any(side*x > 0 and x*x+y*y < 9**2 for x, y, _ in model["data"]["holes"])
    return 3.5 if near else 5.0


def marks(model):
    bands = model["bands"]
    r = bands[-1][1]
    _, _, _, u, v = bands[-1]
    left, right = (pivot_length(model, side) for side in (-1, 1))
    paths = [[(-r-11.5, 0), (-r-6, 0)], [((r+6)*u, (r+6)*v), ((r+11.5)*u, (r+11.5)*v)],
             [(-left, 0), (0, 0), (right*u, right*v)]]
    for (_, x, a, _, _), (_, _, b, _, _) in zip(bands, bands[1:]):
        if a != b:
            dz = min(4, abs(b-a)/3)*(1 if b > a else -1)
            paths.extend([[(x-2.5, a), (x, a), (x, a+dz)], [(x, b-dz), (x, b), (x+2.5, b)]])
    return [LineString(p) for p in paths]


def cross_axis(draw, x, y, u, v, radius):
    length = radius+3
    # Fitting each half independently keeps the long dashes at the common endpoint.
    for sign in (-1, 1):
        draw.line((x, y), (x+sign*u*length, y+sign*v*length),
                  "04_细点画线_中心", ltscale=max(.09, min(.4, length/36)))


def elevation_axes(model):
    depths = {}
    anchor = None
    for x, _, levels in sorted(model["centers"]):
        if anchor is None or x-anchor > .001:
            anchor = x
        depths[anchor] = min(depths.get(anchor, float("inf")), levels[-1][1])
    return depths.items()


def axis_bottom(low):
    return -3 if low == 0 else low-min(3, max(0, low-.5))


def draw_disk(draw, model, setup):
    cx, cy = setup["top"]
    x0, z0 = setup["front"]
    w, _, h = model["data"]["size"]
    r = w/2
    draw.circle((cx, cy), r)
    draw.centerline((cx, cy-r), (cx, cy+r))
    draw.centerline((cx+3, cy), (cx+r, cy), overshoot=3)
    draw.centerline((cx, z0), (cx, z0+h))
    _, _, _, u, v = model["bands"][-1]
    # Start and end each CENTER2 entity on a bore axis. AutoCAD fits a long dash
    # at either end, even when the diameter and pitch change independently.
    holes = model["data"]["holes"]
    for dx, dy in ((-1, 0), (u, v)):
        stations = sorted(x*dx+y*dy for x, y, _ in holes
                          if x*dx+y*dy > 0 and abs(y*dx-x*dy) < 2e-5)
        begin = pivot_length(model, dx)
        for end in [*stations, r+3]:
            draw.line((cx+begin*dx, cy+begin*dy), (cx+end*dx, cy+end*dy),
                      "04_细点画线_中心", ltscale=max(.09, min(.42, (end-begin)/36)))
            begin = end
    for x, y, levels in model["data"]["holes"]:
        for radius, _ in levels:
            draw.circle((cx+x, cy+y), radius)
        if x > 0:
            cross_axis(draw, cx+x, cy+y, -v, u, levels[0][0])
        else:
            cross_axis(draw, cx+x, cy+y, 0, 1, levels[0][0])
            if y:
                cross_axis(draw, cx+x, cy+y, 1, 0, levels[0][0])
    draw.section_cut((cx-r-6, cy), (cx+(r+6)*u, cy+(r+6)*v), (0, 1), "A",
                     tangent=(1, 0), end_tangent=(u, v))
    for mark in marks(model)[2:]:
        points = list(translate(mark, cx, cy).coords)
        for a, b in zip(points, points[1:]):
            draw.line(a, b)
    draw.draw_view_title("A—A", (cx, z0+h+17), height=5)
    draw.dim_linear((x0, z0), (x0+w, z0), (cx, z0-15), 1, text_override="%%c<>")
    draw.dim_linear((x0, z0), (x0, z0+h), (x0-17, z0+h/2), 1, vertical=True)


def draw_plate(draw, model, setup):
    x0, z0 = setup["front"]
    x, y = setup["top"]
    w, d, h = model["data"]["size"]
    top = model["data"]["top"]
    for key, fn in (("lines", draw.line), ("hidden", draw.hidden_line)):
        for (a, b), (c, e) in top[key]:
            fn((x+a, y+b), (x+c, y+e))
    for a, b, r in top["circles"]:
        draw.circle((x+a, y+b), r)
    for a, b, _ in model["centers"]:
        radius = max(r for u, v, r in top["circles"] if (a, b) == (u, v))
        cross_axis(draw, x+a, y+b, 1, 0, radius)
        cross_axis(draw, x+a, y+b, 0, 1, radius)
    for g in model["limits"]:
        draw.poly(list(translate(g, x0, z0).coords), False, "02_细实线_一般")
    for g in model["hidden"]:
        pts = list(translate(g, x0, z0).coords)
        for p, q in zip(pts, pts[1:]):
            draw.hidden_line(p, q)
    draw.dim_linear((x, y), (x+w, y), (x+w/2, y-12), 1)
    draw.dim_linear((x, y), (x, y+d), (x-26, y+d/2), 1, vertical=True)
    draw.dim_linear((x0, z0), (x0, z0+h), (x0-17, z0+h/2), 1, vertical=True)


def emit(draw, model, job, code):
    setup = layout(model, job)
    x, z = setup["front"]
    kind = job["kind"]
    name = {"combined": "孔盘组合剖", "rotated": "孔盘旋转剖", "local": "自由边界局部剖"}[kind]
    draw.draw_frame_and_titleblock(name, drawing_no(code), "待定", "1:1", "结构复核")
    draw.mtext("训练样件   仅供复核", (35, 23), attach=4)
    (draw_plate if kind == "local" else draw_disk)(draw, model, setup)
    for g in model["strokes"]:
        draw.poly(list(translate(g, x, z).coords))
    fill = translate(model["hatch"], x, z)
    for p in getattr(fill, "geoms", [fill]):
        draw.hatch_polygon(list(p.exterior.coords)[:-1], scale=1,
                           inner_loops=[list(r.coords)[:-1] for r in p.interiors])
    for s, low in elevation_axes(model):
        draw.centerline((x+s, z+axis_bottom(low)+3), (x+s, z+model["data"]["size"][2]))
    return dict(setup, section=job)


def read_spec(step):
    def unique(pairs):
        require(len(dict(pairs)) == len(pairs), "duplicate section JSON key")
        return dict(pairs)

    def invalid(token):
        raise ValueError(f"invalid JSON numeric literal {token}")

    spec = read_json(step.with_suffix(".json"), object_pairs_hook=unique, parse_constant=invalid)
    require(isinstance(spec, dict) and set(spec) == {"step_sha256", "section"},
            "expected step_sha256 and section")
    return spec


def load(step):
    spec = read_spec(step)
    require(spec["step_sha256"] == sha(step), "STEP identity mismatch")
    job = spec["section"]
    body = sv.shape(step)
    model = fs.prepare(body, job)
    if "bands" in model:
        checks.check_clearance(marks(model), model["data"]["holes"], model["data"]["size"][0]/2)
    setup = layout(model, job)
    material = translate(model["fill"], *setup["front"])
    for land in getattr(material, "geoms", [material]):
        require(any(g.length >= .3 for g in checks.hatch_grid(land)),
                "no printable ANSI31 line in material region; adjust window or layout")
    return spec, body, model, setup


def draw_batch(pairs, out):
    from cad_session import session, render

    require(re.fullmatch(r"run[0-9]{1,3}", out.name) and not out.exists(), "choose a new run directory")
    batch = []
    for step, code in pairs:
        require(re.fullmatch(r"N[0-9]{2,3}", code) and DRAWING_NO_RE.fullmatch(drawing_no(code)),
                "invalid drawing number")
        spec, _, model, setup = load(step)
        batch.append((step, code, spec, model, setup))
    require(batch and len({row[1] for row in batch}) == len(batch), "duplicate or missing code")
    with session(out) as (app, report):
        for step, code, spec, model, setup in batch:
            require(read_spec(step) == spec, "section changed before drawing")
            stem = out/(drawing_no(code)+"_几何复核_"+setup["paper"])
            render(app, report, code, setup["paper"], stem,
                   lambda draw: emit(draw, model, spec["section"], code), step, spec["step_sha256"])

def check_arrows(entities, job, setup):
    """Check the end arrows from the design angle, including their solid triangle tips."""
    from math import dist
    lines, triangles = [], []
    for ent in checks.entities_on(entities, checks.THIN):
        t = ent["tags"]
        require(ent["kind"] in ("LINE", "SOLID"), "unexpected cut indicator")
        if ent["kind"] == "LINE":
            lines.append((scan.xy(t), scan.xy(t, 11)))
        else:
            points = [scan.xy(t, i) for i in (10, 11, 12, 13)]
            require(dist(points[2], points[3]) < .001, "invalid triangular SOLID")
            triangles.append(points[:3])
    require(len(lines) == len(triangles) == 2, "extra or missing cutting arrow")
    for tip, tail, a, b, _ in checks.arrow_targets(job, setup):
        require(sum(dist(p, tail) < .01 and dist(q, tip) < .01 for p, q in lines) == 1,
                "wrong cutting direction")
        require(sum(dist(t, tip) < .01 and min(dist(i, a)+dist(j, b), dist(i, b)+dist(j, a))
                    < .02 for t, i, j in triangles) == 1, "wrong section arrowhead")
    return dict(ok=True, ends=2)


def printed_centers(page, model, setup):
    """Test both center strokes across each bore; never count the outside contour as ink."""
    from shapely.ops import unary_union

    x0, y0 = setup["top"]
    paths = [g for _, g in checks.paths_on(page, checks.CENTER)]
    coverage = unary_union(paths).buffer(.14)
    if "bands" in model:
        centers = model["data"]["holes"]
    else:
        centers = model["centers"]
    probes, missing = [], []
    for x, y, _ in centers:
        u, v = model["bands"][-1][-2:] if "bands" in model and x > 0 else (1, 0)
        for a, b in ((u, v), (-v, u)):
            probe = LineString([(x0+x+s*a, y0+y+s*b) for s in (-1.2, 1.2)])
            probes.append(probe)
            if not coverage.covers(probe):
                missing.append([x, y, a, b])
    if probes and not missing:
        checks.ink(page, probes, "bore crossings")
    return dict(ok=not missing, count=len(centers), missed=missing)


def check_restore(native):
    saved = native.get("PDFSHX") if isinstance(native, dict) else None
    require(isinstance(saved, list) and len(saved) == 2 and saved[0] == saved[1]
            and all(type(x) is int and x in (0, 1, 2) for x in saved), "PDFSHX not restored")


def review(step, dxf, native=None):
    spec, body, model, setup = load(step)
    job = spec["section"]
    local = job["kind"] == "local"
    front, top = setup["front"], setup["top"]
    footprint = ve.projected_lines(model["plan_projection"], top, 1) if local else ve.projection(body, top, 1)
    if not local:
        footprint += [translate(g, *top) for g in marks(model)]
    section = [translate(g, *front) for g in model["edges"]]
    fill = translate(model["fill"], *front)
    table, ents = scan.audit.parse_dxf(dxf)
    editable = ve.dxf_lines(table, ents)
    pdf = dxf.with_suffix(".pdf")
    views = {}
    with open_pdf(pdf) as doc:
        require(len(doc) == 1, "expected one printed sheet")
        page = doc[0]
        printed = ve.pdf_lines(page)
        views["global"] = checks.check_outlines(section+footprint, editable, printed)
        views["bore_centers"] = printed_centers(page, model, setup)
        views["centerlines"] = checks.check_centers(table, ents, page, model, setup)
        views["annotations"] = checks.check_annotations(page, ents, job, setup, model["data"]["size"])
        views["pattern"] = checks.check_hatching(page, fill, ents)
        for key, expected in (("section", section), ("plan", footprint)):
            views[key] = ve.check_view(page, expected, editable, printed)
        if local:
            views["thin_layers"] = checks.check_local_layers(page, ents, model, setup)
            wave = model["limits"], model["hidden"]
            views.update(local_lines(table, ents, page, wave, front, model["data"]["size"]))
            plan = model["data"]["top"]
            hidden = [LineString(p) for p in plan["hidden"]]
            w, d, _ = model["data"]["size"]
            plan_checks = local_lines(table, ents, page, ([], hidden), top, [w, 0, d])
            views.update({"plan_"+k: v for k, v in plan_checks.items()})
        else:
            views["arrows"] = check_arrows(ents, job, setup)
            views["print_arrows"] = checks.check_printed_arrows(page, job, setup)
            # Measure actual marks, not just the generator's nominal jog coordinates.
            actual = checks.printed_marks(ents, setup, marks(model))
            views["arrows"]["print_clearance_mm"] = checks.check_clearance(
                actual, model["data"]["holes"], setup["dims"][1]/2)
    frame = box(*views["section"]["window_mm"])
    area = check_fill(ents, fill, frame)
    hits = _print_check(pdf, list(getattr(fill, "geoms", [fill])), frame)
    if native is not None:
        check_restore(native)
        rows = [r for r in native["sheets"] if dxf.name in r["sha256"]]
        require(len(rows) == 1, "missing or duplicate native sheet")
        row = rows[0]
        for artifact in (dxf, pdf, dxf.with_suffix(".dwg")):
            require(sha(artifact) == row["sha256"].get(artifact.name), "changed native artifact")
        require(row["readonly_reopen"] is True and row["source_sha256"] == spec["step_sha256"]
                and row["layout"] == dict(setup, section=job), "native source or setup mismatch")
        require(abs(sum(a for _, a in row["hatches"])-area) < .03, "wrong native hatch area")
        for _, kind, value, scale, override in row["dims"]:
            expected = "%%c<>" if not local and abs(value-setup["dims"][1]) < .001 else ""
            require(kind == "AcDbRotatedDimension" and abs(scale-1) < 1e-8 and override == expected,
                    "unexpected native dimension type, scale or text")
        dims = sorted(r[2] for r in row["dims"])
        require(len(dims) == len(setup["dims"]) and
                all(abs(a-b) < .001 for a, b in zip(dims, setup["dims"])), "stock dimensions")
    report = scan.inspect_sheet(dxf, native=native)
    strict = section_gate(dxf, (table, ents), caption=job["kind"] if not local else False, paper=setup["paper"], template_shx=True)
    ok = strict["ok"] and report["status"] == "CLEAR_SCOPED" and all(v["ok"] for v in views.values())
    require(sha(step) == spec["step_sha256"] and read_spec(step) == spec,
            "source changed during review")
    return dict(status="PASS_SCOPED" if ok else "REVIEW", section=job, views=views,
                area_mm2=area, printed_hatch_hits=hits, step_sha256=spec["step_sha256"],
                dxf_sha256=sha(dxf), pdf_sha256=sha(pdf), native=native is not None,
                scan=report, strict_audit=strict)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("step", type=Path)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--draw", type=Path, help="New run directory for exclusive AutoCAD drawing")
    mode.add_argument("--dxf", type=Path, help="Review DXF and sibling PDF")
    mode.add_argument("--check", action="store_true", help="STEP and section geometry only")
    parser.add_argument("--native", type=Path, help="Optional native readback for --dxf")
    parser.add_argument("--code", default="N39")
    args = parser.parse_args()
    step = args.step.resolve()
    if args.native and not args.dxf:
        parser.error("--native requires --dxf")
    if args.check:
        spec, _, model, setup = load(step)
        print(json.dumps(dict(setup, area_mm2=model["fill"].area, status="GEOMETRY_ONLY",
                              step_sha256=spec["step_sha256"]), indent=2))
        return 0
    if args.draw:
        out = args.draw.resolve()
        draw_batch([(step, args.code)], out)
        args.native = out/"native_readback.json"
        args.dxf, = out.glob("*.dxf")
    result = review(step, args.dxf.resolve(), read_json(args.native) if args.native else None)
    print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
    return int(result["status"] != "PASS_SCOPED")


if __name__ == "__main__":
    raise SystemExit(main())
