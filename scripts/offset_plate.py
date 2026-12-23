"""Training and recognition of offset bores in an origin-aligned rectangular plate."""
from collections import defaultdict
from math import pi
from pathlib import Path

from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
from OCP.BRepPrimAPI import BRepPrimAPI_MakeCylinder
from OCP.STEPControl import STEPControl_Writer, STEPControl_AsIs
from shapely.geometry import box
from shapely.ops import unary_union

from _common import require, drawing_no
import step_views as sv
from standard_forms import volume


def fixture():
    # Hole steps run from the top surface down. Each pair is radius, lower z.
    return dict(size=[144, 56, 28], holes=[
        [20, 16, [[10, 21], [5, 0]]],
        [55, 40, [[7, 8]]],
        [90, 16, [[10, 22], [7, 14], [4, 0]]],
        [125, 40, [[8, 0]]],
    ])


def solid(data, *, blank=None):
    block = blank if blank is not None else sv.BRepPrimAPI_MakeBox(*data["size"]).Shape()
    for x, y, levels in data["holes"]:
        for r, z in levels:
            axis = sv.gp_Ax2(sv.gp_Pnt(x, y, z), sv.gp_Dir(0, 0, 1))
            tool = BRepPrimAPI_MakeCylinder(axis, r, data["size"][2]+1-z)
            op = BRepAlgoAPI_Cut(block, tool.Shape())
            require(op.IsDone(), "cylinder cut failed")
            block = op.Shape()
    return block


def write_step(body, path):
    path = Path(path)
    require(not path.exists() and sv.BRepCheck_Analyzer(body).IsValid(), "output occupied or invalid")
    writer = STEPControl_Writer()
    require(writer.Transfer(body, STEPControl_AsIs) == sv.IFSelect_RetDone and
            writer.Write(str(path)) == sv.IFSelect_RetDone, "STEP export")


def analyze(body):
    x0, y0, z0, w, d, h = sv.bounds(body)
    require((x0, y0, z0) == (0, 0, 0), "expected stock at world origin")
    groups = defaultdict(list)
    for c in sv.cylinders(body):
        require(c["inside"] and abs(c["axis"][2]) == 1 and abs(c["angle"]-2*pi)<1e-5,
                "full vertical circular bores required")
        x, y = c["origin"][:2]
        groups[x, y].append((c["r"], c["bounds"][2], c["bounds"][5]))
    holes = []
    for (x, y), rows in sorted(groups.items()):
        levels = []
        upper, last = h, min(x, w-x, y, d-y)
        for radius, low, high in sorted(rows, reverse=True):
            require(high == upper and 0 <= low < high and radius < last, "undercut or side opening")
            levels.append([radius, low])
            upper, last = low, radius
        holes.append([x, y, levels])
    require(holes, "no openings")
    data = dict(size=[w, d, h], holes=holes)
    ref = solid(data)
    common = sv.BRepAlgoAPI_Common(body, ref)
    require(common.IsDone() and abs(volume(body)+volume(ref)-2*volume(common.Shape())) < .003,
            "unexplained geometry outside bore family")
    return data


def route(data):
    holes = data["holes"]
    require(len(holes) >= 2, "need multiple axes")
    breaks, depths = [], [holes[0][1]]
    for (x, y, a), (X, Y, b) in zip(holes, holes[1:]):
        low, high = x+a[0][0], X-b[0][0]
        require(high-low >= 4, "unsafe transition corridor")
        if y != Y:
            breaks.append((low+high)/2)
            depths.append(Y)
    require(breaks, "coplanar axes: use a full section")
    return dict(kind="stepped", breaks=breaks, depths=depths)


def analytic(data, selected):
    """Draft directly from nominal bore intervals, with separate rear edges and hatch lands."""
    w, d, h = data["size"]
    strokes = [[(0, 0), (w, 0), (w, h), (0, h), (0, 0)]]
    voids = []
    for x, y, levels in selected:
        top = h
        for r, bottom in levels:
            voids.append(box(x-r, bottom, x+r, top))
            for u in (x-r, x+r):
                strokes.append([(u, bottom), (u, top)])
            if bottom > 0:
                strokes.append([(x-r, bottom), (x+r, bottom)])
            top = bottom
    return strokes, box(0, 0, w, h).difference(unary_union(voids))

def local_plan(data, index=2):
    """Two open wavy limits across solid webs; cut only the chosen bore."""
    require(type(index) is int and 0 <= index < len(data["holes"]), "invalid bore index")
    w, _, h = data["size"]
    x, y, levels = data["holes"][index]
    r = levels[0][0]
    limits = [x-r-5, x+r+5]
    require(limits[0] > 2 and limits[1] < w-2 and h >= 12, "insufficient material")
    for i, (a, _, rows) in enumerate(data["holes"]):
        if i != index:
            require(a+rows[0][0] < limits[0]-2 or a-rows[0][0] > limits[1]+2,
                    "break passes through a neighboring feature")
    return dict(kind="local", index=index, depth=y, limits=limits)


def waves(data, plan):
    from math import sin

    require(plan == local_plan(data, plan["index"]), "unsafe local plan")
    h = data["size"][2]
    return [[(u+.85*sin(i*pi/12), h*i/48) for i in range(49)] for u in plan["limits"]]


def emit(draw, data, plan, code):
    w, d, h = data["size"]
    holes = data["holes"]
    require(100 <= w <= 148 and 44 <= d <= 58 and 20 <= h <= 32, "practice A4 limits")
    X, Z, Y = 78, 140, 57
    stepped = plan["kind"] == "stepped"
    name = "多级孔板阶梯剖" if stepped else "多级孔板局部剖"
    draw.draw_frame_and_titleblock(name, drawing_no(code), "待定", "1:1", "结构复核")
    draw.mtext("训练样件   仅供复核", (35, 23), attach=4)
    draw.rect(X, Y, X+w, Y+d)
    for x, y, levels in holes:
        for r, bottom in levels:
            draw.circle((X+x, Y+y), r)
        draw.circle_centerlines((X+x, Y+y), levels[0][0])
    if stepped:
        draw.section_cut((X-6, Y+holes[0][1]), (X+w+6, Y+holes[-1][1]),
                         (0, 1), "A", tangent=(1, 0))
        for jog, a, b in zip(plan["breaks"], plan["depths"], plan["depths"][1:]):
            x = X+jog
            dy = min(4, abs(b-a)/3)*(1 if b>a else -1)
            # Separate cut-mark strokes, not open material contours.
            draw.line((x-4, Y+a), (x, Y+a))
            draw.line((x, Y+a), (x, Y+a+dy))
            draw.line((x, Y+b-dy), (x, Y+b))
            draw.line((x, Y+b), (x+4, Y+b))
        draw.draw_view_title("A—A", (X+w/2, Z+h+20), height=5.0)
        selected = holes
        strokes, fill = analytic(data, selected)
    elif plan["kind"] == "local":
        from shapely.geometry import Polygon

        left, right = waves(data, plan)
        selected = [holes[plan["index"]]]
        strokes, fill = analytic(data, selected)
        fill = fill.intersection(Polygon(left + right[::-1]))
        for wave in (left, right):
            draw.poly([(X+x, Z+z) for x, z in wave], False, "02_细实线_一般")
        outside = [v for v in holes if v not in selected]
        for a, b in analytic(data, outside)[0][1:]:
            draw.hidden_line((X+a[0], Z+a[1]), (X+b[0], Z+b[1]))
    else:
        raise ValueError("unknown plan")
    for path in strokes:
        draw.poly([(X+x, Z+z) for x, z in path])
    for piece in getattr(fill, "geoms", [fill]):
        require(not piece.interiors, "unsupported interior loop")
        draw.hatch_polygon([(X+x, Z+z) for x, z in list(piece.exterior.coords)[:-1]], scale=1)
    for x, y, levels in holes:
        draw.centerline((X+x, Z+levels[-1][1]), (X+x, Z+h))
    draw.dim_linear((X, Y), (X+w, Y), (X+w/2, Y-12), 1)
    draw.dim_linear((X, Y), (X, Y+d), (X-26, Y+d/2), 1, vertical=True)
    draw.dim_linear((X, Z), (X, Z+h), (X-17, Z+h/2), 1, vertical=True)
    return dict(plan=plan, area=fill.area, offset=[X, Z], top=[X, Y])


def trial(path, out, code, plan_fn=route):
    from cad_session import session, render

    import re
    require(re.fullmatch("N[0-9]{2,3}", code) and re.fullmatch("run[0-9]{1,3}", out.name),
            "invalid native output name")
    digest = sv.sha(path)
    data = analyze(sv.shape(path))
    plan = plan_fn(data)
    w, d, h = data["size"]
    require(100 <= w <= 148 and 44 <= d <= 58 and 20 <= h <= 32, "practice A4 limits")
    with session(out) as (app, report):
        render(app, report, code, "A4", out/(drawing_no(code)+"_几何复核_A4"),
               lambda draw: emit(draw, data, plan, code), path, digest)
