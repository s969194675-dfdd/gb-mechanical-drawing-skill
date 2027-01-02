"""Explicit two-view rectangular plate audit. The STEP supplies all nominal values."""
import math
import re
from collections import Counter

import direct_diameter as dd
import plate_binding as binding
import plate_intent as face
from plate_axes import inspect_axes
from _common import require
from drawing_fonts import PITCH_OFFSET, TTF, SHX
from dimension_values import diameter_text, endpoint_measurement
from plate_intent import EPS, _close, _pt, _unique, _visible


def _thickness(frame, value, entity, norm, profile, sources):
    """Use either complete vertical outside edge, never a pair of interior points."""
    left, bottom, right, top = frame
    t = dict(entity["tags"])
    a, b = _pt(t, 13), _pt(t, 14)
    rail = _pt(t, 10)[0]
    sides = [x for x, sign in ((left, -1), (right, 1))
             if abs(a[0]-x) <= EPS and abs(b[0]-x) <= EPS and sign*(rail-x) > EPS]
    if len(sides) != 1 or not _close(sorted([a[1], b[1]]), [bottom, top]):
        return ["THICKNESS_ENDPOINTS"]
    edge = dict(id="thickness", axis="Y", a="0", b=str(value), value=value)
    expected = dict(origin=frame[:2], upper=frame[2:], features=[], step_sha256=sources["step"],
                    dimensions=[dict(edge=edge, start=[sides[0], bottom], end=[sides[0], top])])
    result = face._audit_entities(expected, norm.tables, [*profile, entity], norm.blocks, sources["dxf"])
    return result["observations"][0]["issues"] or ([] if result["status"] == "CLEAR_SCOPED"
                                                   else ["THICKNESS_NETWORK"])


def _attached(t, label, block, a, b, height, *, gdt=False, shx=False):
    """The label projects onto the actual chord/extension, not just its infinite line."""
    p, anchor = _pt(label, 10), _pt(t, 11)
    length = math.dist(a, b)
    if length <= EPS or int(label.get(71, 0)) != 5:
        return False
    dx, dy = ((v-u)/length for u,v in zip(a,b))
    def along(q):
        return (q[0]-a[0])*dx + (q[1]-a[1])*dy
    def across(q):
        return (q[1]-a[1])*dx - (q[0]-a[0])*dy
    if gdt or shx:
        if not (abs(height-3.5)<=EPS and abs(abs(across(p))-PITCH_OFFSET[TTF if gdt else SHX])<=EPS):
            return False
    elif not height/2-EPS <= abs(across(p)) <= height+EPS:
        return False
    if abs(along(p)-along(anchor)) > EPS or not (_close(p, anchor) or abs(across(anchor)) <= EPS):
        return False
    for part in block:
        if part["kind"] == "LINE":
            ends = [_pt(dict(part["tags"]), k) for k in (10,11)]
            lo, hi = sorted(map(along, ends))
            if all(abs(across(q)) <= EPS for q in ends) and lo-EPS <= along(p) <= hi+EPS:
                return True
    return False


def _diameter(snapshot, doc, entity, features, diameter, scale, styles, *, direct=None, gdt=False, shx=False):
    """One direct native diameter, anchored to any one member of the entire grid."""
    t = dict(entity["tags"])
    if gdt or shx:
        _unique({"tags":styles[t[3]]},{147})
    a, b = _pt(t, 10), _pt(t, 15)
    center = [(x+y)/2 for x,y in zip(a,b)]
    candidates = [f for f in features if _close(center, f["center"])]
    if len(candidates) != 1 or abs(math.dist(a, b) - diameter*scale) > EPS:
        return ["DIAMETER_ENDPOINTS"], None
    target = candidates[0]
    count = len(features)
    expected = [*target["center"], diameter]
    if count > 1:
        expected.append(count)
    norm = snapshot.normalized
    measured = endpoint_measurement(entity["tags"], 3, styles[t[3]])
    if (measured is None or abs(measured-diameter) > EPS
            or not abs(float(t.get(42, "nan"))-diameter) <= EPS):
        return ["DIAMETER_MEASUREMENT"], None
    block = norm.blocks[t[2]]
    labels = [dict(p["tags"]) for p in block if p["kind"] in ("TEXT", "MTEXT")]
    prefix = "" if count == 1 else str(count)+"×"
    if len(labels) != 1 or 3 in labels[0]:
        return ["DIAMETER_LABEL"], None
    label = labels[0]
    text = diameter_text(label[1])
    match = re.fullmatch(prefix+dd.DIAM_RE+r"([0-9]+(?:\.[0-9]+)?)", text)
    height = float(dict(styles[t[3]])[140])
    if (not match or not abs(float(match[1])-diameter) <= EPS or not height >= 2.5
            or not abs(float(label[40])-height) <= EPS):
        return ["DIAMETER_DISPLAY"], None
    override = diameter_text(t.get(1, ""))
    if override not in ({prefix+"<>", prefix+"%%c<>"} if count > 1 else {"", "<>", "%%c<>"}):
        return ["DIAMETER_OVERRIDE"], None
    if ((gdt or shx) and not abs(float(dict(styles[t[3]]).get(147,"nan"))-1)<=EPS
            or not _attached(t, label, block, a, b, height, gdt=gdt, shx=shx)):
        return ["DIAMETER_DETACHED"], None
    if direct is None:
        direct = dd.check(snapshot.sources["dxf"], [expected], scale=scale, profile=snapshot.profile,
                          normalized=norm, pdf_document=doc)
    rows = direct["checks"]
    proof = dict(anchor=target["id"], direct=direct)
    if (direct["status"] != "PASS_DIRECT" or direct["unmatched"] or len(rows) != 1
            or rows[0].get("handle") != t[5] or rows[0]["errors"]):
        return ["DIAMETER_EVIDENCE"], proof
    return [], proof


def _orientation(t, label):
    """Only the native aligned MTEXT convention is covered by this template."""
    if int(label.get(71, 0)) != 5 or 50 in label:
        return False
    if int(t[70]) & 15 == 3:
        a, b = _pt(t, 10), _pt(t, 15)
        angle = math.atan2(b[1]-a[1], b[0]-a[0])
    else:
        angle = math.radians(float(t.get(50, 0)))
    direction = [math.cos(angle), math.sin(angle)]
    actual = _pt(label, 11) if 11 in label or 21 in label else [1., 0.]
    return _close(direction, actual) or _close([-x for x in direction], actual)


def _native(entity, norm, styles, owners, refs, layers):
    """Reject hidden/ambiguous graphics even if the numeric DXF tags look correct."""
    t = dict(entity["tags"])
    _unique(entity, {1,2,3,5,8,42,50,60,67,70,210,220,230,330} | set(range(10,16))
            | set(range(20,26)) | set(range(30,36)))
    key = t[2]
    if (int(t[70]) not in (32, 160, 35, 163)
            or not re.fullmatch(r"\*D[0-9]+", key) or refs[key.upper()] != 1
            or not norm.block_bases or norm.block_bases.get(key) != (0.,0.)
            or key not in owners or not norm.blocks.get(key) or t[3] not in styles):
        return False
    for part in [entity, *norm.blocks[key]]:
        v = dict(part["tags"])
        _unique(part, {1,5,8,40,50,60,67,71,210,220,230,330} | set(range(10,16))
                | set(range(20,26)) | set(range(30,36)))
        if part is not entity and v.get(330) != owners[key]:
            return False
        if part["kind"] == "POINT":
            if v.get(8) != "Defpoints":
                return False
            continue
        if part["kind"] == "MTEXT":
            if not v.get(1) or (11 in v) != (21 in v):
                return False
            try:
                if not 0 < float(v.get(40, 0)) < math.inf or not _orientation(t, v):
                    return False
            except (KeyError, TypeError, ValueError):
                return False
        if (part["kind"] not in ("DIMENSION", "MTEXT", "SOLID", "LINE")
                or v.get(8) != "07_尺寸标注" or not _visible(v, layers)
                or not all(abs(float(v.get(code, 0))) <= EPS for code in range(30,36))):
            return False
    return True


def _printed(block, triangles, strokes):
    """Require each linear block's actual two witness lines, rail and two solid tips."""
    from dimension_print import _matches
    for part in block:
        if part["kind"] not in ("LINE","SOLID"):
            continue
        tags = dict(part["tags"])
        head = part["kind"] == "SOLID"
        shape = [_pt(tags, k) for k in ((10,11,12) if head else (10,11))]
        if sum(_matches(shape, path) for path in (triangles if head else strokes)) != 1:
            return False
    return True


def dimension_tables(norm):
    styles = {}
    for e in norm.tables["DIMSTYLE"]:
        _unique(e, {2,140,144})
        name = dict(e["tags"])[2]
        require(name not in styles, "duplicate dimension style")
        styles[name] = e["tags"]
    owners = {}
    for record in norm.tables["BLOCK_RECORD"]:
        _unique(record, {2,5})
        tags = dict(record["tags"])
        name = tags[2].upper()
        require(name not in owners, "ambiguous block name")
        owners[name] = tags[5]
    require(len(set(owners.values())) == len(owners), "ambiguous block record")
    return styles, owners


def inspect(snapshot, config, views, rows, doc):
    norm = snapshot.normalized.checked()
    require(not norm.normalized and norm.space_mode == "model_1to1", "native model space required")
    require(len(views) == 2 and {v["view"] for v in views} == {"top", "front"},
            "two distinct plate views required")
    pattern = config.get("pattern")
    if pattern:
        from step_views import extract
        model = extract(snapshot.sources["step"],snapshot=snapshot,grouped=True)
    else:
        model = face._extract(snapshot.sources["step"], snapshot)
    intent = face._from_model(model, config["origin"], config.get("scale_denom", 1))
    diameters = sorted({2*r for _,_,r in model["holes"]})
    if pattern:
        stations = [len({p[i] for p in model["holes"]}) for i in (0,1)]
        require((max(stations)>2)==(pattern in ("matrix","matrix_mixed")),"array scope mismatch")
    require(len(diameters)==(2 if pattern in ("mixed","matrix_mixed") else 1),"equal hole diameters required per group")
    requested = config["bind_view"]
    audit = face._audit_entities(intent, norm.tables, norm.entities, norm.blocks,
                                 snapshot.fingerprints["dxf"])
    bound = binding.bind(snapshot, intent, audit, requested, views, rows)
    other = "front" if requested == "top" else "top"
    scale = 1/intent["scale_denom"]
    require(all(abs(v["scale"]*intent["scale_denom"]-1) <= 1e-9 for v in views),
            "both views must use the declared scale")
    frame = bound["bounds_mm"][other]
    top, front = (bound["bounds_mm"][name] for name in ("top", "front"))
    require(abs(top[0]-front[0]) <= EPS and top[3] < front[1]-EPS,
            "aligned first-angle views required")
    thickness = model["through"]
    require(abs(frame[3]-frame[1]-thickness*scale) <= EPS, "inconsistent thickness frame")
    require(all(abs(x-round(x,2)) <= 1e-7 for x in [thickness]+diameters),
            "nominal not representable at two decimal places")
    features = intent["features"]
    from feature_catalog import plate_ids
    report = dict(scope="PLATE_TWO_VIEW_NOMINAL", face=bound, scale=scale,
                  feature_ids=plate_ids(model,features),
                  thickness=dict(view=other, value_mm=thickness),
                  issues=[])
    members = {}
    for name,d in zip(("diameter","diameter.2"),diameters):
        subset = [f for f in features if abs(f["radius"]*2-d*scale)<=EPS]
        require(subset,"unbound hole group")
        members[name] = subset
        report[name] = dict(view=requested,value_mm=d,count=len(subset),members=[f["id"] for f in subset])
    assignments = {a["handle"]:a for a in bound["assignments"] if a["kind"] == "DIMENSION"}

    def issue(rule, handle=None, detail=None):
        loc = {}
        if handle in assignments:
            loc = dict(handles=[handle], xy_mm=assignments[handle]["points_mm"][0])
        report["issues"].append(dict(rule=rule, detail=detail or handle or rule, location=loc))

    for msg in bound["issues"]:
        rule, _, handle = msg.partition(" ")
        issue(rule, handle, msg)
    report["centers"] = inspect_axes(snapshot, features, frame, doc)
    for row in report["centers"]:
        for rule in row["issues"]:
            report["issues"].append(dict(rule=rule, detail=row["kind"] + " " + ", ".join(row["members"]),
                                         location=dict(xy_mm=row["center"], handles=row.get("handles", []))))
    styles, owners = dimension_tables(norm)
    dims = {dict(e["tags"])[5]:e for e in norm.entities if e["kind"] == "DIMENSION"}
    require(dims.keys() == assignments.keys(), "incomplete assignment")
    refs = Counter(dict(e["tags"])[2].upper() for e in dims.values())
    triangles, strokes = dd.graphic(snapshot.sources["pdf"], doc)
    groups = {name:[] for name in (*members,"thickness")}
    for handle, e in dims.items():
        t = dict(e["tags"])
        view = assignments[handle]["view"]
        if not _native(e, norm, styles, owners, refs, snapshot.layers):
            issue("NATIVE_DIMENSION", handle)
            continue
        if int(t[70]) & 15 == 3:
            if view != requested:
                issue("WRONG_DIAMETER_VIEW", handle)
            else:
                mid = [(a+b)/2 for a,b in zip(_pt(t,10),_pt(t,15))]
                hits = [k for k,g in members.items() if any(_close(mid,f["center"]) for f in g)]
                if len(members)==1:
                    groups["diameter"].append(handle)
                elif len(hits)==1:
                    groups[hits[0]].append(handle)
                else:
                    issue("UNBOUND_DIAMETER",handle)
        else:
            if not _printed(norm.blocks[t[2]], triangles, strokes):
                issue("LINEAR_PRINT", handle)
            if view == other:
                groups["thickness"].append(handle)
            elif handle not in bound["selected"]:
                issue("UNASSIGNED_LINEAR", handle)
    proofs = {}
    if len(members)>1:
        expected = []
        for key,subset in members.items():
            if len(groups[key])!=1:
                issue("GROUP_COUNT",detail=key)
                return dict(report,status="REVIEW")
            tags = dict(dims[groups[key][0]]["tags"])
            mid = [(a+b)/2 for a,b in zip(_pt(tags,10),_pt(tags,15))]
            anchor, = [f for f in subset if _close(mid,f["center"])]
            target = [*anchor["center"],report[key]["value_mm"]]
            if len(subset)>1:
                target.append(len(subset))
            expected.append(target)
        direct = dd.check(snapshot.sources["dxf"],expected,scale=scale,profile=snapshot.profile,
                          normalized=norm,pdf_document=doc)
        for key,row in zip(members,direct["checks"],strict=True):
            proofs[key] = dict(direct,checks=[row])
    for kind, handles in groups.items():
        report[kind]["handles"] = handles
        if len(handles) != 1:
            issue(("MISSING_" if not handles else "DUPLICATE_")+kind.upper(), detail=str(handles))
            continue
        handle = handles[0]
        tags = dict(dims[handle]["tags"])
        report[kind].update(points_mm=assignments[handle]["points_mm"],
                            derived_mm=endpoint_measurement(dims[handle]["tags"],
                                                           int(tags[70]) & 15, styles[tags[3]]),
                            measurement_tag=tags.get(42), override=tags.get(1, ""))
        if kind == "thickness":
            ids = {a["handle"] for a in bound["assignments"]
                   if a["view"] == other and a["kind"] != "DIMENSION"}
            profile = [e for e in norm.entities if dict(e["tags"]).get(5) in ids]
            errors = _thickness(frame, thickness, dims[handle], norm, profile, bound["sources"])
        else:
            from round_print import template_profile, glyph
            mode = template_profile(norm) if "STYLE" in norm.tables else None
            verified = glyph(dims[handle],norm.blocks[tags[2]],doc,mode)
            if mode==TTF and not verified:
                issue("DIAMETER_GLYPH",handle)
            errors, proof = _diameter(snapshot, doc, dims[handle], members[kind], report[kind]["value_mm"], scale, styles,
                                      direct=proofs.get(kind),
                                      gdt=mode==TTF and verified)
            report[kind]["proof"] = proof
        for error in errors:
            issue(error, handle)
    report["status"] = "REVIEW" if report["issues"] else "CLEAR_SCOPED"
    return report
