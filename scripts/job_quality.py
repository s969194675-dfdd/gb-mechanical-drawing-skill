"""Read actual dimension blocks against a freshly computed plate layout."""
import math

from _common import require
from plate_intent import EPS, _pt
from round_layout import GAP


def opposite(lines,center,axis,rail,offset=0.):
    """Find the one native extension from this bore to beyond its rail."""
    side = 1-axis
    sign = 1 if rail>center[side] else -1
    target = list(center)
    target[side] = rail+sign*2.5
    start = list(center)
    start[side] += sign*offset
    hits = [(a,b) for segment in lines for a,b in (segment,segment[::-1])
            if math.dist(a,start)<=EPS and math.dist(b,target)<=EPS]
    require(len(hits)==1,"WITNESS_SPAN")
    return sign


def joints(positions,lines,features):
    points = [h["center"] for h in features]
    if len(points)!=4:
        return []
    shared = []
    for axis,name in enumerate("XY"):
        if max(q[1-axis] for q in points)-min(q[1-axis] for q in points)>EPS:
            continue
        reach = features[0]["radius"]+3 if len({h["radius"] for h in features})==1 else 0.
        for index,edge,step in ((0,"low","step1"),(-1,"high","step2")):
            center = sorted(points,key=lambda p:p[axis])[index]
            keys = [name+"."+edge,name+"."+step]
            signs = []
            for k,offset in zip(keys,(0.,reach)):
                p = positions[k]
                require(abs(p.get("witness_offset",0.)-offset)<=EPS,"WITNESS_OFFSET")
                rail = p["loc"][1-axis]
                signs.append(opposite(lines[k],center,axis,rail,offset))
                if reach and offset:
                    other = sorted(points,key=lambda q:q[axis])[1 if index==0 else -2]
                    opposite(lines[k],other,axis,rail,offset)
            require(signs[0]!=signs[1],"WITNESS_SIDE")
            shared.append(dict(center=center,roles=keys,pitch_offset_mm=reach))
    return shared


def plate(plan,norm,handles,features,origin):
    from shapely.geometry import LineString,Point,Polygon,box
    from shapely.ops import unary_union
    placements = plan["layout"]["placements"]
    entities = {dict(e["tags"])[5]:dict(e["tags"]) for e in norm.entities
                if e["kind"]=="DIMENSION"}
    lines,labels = {},{}
    for role,p in placements.items():
        t = entities[handles[role]]
        block = norm.blocks[t[2]]
        lines[role] = [(_pt(q,10),_pt(q,11)) for e in block if e["kind"]=="LINE"
                       for q in [dict(e["tags"])]]
        text, = [dict(e["tags"]) for e in block if e["kind"]=="MTEXT"]
        labels[role] = Polygon(p["envelope"])
        require(labels[role].buffer(EPS).covers(Point(_pt(text,10))),"TEXT_ENVELOPE "+role)
        if "radius" not in p:
            side = 1-int(p["vertical"])
            require(abs(_pt(t,10)[side]-p["loc"][side])<=EPS,"RAIL_POSITION "+role)
            for key,code in (("a",13),("b",14)):
                require(math.dist(_pt(t,code),p[key])<=EPS,"WITNESS_ORIGIN "+role)
        else:
            direction = math.radians(p["angle"])
            end = [a+(p["radius"]+p["leader"])*b for a,b in
                   zip(p["center"],(math.cos(direction),math.sin(direction)))]
            require(math.dist(_pt(t,11),end)<=EPS,"LEADER_POSITION "+role)
    result = dict(opposite_witnesses=joints(placements,lines,features),
                  anchors_checked=len(labels),outside=[],warnings=[])
    for name,p in placements.items():
        if not p.get("outside"):
            continue
        x,y = origin
        panel = box(x,y,x+placements["X.size"]["value_mm"],y+placements["Y.size"]["value_mm"])
        ink = unary_union([LineString(pair) for pair in lines[name]]).buffer(.52)
        mark = ink.union(labels[name])
        gaps = [labels[name].distance(panel)-.25]
        for role,segments in lines.items():
            if role!=name:
                gaps.append(mark.distance(labels[role]))
                gaps.extend(mark.distance(LineString(seg))-.6 for seg in segments)
        for hole in features:
            center = hole["center"]
            outline = labels[name] if math.dist(p["center"],center)<=EPS else mark
            gaps.append(outline.distance(Point(center))-hole["radius"]-3-.125)
        require(min(gaps)>=GAP,"EXTERNAL_CLEARANCE")
        result["outside"].append(dict(role=name,block_gap_mm=round(min(gaps),6)))
    return result


def visible_breaks(pdf,positions):
    """Require visible paper on each pitch-facing half axis, even under other ink."""
    import fitz
    from plate_axes import _AxisInk
    counts = {}
    with fitz.open(pdf) as doc:
        ink = _AxisInk(doc[0])
        for name,p in positions.items():
            if "witness_offset" not in p:
                continue
            side = 1-int(p["vertical"])
            counts[name] = []
            for key in ("a","b"):
                point = list(p[key])
                start = point[side]
                sign = 1 if p["loc"][side]>start else -1
                consecutive = best = 0
                # Keep at least three adjacent clear samples 0.1 mm apart.
                for i in range(1,int(p["witness_offset"]*10)):
                    point[side] = start+sign*i/10
                    consecutive = consecutive+1 if ink.gap(point) else 0
                    best = max(best,consecutive)
                require(best>=3,"AXIS_MASKED "+name)
                counts[name].append(best)
    return counts


def round_warnings(features):
    """Cardinal bolt holes have a tangent pitch arc alongside one local axis."""
    x,y = features[0]["center"]
    return [dict(reason="PITCH_TANGENCY",center=h["center"]) for h in features[1:]
            if min(abs(h["center"][0]-x),abs(h["center"][1]-y))<=EPS]
