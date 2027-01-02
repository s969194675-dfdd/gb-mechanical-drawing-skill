"""Independent disk section checks against recorded operations. Not native evidence."""
import math
from _common import require, sha

EPS = 1e-5


def match(rows,expected):
    pool = list(rows)
    for point in expected:
        found = [i for i,row in enumerate(pool) if len(row)==len(point) and math.dist(point,row)<EPS]
        if len(found)!=1:
            return False
        pool.pop(found[0])
    return not pool


def sections(path,rotation_z=0.):
    import ocp_core as oc
    body = oc.shape(path)
    _,_,lo,_,_,hi = oc.bounds(body)
    rings = []
    for fraction in (.2,.5,.8):
        plane = oc.gp_Pln(oc.gp_Pnt(0,0,lo+fraction*(hi-lo)),oc.gp_Dir(0,0,1))
        op = oc.BRepAlgoAPI_Section(body,plane,False)
        op.Build()
        require(op.IsDone(),"SECTION_FAILURE")
        rows = []
        for c,a,b in oc.edges(op.Shape()):
            require(c.GetType()==oc.GeomAbs_Circle and abs(b-a-math.tau)<EPS,"SECTION_NOT_FULL_CIRCLE")
            p = c.Circle().Location()
            rows.append((p.X(),p.Y(),c.Circle().Radius()))
        require(rows and (not rings or match(rows,rings[0])),"NONUNIFORM_SECTION")
        rings.append(rows)
    # Independent of the BRep transformation used by HLR and the author.
    a = math.radians(rotation_z)
    c,s = math.cos(a),math.sin(a)
    transformed = [(x*c-y*s,x*s+y*c,r) for x,y,r in rings[1]]
    return sorted(transformed,key=lambda row:-row[2]),lo,hi


def axis_spans(disk, ring, lo, hi):
    """Reference partition from independent section circles, including shared columns."""
    x,y,r = disk
    for u,v,s in ring:
        yield "hole",1,(u-s-3,v,u+s+3,v)
        yield "hole",0,(u,v-s-3,u,v+s+3)
    for fixed in (0,1):
        center=disk[1-fixed]
        ends=[center-r-3,center+r+3]
        for p in ring:
            if abs(p[fixed]-disk[fixed])<EPS:
                ends.extend([p[1-fixed]-p[2]-3,p[1-fixed]+p[2]+3])
        ends.sort()
        for a,b in zip(ends[::2],ends[1::2]):
            yield "disk",fixed,(a,y,b,y) if fixed else (x,a,x,b)
    columns=[]
    for u,_,_ in [disk]+ring:
        if all(abs(u-v)>=EPS for v in columns):
            columns.append(u)
            yield "front",0,(u,lo-3,u,hi+3)


def probe(path,plan):
    require(sha(path)==plan["source_sha256"],"STALE_STEP")
    sections_mm,lo,hi = sections(path,plan.get("rotation_z",0.))
    issues = []
    def check(condition,code):
        if not condition:
            issues.append(code)
    top,front = plan["views"]
    ox,oy = top["offset"]
    dx,dz = front["offset"]
    lo,hi = lo+dz,hi+dz
    check(top["view"]=="top" and front["view"]=="front" and abs(dx-ox)<EPS
          and top["scale"]==front["scale"]==1,"VIEW_BINDING")
    circles = [(x+ox,y+oy,r) for x,y,r in sections_mm]
    x,y,r = circles[0]
    check(lo>y+r+6,"VIEW_ORDER")
    operations = plan["recording"]["views"]
    def of(kind,layer):
        return [o for o in operations if o[0]==kind and o[3]==layer]
    outline,axis,hidden = "01_粗实线_轮廓","04_细点画线_中心","03_细虚线_不可见"
    check(match([(*o[1],o[2]) for o in of("circle",outline)],circles),"CIRCLE_SET")
    rect = of("poly",outline)
    check(len(rect)==1 and rect[0][2] and match(rect[0][1],[(x-r,lo),(x+r,lo),(x+r,hi),(x-r,hi)]),"FRONT")
    dims = plan["layout"]["placements"]
    sizes = {"outer":2*r,"thickness":hi-lo}
    ring = []
    axes = [x]
    walls = []
    for u,v,s in circles[1:]:
        if math.dist([u,v],[x,y])<EPS:
            sizes["center"] = 2*s
        else:
            ring.append((u,v,s))
        if all(abs(u-a)>=EPS for a in axes):
            axes.append(u)
        for pos in (u-s,u+s):
            if all(abs(pos-a)>=EPS for a in walls):
                walls.append(pos)
    expected_pitch = []
    if ring:
        q = math.dist(ring[0][:2],[x,y])
        angles = sorted(math.atan2(v-y,u-x) for u,v,_ in ring)
        gaps = [b-a for a,b in zip(angles,angles[1:]+[angles[0]+math.tau])]
        check(len(ring)>=3 and all(abs(q*(g-math.tau/len(ring)))<EPS for g in gaps)
              and all(abs(s-ring[0][2])<EPS and abs(math.dist([u,v],[x,y])-q)<EPS for u,v,s in ring),
              "SPACING")
        sizes.update(member=ring[0][2]*2,pitch=2*q)
        expected_pitch.append((x,y,q))
        member = dims.get("member",{})
        check(member.get("override")==str(len(ring))+"×<>","COUNT")
        check("center" in member and any(math.dist(member["center"],p[:2])<EPS for p in ring),"ANCHOR")
    check(match([(*o[1],o[2]) for o in of("circle",axis)],expected_pitch),"PITCH_CIRCLE")
    check(set(dims)==set(sizes),"DIMENSION_SET")
    for role in set(dims)&set(sizes):
        p = dims[role]
        value = p["radius"]*2 if "radius" in p else math.dist(p["a"],p["b"])
        check(abs(sizes[role]-value)<EPS and abs(sizes[role]-p["value_mm"])<EPS,role.upper()+"_VALUE")
    marks = [span for _,_,span in axis_spans(circles[0],ring,lo,hi)]
    def segments(layer):
        return [(*o[1],*o[2]) for o in of("line",layer)]
    check(match(segments(axis),marks),"CENTERS")
    check(match(segments(hidden),[(u,lo,u,hi) for u in walls]),"WALLS")
    require(sha(path)==plan["source_sha256"],"STALE_STEP")
    return dict(scope="THREE_SLICES_VS_RECORDING",sections=3,circles=len(circles),sizes=sizes,
                ring_members=len(ring),front_axes=len(axes),front_walls=len(walls),issues=issues)
