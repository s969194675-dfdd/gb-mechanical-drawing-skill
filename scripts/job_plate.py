"""Bounded top/front through-plate authoring. Never consume a stored drawing plan."""
import math

from _common import require, sha
from drafting_canvas import RecordingCanvas
from plate_intent import _from_model
from round_layout import GAP, TITLE, FRAME, _diameter, _linear


def layout(face, front):
    from shapely.geometry import box, LineString, Point
    from shapely.ops import unary_union
    from plate_layout import plan
    x,y = face["origin"]
    u,v = face["upper"]
    panel,edge = box(x,y,u,v),box(*front)
    frame = box(*FRAME).buffer(-GAP)
    title = box(*TITLE)
    if any(not frame.covers(obj) or obj.distance(title)<GAP for obj in (panel,edge.buffer(3))):
        return dict(status="NO_LAYOUT")
    # Size the rails for both supported fonts. Reserve the complete projected axes.
    lines = plan(face,FRAME,[TITLE,edge.buffer(3).bounds],
                 measure=lambda text,h:(len(text)*h,5.))
    if lines["status"]!="OK":
        return dict(status=lines["status"])
    dims = {}
    marks = []
    anchors = []
    for req,p in zip(lines["requests"],lines["placements"],strict=True):
        label = box(*p["text_box"])
        ink = unary_union([LineString([(a,b),(c,d)]).buffer(.6)
                           for a,b,c,d in p["segments"]])
        marks.append(ink.union(label))
        anchors.append([req["a"],req["b"]])
        vertical = req["vertical"]
        idx = int(vertical)
        dims[req["id"]] = dict(a=req["a"],b=req["b"],loc=p["loc"],vertical=vertical,
            value_mm=abs(req["a"][idx]-req["b"][idx]),override=None,
            envelope=list(label.exterior.coords)[:-1])
    occupied = unary_union(marks+[title])
    lo,hi = front[1],front[3]
    gauge = dict(id="plate",diameter=hi-lo)
    for spec,ink,label in _linear("thickness",gauge,(u,lo),(u,hi),(u+16,hi),True):
        mark = ink.union(label)
        if (not frame.covers(mark) or mark.distance(occupied)<GAP or
                label.distance(edge)<GAP or mark.distance(panel)<GAP):
            continue
        spec["envelope"] = list(label.exterior.coords)[:-1]
        dims["thickness"] = spec
        thickness_mark = mark
    if "thickness" not in dims:
        return dict(status="NO_LAYOUT")
    # A diagonal leader inside the face keeps the outer chains unobstructed.
    holes = face["features"]
    safe = panel.buffer(-GAP-.25)
    # On a dense grid route a single direct diameter through the free
    # bottom or left corridor. Its full text must clear the part outline.
    border = box(*FRAME).buffer(-GAP-.25)
    reserved = unary_union([occupied,edge.buffer(3),thickness_mark,
                            box(20,148,30,149),box(209.5,0,210.5,10)])
    series = len(holes)==4 and any(len({q["center"][i] for q in holes})==1 for i in (0,1))
    if series and len({q["radius"] for q in holes})==1:
        # Keep the true dimension origins. Only the printed inner pitch
        # witnesses start at the end of the corresponding centre marks.
        for key,p in dims.items():
            if key.endswith((".step1",".step2")):
                p["witness_offset"] = holes[0]["radius"]+3
    def outside(group):
        for axis,angles in ((1,(-60,-65,-70,-110,-115,-120)),
                            (0,(150,155,160,200,205,210))):
            outer = min(q["center"][axis] for q in holes)
            for hole in group:
                xy = hole["center"]
                if xy[axis]!=outer or any(any(math.dist(p,xy)<1e-5 for p in ends)
                                           for ends in anchors):
                    continue
                f = dict(id=hole["id"],center=xy,diameter=hole["radius"]*2)
                for angle in angles:
                    for length in (34,38,42,46,50):
                        spec,ink,label = _diameter("member",f,1,angle,length,count=len(group))
                        if label.distance(panel)<GAP+.25:
                            continue
                        shape = ink.union(label)
                        if not border.covers(shape) or shape.distance(reserved)<GAP:
                            continue
                        gap = min(label.distance(panel)-.25,shape.distance(reserved),
                                  shape.distance(box(*FRAME).boundary)-.25)
                        for q in holes:
                            obj = label if q is hole else shape
                            gap = min(gap,obj.distance(Point(q["center"]))-q["radius"]-3-.125)
                        if gap>=GAP:
                            spec.update(envelope=list(label.exterior.coords)[:-1],outside=True)
                            yield spec,shape,gap

    def choices(group,angles=(35,25,45,145,155,135,215,325),lengths=(22,26,18)):
        for hole in group:
            f = dict(id=hole["id"],center=hole["center"],diameter=hole["radius"]*2)
            for length in lengths:
                for angle in angles:
                    spec,ink,label = _diameter("member",f,1,angle,length,len(group))
                    mark = ink.union(label)
                    # Only the defining hole centre may be shared with a location
                    # dimension. A different witness must stay clear of the chord.
                    own = Point(f["center"]).buffer(hole["radius"])
                    if (not safe.covers(mark) or label.distance(occupied)<GAP
                            or any((ink.difference(own) if any(math.dist(f["center"],p)<1e-5
                                       for p in ends) else ink).distance(m)<GAP
                                   for m,ends in zip(marks,anchors,strict=True))):
                        continue
                    if any((label if q is hole else mark).distance(Point(q["center"])) <
                           q["radius"]+3+GAP+.125 for q in holes):
                        continue
                    spec["envelope"] = list(label.exterior.coords)[:-1]
                    yield spec,mark

    groups = [[h for h in holes if h["radius"]==r] for r in sorted({h["radius"] for h in holes})]
    if any(".step" in role for role in dims):
        from shapely.geometry import Polygon

        def ranked(options):
            for spec,mark in options:
                label = Polygon(spec["envelope"])
                gaps = [label.distance(occupied),mark.distance(panel.boundary)-.25]
                for q in holes:
                    shape = label if q["id"]==spec["anchor"] else mark
                    gaps.append(shape.distance(Point(q["center"]))-q["radius"]-3-.125)
                yield spec,mark,min(gaps)

        pool = [list(ranked(choices(group))) for group in groups]
        if series:
            # A narrow row needs the transverse directions of a column.
            for i,group in enumerate(groups):
                if not pool[i]:
                    pool[i] = list(ranked(choices(group,(55,60,65,70,110,115,120,125,
                                                         20,25,30,150,155,160,330,335,340),
                                                   range(22,29))))
        if len(groups)==1 and not pool[0]:
            pool[0] = list(outside(groups[0]))
        if not all(pool):
            return dict(status="NO_LAYOUT")
        def legal():
            for first,ink,gap in pool[0]:
                if len(pool)==1:
                    yield [first],gap
                else:
                    for second,other,clearance in pool[1]:
                        space = ink.distance(other)
                        if space>=GAP:
                            yield [first,second],min(gap,clearance,space)
        return best_labels(dims,legal())
    for first,ink in choices(groups[0]):
        if len(groups)==1:
            dims["member"] = first
            return dict(status="OK",scale=1,placements=dims)
        for second,other in choices(groups[1]):
            if ink.distance(other)>=GAP:
                dims.update({"member":first,"member.2":second})
                return dict(status="OK",scale=1,placements=dims)
    return dict(status="NO_LAYOUT")


def best_labels(dims,options):
    """Rank only feasible sets. Preserve clearance before trading leader length."""
    best = initial = None
    count = 0
    for specs,gap in options:
        count += 1
        rank = (round(gap,6),-sum(p["leader"] for p in specs))
        if initial is None:
            initial = rank
        if best is None or rank>best[0]:
            best = rank,specs
    if best is None:
        return dict(status="NO_LAYOUT")
    rank,specs = best
    placed = dict(dims)
    placed.update(zip(("member","member.2"),specs))
    return dict(status="OK",scale=1,placements=placed,score=dict(feasible=count,
                initial_gap_mm=initial[0],gap_mm=rank[0],leader_mm=-rank[1],
                initial_leader_mm=-initial[1]))


def plot_error(dims,dx=0.,dy=0.):
    """600 dpi A3 device model, used only for placement. PDF remains authoritative."""
    def offset(v,span):
        dots = math.floor(span*600/25.4)
        return v-math.floor(round(v*dots/span,8))*25.4/600
    def error(x,y):
        return math.hypot(offset(x+dx,420),offset(y+dy,297))
    worst = 0.
    for p in dims.values():
        if "radius" in p:
            continue
        vertical = p["vertical"]
        axis = int(vertical)
        rail = p["loc"][1-axis]
        for sign,end in ((1,p["a"]),(-1,p["b"])):
            point = end[axis]
            extra = 2.5 if rail>end[1-axis] else -2.5
            worst = max(worst,error(*end))
            for a,b in ((point,rail+extra),(point,rail),(point+3*sign,rail),
                        (point+3*sign,rail-.5),(point+3*sign,rail+.5)):
                worst = max(worst,error(b,a) if vertical else error(a,b))
    return worst


def refine(dims):
    from dimension_print import PLOT
    if plot_error(dims)<=PLOT-.0001:
        return None
    trials = [(plot_error(dims,i/100,j/100),i,j)
              for i in range(-4,5) for j in range(-4,5)]
    _,i,j = min(trials)
    return i/100,j/100


def compile_plate(job,src,checks):
    from step_views import extract
    from plate_probe import probe
    sig = sha(src)
    model = extract(src,grouped=True)
    require(model["axis"]=="Z" and model["kind"]=="plate","OUTSIDE_PLATE")
    ox,oy,oz = model["bounds"][:3]
    w,h,t = model["size"]
    require(all(abs(q-round(q,2))<1e-6 for q in [t]+[2*r for a,b,r in model["holes"]]),
            "plate requires two-decimal sizes")
    attempts = []
    result = dict(protocol="through-plate-1",job=job,source_sha256=sig,template="plate",
                  attempts=attempts,native="UNVERIFIED",delivery="UNVERIFIED",
                  required_checks={k:"UNVERIFIED" for k in checks})
    matrix = max(len({q[i] for q in model["holes"]}) for i in (0,1))>2
    poses = [(100,95,False),(75,80,False),(60,55,False)]
    if matrix:
        poses.extend([(75,74,False),(48,65,False)])
    while poses:
        x,y,adjusted = poses.pop(0)
        face = _from_model(model,(x,y),1)
        lo = y+h+44
        hi = lo+t
        front = [x,lo,x+w,hi]
        c = RecordingCanvas("A3",False)
        d = job["drawing"]
        c.draw_frame_and_titleblock(d["name"],d["number"],"","1:1")
        count = len(c.operations)
        c.rect(x,y,x+w,y+h)
        c.rect(*front)
        holes = face["features"]
        c.grouped_plate_projection(holes,lo,hi)
        views = [dict(view="top",offset=[x-ox,y-oy],scale=1),
                 dict(view="front",offset=[x-ox,lo-oz],scale=1)]
        trial = layout(face,front)
        attempts.append(dict(views=views,status=trial["status"]))
        if trial["status"]!="OK":
            continue
        if matrix and not adjusted:
            shift = refine(trial["placements"])
            if shift:
                attempts[-1].update(status="RETRY",reason="PLOT_GRID",shift_mm=list(shift))
                poses.insert(0,(x+shift[0],y+shift[1],True))
                continue
        from drawing_job import clear_marks
        if not clear_marks(dict(views=c.operations[count:])):
            attempts[-1].update(status="NO_LAYOUT",reason="CENTRING_MARK")
            continue
        result.update(layout=trial,views=views,
                      recording=dict(border=c.operations[:count],views=c.operations[count:]))
        proof = probe(src,result)
        result.update(section_probe=proof,planning="REVIEW" if proof["issues"] else "READY")
        break
    else:
        result.update(planning="LIMIT" if any(a["status"] in ("BUDGET","LIMIT") for a in attempts)
                      else "NO_LAYOUT",reason="BOUNDED_PLATE_SEARCH")
    require(sha(src)==sig==model["sha256"],"SOURCE_CHANGED")
    return result
