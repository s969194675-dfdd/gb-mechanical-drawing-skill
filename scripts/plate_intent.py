"""Scoped dimensions for an isolated rectangular through-plate face.

Rebuild the expected coordinate network from the STEP, not from placements.
Model coordinates are local to the lower left of the hole-bearing face.
"""
import argparse
import json
import math
from pathlib import Path

from _common import finite, require, sha
from dimension_network import audit
from dimension_values import endpoint_measurement
from drawing_io import read_sheet
from drawing_profile import parse_layer_table

EPS = 1e-5
SCOPE = "PLATE_FACE_LINEAR_ONLY"
EXCLUDED = ["hole diameter dimensions", "thickness", "tolerances", "print and layout"]


def _extract(step, snapshot=None):
    from step_views import extract
    return extract(Path(step), snapshot=snapshot)


def _xy(point):
    require(isinstance(point, (tuple, list)) and len(point) == 2, "expected paper point")
    return [finite(v) for v in point]


def plate_intent(step, origin, scale_denom=1., *, snapshot=None):
    """Derive explicit edge and hole-centre distances. Never infer tolerances."""
    return _from_model(_extract(step, snapshot), origin, scale_denom)


def _from_model(model, origin, scale_denom):
    require(model["kind"] == "plate", "rectangular plate required")
    point = _xy(origin)
    denom = finite(scale_denom)
    require(denom > 0, "positive scale denominator required")
    axis = model["axis"]
    w = model["size"][0]
    h = model["size"][1 if axis == "Z" else 2]
    holes = sorted(model["holes"])
    require(holes and len(set(holes)) == len(holes), "ambiguous holes")
    xs, ys = (sorted({p[i] for p in holes}) for i in (0, 1))
    span_count = max(len(xs),len(ys))
    require(span_count<=(4 if model.get("grouped") else 2) and
            len({(x,y) for x,y,r in holes})==len(holes) and
            (len(holes)==len(xs)*len(ys) or model.get("grouped") and span_count<=2),
            "unsupported hole grid")
    require(all(r > 0 and r < x < w-r and r < y < h-r for x,y,r in holes),
            "open or degenerate hole")
    def paper(x, y):
        return _xy([point[0]+x/denom, point[1]+y/denom])
    def station(x):
        return f"{x:.6f}"
    features = [dict(id=f"{axis}/{station(x)}/{station(y)}/{station(r)}",
                     local_mm=[x,y], center=paper(x,y), radius=r/denom) for x,y,r in holes]
    dims = []
    for i, (values, span, cross) in enumerate(((xs,w,h),(ys,h,w))):
        name = "XY"[i]
        def add(key, start, end, u, v, side):
            value = round(end-start, 6)
            require(value > 0 and abs(value-round(value,2)) < 1e-7,
                    "nominal not representable at two decimal places")
            def pt(x,y):
                return paper(y,x) if i else paper(x,y)
            edge = dict(id=f"{name}.{key}", axis=name, a=station(start), b=station(end), value=value)
            dims.append(dict(edge=edge, start=pt(start,u), end=pt(end,v),
                             side=side, boundary=point[1-i]+(cross/denom if side>0 else 0.)))
        def near(value):
            # The nearest occupied station may differ at each end of a sparse row.
            return min(p[1-i] for p in holes if p[i]==value)
        # Interior stations attach to the closest outside station. Put these
        # spans on the far side, inside the overall rail. No shared witnesses.
        if len(values)>=3:
            far = (xs if i else ys)[-1]
            add("step1",values[0],values[1],far,far,1)
            if len(values)==4:
                add("step2",values[2],values[3],far,far,1)
        add("size", 0., span, cross, cross, 1)
        add("low", 0., values[0], 0., near(values[0]), -1)
        if len(values)>=2:
            add("high", values[-1], span, near(values[-1]), 0., -1)
    return dict(scope=SCOPE, excluded=list(EXCLUDED), step_sha256=model["sha256"],
                view="top" if axis=="Z" else "front", origin=point, scale_denom=denom,
                upper=paper(w,h), features=features, dimensions=dims)


def _close(p,q):
    return math.dist(p,q) <= EPS


def _pt(tags, code):
    return [finite(float(tags[k])) for k in (code, code+10)]


def _unique(entity, codes):
    keys = [k for k,_ in entity["tags"] if k in codes]
    require(len(keys)==len(set(keys)), "ambiguous repeated DXF field")


def _visible(t, layers):
    return (layers.get(t.get(8),{}).get("printable") and not int(t.get(60,0))
            and not int(t.get(67,0)) and abs(float(t.get(210,0))) < EPS
            and abs(float(t.get(220,0))) < EPS and abs(float(t.get(230,1))-1) < EPS)


def _outline(intent, entities, layers, flags):
    x,y = intent["origin"]
    u,v = intent["upper"]
    corners = [(x,y),(u,y),(u,v),(x,v)]
    wanted = list(zip(corners,corners[1:]+corners[:1]))
    circles = list(intent["features"])
    for e in entities:
        t = dict(e["tags"])
        if t.get(8) != "01_粗实线_轮廓":
            continue
        _unique(e, {5,8,60,67,70,90,210,220,230} |
                (set() if e["kind"]=="LWPOLYLINE" else {10,20,11,21,40}))
        if not _visible(t, layers):
            flags.append("HIDDEN_PROFILE")
            continue
        if e["kind"] == "CIRCLE":
            match = [q for q in circles if _close(q["center"],_pt(t,10)) and
                     abs(q["radius"]-float(t[40])) <= EPS]
            if len(match)==1:
                circles.remove(match[0])
            else:
                flags.append("UNEXPECTED_HOLE")
            continue
        if e["kind"] == "LINE":
            edges = [(_pt(t,10),_pt(t,11))]
        elif e["kind"] == "LWPOLYLINE" and int(t.get(70,0)) & 1:
            if any(float(val)!=0 for k,val in e["tags"] if k==42):
                flags.append("UNSUPPORTED_PROFILE")
                continue
            xx,yy = ([float(v) for k,v in e["tags"] if k==code] for code in (10,20))
            pts = list(zip(xx,yy,strict=True))
            require(len(pts)==int(t[90]), "bad outline vertex count")
            edges = list(zip(pts,pts[1:]+pts[:1]))
        else:
            flags.append("UNSUPPORTED_PROFILE")
            continue
        for a,b in edges:
            hit = [q for q in wanted if any(_close(a,p) and _close(b,r)
                                           for p,r in (q,q[::-1]))]
            if len(hit)==1:
                wanted.remove(hit[0])
            else:
                flags.append("UNEXPECTED_EDGE")
    if wanted:
        flags.append("MISSING_EDGE")
    flags.extend("MISSING_HOLE "+q["id"] for q in circles)


def _pitch_override(tags,offset):
    data = [(k,str(v).strip()) for k,v in tags if k>=1000]
    return (len(data)==6 and data[:4]==[(1001,"ACAD"),(1000,"DSTYLE"),(1002,"{"),(1070,"42")]
            and data[4][0]==1040 and abs(float(data[4][1])-offset)<=EPS and data[5]==(1002,"}"))


def _dimension_ink(block, t, layers, axis, a, b, offset=0.):
    """Native template: two witness lines, a rail and two closed filled tips."""
    other = 1-axis
    rail = _pt(t,10)[other]
    lines, tips = [], []
    for part in block:
        if part["kind"] not in ("SOLID","LINE"):
            continue
        _unique(part, {8,10,20,11,21,12,22,13,23,60,67})
        tags = dict(part["tags"])
        if not _visible(tags,layers):
            return False
        p,q = _pt(tags,10),_pt(tags,11)
        if part["kind"]=="LINE":
            lines.append((p,q))
        else:
            third = _pt(tags,12)
            if not _close(third,_pt(tags,13)):
                return False
            points = [p,q,third]
            apex = [v for v in points if abs(v[other]-rail)<=EPS]
            if len(apex)!=1:
                return False
            tip = apex[0]
            p,q = [v for v in points if v is not tip]
            if (abs(p[axis]-q[axis])>EPS or abs(p[axis]-tip[axis])<EPS
                    or not min(p[other],q[other]) < rail < max(p[other],q[other])):
                return False
            tips.append((tip[axis],p[axis]))
    if len(tips)!=2 or len(lines)!=3:
        return False
    (lo,left),(hi,right) = sorted(tips)
    ends = sorted([a[axis],b[axis]])
    if not lo < left < right < hi or not _close([lo,hi],ends):
        return False
    for source in (a,b):
        point = list(source)
        if offset:
            if rail-source[other]<=offset:
                return False
            point[other] += offset
        if not any(_close(start,point) and abs(end[axis]-point[axis])<=EPS
                   and (end[other]-rail)*(point[other]-rail)<0
                   for pair in lines for start,end in (pair,pair[::-1])):
            return False
    return any(abs(p[other]-rail)<=EPS and abs(q[other]-rail)<=EPS
               and any(_close(sorted([p[axis],q[axis]]),span) for span in ([left,right],[lo,hi]))
               for p,q in lines)


def audit_plate(step, dxf, origin, scale_denom=1., *, snapshot=None):
    """Independent single-view DXF check. No plan or handle map is trusted."""
    return _audit_plate(step,dxf,origin,scale_denom,snapshot=snapshot)[1]


def _audit_plate(step, dxf, origin, scale_denom=1., *, snapshot=None):
    if snapshot is None:
        digest = sha(dxf)
        (tables,entities),blocks,_ = read_sheet(dxf)
    else:
        digest = snapshot.digest("dxf",dxf)
        norm = snapshot.normalized.checked()
        require(not norm.normalized and norm.space_mode=="model_1to1", "native model space required")
        tables,entities,blocks = norm.tables,norm.entities,norm.blocks
    intent = plate_intent(step,origin,scale_denom,snapshot=snapshot)
    result = _audit_entities(intent,tables,entities,blocks,digest)
    if snapshot is None:
        require(sha(dxf)==digest and sha(step)==intent["step_sha256"],"changed source")
    return intent, result


def _audit_entities(intent,tables,entities,blocks,digest, *, resolve=None):
    layers = parse_layer_table(tables)
    styles = {dict(e["tags"]).get(2):e["tags"] for e in tables["DIMSTYLE"]}
    expected = [d["edge"] for d in intent["dimensions"]]
    flags,observed,evidence = [],[],[]
    _outline(intent,entities,layers,flags)
    seen = set()
    for i,e in enumerate(entities):
        if e["kind"]=="INSERT":
            flags.append("UNEXPANDED_INSERT")
        if e["kind"]!="DIMENSION":
            continue
        t = dict(e["tags"])
        handle = t.get(5)
        if not handle or handle in seen:
            flags.append("INVALID_HANDLE")
        seen.add(handle)
        row = dict(handle=handle,issues=[])
        evidence.append(row)
        issues = row["issues"]
        try:
            _unique(e, {1,2,3,5,8,10,20,11,21,13,23,14,24,30,31,33,34,42,50,60,67,70,210,220,230})
            if not _visible(t,layers) or t.get(8)!="07_尺寸标注":
                issues.append("INACTIVE_DIMENSION")
            if int(t[70]) & 15:
                issues.append("UNSUPPORTED_DIMENSION")
                continue
            a,b = _pt(t,13),_pt(t,14)
            row.update(points=[a,b],xy_mm=_pt(t,11))
            angle = float(t.get(50,0)) % 180
            candidates = []
            equivalent = None
            for d in intent["dimensions"]:
                target = 90 if d["edge"]["axis"]=="Y" else 0
                if not abs(math.remainder(angle-target,180)) <= EPS:
                    continue
                if any(_close(a,x) and _close(b,y) for x,y in
                       [(d["start"],d["end"]),(d["end"],d["start"])]):
                    candidates.append(d)
                elif resolve is not None and not flags:
                    proof = resolve(d,a,b,_pt(t,10))
                    if proof:
                        equivalent = proof
                        candidates.append(d)
            if len(candidates)!=1:
                issues.append("UNBOUND_ENDPOINTS")
                continue
            edge = candidates[0]["edge"]
            row["intent"] = edge["id"]
            if any(abs(finite(float(t.get(k,0))))>EPS for k in (30,31,33,34)):
                issues.append("NON_PLANAR")
            style = styles[t[3]]
            derived = endpoint_measurement(e["tags"],0,style)
            value = float(t[42]) if 42 in t else derived
            if (derived is None or not abs(derived-edge["value"]) <= EPS
                    or not abs(value-edge["value"]) <= EPS):
                issues.append("WRONG_MEASUREMENT")
            if t.get(1,"") not in ("","<>"):
                issues.append("OVERRIDE_OR_REFERENCE")
            block = blocks.get(t.get(2),())
            labels = []
            for part in block:
                if part["kind"] in ("TEXT","MTEXT"):
                    _unique(part, {1,8,10,20,40,60,67})
                    labels.append((part["kind"],dict(part["tags"])))
            if len(labels)!=1 or not _visible(labels[0][1],layers):
                issues.append("UNVERIFIED_LABEL")
            else:
                kind,label = labels[0]
                text = label[1].strip()
                if kind=="MTEXT":
                    text = text.removeprefix(r"\A1;").strip()
                height = finite(float(dict(style)[140]))
                axis = int(edge["axis"]=="Y")
                pos = row["xy_mm"]
                dist = (pos[1-axis]-_pt(t,10)[1-axis]) * (-1 if axis else 1)
                if not (min(a[axis],b[axis]) <= pos[axis] <= max(a[axis],b[axis])
                        and height/2-EPS <= dist <= height+EPS):
                    issues.append("DETACHED_LABEL")
                if (height < 2.5-EPS or abs(finite(float(label[40]))-height)>EPS
                        or 3 in label or not text or not all(ch in "0123456789." for ch in text)
                        or not abs(float(text)-edge["value"]) <= EPS
                        or not _close(_pt(label,10),row["xy_mm"])):
                    issues.append("DISPLAY_MISMATCH")
            axis = int(edge["axis"]=="Y")
            offset = 0.
            features = intent["features"]
            if (edge["id"].endswith((".step1",".step2")) and len(features)==4
                    and len({q["center"][1-axis] for q in features})==1
                    and len({q["radius"] for q in features})==1):
                offset = features[0]["radius"]+3
                # Native entity override and anonymous block must both agree
                # with the independent STEP radius and cross extension.
                if not _pitch_override(e["tags"],offset):
                    issues.append("PITCH_OFFSET")
            if not _dimension_ink(block,t,layers,axis,a,b,offset):
                issues.append("UNVERIFIED_DIMENSION_LINES")
            if not issues:
                if equivalent:
                    row["equivalence"] = equivalent
                observed.append(dict(edge,id=f"dim-{i}",value=value,reference=False))
        except (KeyError, ValueError, TypeError, OverflowError):
            issues.append("MALFORMED_DIMENSION")
    graph = audit(expected,observed,tol=EPS)
    used = [q.get("intent") for q in evidence if not q["issues"]]
    missing = [q["id"] for q in expected if q["id"] not in used]
    ok = not flags and not missing and not any(r["issues"] for r in evidence) and graph["status"]=="PASS"
    return dict(status="CLEAR_SCOPED" if ok else "REVIEW", scope=SCOPE, excluded=list(EXCLUDED),
                dxf_sha256=digest,step_sha256=intent["step_sha256"],network=graph,
                missing=missing,geometry=flags,observations=evidence)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("step",type=Path)
    parser.add_argument("--origin",type=float,nargs=2,required=True)
    parser.add_argument("--scale-denom",type=float,default=1.)
    parser.add_argument("--dxf",type=Path,help="verify a saved single-view model-space drawing")
    args = parser.parse_args()
    try:
        result = (audit_plate(args.step,args.dxf,args.origin,args.scale_denom) if args.dxf
                  else plate_intent(args.step,args.origin,args.scale_denom))
        print(json.dumps(result,ensure_ascii=False,allow_nan=False,indent=2))
    except Exception as exc:
        print(json.dumps(dict(status="UNVERIFIED",reason=str(exc) or type(exc).__name__)))
        raise SystemExit(2)
    raise SystemExit(int(result.get("status")=="REVIEW"))
