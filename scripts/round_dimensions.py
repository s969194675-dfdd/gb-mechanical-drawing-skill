"""Explicit native two-view nominal dimensions for flat circular parts."""
from collections import Counter
import math
import re

from drawing_fonts import PITCH_OFFSET, TTF, SHX
from dimension_values import diameter_text, endpoint_measurement
from plate_intent import _close, _dimension_ink
from _common import require
from plate_intent import _unique, _pt, _visible, EPS
from plate_binding import CENTER, _frames
from plate_axes import printed_axes
import plate_complete as native
from feature_catalog import catalog
from round_intent import plan


def _pitch_print(doc, center, r):
    segments, ink = printed_axes(doc)
    sectors = set()
    coverage = set()
    for a,b in segments:
        if max(abs(math.dist(p,center)-r) for p in (a,b))>.12:
            continue
        mid = [(x+y)/2 for x,y in zip(a,b)]
        if abs(math.dist(mid,center)-r)>.15 or not ink.at(mid,.12):
            continue
        angle = math.atan2(mid[1]-center[1],mid[0]-center[0]) % math.tau
        sectors.add(int(angle*12/math.tau)%12)
        samples = max(1,math.ceil(math.dist(a,b)/.15))
        for j in range(samples+1):
            x,y = [s+(t-s)*j/samples for s,t in zip(a,b)]
            phi = math.atan2(y-center[1],x-center[0]) % math.tau
            coverage.add(int(phi*360/math.tau)%360)
    return len(sectors)==12 and len(coverage)>=216


def _pitch_circle(entities,layers,center,r):
    hits = []
    for e in entities:
        if e["kind"]!="CIRCLE":
            continue
        t = dict(e["tags"])
        if math.dist(_pt(t,10),center)<=EPS and abs(float(t[40])-r)<=EPS:
            _unique(e,{5,6,8,10,20,30,40,48,60,67,210,220,230,370})
            hits.append(t)
    if len(hits)!=1:
        return None
    t = hits[0]
    layer = layers.get(CENTER,{})
    style = t.get(6,"BYLAYER").upper()
    if style=="BYLAYER":
        style = layer.get("ltype","").upper()
    weight = int(t.get(370,-1))
    if (t.get(8)!=CENTER or not _visible(t,layers) or abs(float(t.get(30,0)))>EPS
            or style not in ("CENTER","CENTER2","CENTERX2")
            or (layer.get("lw") if weight==-1 else weight)!=25
            or not 0<float(t.get(48,1))<=1):
        return None
    return list(t.items())


def _targets(model, bores, project):
    center = project(model["center_mm"])
    def target(key,d,p):
        return dict(id=key,center=p,diameter=d)
    groups = {"outer":[target(model["id"],model["outer_mm"],center)]}
    hub = model["center_bore"]
    if hub:
        groups["center"] = [target(hub["id"],hub["stages"][0]["diameter_mm"],center)]
    for ring in model["patterns"]:
        groups["pitch"] = [target(ring["id"],ring["pitch_diameter_mm"],center)]
        groups["member"] = [target(k,ring["stages"][0]["diameter_mm"],project(bores[k]["offset_mm"]))
                            for k in ring["members"]]
    return groups


def _pitch_axis(t, target, scale):
    """Require the two actual cardinal antipodes, not merely a parallel chord."""
    a,b = _pt(t,13),_pt(t,14)
    for axis in (0,1):
        lo,hi = list(target["center"]),list(target["center"])
        delta = target["diameter"]*scale/2
        lo[axis] -= delta
        hi[axis] += delta
        if (abs(math.remainder(float(t.get(50,0))-90*axis,180))<=EPS
                and any(_close(a,p) and _close(b,q) for p,q in ((lo,hi),(hi,lo)))):
            return axis
    return None


def _pitch_label(entity, block, style, target, dist, mode=TTF):
    t = dict(entity["tags"])
    value = target["diameter"]
    derived = endpoint_measurement(entity["tags"],0,style)
    labels = []
    for part in block:
        if part["kind"]=="MTEXT":
            _unique(part,{7})
            labels.append(dict(part["tags"]))
    _unique({"tags":style},{147})
    if (len(labels)!=1 or diameter_text(t.get(1,""))!="%%c<>"
            or derived is None or not abs(derived-value)<=EPS
            or not abs(float(t.get(42,"nan"))-value)<=EPS):
        return False
    label = labels[0]
    settings = dict(style)
    height = float(settings.get(140,"nan"))
    pos = _pt(t,11)
    # GB_FS with the embedded GDT glyph uses a taller line box than digits.
    # Only the measured A3 template offset is qualified for this mode.
    aligned = (abs(height-3.5)<=EPS and abs(float(settings.get(147,"nan"))-1)<=EPS
               and label.get(7)=="GB_FS" and mode in PITCH_OFFSET and abs(dist-PITCH_OFFSET[mode])<=EPS)
    token = re.fullmatch(r"%%c([0-9]+(?:\.[0-9]+)?)",diameter_text(label[1]))
    return bool(token and 3 not in label and abs(float(token[1])-value)<=EPS
                and height>=2.5-EPS and abs(float(label[40])-height)<=EPS
                and _close(pos,_pt(label,10)) and aligned)


def _pitch_value(entity, block, style, axis, target, outer_radius, layers, mode=TTF):
    t = dict(entity["tags"])
    rail = _pt(t,10)[1-axis]
    a,b = _pt(t,13),_pt(t,14)
    pos = _pt(t,11)
    dist = (pos[1-axis]-rail)*(-1 if axis else 1)
    return (abs(_pt(t,10)[axis]-b[axis])<=EPS
            and abs(rail-target["center"][1-axis])>outer_radius+EPS
            and _pitch_label(entity,block,style,target,dist,mode)
            and min(a[axis],b[axis])<=pos[axis]<=max(a[axis],b[axis])
            and _dimension_ink(block,t,layers,axis,a,b))


def _inclined(t,target,k):
    """Identify rotated axes and shifted oblique witnesses on actual antipodes."""
    a,b = _pt(t,13),_pt(t,14)
    diameter = k*target["diameter"]
    mid = [(x+y)/2 for x,y in zip(a,b)]
    if not (_close(mid,target["center"]) and abs(math.dist(a,b)-diameter)<=EPS):
        return False
    return (_pitch_axis(t,target,k) is None or
            abs(sum((v-u)*(p-v) for u,v,p in zip(a,b,_pt(t,10))))>EPS*diameter)


def _oblique_value(entity,block,style,targets,k,mode=TTF):
    """Reconstruct native A3 witness and head geometry from independent DXF evidence."""
    from shapely.geometry import LineString, Point
    t = dict(entity["tags"])
    f = targets["pitch"][0]
    members = targets["member"]
    n = len(members)
    if n not in (4,6,8,10,12) or int(t[70])!=32 or not _inclined(t,f,k):
        return False
    _unique(entity,{52})
    a,b = _pt(t,13),_pt(t,14)
    angle = math.radians(float(t.get(50,0)))
    u,v = math.cos(angle),math.sin(angle)
    length = k*f["diameter"]
    if not _close([b[0]-a[0],b[1]-a[1]],[length*u,length*v]):
        return False
    # Coordinates along and normal to the dimension line, origin at first antipode.
    def local(p):
        dx,dy = p[0]-a[0],p[1]-a[1]
        return [dx*u+dy*v,dy*u-dx*v]
    peak,depth = local(_pt(t,10))
    shift = peak-length
    if abs(depth)<=targets["outer"][0]["diameter"]*k/2+EPS:
        return False
    slope = shift/depth
    tilt = abs(math.degrees(math.atan(slope)))
    primary = n>=8 and abs(tilt-(36 if n==10 else 45))<=EPS
    extra = {6:(55,),10:(54,),12:(58,59,59.5)}.get(n,())
    if not (tilt<=EPS or primary or any(abs(tilt-z)<=EPS for z in extra)):
        return False
    if not 2 <= 2.5*math.hypot(1,slope) <= 5:
        return False
    # Some native exports omit optional code 52. Strokes remain mandatory.
    if 52 in t and not abs(math.remainder(float(t[52])-math.degrees(math.atan2(1,slope)),180))<=EPS:
        return False
    station,offset = local(_pt(t,11))
    if (abs(station-shift-length/2)>EPS
            or not _pitch_label(entity,block,style,f,offset-depth,mode)):
        return False
    tip = depth+math.copysign(2.5,depth)
    lines = [([p,0],[p+tip*slope,tip]) for p in (0,length)]
    lines.append(([shift+3,depth],[peak-3,depth]))
    heads = [(p,p+sign*3) for p,sign in ((shift,1),(peak,-1))]
    for part in block:
        d = dict(part["tags"])
        if part["kind"]=="LINE":
            p,q = [local(_pt(d,i)) for i in (10,11)]
            hits = [pair for pair in lines if any(_close(p,m) and _close(q,o)
                    for m,o in (pair,pair[::-1]))]
            if len(hits)!=1:
                return False
            lines.remove(hits[0])
        elif part["kind"]=="SOLID":
            p,q,t1,t2 = [local(_pt(d,i)) for i in (10,11,12,13)]
            hits = [(x,y) for x,y in heads if _close(t1,[x,depth]) and _close(t2,[x,depth])
                    and _close([p[0],q[0]],[y,y])
                    and _close(sorted([p[1],q[1]]),[depth-.5,depth+.5])]
            if len(hits)!=1:
                return False
            heads.remove(hits[0])
    if lines or heads:
        return False
    # Exact clearance to each hole, independent of the planner's polygonal buffers.
    for target in [*members,*targets.get("center",[])]:
        point = Point(local(target["center"]))
        radius = k*target["diameter"]/2
        for p in (0,length):
            if LineString([(p,0),(p+tip*slope,tip)]).distance(point)<radius+.125+.8:
                return False
    return True



def _assign(dims, targets, scale):
    by_role = {name:[] for name in targets}
    by_role["thickness"] = []
    unknown = []
    for handle,entity in dims.items():
        t = dict(entity["tags"])
        kind = int(t[70]) & 15
        if kind==0:
            if "pitch" in targets and (_pitch_axis(t,targets["pitch"][0],scale) is not None
                    or _inclined(t,targets["pitch"][0],scale)):
                by_role["pitch"].append((handle,targets["pitch"][0]))
            else:
                by_role["thickness"].append((handle,None))
            continue
        if kind!=3:
            unknown.append(handle)
            continue
        a,b = _pt(t,10),_pt(t,15)
        mid = [(x+y)/2 for x,y in zip(a,b)]
        hits = [(key,f) for key,group in targets.items() for f in group
                if math.dist(mid,f["center"])<=EPS and abs(math.dist(a,b)-scale*f["diameter"])<=EPS]
        if len(hits)==1:
            key,feature = hits[0]
            by_role[key].append((handle,feature))
        else:
            unknown.append(handle)
    return by_role,unknown


def _bound_dimensions(dims, norm, styles, owners, layers, issue):
    """Count all references before filtering. Never dereference missing records."""
    refs = Counter(dict(e["tags"]).get(2,"").upper() for e in dims.values())
    bound = {}
    for handle,e in dims.items():
        tags = dict(e["tags"])
        block = tags.get(2)
        style = tags.get(3)
        if not block or not norm.blocks.get(block):
            issue("MISSING_DIMENSION_BLOCK",handle)
            continue
        if not style or style not in styles:
            issue("MISSING_DIMENSION_STYLE",handle)
            continue
        if not native._native(e,norm,styles,owners,refs,layers):
            issue("NATIVE_DIMENSION",handle)
            continue
        bound[handle] = e
    return bound


def inspect(snapshot, views, rows, doc):
    from ocp_core import bounds
    norm = snapshot.normalized.checked()
    require(snapshot.profile.is_default_gb_skill and not snapshot.profile.is_partial
            and not norm.normalized and norm.space_mode=="model_1to1","native gb_skill required")
    require(len(views)==len(rows)==2 and {v["view"] for v in views}=={"front","top"},
            "top and front required")
    src = {k:snapshot.fingerprints[k] for k in ("step","dxf","pdf")}
    body = snapshot.body
    inv = catalog(body,src["step"])
    model = plan(body,inv)
    require(model["flat_audit_supported"],"flat disk or one uniform bolt circle required")
    xyz = bounds(body)
    top = next(v for v in views if v["view"]=="top")
    x,y = top["offset"]
    k = top["scale"]
    def project(p):
        return [x+p[0]*k,y+p[1]*k]
    intent = dict(origin=project(xyz[:2]),upper=project(xyz[3:5]),scale_denom=1/k)
    # The HLR tessellation need not contain all four circle extrema.
    # Recompute the footprint, keeping the analytic frame for dimension datums.
    from visible_edges import projection
    from shapely.ops import unary_union
    projected = {v["view"]:unary_union(projection(body,v["offset"],v["scale"],
                 normal=(0,0,1) if v["view"]=="top" else (0,-1,0),right=(1,0,0))).bounds
                 for v in views}
    frames = _frames(intent,"top",views,rows,src,xyz,projected=projected)
    front = frames["front"]
    require(abs(front[0]-frames["top"][0])<=EPS and front[1]>frames["top"][3]+EPS
            and all(abs(v["scale"]-k)<=1e-9 for v in views),"aligned equal scales required")
    targets = _targets(model,{b["id"]:b for b in inv["bores"]},project)
    thickness = model["thickness_mm"]
    require(all(abs(v-round(v,2))<=EPS for v in [thickness]+[g[0]["diameter"] for g in targets.values()]),
            "two decimal nominal required")
    issues, evidence = [],{}
    def issue(rule, detail):
        issues.append(dict(rule=rule,detail=str(detail)))
    # HLR alone cannot establish native circle identity or detect duplicates.
    circles = []
    for e in norm.entities:
        if e["kind"]=="CIRCLE" and dict(e["tags"]).get(8)=="01_粗实线_轮廓":
            _unique(e,{5,8,10,20,30,40,60,67,210,220,230})
            circles.append(dict(e["tags"]))
    for role,group in targets.items():
        if role=="pitch":
            continue
        for feature in group:
            hits = [t for t in circles if math.dist(_pt(t,10),feature["center"])<=EPS
                    and abs(float(t[40])-k*feature["diameter"]/2)<=EPS]
            if (len(hits)!=1 or not _visible(hits[0],snapshot.layers)
                    or not abs(float(hits[0].get(30,0)))<=EPS):
                issue("CIRCLE_MEMBER",feature["id"])
    styles,owners = native.dimension_tables(norm)
    dims,profile = {},[]
    for e in norm.entities:
        t = dict(e["tags"])
        if e["kind"]=="DIMENSION":
            require(t.get(5) and t[5] not in dims,"duplicate dimension handle")
            dims[t[5]]=e
        elif e["kind"]=="INSERT":
            issue("INSERT",t.get(5))
        elif e["kind"] in ("LINE","LWPOLYLINE") and t.get(8)=="01_粗实线_轮廓":
            if all(front[1]-EPS<=float(v)<=front[3]+EPS for code,v in e["tags"] if code in (20,21)):
                profile.append(e)
    if any(sum(k == 330 for k,v in e["tags"]) > 1 for e in dims.values()):
        from native_association import graph
        from _common import sha
        path = snapshot.sources["dxf"]
        require(sha(path) == src["dxf"], "changed association source")
        dims = graph(path, dims)
        require(sha(path) == src["dxf"], "changed association source")
    dims = _bound_dimensions(dims,norm,styles,owners,snapshot.layers,issue)
    assigned,unknown = _assign(dims,targets,k)
    if unknown:
        issue("UNASSIGNED",unknown)
    for role,hits in assigned.items():
        if len(hits)!=1:
            issue("MISSING" if not hits else "DUPLICATE",role)
    triangles,lines = native.dd.graphic(snapshot.sources["pdf"],doc)
    if len(assigned["thickness"])==1:
        handle = assigned["thickness"][0][0]
        t = dict(dims[handle]["tags"])
        evidence["thickness"] = dict(handle=handle,value_mm=thickness,members=[model["id"]])
        for err in native._thickness(front,thickness,dims[handle],norm,profile,src):
            issue(err,handle)
        if not native._printed(norm.blocks[t[2]],triangles,lines):
            issue("THICKNESS_PRINT",handle)
    pitch = None
    if "pitch" in targets:
        p = targets["pitch"][0]
        radius = k*p["diameter"]/2
        pitch = _pitch_circle(norm.entities,snapshot.layers,p["center"],radius)
        if not pitch or not _pitch_print(doc,p["center"],radius):
            issue("PITCH_CIRCLE",p["id"])
    direct = None
    from round_print import glyph, template_profile
    mode = template_profile(norm)
    if mode is None:
        issue("ROUND_FONT","GB_FS")
    else:
        from lettering_check import inspect as inspect_fonts
        binding = inspect_fonts(norm,{"font_profile":mode})
        for rule,detail in binding["issues"]:
            issue(rule,detail)
    verified = set()
    if all(len(assigned[key])==1 for key in targets):
        expected = []
        direct_keys = []
        for key,group in targets.items():
            handle,f = assigned[key][0]
            evidence[key] = dict(handle=handle,anchor=f["id"],value_mm=f["diameter"],
                                 members=[m["id"] for m in group])
            entity = dims[handle]
            t = dict(entity["tags"])
            if glyph(entity,norm.blocks[t[2]],doc,mode):
                verified.add(handle)
            else:
                issue("DIAMETER_GLYPH",handle)
            if key=="pitch" and int(t[70]) & 15 == 0:
                axis = _pitch_axis(t,f,k)
                block = norm.blocks[t[2]]
                inclined = _inclined(t,f,k)
                if inclined:
                    if not _oblique_value(entity,block,styles[t[3]],targets,k,mode):
                        issue("PITCH_OBLIQUE",handle)
                elif not _pitch_value(entity,block,styles[t[3]],axis,f,k*model["outer_mm"]/2,snapshot.layers,mode):
                    issue("PITCH_LINEAR",handle)
                if not native._printed(block,triangles,lines):
                    issue("PITCH_PRINT",handle)
                from pitch_marks import check_marks
                for rule in check_marks(snapshot,doc,entity,block,targets["member"],k):
                    issue(rule,handle)
                evidence[key]["mode"] = "ROUTED_DIAMETER" if inclined else "EXTERNAL_DIAMETER"
                continue
            direct_keys.append(key)
            expected.append([*f["center"],f["diameter"]]+([len(group)] if len(group)>1 else []))
        direct = native.dd._check(snapshot.sources["dxf"],expected,scale=k,profile=snapshot.profile,
                                  normalized=norm,pdf_document=doc,pitch=pitch)
        if direct["status"]!="PASS_DIRECT":
            issue("DIRECT_DIAMETERS",direct["unmatched"])
        for key,proof in zip(direct_keys,direct["checks"],strict=True):
            group = targets[key]
            handle,f = assigned[key][0]
            single = dict(status=direct["status"],checks=[proof],unmatched=direct["unmatched"])
            errors,_ = native._diameter(snapshot,doc,dims[handle],group,f["diameter"],k,styles,
                                        direct=single,gdt=handle in verified and mode==TTF,
                                        shx=handle in verified and mode==SHX)
            for err in errors:
                issue(err,key)
    return dict(scope="FLAT_DISK_NOMINAL",font_profile=mode,model=model,dimensions=evidence,direct=direct,issues=issues,
                status="REVIEW" if issues else "CLEAR_SCOPED")
