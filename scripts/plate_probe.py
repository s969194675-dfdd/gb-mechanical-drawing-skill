"""Independent STEP slices for plate plans and postflight. No feature extractor imports."""
import math
from _common import require,sha
from section_probe import match,EPS


def targets(path,views):
    import ocp_core as oc
    body = oc.shape(path)
    left,base,z,right,back,end = oc.bounds(body)
    top,front = views
    ox,oy = top["offset"]
    dx,dz = front["offset"]
    require(top["view"]=="top" and front["view"]=="front" and
            top["scale"]==front["scale"]==1 and abs(dx-ox)<EPS,"VIEW_BINDING")
    x,y,u,v = left+ox,base+oy,right+ox,back+oy
    lo,hi = z+dz,end+dz
    require(lo>v+6,"VIEW_ORDER")
    corners = [(x,y),(u,y),(u,v),(x,v)]
    def seg(a,b):
        return (*min(a,b),*max(a,b))
    edges = [seg(a,b) for a,b in zip(corners,corners[1:]+corners[:1])]
    rows = []
    for fraction in (.2,.5,.8):
        plane = oc.gp_Pln(oc.gp_Pnt(0,0,z+fraction*(end-z)),oc.gp_Dir(0,0,1))
        op = oc.BRepAlgoAPI_Section(body,plane,False)
        op.Build()
        require(op.IsDone(),"SECTION_FAILURE")
        lines,circles = [],[]
        def point(p):
            return (p.X()+ox,p.Y()+oy)
        for c,a,b in oc.edges(op.Shape()):
            if c.GetType()==oc.GeomAbs_Line:
                lines.append(seg(point(c.Value(a)),point(c.Value(b))))
            else:
                require(c.GetType()==oc.GeomAbs_Circle and abs(b-a-math.tau)<EPS,"PLATE_CURVE")
                circles.append((*point(c.Circle().Location()),c.Circle().Radius()))
        require(match(lines,edges) and circles and (not rows or match(circles,rows)),"PLATE_SECTION")
        rows = circles
    rows.sort()
    xs,ys = [sorted({round(p[i],6) for p in rows}) for i in (0,1)]
    radii = sorted({round(p[2],6) for p in rows})
    matrix = max(len(xs),len(ys))>2
    require(max(len(xs),len(ys))<=4 and len(radii)<=2 and
            (not matrix or len(rows)==len(xs)*len(ys)) and
            len({(round(a,6),round(b,6)) for a,b,r in rows})==len(rows) and
            len({(round(a,6),round(r,6)) for a,b,r in rows})==len(xs),"PLATE_GRID")
    radius = radii[0]
    sizes = {"X.size":u-x,"Y.size":v-y,"X.low":xs[0]-x,"Y.low":ys[0]-y,
             "thickness":hi-lo,"member":radius*2}
    if len(radii)==2:
        sizes["member.2"]=2*radii[1]
    if len(xs)>1:
        sizes["X.high"] = u-xs[-1]
    if len(ys)>1:
        sizes["Y.high"] = v-ys[-1]
    for name,stations in (("X",xs),("Y",ys)):
        if len(stations)>2:
            sizes[name+".step1"]=stations[1]-stations[0]
        if len(stations)>3:
            sizes[name+".step2"]=stations[-1]-stations[-2]
    holes = [dict(id="section-"+str(i),diameter_mm=2*r,end=dict(center=[a,b],scale=1),
                  profiles=[dict(view="front",axis="y",center=a,scale=1,spans=[[lo,hi]])])
             for i,(a,b,r) in enumerate(rows)]
    cfg = dict(views=views,through_holes=holes,
               plate_complete=dict(origin=[x,y],scale_denom=1,bind_view="top"))
    if matrix:
        cfg["plate_complete"]["pattern"]="matrix_mixed" if len(radii)>1 else "matrix"
    elif len(radii)>1 or len(rows)!=len(xs)*len(ys):
        cfg["plate_complete"]["pattern"]="mixed" if len(radii)>1 else "sparse"
    features = [dict(id=h["id"],center=h["end"]["center"],radius=h["diameter_mm"]/2) for h in holes]
    return cfg,features,[x,lo,u,hi],sizes


def probe(path,plan):
    require(sha(path)==plan["source_sha256"],"STALE_STEP")
    cfg,features,front,sizes = targets(path,plan["views"])
    ops = plan["recording"]["views"]
    dims = plan["layout"]["placements"]
    issues = []
    def check(ok,code):
        if not ok:
            issues.append(code)
    x,y = cfg["plate_complete"]["origin"]
    _,lo,u,hi = front
    v = y+sizes["Y.size"]
    rects = [o for o in ops if o[0]=="poly" and o[3].startswith("01")]
    check(len(rects)==2 and all(o[2] and match(o[1],[(x,a),(u,a),(u,b),(x,b)])
          for o,(a,b) in zip(rects,[(y,v),(lo,hi)])),"RECTANGLES")
    circles = [(*q["center"],q["radius"]) for q in features]
    check(match([(*o[1],o[2]) for o in ops if o[0]=="circle" and o[3].startswith("01")],
                circles),"CIRCLES")
    marks,walls = [],[]
    for a,b,r in circles:
        s = r+3
        marks.extend([(a-s,b,a+s,b),(a,b-s,a,b+s)])
    for a in sorted({round(p[0],6) for p in circles}):
        marks.append((a,lo-3,a,hi+3))
        for side in (-1,1):
            w = a+side*next(r for x,y,r in circles if abs(a-x)<EPS)
            walls.append((w,lo,w,hi))
    for layer,expected,rule in [("04",marks,"CENTERS"),("03",walls,"WALLS")]:
        check(match([(*o[1],*o[2]) for o in ops if o[0]=="line" and o[3].startswith(layer)],
                    expected),rule)
    check(set(dims)==set(sizes),"DIMENSION_SET")
    for key in dims.keys() & sizes.keys():
        p = dims[key]
        if key in ("member","member.2"):
            actual = p["radius"]*2
            group = [q for q in circles if abs(2*q[2]-sizes[key])<EPS]
            check(any(math.dist(p["center"],q[:2])<EPS for q in group),"ANCHOR")
            check(p["override"]==(str(len(group))+"×<>" if len(group)>1 else None),"COUNT")
        else:
            axis = int(key.startswith("Y") or key=="thickness")
            actual = abs(p["b"][axis]-p["a"][axis])
            check(p["vertical"]==bool(axis) and not p["override"],"LINEAR_BINDING")
            if key.endswith((".step1",".step2")):
                stations = sorted({round(q[axis],6) for q in circles})
                ends = stations[:2] if key.endswith(".step1") else stations[-2:]
                cross = max(q[1-axis] for q in circles)
                check(all(abs(pt[axis]-pos)<EPS and abs(pt[1-axis]-cross)<EPS
                          for pt,pos in zip((p["a"],p["b"]),ends)),"PITCH_ANCHOR")
            if key.endswith((".low",".high")):
                target = p["a"] if key.endswith(".high") else p["b"]
                edge = p["b"] if key.endswith(".high") else p["a"]
                check(any(math.dist(target,q[:2])<EPS for q in circles) and
                      abs(edge[axis]-((u,v) if key.endswith(".high") else (x,y))[axis])<EPS,
                      "LOCATION_ANCHOR")
        check(abs(actual-sizes[key])<EPS and abs(p["value_mm"]-sizes[key])<EPS,key+"_VALUE")
    return dict(sections=3,circles=len(circles),sizes=sizes,issues=sorted(issues))
