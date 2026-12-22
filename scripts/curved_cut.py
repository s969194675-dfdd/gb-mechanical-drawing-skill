"""Section perpendicular to X. Export circular contours as arcs and sample fill paths separately."""
import math
from shapely.geometry import LineString
from shapely.ops import polygonize,unary_union
import step_views as sv
from step_views import require


def curved_x(body,x):
    xmin,ymin,zmin,xmax,ymax,zmax=sv.bounds(body)
    require(xmin<x<xmax,'outside X')
    cutter=sv.gp_Pln(sv.gp_Pnt(x,0,0),sv.gp_Dir(1,0,0))
    op=sv.BRepAlgoAPI_Section(body,cutter,False)
    op.Build()
    require(op.IsDone(),'no cut')
    def uv(p):
        return [round(p.Y()-ymin,6),round(p.Z()-zmin,6)]
    lines=[]
    arcs=[]
    paths=[]
    for c,a,b in sv.edges(op.Shape()):
        start,end=uv(c.Value(a)),uv(c.Value(b))
        if c.GetType()==sv.GeomAbs_Circle:
            circle=c.Circle()
            radius=circle.Radius()
            center=uv(circle.Location())
            if circle.Axis().Direction().X()<0:start,end=end,start
            alpha=math.atan2(start[1]-center[1],start[0]-center[0])
            arcs.append([center,round(radius,6),math.degrees(alpha)%360,math.degrees(alpha+b-a)%360])
            n=max(6,math.ceil((b-a)/math.sqrt(8*.0004/radius)))
            points=[uv(c.Value(a+(b-a)*i/n)) for i in range(n+1)]
        else:
            require(c.GetType()==sv.GeomAbs_Line,'unsupported section curve')
            points=[start,end]
            lines.append(points)
        paths.append(LineString(points))
    material=[]
    for face in polygonize(unary_union(paths)):
        p=face.representative_point()
        if sv.BRepClass3d_SolidClassifier(body,sv.gp_Pnt(x,ymin+p.x,zmin+p.y),1e-7).State()==sv.TopAbs_IN:
            material.append(face)
    blank=sv.BRepPrimAPI_MakeBox(sv.gp_Pnt(xmin-1,ymin-1,zmin-1),sv.gp_Pnt(x,ymax+1,zmax+1)).Shape()
    kept=sv.BRepAlgoAPI_Common(body,blank)
    require(kept.IsDone(),'failed clip')
    clip=kept.Shape()
    actual=0.
    for face in sv.walk(clip,sv.TopAbs_FACE):
        b=sv.bounds(face)
        if max(abs(b[i]-x) for i in (0,3))<1e-5:
            prop=sv.GProp_GProps()
            sv.BRepGProp.SurfaceProperties_s(face,prop)
            actual+=prop.Mass()
    target=unary_union(material)
    require(actual>0 and abs(target.area-actual)<.012,'cut area')
    # Subtract the already emitted straight boundaries from the retained HLR projection.
    vis,_,edge,_=sv.project(clip,(x,ymin,zmin),(1,0,0),(0,1,0))
    projected=[]
    rounds=[]
    for obj in (vis,edge):
        for c,a,b in sv.edges(obj):
            if c.GetType()==sv.GeomAbs_Circle:
                rounds.append(LineString([sv.uv(c.Value(a+(b-a)*i/256)) for i in range(257)]))
            else:
                projected.append(LineString(sv.line2(c,a,b)))
    known=unary_union([LineString(q) for q in lines])
    seen=unary_union(projected)
    require(known.difference(seen).length<.001,'absent section edge')
    require(rounds and unary_union(rounds).hausdorff_distance(unary_union(
            [p for p in paths if len(p.coords)>2]))<.001,'unhandled rear curve')
    rear=seen.difference(known)
    extra=[list(q.coords) for q in getattr(rear,'geoms',[rear]) if q.length>.0001]
    require(all(len(q)==2 for q in extra),'unexpected polyline')
    return dict(area=actual,sampled=target.area,lines=lines,rear=extra,arcs=arcs,
                loops=[[list(t.coords)[:-1] for t in (g.exterior,*g.interiors)] for g in material])
