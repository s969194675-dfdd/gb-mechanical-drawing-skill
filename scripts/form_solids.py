"""Canonical X-axis samples. Actual design thread data is always external to STEP."""

import math
from OCP.BRepBuilderAPI import (
    BRepBuilderAPI_MakeWire as Wire,
    BRepBuilderAPI_MakeFace as Face,
    BRepBuilderAPI_MakeEdge as Edge,
)
from OCP.GC import GC_MakeArcOfCircle
from OCP.BRepPrimAPI import BRepPrimAPI_MakeRevol, BRepPrimAPI_MakeBox, BRepPrimAPI_MakeCylinder
from OCP.gp import gp_Ax1, gp_Pnt as P, gp_Dir as D, gp_Ax2
from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut, BRepAlgoAPI_Fuse


def sleeve(length, outer, bore):
    axis = gp_Ax2(P(0, 0, 0), D(1, 0, 0))

    def cyl(r):
        return BRepPrimAPI_MakeCylinder(axis, r, length).Shape()

    return BRepAlgoAPI_Cut(cyl(outer), cyl(bore)).Shape()


def shaft(
    length=96,
    shoulder=38,
    outer=12,
    r=8,
    root=6.5,
    start=71,
    relief=3,
    fillet=1.5,
    chamfer=1,
    key=(11, 27, 4, 4),
):
    f = fillet
    x = shoulder
    a = x + f
    pts = [
        (0, 0),
        (0, outer),
        (x, outer),
        (x, r + f),
        (a, r),
        (start - relief, r),
        (start - relief, root),
        (start, root),
        (start, r),
        (length - chamfer, r),
        (length, r - chamfer),
        (length, 0),
        (0, 0),
    ]
    w = Wire()
    for i, (p, q) in enumerate(zip(pts, pts[1:])):
        A, B = P(*p, 0), P(*q, 0)
        if i == 3:
            mid = P(a - f / math.sqrt(2), r + f - f / math.sqrt(2), 0)
            e = Edge(GC_MakeArcOfCircle(A, mid, B).Value())
        else:
            e = Edge(A, B)
        w.Add(e.Edge())
    solid = BRepPrimAPI_MakeRevol(
        Face(w.Wire()).Face(), gp_Ax1(P(0, 0, 0), D(1, 0, 0)), 2 * math.pi, True
    ).Shape()
    left, right, rad, depth = key
    floor = outer - depth
    tool = BRepPrimAPI_MakeBox(P(left, -rad, floor), P(right, rad, outer + 1)).Shape()
    for t in (left, right):
        tool = BRepAlgoAPI_Fuse(
            tool,
            BRepPrimAPI_MakeCylinder(gp_Ax2(P(t, 0, floor), D(0, 0, 1)), rad, depth + 1).Shape(),
        ).Shape()
    cut = BRepAlgoAPI_Cut(solid, tool)
    cut.SimplifyResult()
    return cut.Shape()


def make_cases(folder):
    from OCP.STEPControl import STEPControl_Writer, STEPControl_AsIs
    from OCP.IFSelect import IFSelect_RetDone
    from step_views import sha
    import json

    from thread_evidence import basic_bore

    folder.mkdir(exist_ok=False)
    for name, body, kind, pitch, a, b in [
        ("shaft", shaft(), "external", 1.5, 71, 96),
        ("bush", sleeve(32, 16, basic_bore(16, 2)/2), "internal", 2, 0, 32),
    ]:
        p = folder / (name + ".step")
        writer = STEPControl_Writer()
        if (
            writer.Transfer(body, STEPControl_AsIs) != IFSelect_RetDone
            or writer.Write(str(p)) != IFSelect_RetDone
        ):
            raise RuntimeError("STEP export")
        spec = dict(
            kind=kind,
            major=16,
            minor=14 if kind == "external" else basic_bore(16, pitch),
            pitch=pitch,
            start=a,
            end=b,
            source="Synthetic design " + name,
        )
        p.with_suffix(".json").write_text(
            json.dumps(dict(step=sha(p), thread=spec), indent=2), "utf8"
        )
