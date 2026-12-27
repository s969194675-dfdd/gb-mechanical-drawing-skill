"""Shared, template-free STEP and projection primitives. No drawing side effects."""
from _common import sha
from pathlib import Path
import math
from OCP.BRepAlgoAPI import BRepAlgoAPI_Common
from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
from OCP.BRepClass3d import BRepClass3d_SolidClassifier
from OCP.TopAbs import TopAbs_IN
from OCP.GeomAbs import GeomAbs_Plane
from OCP.STEPControl import STEPControl_Reader
from OCP.IFSelect import IFSelect_RetDone
from OCP.BRepAdaptor import BRepAdaptor_Surface,BRepAdaptor_Curve
from OCP.BRepBndLib import BRepBndLib
from OCP.Bnd import Bnd_Box
from OCP.TopoDS import TopoDS
from OCP.TopAbs import TopAbs_FACE,TopAbs_SOLID,TopAbs_EDGE,TopAbs_REVERSED
from OCP.TopExp import TopExp_Explorer
from OCP.GeomAbs import GeomAbs_Cylinder, GeomAbs_Line, GeomAbs_Circle
from OCP.BRepGProp import BRepGProp
from OCP.GProp import GProp_GProps
from OCP.BRepCheck import BRepCheck_Analyzer
from OCP.gp import gp_Pnt,gp_Dir,gp_Ax2,gp_Pln
from OCP.HLRBRep import HLRBRep_Algo,HLRBRep_HLRToShape
from OCP.HLRAlgo import HLRAlgo_Projector
from OCP.BRepAlgoAPI import BRepAlgoAPI_Section

def walk(body,kind):
    it=TopExp_Explorer(body,kind)
    while it.More():
        yield it.Current()
        it.Next()

def bounds(body, *, precise=False):
    b=Bnd_Box()
    BRepBndLib.AddOptimal_s(body,b,False,False)
    return list(b.Get()) if precise else [round(a,6) for a in b.Get()]

def shape(path):
    reader=STEPControl_Reader()
    if reader.ReadFile(str(path.resolve()))!=IFSelect_RetDone or reader.TransferRoots()!=1:
        raise ValueError('single STEP root required')
    body=reader.OneShape()
    if len(list(walk(body,TopAbs_SOLID)))!=1 or not BRepCheck_Analyzer(body).IsValid():
        raise ValueError('need a valid single solid')
    return body

def cylinders(body, *, precise_origin=False, precise_dimensions=False):
    out=[]
    for face in walk(body,TopAbs_FACE):
        f=BRepAdaptor_Surface(TopoDS.Face_s(face))
        if f.GetType()!=GeomAbs_Cylinder: continue
        c=f.Cylinder()
        a=c.Axis()
        out.append(dict(
            r=c.Radius() if precise_dimensions else round(c.Radius(),6),
            origin=[x if precise_origin else round(x,6) for x in a.Location().Coord()],
            axis=[round(x,7) for x in a.Direction().Coord()],
            angle=round(f.LastUParameter()-f.FirstUParameter(),8),
            inside=face.Orientation()==TopAbs_REVERSED,
            bounds=bounds(face, precise=precise_dimensions)))
    return out
def project(body,origin=(0,0,0),normal=(0,0,1),right=(1,0,0)):
    algo=HLRBRep_Algo()
    algo.Add(body)
    algo.Projector(HLRAlgo_Projector(gp_Ax2(gp_Pnt(*origin),gp_Dir(*normal),gp_Dir(*right))))
    algo.Update()
    algo.Hide()
    hlr=HLRBRep_HLRToShape(algo)
    return [hlr.VCompound(),hlr.HCompound(),hlr.OutLineVCompound(),hlr.OutLineHCompound()]
def edges(compound):
    if compound.IsNull():return
    from OCP.BRepLib import BRepLib
    BRepLib.BuildCurves3d_s(compound)
    for e in walk(compound,TopAbs_EDGE):
        c=BRepAdaptor_Curve(TopoDS.Edge_s(e))
        a,b=c.FirstParameter(),c.LastParameter()
        yield c,a,b





def uv(p):
    return tuple(round(t,6) for t in p.Coord()[:2])
