"""Nominals for Z-axis disks and concentric flange stacks. Units are model mm."""
import math
from collections import defaultdict

from _common import require
from feature_catalog import feature_id

EPS = 1e-5


def groups(source, center, bores):
    """Never infer an equal angular pitch from count and radius alone."""
    buckets = defaultdict(list)
    single = []
    for row in bores:
        xy = row["offset_mm"]
        radius = math.dist(xy,center)
        if radius <= EPS:
            single.append(row["id"])
            continue
        profile = tuple((s["diameter_mm"],s["start_mm"][2],s["end_mm"][2]) for s in row["stages"])
        buckets[profile].append((radius,row))
    rings = []
    for profile, candidates in sorted(buckets.items()):
        batch = []
        for radius,row in sorted(candidates,key=lambda p:(p[0],p[1]["id"])):
            if not batch or radius-batch[-1][0][0]>EPS:
                batch.append([])
            batch[-1].append((radius,row))
        for ring in batch:
            n = len(ring)
            def polar(pair):
                x,y = pair[1]["offset_mm"]
                return math.atan2(y-center[1],x-center[0]) % math.tau
            ring.sort(key=polar)
            angles = list(map(polar,ring))
            pitch = math.tau/n
            r0 = sum(r for r,_ in ring)/n
            ids = [row["id"] for r,row in ring]
            if n<3 or any(abs(a-angles[0]-i*pitch)*r0>EPS for i,a in enumerate(angles)):
                single.extend(ids)
                continue
            rings.append(dict(id=feature_id(source,"pattern",sorted(ids)),members=ids,count=n,
                              pitch_diameter_mm=round(2*r0,6),pitch_deg=360/n,
                              angles_deg=[round(math.degrees(a),6) for a in angles],
                              stages=[dict(diameter_mm=d,low_mm=a,high_mm=b,depth_mm=round(b-a,6))
                                      for d,a,b in profile]))
    return rings, sorted(single)


def plan(body, inventory):
    import ocp_core as oc
    from feature_catalog import _tube_clear
    source = inventory["source_sha256"]
    require(not inventory["candidates"], "unresolved wall evidence")
    for face in oc.walk(body,oc.TopAbs_FACE):
        surf = oc.BRepAdaptor_Surface(oc.TopoDS.Face_s(face))
        if surf.GetType()==oc.GeomAbs_Plane:
            require(abs(surf.Plane().Axis().Direction().Z())>1-1e-12, "non-axial end plane")
        else:
            require(surf.GetType()==oc.GeomAbs_Cylinder and
                    abs(surf.Cylinder().Axis().Direction().Z())>1-1e-12, "non-axial wall")
    shells = defaultdict(float)
    for wall in oc.cylinders(body):
        if not wall["inside"]:
            a,b = wall["bounds"][2::3]
            shells[a,b,wall["r"],tuple(wall["origin"][:2])] += wall["angle"]
    require(shells and all(abs(t-math.tau)<=EPS for t in shells.values()),"partial exterior")
    outer = sorted(shells)
    lo,hi = outer[0][0],outer[-1][1]
    center = list(outer[0][3])
    require(all(math.dist(p,center)<EPS and a<b for a,b,r,p in outer)
            and all(abs(a[1]-b[0])<EPS for a,b in zip(outer,outer[1:])), "nonconcentric stack")
    radius = max(r for a,b,r,p in outer)
    require(hi-lo<2*radius,"not a disk")
    bores = inventory["bores"]
    require(all(row.get("axis")=="Z" and row["kind"] in ("through","stepped_through")
                for row in bores), "unsupported bore type")
    require(len({row["id"] for row in bores})==len(bores),"duplicate bore")
    volume = sum(math.pi*r*r*(b-a) for a,b,r,p in outer)
    for row in bores:
        for stage in row["stages"]:
            p,q = stage["start_mm"],stage["end_mm"]
            r = stage["diameter_mm"]/2
            require(_tube_clear(body,p,q,r), "obstructed bore")
            volume -= math.pi*r*r*(q[2]-p[2])
    props = oc.GProp_GProps()
    oc.BRepGProp.VolumeProperties_s(body,props)
    require(abs(props.Mass()-volume)<=max(.0001,volume*1e-7), "unexplained material")
    hubs = [b for b in bores if math.dist(b["offset_mm"],center)<=EPS]
    require(len(hubs)<=1,"split center bore")
    groups_, other = groups(source,center,[b for b in bores if b not in hubs])
    core = hubs[0] if hubs else None
    profile = [dict(diameter_mm=2*r,low_mm=a,high_mm=b,length_mm=round(b-a,6)) for a,b,r,p in outer]
    flat = (len(outer)==1 and not other and len(groups_)<=1 and
            all(len(b["stages"])==1 and abs(b["stages"][0]["start_mm"][2]-lo)<EPS and
                abs(b["stages"][0]["end_mm"][2]-hi)<EPS for b in bores))
    return dict(id=feature_id(source,"disk",[center,profile]),source_sha256=source,
                center_mm=center,outer_mm=2*radius,thickness_mm=round(hi-lo,6),profile=profile,
                center_bore=core,patterns=groups_,unassigned=other,
                status="REVIEW" if other else "MEASURED", flat_audit_supported=flat)
