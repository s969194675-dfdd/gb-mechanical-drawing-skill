"""Read one STEP solid in mm. Validate rectangular through plates and slotted guides.
The layout refuses unsupported topology instead of approximating missing curves.
"""
from _common import require, sha
import math, argparse, json
from pathlib import Path
from shapely.geometry import LineString, Point, box
from shapely.ops import unary_union, polygonize
if __name__ == "__main__":
    from _common import require_ocp_cli
    require_ocp_cli()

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

def line2(c,a,b,f=uv):
    u,v=f(c.Value(a)),f(c.Value(b))
    # End-on STEP seams may be splines on a straight support.
    require(u!=v,'degenerate projection')
    seg=LineString([u,v])
    require(c.GetType()==GeomAbs_Line or all(
        seg.distance(Point(f(c.Value(a+(b-a)*i/32))))<.00001 for i in range(1,32)),
        'unsupported curved edge')
    return tuple(sorted((u,v)))

def view(body,origin,normal):
    return projected_view(project(body,origin,normal))

def projected_view(projection):
    vis,hid,outline,occluded=projection
    lines,circles=set(),{}
    hidden=[]
    for obj in [vis,outline]:
        for c,a,b in edges(obj):
            if c.GetType()==GeomAbs_Circle:
                circ=c.Circle()
                key=uv(circ.Location())+(round(circ.Radius(),6),)
                circles[key]=circles.get(key,0)+b-a
            else:lines.add(line2(c,a,b))
    require(lines and all(abs(i-2*math.pi)<1e-5 for i in circles.values()),'partial circle or empty view')
    seen=unary_union([LineString(x) for x in lines])
    from itertools import chain
    for c,a,b in chain(edges(hid),edges(occluded)):
        if c.GetType()==GeomAbs_Circle:
            circ=c.Circle()
            require(uv(circ.Location())+(round(circ.Radius(),6),) in circles,'unmatched hidden circle')
            continue
        rem=LineString(line2(c,a,b)).difference(seen)
        for seg in getattr(rem,'geoms',[rem]):
            if not seg.is_empty and seg.length>.00001:
                hidden.append(tuple(sorted((tuple(seg.coords[0]),tuple(seg.coords[-1])))))
    return dict(lines=sorted(lines),circles=sorted(circles),hidden=sorted(set(hidden)))

def cut_y(body,o,y):
    """Project everything behind the cutting plane. Fill only actual section faces."""
    x0,y0,z0=o
    _,_,_,x1,y1,z1=bounds(body)
    require(y0<y<y1,'cut outside')
    plane=gp_Pln(gp_Pnt(x0,y,z0),gp_Dir(0,1,0))
    op=BRepAlgoAPI_Section(body,plane,False)
    op.Build()
    require(op.IsDone(),'section failed')
    def coord(p):return round(p.X()-x0,6),round(p.Z()-z0,6)
    lines=unary_union([LineString(line2(c,a,b,coord)) for c,a,b in edges(op.Shape())])
    mat=[]
    for face in polygonize(lines):
        pt=face.representative_point()
        if BRepClass3d_SolidClassifier(body,gp_Pnt(x0+pt.x,y,z0+pt.y),1e-7).State()==TopAbs_IN:
            mat.append(face)
    require(mat and lines.difference(unary_union([p.boundary for p in mat])).length<.0001,'open section')
    keep=BRepPrimAPI_MakeBox(gp_Pnt(x0-1,y,z0-1),gp_Pnt(x1+1,y1+1,z1+1)).Shape()
    result=BRepAlgoAPI_Common(body,keep)
    require(result.IsDone() and BRepCheck_Analyzer(result.Shape()).IsValid(),'clipping failure')
    boundary=view(result.Shape(),o,(0,-1,0))
    seen=unary_union([LineString(x) for x in boundary['lines']])
    require(lines.difference(seen).length<.001,'missing material boundary in HLR')
    area=0.
    for face in walk(result.Shape(),TopAbs_FACE):
        b=bounds(face)
        if max(abs(b[i]-y) for i in (1,4))<1e-5:
            prop=GProp_GProps()
            BRepGProp.SurfaceProperties_s(face,prop)
            area+=prop.Mass()
    require(abs(sum(i.area for i in mat)-area)<.001,'boolean area mismatch')
    def loops(p):return [list(k.coords)[:-1] for k in (p.exterior,*p.interiors)]
    return dict(y=y-y0,area=area,loops=[loops(p) for p in mat],projection=boundary,
                rear_mm=seen.difference(lines).length)

def extract(path):
    path=Path(path)
    sig=sha(path)
    body=shape(path)
    bound=bounds(body)
    o=bound[:3]
    W,D,H=[round(a-b,6) for a,b in zip(bound[3:],o)]
    vol=GProp_GProps()
    BRepGProp.VolumeProperties_s(body,vol)
    require(vol.Mass()>0 and all(BRepAdaptor_Surface(TopoDS.Face_s(f)).GetType()
            in (GeomAbs_Plane,GeomAbs_Cylinder) for f in walk(body,TopAbs_FACE)),'unsupported surface')
    groups={}
    for c in cylinders(body):
        require(c['inside'] and abs(abs(c['axis'][1])+abs(c['axis'][2])-1)<1e-7,'non-axial or outer cylinder')
        axis=1 if abs(c['axis'][1])>.9999999 else 2
        i=3-axis
        b=c['bounds']
        key=(axis,round(c['origin'][0]-o[0],6),round(c['origin'][i]-o[i],6),c['r'],
             round(b[axis]-o[axis],6),round(b[axis+3]-o[axis],6))
        groups[key]=groups.get(key,0)+c['angle']
    require(groups and all(abs(i-2*math.pi)<1e-5 for i in groups.values()),'need continuous cylindrical walls')
    require(len({(a,r,l,t) for a,x,y,r,l,t in groups})==1,'mixed holes need manual planning')
    a,_,_,radius,low,high=next(iter(groups))
    require(low==0,'blind or counterbored')
    holes=sorted((x,y,r) for _,x,y,r,_,_ in groups)
    front=view(body,o,(0,-1,0))
    plan=view(body,o,(0,0,1))
    face,edge=(front,plan) if a==1 else (plan,front)
    require(face['circles']==holes and not face['hidden'] and not edge['circles'],'projection/face mismatch')
    xset=sorted({h[0] for h in holes})
    yset=sorted({h[1] for h in holes})
    require(len(holes)==len(xset)*len(yset),'incomplete hole array')
    bore=len(holes)*math.pi*radius**2*high
    model=dict(file=path.name,sha256=sig,bounds=bound,volume=vol.Mass(),size=[W,D,H],
               axis='XYZ'[a],holes=holes,through=high,front=front,plan=plan)
    walls=sorted([((round(x+i*radius,6),0.),(round(x+i*radius,6),high)) for x in xset for i in [-1,1]])
    require(edge['hidden']==walls,'occlusion mismatch')
    if abs(W*D*H-bore-vol.Mass())<.001:
        require(high==(D if a==1 else H) and len(face['lines'])==len(edge['lines'])==4,'not simple extrusion')
        model.update(kind='plate')
    else:
        require(a==2 and len(xset)==len(yset)==2 and high<H,'not a guide')
        sec=cut_y(body,o,o[1]+yset[0])
        # Four raised shoulder/slot walls along the entire depth.
        xs=sorted({p[0] for p,q in plan['lines'] if p[0]==q[0] and 0<p[0]<W and q[1]-p[1]==D})
        require(len(xs)==4,'unexpected guide topology')
        l,i,j,r=xs
        floor,=[p[1] for p,q in front['lines'] if p[0]==i and q[0]==j and p[1]==q[1] and 0<p[1]<H]
        profile=box(0,0,W,high).union(box(l,high,r,H)).difference(box(i,floor,j,H+1))
        wanted=profile
        for x in xset:
            require(x+radius<l or x-radius>r,'hole meets shoulder')
            wanted=wanted.difference(box(x-radius,-1,x+radius,high+1))
        from shapely.geometry import Polygon
        got=unary_union([Polygon(k[0],k[1:]) for k in sec['loops']])
        require(abs(profile.area*D-bore-vol.Mass())<.001 and got.symmetric_difference(wanted).area<.001,
                'profile volume or material mismatch')
        model.update(kind='guide',section=sec,shoulders=xs,floor=floor)
    require(sha(path)==sig,'source changed')
    return model

def _safe_step_summary(path: Path) -> dict | None:
    try:
        body = shape(path)
        bound = bounds(body)
        size = [round(b - a, 6) for a, b in zip(bound[:3], bound[3:])]
        vol = GProp_GProps()
        BRepGProp.VolumeProperties_s(body, vol)
        face_counts: dict[str, int] = {}
        for f in walk(body, TopAbs_FACE):
            t = BRepAdaptor_Surface(TopoDS.Face_s(f)).GetType()
            key = str(t).rsplit(".", 1)[-1].removeprefix("GeomAbs_").lower()
            face_counts[key] = face_counts.get(key, 0) + 1
        return {
            "bounds_mm": bound,
            "size_mm": size,
            "volume_mm3": round(vol.Mass(), 6),
            "face_counts": face_counts,
            "cylinder_count": len(cylinders(body)),
        }
    except Exception:
        return None


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('step', type=Path)
    step_path = ap.parse_args().step
    try:
        data = extract(step_path)
        data.setdefault("status", "OK")
        print(json.dumps(data, indent=2, ensure_ascii=False, allow_nan=False))
    except (ValueError, RuntimeError, OSError) as exc:
        summary = _safe_step_summary(step_path) if step_path.is_file() else None
        payload = {
            "status": "UNSUPPORTED_TEMPLATE" if summary is not None else "INVALID_STEP",
            "file": step_path.name,
            "reason": str(exc) or type(exc).__name__,
            "summary": summary,
            "recommended_next": [
                f"brep_summary.py {step_path.name}",
                f"hlr_dump.py {step_path.name} --view front",
                f"step_atlas.py {step_path.name} preview.pdf",
            ],
        }
        print(json.dumps(payload, indent=2, ensure_ascii=False, allow_nan=False))
        raise SystemExit(1)

