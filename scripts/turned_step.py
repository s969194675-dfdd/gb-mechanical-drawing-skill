"""Coaxial turned STEP solids. Internal voids must be cylindrical, no thread inference."""
from _common import drawing_no
from pathlib import Path
import math
if __name__ == "__main__":
    from _common import require_ocp_cli
    require_ocp_cli()

import step_views as sv
from step_views import require
from shapely.geometry import box,LineString
from shapely.ops import unary_union
from axis_profile import profile


def analyze(path):
    body=sv.shape(Path(path))
    cyl=sv.cylinders(body)
    require(cyl,'no cylindrical surface')
    i=max(range(3),key=lambda u:abs(cyl[0]['axis'][u]))
    j,k=(i+1)%3,(i+2)%3
    ctr=cyl[0]['origin']
    b=sv.bounds(body)
    lo,hi=b[i],b[i+3]
    walls=[]
    for c in cyl:
        require(abs(c['axis'][i])>.9999999 and all(abs(c['origin'][a]-ctr[a])<1e-5 for a in (j,k)),
                'eccentric or crossed axis')
        walls.append((c['bounds'][i],c['bounds'][i+3],c['r'],c['inside'],c['angle']))
    for face in sv.walk(body,sv.TopAbs_FACE):
        f=sv.BRepAdaptor_Surface(sv.TopoDS.Face_s(face))
        if f.GetType()==sv.GeomAbs_Cylinder:continue
        require(f.GetType()==sv.GeomAbs_Plane and
                abs(f.Plane().Axis().Direction().Coord()[i])>.99999999,'non-turning face')
    vol=sv.GProp_GProps()
    sv.BRepGProp.VolumeProperties_s(body,vol)
    result=profile(walls,lo,hi,vol.Mass())
    segments=result['segments']
    # Check the reconstructed meridian against an independent kernel section.
    regions=[]
    for a,z,r,R in segments:
        regions.extend((box(a,-R,z,-r),box(a,r,z,R)))
    target=unary_union(regions)
    require(abs(target.area-result['area'])<.001,'wrong section area')
    plane=sv.gp_Pln(sv.gp_Pnt(*ctr),sv.gp_Dir(*[int(t==k) for t in range(3)]))
    op=sv.BRepAlgoAPI_Section(body,plane,False)
    op.Build()
    require(op.IsDone(),'meridian not found')
    def pos(p):
        v=p.Coord()
        return (v[i],v[j]-ctr[j])
    wires=unary_union([LineString(sv.line2(c,a,z,pos)) for c,a,z in sv.edges(op.Shape())])
    diff=wires.hausdorff_distance(target.boundary)
    require(diff<.0001 and abs(wires.length-target.length)<.0001,'wrong meridian')
    return dict(**result,axis='XYZ'[i],center=[ctr[j],ctr[k]],section_error=diff,
                kind='ring' if any(p[2] for p in segments) else 'shaft',
                kernel_volume=vol.Mass(),source=Path(path).name)


def sheet(m):
    seg=m['segments']
    lo,hi=seg[0][0],seg[-1][1]
    length=hi-lo
    R=max(p[3] for p in seg)
    if m['kind']=='ring':
        require(len(seg)==1 and 5<=R<=11 and 1.4<=length<=5,'ring layout requires review')
        scale=5
        return 'A4',scale
    require(1<=len(seg)<=3 and length<=98 and R<=32 and min(p[1]-p[0] for p in seg)>=3.5,
            'shaft layout requires review')
    return 'A4',2


def emit(draw,m,code):
    _,k=sheet(m)
    seg=m['segments']
    y=116
    ring=m['kind']=='ring'
    draw.draw_frame_and_titleblock('平垫圈剖视' if ring else '阶梯轴外形',drawing_no(code),'待定',f'{k}:1','几何复核')
    draw.mtext('仅供几何复核',(38,23),height=3.5,attach=4)
    dims=[]
    def measure(key,p,q,pos,dia=False,count=1):
        label=((str(count)+'×' if count>1 else '')+'%%c<>') if dia else None
        obj=draw.dim_linear(p,q,pos,1/k,vertical=dia,text_override=label)
        dims.append([str(obj.Handle),key,abs(p[int(dia)]-q[int(dia)])/k,dia,count,p,q])
    if ring:
        a,b,r,R=seg[0]
        L=(b-a)*k
        r,R=r*k,R*k
        c=(109,y)
        draw.circle(c,R)
        draw.circle(c,r)
        draw.circle_centerlines(c,R)
        draw.section_cut((109,y-R-8),(109,y+R+8),(1,0),'A')
        x=210-L/2
        draw.mtext('A-A',(210,y+R+22),height=4.5)
        for u,v in [(y-R,y-r),(y+r,y+R)]:
            draw.rect(x,u,x+L,v)
            draw.hatch_polygon([(x,u),(x+L,u),(x+L,v),(x,v)],scale=.85)
        for t in (x,x+L):draw.line((t,y-r),(t,y+r))
        draw.centerline((x-5,y),(x+L+5,y))
        measure('thickness',(x,y+R),(x+L,y+R),(210,y+R+12))
        measure('bore',(x+L,y-r),(x+L,y+r),(x+L+14,y),True)
        # Diameter on the end view, placed to clear the bore.
        draw.dim_diametric(c,R,32,0,1/k)
        return dict(dims=dims,diameters=[[*c,2*R/k]],scale=k,area=m['area']*k*k)
    start=seg[0][0]
    L=seg[-1][1]-start
    x=160-k*L/2
    H=max(g[3] for g in seg)*k
    rows=[(x+(a-start)*k,x+(b-start)*k,r*k) for a,b,_,r in seg]
    for a,b,r in rows:
        for sign in (1,-1):
            draw.line((a,y+sign*r),(b,y+sign*r))
    for t in range(len(rows)+1):
        u=rows[t][0] if t<len(rows) else rows[-1][1]
        R=max(g[2] for g in rows[max(0,t-1):t+1])
        draw.line((u,y-R),(u,y+R))
    draw.centerline((x,y),(x+L*k,y))
    for index,(a,b,r) in enumerate(rows[:-1]):
        top=max(rows[max(0,index-1)][2],r)
        measure('length_'+str(index),(a,y+top),(b,y+max(r,rows[index+1][2])),((a+b)/2,y+H+12))
    last=rows[-1][1]
    # Project the total length below, using separate extension origins where diameters differ.
    p=(x,y-rows[0][2]);q=(last,y-rows[-1][2])
    obj=draw.dim_linear(p,q,(160,y-H-12),1/k)
    dims.append([str(obj.Handle),'overall',L,False,1,p,q])
    seen=set()
    for index,(a,b,r) in enumerate(rows):
        if r in seen:continue
        seen.add(r)
        count=sum(t[2]==r for t in rows)
        edge=a if index==0 else b
        rail=x-14 if index==0 else last+14+13*(len(rows)-1-index)
        measure('diameter_'+str(index),(edge,y-r),(edge,y+r),(rail,y),True,count)
    return dict(dims=dims,diameters=[],scale=k,area=0)


def verify(m,row,ents,table,filled):
    from sheet_scan import get,xy
    k=sheet(m)[1]
    seg=m['segments']
    a,z,r,R=seg[0]
    L=seg[-1][1]-a
    y=116
    if r:
        required=dict(thickness=L,bore=2*r,direct_0=2*R)
        wanted=unary_union([box(210-L*k/2,y+u*k,210+L*k/2,y+v*k) for u,v in ((r,R),(-R,-r))])
        require(len(filled)==2 and unary_union(filled).symmetric_difference(wanted).area<.001,'ring hatch')
        rims=sorted((xy(e['tags']),float(get(e['tags'],40))) for e in ents if e['kind']=='CIRCLE'
                    and get(e['tags'],8).startswith('01'))
        require(len(rims)==2 and all(math.dist(p,(109,y))<.001 and abs(rad-target*k)<.001
                for (p,rad),target in zip(rims,(r,R))),'ring end view')
    else:
        required={'overall':L}
        unique=set()
        strokes=[]
        start=160-L*k/2
        for i,(u,v,_,radius) in enumerate(seg):
            if i+1<len(seg):required['length_'+str(i)]=v-u
            if radius not in unique:
                required['diameter_'+str(i)]=2*radius
                unique.add(radius)
            strokes.append(box(start+(u-a)*k,y-radius*k,start+(v-a)*k,y+radius*k).boundary)
        out=unary_union(strokes)
        actual=unary_union([LineString([xy(e['tags']),xy(e['tags'],11)]) for e in ents
                if e['kind']=='LINE' and get(e['tags'],8).startswith('01')])
        require(abs(out.length-actual.length)<.001 and out.hausdorff_distance(actual)<.001,'step outline')
    require(required.keys()==table.keys() and all(abs(table[key]-v)<.001 for key,v in required.items()),'incomplete axial dimensions')
    return dict(segments=len(seg),kernel_volume=m['kernel_volume'],meridian_error=m['section_error'])

def hex_envelope(path):
    """Identify a regular hexagonal body or head joined to a coaxial cylindrical stack.
    Return geometric extents only. Nominal threads and fastener identity are unknown.
    """
    body=sv.shape(Path(path))
    cyl=sv.cylinders(body)
    require(cyl and all(abs(c['axis'][2])>.999999 for c in cyl),'requires Z axis')
    x,y=cyl[0]['origin'][:2]
    sides=[]
    for face in sv.walk(body,sv.TopAbs_FACE):
        f=sv.BRepAdaptor_Surface(sv.TopoDS.Face_s(face))
        if f.GetType()==sv.GeomAbs_Cylinder:continue
        require(f.GetType()==sv.GeomAbs_Plane,'curved head')
        plane=f.Plane()
        u,v,w=plane.Axis().Direction().Coord()
        if abs(w)>.999999:continue
        b=sv.bounds(face)
        require(abs(w)<1e-7,'beveled head')
        dx,dy,_=plane.Location().Coord()
        dot=(dx-x)*u+(dy-y)*v
        sides.append((math.atan2(v*dot,u*dot),abs(dot),b[2],b[5]))
    require(len(sides)==6,'need six flats')
    sides.sort()
    _,a,l,h=sides[0]
    for i,(angle,r,p,q) in enumerate(sides):
        require(abs(angle-sides[0][0]-i*math.pi/3)<1e-5 and
                max(abs(r-a),abs(l-p),abs(h-q))<1e-5,'irregular flats')
    lo,hi=sv.bounds(body)[2::3]
    C=sv.GProp_GProps()
    sv.BRepGProp.VolumeProperties_s(body,C)
    hex_vol=2*math.sqrt(3)*a*a*(h-l)
    walls=[]
    for c in cyl:
        require(math.dist(c['origin'][:2],(x,y))<1e-5,'offset head')
        walls.append((*c['bounds'][2::3],c['r'],c['inside'],c['angle']))
    if all(q[3] for q in walls):
        require((lo,hi)==(l,h) and all(q[2]<a for q in walls),'partial flats')
        m=profile(walls+[(l,h,a,False,2*math.pi)],l,h,C.Mass()-hex_vol+math.pi*a*a*(h-l))
        kind='hex_bore'
    else:
        require((l==lo or h==hi) and not any(q[3] for q in walls),'internal head')
        m=profile(walls, h if l==lo else lo,hi if l==lo else l,C.Mass()-hex_vol)
        kind='hex_shank'
    return dict(kind=kind,flat_width=2*a,head=[l,h],segments=m['segments'],kernel_volume=C.Mass(),
                volume_error=abs(m['volume']+hex_vol-(math.pi*a*a*(h-l) if kind=='hex_bore' else 0)-C.Mass()),
                scope='GEOMETRY_ONLY')


if __name__=='__main__':
    import argparse
    import json
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('step',type=Path,help='Single coaxial turned or hex-headed STEP solid')
    step_path=ap.parse_args().step
    try:
        try:
            data=analyze(step_path)
        except (ValueError,RuntimeError) as first_exc:
            try:
                data=hex_envelope(step_path)
            except (ValueError,RuntimeError):
                raise first_exc
        data.setdefault('status','OK')
        print(json.dumps(data,ensure_ascii=False,indent=2,allow_nan=False))
    except (ValueError,RuntimeError,OSError) as exc:
        payload=dict(
            status='UNSUPPORTED_TURNED_PART',
            file=step_path.name,
            reason=str(exc) or type(exc).__name__,
            recommended_next=[
                f'brep_summary.py {step_path.name}',
                f'hlr_dump.py {step_path.name} --view front',
            ],
        )
        print(json.dumps(payload,ensure_ascii=False,indent=2,allow_nan=False))
        raise SystemExit(1)
