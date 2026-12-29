"""Supplemental face evidence, never a whole-sheet verdict."""

from _common import require
from plate_intent import EPS, _close, _outline, _pt, _unique, _visible, _audit_entities


CENTER = "04_细点画线_中心"


def _center_lines(entities, layers):
    """Only printable planar native center lines can extend a witness."""
    layer = layers.get(CENTER, {})
    lines = []
    for e in entities:
        t = dict(e["tags"])
        if e["kind"] != "LINE" or t.get(8) != CENTER:
            continue
        _unique(e, {5,6,8,10,20,30,11,21,31,60,67,210,220,230})
        style = t.get(6, "BYLAYER").upper()
        if style == "BYLAYER":
            style = layer.get("ltype","").upper()
        if (style not in ("CENTER", "CENTER2", "CENTERX2") or not _visible(t,layers)
                or not all(abs(float(t.get(k,0))) <= EPS for k in (30,31))):
            continue
        p,q = _pt(t,10),_pt(t,11)
        lines.append((t[5],p,q))
    return lines


def _span(lines, fixed, anchor):
    """Find the unique center stroke at anchor and at most one joined extension."""
    free = 1-fixed
    segments = []
    for handle,p,q in lines:
        if all(abs(x[fixed]-anchor[fixed]) <= EPS for x in (p,q)):
            lo,hi = sorted((p[free],q[free]))
            if hi-lo > EPS:
                segments.append((lo,hi,handle))
    hits = [s for s in segments if s[0]-EPS <= anchor[free] <= s[1]+EPS]
    if len(hits) != 1:
        return None
    lo,hi,key = hits[0]
    others = [s for s in segments if s[2]!=key and s[0]<=hi+EPS and s[1]>=lo-EPS]
    if not others:
        return lo,hi,[key]
    if len(others)!=1:
        return None
    a,b,other = others[0]
    if min(abs(lo-b),abs(hi-a)) > EPS:
        return None
    lo,hi = min(lo,a),max(hi,b)
    if any(k not in (key,other) and x<=hi+EPS and y>=lo-EPS for x,y,k in segments):
        return None
    return lo,hi,[key,other]


def _equivalent(intent, d, a, b, rail, lines, other_frames):
    """Match only actual edge corners or a uniquely led hole, never a value alone."""
    axis = int(d["edge"]["axis"] == "Y")
    cross = 1-axis
    if a[axis] > b[axis]:
        a,b = b,a
    if abs(a[cross]-b[cross]) > EPS or not _close(
            [a[axis],b[axis]],[d["start"][axis],d["end"][axis]]):
        return None
    side = a[cross]
    if not any(abs(side-corner[cross]) <= EPS and
               sign*(rail[cross]-side) > EPS
               for sign,corner in ((-1,intent["origin"]),(1,intent["upper"]))):
        return None
    if d["edge"]["id"].endswith(".size"):
        return dict(method="OPPOSITE_EDGE")
    low = d["edge"]["id"].endswith(".low")
    point, target = (b,d["end"]) if low else (a,d["start"])
    path = _span(lines,axis,point)
    if not path:
        return None
    lo,hi,chain = path
    def crosses(i, fixed, start, end):
        return any(rect[i]-EPS <= fixed <= rect[i+2]+EPS and
                   rect[1-i] <= end+EPS and rect[3-i] >= start-EPS for rect in other_frames)

    if crosses(axis,point[axis],lo,hi):
        return None
    holes = [f for f in intent["features"] if abs(f["center"][axis]-point[axis]) <= EPS
             and lo-EPS <= f["center"][cross] <= hi+EPS]
    if len(holes)!=1 or not _close(holes[0]["center"],target):
        return None
    hole = holes[0]
    c,r = hole["center"],hole["radius"]
    transverse = _span(lines,cross,c)
    if not transverse or not (lo < c[cross]-r and hi > c[cross]+r
                              and transverse[0] < c[axis]-r and transverse[1] > c[axis]+r):
        return None
    if crosses(cross,c[cross],transverse[0],transverse[1]):
        return None
    return dict(method="PROJECTED_CENTER", feature=hole["id"], center_mm=c,
                witness=chain, transverse=transverse[2])


def bind(snapshot, intent, audit, requested, views, projections):
    from ocp_core import bounds
    require(snapshot.profile.is_default_gb_skill and not snapshot.profile.is_partial,
            "native template required")
    require(requested == intent["view"], "wrong hole-bearing view")
    require(views and projections and len(views) == len(projections), "missing projection")
    src = {k: snapshot.fingerprints[k] for k in ("step", "dxf", "pdf")}
    require(audit["dxf_sha256"] == src["dxf"] and
            audit["step_sha256"] == intent["step_sha256"] == src["step"], "wrong source")
    frames = _frames(intent, requested, views, projections, src, bounds(snapshot.body))
    return _assign(snapshot, intent, audit, requested, src, frames)


def _frames(intent, requested, views, projections, src, xyz, *, projected=None):
    frames = {}
    for view, row in zip(views, projections, strict=True):
        name = view["view"]
        require(name in ("front", "top") and name not in frames and
                view.get("cut_at") is None, "ambiguous or unsupported projection")
        require(row["status"] == "PASS_SCOPED" and row["result"]["ok"] is True
                and all(row[k] == view[k] for k in ("view","offset","scale"))
                and row["cut_at"] is None and all(row[k+"_sha256"] == v for k,v in src.items()),
                "unverified projection")
        s, (x,y) = view["scale"], view["offset"]
        j = 1 if name == "top" else 2
        frame = [x+s*xyz[0], y+s*xyz[j], x+s*xyz[3], y+s*xyz[j+3]]
        margin = view.get("margin", 1)
        footprint = frame if projected is None else projected[name]
        window = [v+direction*margin for v,direction in zip(footprint,(-1,-1,1,1))]
        require(_close(window, row["result"]["window_mm"]), "projection window mismatch")
        if name == requested:
            require(abs(intent["scale_denom"]*s-1) <= 1e-9, "inconsistent scale")
            require(_close(intent["origin"]+intent["upper"], frame), "inconsistent plate origin")
        for left,bottom,right,top in frames.values():
            require(frame[2] < left-EPS or right < frame[0]-EPS or
                    frame[3] < bottom-EPS or top < frame[1]-EPS, "ambiguous view overlap")
        frames[name] = frame
    require(requested in frames, "missing selected view")

    return frames


def _assign(snapshot, intent, audit, requested, src, frames):
    issues, assignments, selected, outside = [], [], [], []
    profiles = {k:[] for k in frames}
    evidence = {row["handle"]: row for row in audit["observations"]}
    seen = set()
    for entity in snapshot.normalized.entities:
        kind, tags = entity["kind"], dict(entity["tags"])
        if kind == "INSERT":
            issues.append("UNEXPANDED_INSERT")
            continue
        if kind != "DIMENSION" and tags.get(8) not in ("01_粗实线_轮廓", CENTER):
            continue
        _unique(entity, {5,8,60,67,70} | (set() if kind == "LWPOLYLINE" else
                                         {10,20,11,21,13,23,14,24,15,25,40}))
        handle = tags[5]
        require(handle and handle not in seen, "ambiguous handle")
        seen.add(handle)
        if tags.get(8) == CENTER and kind != "DIMENSION":
            continue
        if kind == "DIMENSION":
            mode = int(tags[70]) & 15
            require(mode in (0,3), "unsupported dimension type")
            points = [_pt(tags,k) for k in ((10,15) if mode else (13,14))]
        elif kind == "LINE":
            points = [_pt(tags,10), _pt(tags,11)]
        elif kind == "CIRCLE":
            cx,cy = _pt(tags,10)
            r = float(tags[40])
            points = [[cx-r,cy-r],[cx+r,cy+r]]
        elif kind == "LWPOLYLINE":
            points = [list(p) for p in zip(*([float(v) for k,v in entity["tags"] if k==code]
                                             for code in (10,20)), strict=True)]
        else:
            raise ValueError("unsupported profile entity")
        owners = [key for key,(a,b,c,d) in frames.items() if points and
                  all(a-EPS <= x <= c+EPS and b-EPS <= y <= d+EPS for x,y in points)]
        owner = owners[0] if len(owners)==1 else None
        rec = dict(handle=handle, kind=kind, view=owner, points_mm=points)
        assignments.append(rec)
        if owner is None:
            issues.append("NO_UNIQUE_VIEW "+handle)
            continue
        if kind != "DIMENSION":
            profiles[owner].append(entity)
            continue
        obs = evidence[handle]
        if mode or owner != requested:
            rec["excluded"] = "diameter" if mode else "other view"
            outside.append(handle)
            if obs["issues"] != (["UNSUPPORTED_DIMENSION"] if mode else ["UNBOUND_ENDPOINTS"]):
                issues.append("UNEXPECTED_DIMENSION "+handle)
        else:
            selected.append(entity)
    for key, group in profiles.items():
        if key != requested:
            frame = frames[key]
            _outline(dict(origin=frame[:2],upper=frame[2:],features=[]),group,snapshot.layers,issues)

    norm = snapshot.normalized
    lines = _center_lines(norm.entities,snapshot.layers)
    others = [box for name,box in frames.items() if name != requested]

    def resolve(d,a,b,rail):
        return _equivalent(intent,d,a,b,rail,lines,others)

    face = _audit_entities(intent, norm.tables, profiles[requested]+selected, norm.blocks,
                           src["dxf"], resolve=resolve)
    lookup = {row["handle"]:row for row in face["observations"]}
    for rec in assignments:
        obs = lookup.get(rec["handle"])
        if obs:
            rec["intent"] = obs.get("intent")
            issues.extend(msg+" "+obs["handle"] for msg in obs["issues"])
    issues.extend(face["geometry"])
    issues.extend("MISSING "+key for key in face["missing"])
    if face["network"]["status"] != "PASS" or face["missing"]:
        issues.append("INCOMPLETE_NETWORK")
    require(issues or face["status"] == "CLEAR_SCOPED", "unverified face")
    return dict(scope=intent["scope"], view=requested, bounds_mm=frames,
                sources=src, selected=list(lookup), excluded_dimensions=outside,
                assignments=assignments, issues=issues, observations=face["observations"],
                network=face["network"], missing=face["missing"])
