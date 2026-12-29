"""Source-bound identities and conservative, additional STEP passage evidence."""
from collections import defaultdict
import hashlib
import itertools
import json
import math

from _common import require


def feature_id(source, role, geometry):
    """Identity in one model revision. Neither a face index nor a drawing handle."""
    require(isinstance(source, str) and len(source) == 64
            and all(c in "0123456789abcdef" for c in source), "STEP digest required")
    encoded = json.dumps([source, role, geometry], allow_nan=False, sort_keys=True,
                         separators=(",", ":")).encode()
    return role + "/" + hashlib.sha256(encoded).hexdigest()


def _rounded(values):
    return [round(float(v), 6) or 0. for v in values]


def axis_point(axis, offset, z):
    p = list(offset)
    p.insert("XYZ".index(axis), z)
    return _rounded(p)


def _record(source, direction, stages, kind, evidence):
    rows = [dict(start_mm=_rounded(p), end_mm=_rounded(q), diameter_mm=round(float(d),6))
            for p,q,d in stages]
    return dict(id=feature_id(source,"bore",rows), kind=kind, direction=_rounded(direction),
                stages=rows, evidence=evidence,
                length_mm=round(sum(math.dist(t["start_mm"], t["end_mm"]) for t in rows),6))


def _legacy(source, bore):
    axis, offset = bore["axis"], bore["offset"]
    direction = [int(v == axis) for v in "XYZ"]
    stages = [(axis_point(axis,offset,a),axis_point(axis,offset,b),2*r)
              for a,b,r in bore["stages"]]
    row = _record(source,direction,stages,bore["kind"],"BORE_PROBE")
    row.update(axis=axis, offset_mm=_rounded(offset), open=bore["open"])
    radii = [r for a,b,r in bore["stages"]]
    if (len(radii)==3 and radii[0]==radii[2]<radii[1]
            and bore["kind"]=="stepped_through"):
        row["profile"] = "INTERNAL_ENLARGEMENT"
    return row


def plate_ids(model, features):
    """Link local plate labels to unscaled world-space cylinders, not sheet coordinates."""
    axis = model["axis"]
    k = "XYZ".index(axis)
    bounds = model["bounds"]
    base = [v for j,v in enumerate(bounds[:3]) if j!=k]
    result = {}
    for f,(x,y,r) in zip(features,sorted(model["holes"]),strict=True):
        offset = [base[0]+x,base[1]+y]
        p = axis_point(axis,offset,bounds[k])
        q = axis_point(axis,offset,bounds[k+3])
        result[f["id"]] = _record(model["sha256"],[int(j==k) for j in range(3)],
                                  [(p,q,2*r)],"through","PLATE")["id"]
    require(len(set(result.values()))==len(features),"ambiguous plate identity")
    return result


def _tube_clear(body, p, q, radius):
    """Reject a core or a transverse web anywhere in the nominal passage."""
    import ocp_core as oc
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeCylinder
    if radius <= .001 or math.dist(p,q) <= .001:
        return False
    direction = oc.gp_Dir(*(b-a for a,b in zip(p,q)))
    frame = oc.gp_Ax2(oc.gp_Pnt(*p), direction)
    tool = BRepPrimAPI_MakeCylinder(frame, radius-.00001, math.dist(p,q)).Shape()
    op = oc.BRepAlgoAPI_Common(body,tool)
    return (op.IsDone() and not op.Shape().IsNull()
            and not any(True for _ in oc.walk(op.Shape(),oc.TopAbs_SOLID)))


def _mouths(body, direction, start, end, first, last, axis):
    """Check wall support just inside both exterior planes, including elliptical rims."""
    import ocp_core as oc
    from OCP.TopAbs import TopAbs_OUT
    classifier = oc.BRepClass3d_SolidClassifier(body)
    frame = oc.gp_Ax2(oc.gp_Pnt(*start),oc.gp_Dir(*direction))
    u,v = frame.XDirection().Coord(), frame.YDirection().Coord()
    for p,sign,radius in ((start,1,first),(end,-1,last)):
        for i in range(32):
            angle = (i+.371)*math.tau/32
            dr = [a*math.cos(angle)+b*math.sin(angle) for a,b in zip(u,v)]
            # Shift parallel to the bore until the rim lies on the outer plane.
            transverse = [x-d*dr[axis]/direction[axis] for x,d in zip(dr,direction)]
            for delta,state in ((.001,oc.TopAbs_IN),(-.001,TopAbs_OUT)):
                xyz = [a+t*(radius+delta)+sign*.002*d for a,t,d in zip(p,transverse,direction)]
                classifier.Perform(oc.gp_Pnt(*xyz),1e-7)
                if classifier.State()!=state:
                    return False
    return True


def _oblique(body, source, limits, face, trace):
    axis = max(range(3),key=lambda j:abs(face["axis"][j]))
    v = [x*(1 if face["axis"][axis]>0 else -1) for x in face["axis"]]
    p = face["origin"]
    def at(t):
        return [a+(t-p[axis])*b/v[axis] for a,b in zip(p,v)]
    a,b = at(limits[axis]),at(limits[axis+3])
    r = face["r"]
    if (abs(face["angle"]-math.tau)>1e-5
            or any(abs(face["bounds"][i]-limits[i])>1e-5 for i in (axis,axis+3))):
        return None
    trace.update(start_mm=_rounded(a),end_mm=_rounded(b),span_mm=round(math.dist(a,b),6),
                 clear_core=_tube_clear(body,a,b,r),supported_rims=_mouths(body,v,a,b,r,r,axis))
    if not trace["clear_core"] or not trace["supported_rims"]:
        return None
    return _record(source,v,[(a,b,2*r)],"oblique_through","EXTERIOR_RIMS_AND_CLEAR_CORE")


def _axial(body, source, limits, name, offset, walls, trace):
    """An outer annular cavity must never be joined onto a smaller through bore."""
    axis = "XYZ".index(name)
    lo,hi = limits[axis],limits[axis+3]
    full = [(a,b,r) for (a,b,r),angle in sorted(walls.items()) if abs(angle-math.tau)<1e-5]
    # An isolated full-height inner cylinder may coexist with a wider annular cavity.
    whole = [s for s in full if abs(s[0]-lo)<1e-5 and abs(s[1]-hi)<1e-5]
    if len(whole)==1 and all(r>whole[0][2] for a,b,r in full if (a,b,r)!=whole[0]):
        full = whole
    if (not full or len(full)>8 or abs(full[0][0]-lo)>1e-5 or abs(full[-1][1]-hi)>1e-5
            or any(abs(u[1]-v[0])>1e-6 for u,v in zip(full,full[1:]))):
        return None
    stages = [(axis_point(name,offset,a),axis_point(name,offset,b),2*r) for a,b,r in full]
    direction = [int(k==axis) for k in range(3)]
    trace.update(clear_core=all(_tube_clear(body,p,q,d/2) for p,q,d in stages),
                 supported_rims=_mouths(body,direction,stages[0][0],stages[-1][1],full[0][2],full[-1][2],axis))
    if not trace["clear_core"] or not trace["supported_rims"]:
        return None
    kind = "through" if len(full)==1 else "stepped_through"
    row = _record(source,direction,stages,kind,"EXTERIOR_RIMS_AND_CLEAR_CORE")
    row.update(axis=name,offset_mm=list(offset),open=["low","high"])
    return row


def _junctions(body, source):
    """Nonparallel internal cylinders sharing an actual nondegenerate B-Rep edge."""
    import ocp_core as oc
    from OCP.BRep import BRep_Tool
    by_edge = defaultdict(list)
    for face in oc.walk(body,oc.TopAbs_FACE):
        if face.Orientation()!=oc.TopAbs_REVERSED:
            continue
        surf = oc.BRepAdaptor_Surface(oc.TopoDS.Face_s(face))
        if surf.GetType()!=oc.GeomAbs_Cylinder:
            continue
        cyl = surf.Cylinder()
        v = list(cyl.Axis().Direction().Coord())
        origin = cyl.Axis().Location().Coord()
        axis = max(range(3),key=lambda j:abs(v[j]))
        if v[axis]<0:
            v = [-x for x in v]
        t = sum(a*b for a,b in zip(v,origin))
        point = _rounded(a-t*b for a,b in zip(origin,v))
        wall = dict(direction=_rounded(v),axis_point_mm=point,diameter_mm=round(2*cyl.Radius(),6))
        wall["axis_id"] = feature_id(source,"axis",[point,wall["direction"]])
        for edge in oc.walk(face,oc.TopAbs_EDGE):
            edge = oc.TopoDS.Edge_s(edge)
            if not BRep_Tool.Degenerated_s(edge):
                by_edge[hash(edge)].append((edge,wall))
    pairs = {}
    for neighbors in by_edge.values():
        for (e,a),(f,b) in itertools.combinations(neighbors,2):
            if not e.IsSame(f):
                continue
            if abs(sum(u*v for u,v in zip(a["direction"],b["direction"])))>=1-1e-5:
                continue
            walls = sorted([a,b],key=lambda x:x["axis_id"])
            key = feature_id(source,"junction",walls)
            pairs[key] = dict(id=key,walls=walls,evidence="SHARED_CYLINDER_EDGE")
    return [pairs[key] for key in sorted(pairs)]


def _wall_class(walls, reasons, trace):
    if trace.get("clear_core") and not trace.get("supported_rims"):
        return "INTERRUPTED_RIM"
    if any(a["high_mm"]>b["low_mm"]+1e-5 for a,b in zip(walls,walls[1:])):
        return "OVERLAPPING_WALL_SPANS"
    if "partial wall" in reasons:
        return "PARTIAL_ARC"
    if "unverified axial termination" in reasons:
        return "UNPROVEN_TERMINATION"
    return "INTERRUPTED_WALL_OR_CORE"


def catalog(body, source, probe=None):
    """Keep unresolved wall segments separate from measured passages and functional intent."""
    import bore_probe
    import ocp_core as oc
    from OCP.Standard import Standard_Failure
    if probe is None:
        probe = bore_probe.inspect(body)
    limits = oc.bounds(body,precise=True)
    rows = [_legacy(source,b) for b in probe["bores"]]
    known = {(b["axis"],tuple(b["offset_mm"])) for b in rows}
    groups = defaultdict(lambda:defaultdict(float))
    inclined = []
    for f in oc.cylinders(body):
        if not f["inside"]:
            continue
        k = max(range(3), key=lambda j:abs(f["axis"][j]))
        if abs(f["axis"][k]) < .9999999:
            inclined.append(f)
            continue
        offset = tuple(x for j,x in enumerate(f["origin"]) if j!=k)
        groups["XYZ"[k],offset][f["bounds"][k],f["bounds"][k+3],f["r"]] += f["angle"]
    unresolved = []
    for face in inclined:
        trace = {}
        try:
            row = _oblique(body,source,limits,face,trace)
        except (ValueError,RuntimeError,Standard_Failure):
            row = None
        if row:
            rows.append(row)
        else:
            unresolved.append(dict(reason="INCLINED_ENDS_UNVERIFIED",face=face,proof=trace,
                                   category="INTERRUPTED_RIM" if trace.get("clear_core") else "INCLINED"))
    for (axis,offset),walls in sorted(groups.items()):
        relevant = [f for f in probe["review"] if f.get("axis")==axis and f.get("offset")==list(offset)]
        if not relevant and (axis,offset) in known:
            continue
        reasons = sorted({f["reason"] for f in relevant})
        row = None
        trace = {}
        if ((axis,offset) not in known and reasons and
                set(reasons) <= {"interrupted or core","cannot link"}):
            try:
                row = _axial(body,source,limits,axis,offset,walls,trace)
            except (ValueError,RuntimeError,Standard_Failure):
                reasons.append("CORE_CHECK_FAILED")
        if row:
            rows.append(row)
        measured = [dict(low_mm=a,high_mm=b,diameter_mm=round(2*r,6),angle_rad=round(t,7))
                    for (a,b,r),t in sorted(walls.items())]
        if not row or len(row["stages"])!=len(walls):
            unresolved.append(dict(axis=axis,offset_mm=list(offset),walls=measured,
                                   category=_wall_class(measured,reasons,trace),
                                   reasons=reasons, proof=trace, related_id=row["id"] if row else None))
    rows.sort(key=lambda x:x["id"])
    require(len({r["id"] for r in rows})==len(rows), "ambiguous feature identity")
    for key,items in itertools.groupby(sorted((r for r in rows if "axis" in r),
                                              key=lambda r:(r["axis"],r["offset_mm"])),
                                       key=lambda r:(r["axis"],r["offset_mm"])):
        group = list(items)
        if len(group)>1:
            for row in group:
                row["coaxial_ids"] = sorted(other["id"] for other in group if other!=row)
    junctions = _junctions(body,source)
    for item in rows+unresolved:
        if "axis" in item:
            point = axis_point(item["axis"],item["offset_mm"],0)
            direction = [float(v==item["axis"]) for v in "XYZ"]
            axis_id = feature_id(source,"axis",[point,direction])
            item["axis_id"] = axis_id
            diameters = {t["diameter_mm"] for t in item.get("stages",item.get("walls",[]))}
            item["wall_junctions"] = [j["id"] for j in junctions
                                      if any(t["axis_id"]==axis_id and t["diameter_mm"] in diameters
                                             for t in j["walls"])]
        else:
            face = item.get("face")
            p = face["origin"] if face else item["stages"][0]["start_mm"]
            d = 2*face["r"] if face else item["stages"][0]["diameter_mm"]
            v = face["axis"] if face else item["direction"]
            t = sum(a*b for a,b in zip(p,v))/sum(a*a for a in v)
            point = [a-t*b for a,b in zip(p,v)]
            item["wall_junctions"] = [j["id"] for j in junctions if any(
                abs(u["diameter_mm"]-d)<1e-5 and math.dist(u["axis_point_mm"],point)<1e-4
                and abs(abs(sum(a*b for a,b in zip(u["direction"],v)))-1)<1e-5 for u in j["walls"])]
    for item in unresolved:
        item["status"] = "UNVERIFIED"
        item["id"] = feature_id(source,"candidate",item)
    return dict(source_sha256=source, bores=rows, junctions=junctions,
                candidates=sorted(unresolved,key=lambda x:x["id"]),
                scope="CYLINDRICAL_GEOMETRY_ONLY", status="REVIEW" if unresolved else "MEASURED")
