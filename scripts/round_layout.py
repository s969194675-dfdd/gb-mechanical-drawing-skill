"""Joint placement for the native A3 two-view disk template, in paper mm."""
import math
from functools import lru_cache
from pathlib import Path

from shapely.geometry import LineString, Point, Polygon, box
from shapely.ops import unary_union

from _common import finite, require, sha
from dimension_layout import _box, _seq
from plate_intent import EPS
from sheet_solver import _search

FRAME = (25,5,415,292)
TITLE = (235,5,415,61)
GAP = .8


def _span(number):
    return f"{number:.2f}".rstrip("0").rstrip(".")


def _linear(role, f, a, b, loc, vertical):
    axis = int(vertical)
    side = 1-axis
    rail = loc[side]
    sign = 1 if rail>a[side] else -1
    def point(x, y):
        return (y,x) if vertical else (x,y)
    low,high = a[axis],b[axis]
    mid = (low+high)/2
    pitch = role=="pitch"
    width = 3.5*len(_span(f["diameter"]))+(6 if pitch else 0)
    if high-low < width+6:
        return
    segments = [LineString([p,point(p[axis],rail+sign*2.5)]) for p in (a,b)]
    line = LineString([point(low,rail),point(high,rail)])
    # The two 0.25 mm witness lines carry no arrowheads.
    ink = unary_union(segments).buffer(.125).union(line.buffer(.52))
    # Include the mixed GDT / FangSong print box and the rail-side margin.
    near,far = (-.25,7.5) if pitch else (0,7)
    text = box(*point(mid-width/2,rail+(-far if vertical else near)),
               *point(mid+width/2,rail+(-near if vertical else far)))
    yield (dict(anchor=f["id"],value_mm=f["diameter"],a=a,b=b,loc=loc,
                vertical=vertical,override="%%c<>" if pitch else None),
           ink,text)


def _label_width(diameter, prefix):
    return 4+3.5*len(prefix+_span(diameter))


def _diameter(role, f, k, angle, length, count):
    x,y = f["center"]
    radius = f["diameter"]*k/2
    prefix = f"{count}×" if count>1 else ""
    width = _label_width(f["diameter"],prefix)
    theta = math.radians(angle)
    u,v = math.cos(theta),math.sin(theta)
    def point(along, across=0):
        return (x+along*u-across*v,y+along*v+across*u)
    # Bracket both automatic and explicitly extended native leader positions.
    end = radius+length
    near = end-width/2-1
    far = end+width/2+7
    # Reserve the mixed-font printed quantity, symbol and number as one run.
    half = 7.5 if role=="member" else 6
    text = Polygon([point(t,s) for t,s in ((near,-half),(far,-half),(far,half),(near,half))])
    rail = LineString([point(-radius-6),point(far)]).buffer(.52)
    return (dict(anchor=f["id"],value_mm=f["diameter"],center=[x,y],radius=radius,
                 angle=angle,leader=length,override=prefix+"<>" if prefix else None),
            rail,text)


def _choices(role, group, center, radius, front, k):
    x,y = center
    f = group[0]
    if role=="thickness":
        left,bottom,right,top = front
        for offset in (16,24,32):
            for side,sign in ((right,1),(left,-1)):
                yield from _linear(role,f,(side,bottom),(side,top),(side+sign*offset,top),True)
    elif role=="pitch":
        d = f["diameter"]*k/2
        for offset in (15,23,31):
            for sign in (-1,1):
                yield from _linear(role,f,(x-d,y),(x+d,y),(x,y+sign*(radius+offset)),False)
                yield from _linear(role,f,(x,y-d),(x,y+d),(x-sign*(radius+offset),y),True)
    elif role=="member":
        for tilt in (-15,15,0,-30,30):
            for member in group:
                u,v = member["center"]
                angle = math.degrees(math.atan2(v-y,u-x))+tilt
                if abs(math.remainder(angle,90))<10:
                    continue
                reach = (radius-math.hypot(u-x,v-y))/math.cos(math.radians(tilt))
                extra = 15
                if len(group) in (10,12):
                    width = _label_width(member["diameter"],f"{len(group)}×")
                    # Include half the label, inset, axis overshoot, gap and reserve.
                    extra = max(extra,width/2+1+3+GAP+1)
                length = reach-member["diameter"]*k/2+extra
                yield _diameter(role,member,k,angle,length,len(group))
    else:
        angles = [110,70,155,25,120,60,140,40,100,80,165,15,130,50,150,30]
        if role=="center":
            angles = angles[1:]+angles[:1]
        for extra in (0,8):
            for flip in (0,180):
                for angle in angles:
                    length = (15 if role=="outer" else 10)+extra
                    yield _diameter(role,f,k,flip+angle,length,1)


def _layout(groups, front, k, obstacles, budget, *, joint=False):
    require(type(budget) is int and budget>0,"positive integer budget required")
    frame = box(*FRAME).buffer(-GAP)
    reserved = unary_union([box(*TITLE)]+[box(*_box(o,"keepout")) for o in _seq(obstacles,"keepouts")])
    outer = groups["outer"][0]
    center = outer["center"]
    x,y = center
    radius = k*outer["diameter"]/2
    disk = Point(center).buffer(radius+3, quad_segs=64)
    edge = box(*front)
    axes = [LineString([(x-radius-3,y),(x+radius+3,y)]),
            LineString([(x,y-radius-3),(x,y+radius+3)])]
    holes = {f["id"]:(Point(f["center"]),k*f["diameter"]/2)
             for f in groups.get("member",())}
    # Full centre marks, including their 3 mm extensions. Do not route
    # through the unprinted portion of a dash pattern.
    cross = unary_union([LineString([(p.x-a*(u+3),p.y-b*(u+3)),
                                     (p.x+a*(u+3),p.y+b*(u+3))])
                         for p,u in holes.values() for a,b in ((1,0),(0,1))])
    # Only concentric contour chords may meet; a pitch diameter is external.
    domain = {}
    available = all(frame.covers(shape) and shape.distance(reserved)>=GAP
                    for shape in (disk,edge.buffer(3)))
    for role,group in groups.items():
        candidates = domain[role] = []
        if not available:
            continue
        def routes():
            yield from _choices(role,group,center,radius,front,k)
            if role=="pitch" and (joint or not candidates) and "member" in groups:
                from oblique_pitch import choices
                yield from choices(groups,center,radius,k)
                if joint or not candidates:
                    yield from choices(groups,center,radius,k,alternate=True)
        for spec,rail,text in routes():
            if role=="pitch" and holes and rail.distance(cross)<GAP+.125:
                continue
            mark = rail.union(text)
            if not frame.covers(mark) or mark.distance(reserved)<GAP:
                continue
            if role!="thickness" and mark.distance(edge)<GAP+3:
                continue
            if role!="center" and text.distance(disk)<GAP:
                continue
            if role=="center":
                limit = groups.get("pitch",groups["outer"])[0]["diameter"]*k/2
                if text.distance(Point(center)) < spec["radius"]+GAP:
                    continue
                if not Point(center).buffer(limit-GAP).covers(text) or any(
                        text.distance(line)<GAP for line in axes):
                    continue
            if role=="thickness" and (text.distance(edge)<GAP or mark.distance(disk)<GAP):
                continue
            if role in ("member","pitch") and "center" in groups:
                hub = groups["center"][0]["diameter"]*k/2
                if rail.distance(Point(center)) < hub+GAP:
                    continue
            if any(key!=spec["anchor"] and mark.distance(point)<hole_radius+GAP
                   for key,(point,hole_radius) in holes.items()):
                continue
            spec["envelope"] = list(text.exterior.coords)[:-1]
            candidates.append((spec,rail,text))
    @lru_cache(maxsize=32768)
    def conflicts(a,i,b,j):
        p,r,t = domain[a][i]
        q,s,u = domain[b][j]
        if min(t.distance(u),t.distance(s),u.distance(r))<GAP:
            return True
        if {a,b}=={"outer","center"}:
            return abs(math.remainder(p["angle"]-q["angle"],180))<20
        return r.distance(s)<GAP
    sizes = {role:len(rows) for role,rows in domain.items()}
    result = _search({key:range(n) for key,n in sizes.items()},conflicts,budget)
    result["candidates"] = sizes
    result["placements"] = {key:domain[key][idx][0] for key,idx in result.pop("chosen").items()}
    return result


def _author_targets(model, bores, project):
    """Use actual member positions. Never import the review target builder."""
    center = project(model["center_mm"])
    def circle(row):
        return dict(id=row["id"], diameter=row["stages"][0]["diameter_mm"],
                    center=project(row["offset_mm"]))
    groups = {"outer": [dict(id=model["id"], diameter=model["outer_mm"], center=center)]}
    if model["center_bore"]:
        groups["center"] = [circle(model["center_bore"])]
    if model["patterns"]:
        ring, = model["patterns"]
        groups["pitch"] = [dict(id=ring["id"], diameter=ring["pitch_diameter_mm"], center=center)]
        groups["member"] = [circle(bores[key]) for key in ring["members"]]
    return groups


def plan(step, views, obstacles, *, budget=20000):
    """Dry run; validate the STEP and both projection frames before searching."""
    import ocp_core as oc
    import round_intent
    from feature_catalog import catalog
    step = Path(step)
    source = sha(step)
    body = oc.shape(step)
    require(source==sha(step),"STEP changed during import")
    inv = catalog(body,source)
    model = round_intent.plan(body,inv)
    require(model["flat_audit_supported"],"unsupported disk")
    return _from_snapshot(model, inv, views, obstacles, budget)


def _from_snapshot(model, inv, views, obstacles, budget, *, joint=False):
    """Private, in-memory analysis only. Caller pins STEP before and after planning."""
    source = model["source_sha256"]
    require(source == inv["source_sha256"] and model["flat_audit_supported"], "invalid snapshot")
    frames = {}
    for view in _seq(views,"views",2):
        require(isinstance(view,dict) and set(view)=={"view","offset","scale"},"invalid view")
        x,y = (finite(v) for v in _seq(view["offset"],"offset",2))
        frames[view["view"]] = (x,y,finite(view["scale"]))
    require(set(frames)=={"top","front"},"need top and front")
    x,y,k = frames["top"]
    u,v,other = frames["front"]
    require(k>0 and other==k and abs(x-u)<=EPS,"need aligned equal scales")
    low,high = model["profile"][0]["low_mm"],model["profile"][0]["high_mm"]
    def project(p):
        return [x+p[0]*k,y+p[1]*k]
    groups = _author_targets(model,{b["id"]:b for b in inv["bores"]},project)
    cx,cy = groups["outer"][0]["center"]
    radius = model["outer_mm"]*k/2
    front = [cx-radius,v+low*k,cx+radius,v+high*k]
    require(front[1]>cy+radius+6,"edge view must be above disk")
    groups["thickness"] = [dict(id=model["id"],diameter=model["thickness_mm"])]
    require(all(abs(g[0]["diameter"]-round(g[0]["diameter"],2))<=EPS for g in groups.values()),
            "two decimal nominal required")
    result = _layout(groups,front,k,obstacles,budget,joint=joint)
    result.update(source_sha256=source,scale=k)
    return result


def place(draw, step, views, obstacles, *, budget=20000):
    """Search first. Discard the working document on any native emission error."""
    from drawing_fonts import BUILTINS, verify_document
    require(draw.paper=="A3" and draw.font_profile in BUILTINS,"A3 built-in lettering required")
    zones = list(_seq(obstacles,"keepouts"))+list(getattr(draw,"_section_keepouts",()))
    result = plan(step,views,zones,budget=budget)
    if result["status"]!="OK":
        return result
    require(sha(step)==result["source_sha256"],"STEP changed after planning")
    return _emit(draw, result)


def _emit(draw, result, *, order=("outer","center","member","thickness","pitch")):
    """Consume only an internally solved layout on a fresh native document."""
    from drawing_fonts import BUILTINS, verify_document
    require(draw.paper == "A3" and draw.font_profile in BUILTINS and result["status"]=="OK",
            "invalid round emission")
    require(not draw.font_roles and draw.lettering == BUILTINS[draw.font_profile]
            and draw.dim_txt==3.5 and abs(draw.doc.GetVariable("DIMGAP")-1)<1e-6,
            "round sheet requires a single built-in profile")
    verify_document(draw)
    result["font_profile"] = draw.font_profile
    if "witness" in result["placements"].get("pitch",{}):
        from oblique_pitch import preflight
        preflight(draw)
    scale = 1/result["scale"]
    # Keep the external pitch diameter last.
    for key in order:
        p = result["placements"].get(key)
        if p is None:
            continue
        if "witness" in p:
            from oblique_pitch import emit
            dim = emit(draw,p,scale)
        elif "radius" in p:
            dim = draw.dim_diametric(p["center"],p["radius"],p["angle"],p["leader"],scale,p["override"])
        else:
            dim = draw.dim_linear(p["a"],p["b"],p["loc"],scale,vertical=p["vertical"],
                                  text_override=p["override"])
        if "witness_offset" in p:
            dim.ExtensionLineOffset = p["witness_offset"]
            dim.Update()
            require(abs(float(dim.ExtensionLineOffset)-p["witness_offset"])<EPS,
                    "witness offset unavailable")
        p["handle"] = str(dim.Handle)
    return result
