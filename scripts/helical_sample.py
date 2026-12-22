"""A swept internal metric basic-profile fixture. Millimetres, axis +X, angular zero +Y."""
import math
from OCP.BRepBuilderAPI import (
    BRepBuilderAPI_MakeEdge, BRepBuilderAPI_MakeFace, BRepBuilderAPI_MakePolygon,
    BRepBuilderAPI_MakeSolid, BRepBuilderAPI_Sewing,
)
from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
from OCP.BRepFill import BRepFill
from OCP.BRepLib import BRepLib
from OCP.GCE2d import GCE2d_MakeSegment
from OCP.Geom import Geom_CylindricalSurface
from OCP.gp import gp_Ax3, gp_Pnt2d
from _common import require
from form_solids import sleeve
from thread_evidence import basic_bore
import step_views as sv


def fixture(length=24, outer=16, major=16, pitch=2, hand=1):
    """Cut a trapezoidal helical channel. Extend the flanks slightly into the bore."""
    basic_bore(major, pitch)
    require(hand in (-1, 1) and 20 <= length <= 42 and major/2 < outer <= 19, "fixture limits")
    if hand == -1:
        from OCP.gp import gp_Trsf
        from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform

        # Mirror a checked right-hand cut, keeping the axial extent unchanged.
        mirror = gp_Trsf()
        mirror.SetMirror(sv.gp_Ax2(sv.gp_Pnt(0, 0, 0), sv.gp_Dir(0, 0, 1)))
        return BRepBuilderAPI_Transform(fixture(length, outer, major, pitch), mirror, True).Shape()
    p = pitch
    hi = major/2
    lo = hi-5*math.sqrt(3)*p/16
    inner = lo-.08
    half = p/16 + (hi-inner)/math.sqrt(3)
    profile = [(-half, inner), (-p/16, hi), (p/16, hi), (half, inner)]
    axis = gp_Ax3(sv.gp_Pnt(0, 0, 0), sv.gp_Dir(1, 0, 0), sv.gp_Dir(0, 1, 0))
    n = math.ceil(length/p) + 2
    rails = []
    for shift, r in profile:
        surf = Geom_CylindricalSurface(axis, r)
        uv = GCE2d_MakeSegment(gp_Pnt2d(0, shift-p),
                               gp_Pnt2d(n*math.tau, shift+(n-1)*p)).Value()
        rail = BRepBuilderAPI_MakeEdge(uv, surf).Edge()
        require(BRepLib.BuildCurve3d_s(rail, 1e-7), "helix construction")
        rails.append(rail)
    sewing = BRepBuilderAPI_Sewing(1e-5)
    for a, b in zip(rails, rails[1:]+rails[:1]):
        sewing.Add(BRepFill.Face_s(a, b))
    for x in (-p, (n-1)*p):
        cap = BRepBuilderAPI_MakePolygon()
        for shift, r in profile:
            cap.Add(sv.gp_Pnt(x+shift, r, 0))
        cap.Close()
        sewing.Add(BRepBuilderAPI_MakeFace(cap.Wire()).Face())
    sewing.Perform()
    require(sewing.NbFreeEdges() == 0, "open tool")
    tool = BRepBuilderAPI_MakeSolid(sv.TopoDS.Shell_s(sewing.SewedShape())).Solid()
    require(BRepLib.OrientClosedSolid_s(tool) and sv.BRepCheck_Analyzer(tool).IsValid(), "invalid tool")
    result = BRepAlgoAPI_Cut(sleeve(length, outer, lo), tool)
    require(result.IsDone() and sv.BRepCheck_Analyzer(result.Shape()).IsValid(), "failed helical cut")
    from standard_forms import volume

    mean_sq = lo**2/4 + hi**2/8 + 5*(lo**2+lo*hi+hi**2)/24
    require(abs(volume(result.Shape())-math.pi*length*(outer**2-mean_sq)) < .01,
            "unexpected sweep volume")
    return result.Shape()
