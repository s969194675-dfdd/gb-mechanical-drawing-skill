"""Local bolt-hole cross marks versus native external pitch dimensions."""
from shapely.geometry import LineString

from plate_axes import printed_axes
from plate_binding import CENTER
from plate_intent import EPS, _close, _pt, _unique, _visible


def _thin(entity, layers, center):
    _unique(entity,{5,6,8,10,20,30,11,21,31,48,60,62,67,210,220,230,370,420,440})
    t = dict(entity["tags"])
    layer = layers.get(t.get(8),{})
    weight = int(t.get(370,-1))
    style = t.get(6,"BYLAYER").upper()
    if style=="BYLAYER":
        style = layer.get("ltype","").upper()
    return (_visible(t,layers) and (layer.get("lw") if weight==-1 else weight)==25
            and int(t.get(62,256)) in (7,256) and 420 not in t
            and int(t.get(440,16777216))==16777216
            and all(abs(float(t.get(i,0)))<=EPS for i in (30,31))
            and (style in ("CENTER","CENTER2","CENTERX2") and .08<=float(t.get(48,1))<=.45
                 if center else style=="CONTINUOUS"))


def _marked(printing, fixed, p, q):
    # A global disk axis may be collinear. Look for the two ends and
    # a central stroke within this span, without treating gaps as free space.
    segments,ink = printing
    free = 1-fixed
    mid = (p[free]+q[free])/2
    ends = [False]*3
    for a,b in segments:
        if max(abs(z[fixed]-p[fixed]) for z in (a,b))>.1:
            continue
        lo,hi = sorted([a[free],b[free]])
        if lo<p[free]-.1 or hi>q[free]+.1 or hi-lo<.15:
            continue
        if not ink.at([(x+y)/2 for x,y in zip(a,b)],.12):
            continue
        if hi<mid and abs(lo-p[free])<=.1:
            ends[0] = True
        if lo<mid<hi:
            ends[1] = True
        if lo>mid and abs(hi-q[free])<=.1:
            ends[2] = True
    return all(ends)


def check_marks(snapshot,doc,entity,block,members,k):
    """Require the template's full 3 mm overshoot and 0.25 mm strokes."""
    issues = set()
    layers = snapshot.layers
    strokes = []
    if not _thin(entity,layers,False):
        issues.add("PITCH_WEIGHT")
    for part in block:
        if part["kind"]=="LINE":
            if not _thin(part,layers,False):
                issues.add("PITCH_WEIGHT")
            t = dict(part["tags"])
            strokes.append(LineString([_pt(t,10),_pt(t,11)]))
    axes = []
    for part in snapshot.normalized.entities:
        t = dict(part["tags"])
        if part["kind"]=="LINE" and t.get(8)==CENTER:
            axes.append((part,_pt(t,10),_pt(t,11)))
    printing = printed_axes(doc)
    for m in members:
        x,y = m["center"]
        extent = k*m["diameter"]/2+3
        for fixed in (0,1):
            p,q = [x,y],[x,y]
            p[1-fixed] -= extent
            q[1-fixed] += extent
            hits = [e for e,a,b in axes if any(_close(p,s) and _close(q,t)
                                                for s,t in ((a,b),(b,a)))]
            if len(hits)!=1 or not _thin(hits[0],layers,True):
                issues.add("MEMBER_CROSS")
            if not _marked(printing,fixed,p,q):
                issues.add("MEMBER_CROSS_PRINT")
            if any(line.distance(LineString([p,q]))<.8+.125+.125 for line in strokes):
                issues.add("PITCH_CROSS_GAP")
    return sorted(issues)
