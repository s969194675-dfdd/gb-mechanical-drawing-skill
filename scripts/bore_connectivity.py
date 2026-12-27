"""Conservative reconstruction of orthogonal passages. Units are model mm."""
from collections import defaultdict
import math

from OCP.BRepAlgoAPI import BRepAlgoAPI_Common
from OCP.BRepPrimAPI import BRepPrimAPI_MakeCylinder
from OCP.TopAbs import TopAbs_OUT, TopAbs_IN, TopAbs_SOLID
from OCP.Standard import Standard_Failure
from OCP.TopExp import TopExp_Explorer
from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt


def point(axis, offset, z):
    p = list(offset)
    p.insert(axis, z)
    return p


def clear_sleeve(body, axis, offset, lo, hi, radius):
    """Reject even a thin transverse web or a core between two mouths."""
    direction = [0., 0., 0.]
    direction[axis] = 1.
    if radius <= .001 or hi-lo <= .001:
        return False
    frame = gp_Ax2(gp_Pnt(*point(axis, offset, lo)), gp_Dir(*direction))
    tool = BRepPrimAPI_MakeCylinder(frame, radius-.0001, hi-lo).Shape()
    common = BRepAlgoAPI_Common(body, tool)
    return (common.IsDone() and not common.Shape().IsNull() and
            not TopExp_Explorer(common.Shape(), TopAbs_SOLID).More())


def _ring(classifier, axis, offset, z, radius):
    # Require near-complete wall support on a section at each mouth.
    for i in range(16):
        a = (i+.37)*math.tau/16
        xy = [offset[0]+radius*math.cos(a), offset[1]+radius*math.sin(a)]
        classifier.Perform(gp_Pnt(*point(axis, xy, z)), 1e-7)
        if classifier.State() != TopAbs_IN:
            return False
    return True


def inspect_passages(body, groups, limits, classifier, bores, flags):
    """Rejoin only supported axial runs with cross drilling and two exterior mouths.

    Connections are evidence, not additional bores. A buried branch or a
    measured wall ending at a recess cannot authorize a through callout.
    """
    runs = defaultdict(list)
    for (axis, offset, lo, hi, radius), angle in groups.items():
        if abs(angle-math.tau) < .00001:
            runs[axis, offset].append([lo, hi, radius])
    ambiguous = {(f["axis"], tuple(f["offset"])) for f in flags
                 if f["reason"] == "interrupted or core"}
    evidence = []
    for (axis, offset), intervals in sorted(runs.items()):
        name = "XYZ"[axis]
        if (name, offset) not in ambiguous or len(intervals) > 12:
            continue
        spans = sorted(intervals)
        lo, hi = spans[0][0], max(s[1] for s in spans)
        if any(a[1] > b[0]+1e-5 and abs(a[2]-b[2]) > 1e-5 for a, b in zip(spans, spans[1:])):
            continue
        mouths = [abs(lo-limits[axis]) < 1e-5, abs(hi-limits[axis+3]) < 1e-5]
        try:
            hits = []
            for (other, xy), cross in runs.items():
                if axis == other:
                    continue
                ref = point(axis, offset, 0.)
                peer = point(other, xy, 0.)
                z, w = peer[axis], ref[other]
                d = abs(peer[3-axis-other]-ref[3-axis-other])
                for low, high, r in cross:
                    if not lo-r < z < hi+r or d >= r-1e-5:
                        continue
                    if not any(low-rad < w < high+rad and d < rad-1e-5
                               and start-r < z < end+r for start, end, rad in spans):
                        continue
                    center = point(axis, offset, z)
                    classifier.Perform(gp_Pnt(*center), 1e-7)
                    if classifier.State() == TopAbs_OUT:
                        hits.append((z, r, "XYZ"[other]))
            # Do not certify an isolated shoulder when its continuation was rejected,
            # including oblique cross-drilling without an axis-aligned peer.
            blocked = [f for f in flags if f.get("axis") == name and f.get("offset") == list(offset)
                       and f["reason"] == "interrupted or core"]
            for b in list(bores):
                if b["axis"] != name or tuple(b["offset"]) != offset:
                    continue
                if any(abs(f["high"]-b["stages"][0][0]) < 1e-5 or
                       abs(f["low"]-b["stages"][-1][1]) < 1e-5 for f in blocked):
                    bores.remove(b)
            info = dict(axis=name, offset=list(offset), measured=spans, mouths=mouths,
                        candidate_junctions=[list(x) for x in sorted(set(hits))], status="UNVERIFIED")
            evidence.append(info)
            if not hits or not all(mouths) or any(b["axis"] == name and tuple(b["offset"]) == offset for b in bores):
                continue
            joined = []
            for start, end, rad in spans:
                if joined and joined[-1][1] < start-1e-5:
                    if abs(joined[-1][2]-rad) > 1e-5 or not any(
                            z-r <= joined[-1][1]+1e-5 and z+r >= start-1e-5 for z, r, _ in hits):
                        break
                if joined and abs(joined[-1][2]-rad) < 1e-5:
                    joined[-1][1] = max(joined[-1][1], end)
                else:
                    joined.append([start, end, rad])
            if not joined or joined[-1][1] != hi:
                continue
            if not (_ring(classifier, axis, offset, lo+.001, joined[0][2]+.001) and
                    _ring(classifier, axis, offset, hi-.001, joined[-1][2]+.001)):
                continue
            try:
                if not all(clear_sleeve(body, axis, offset, *stage) for stage in joined):
                    continue
            except (RuntimeError, Standard_Failure):
                info["reason"] = "sleeve check failed"
                flags.append(dict(axis=name, offset=list(offset), reason=info["reason"]))
                continue
        except (RuntimeError, Standard_Failure):
            # No shoulder on this axis is certified without the junction evidence.
            bores[:] = [b for b in bores if (b["axis"], tuple(b["offset"])) != (name, offset)]
            flags.append(dict(axis=name, offset=list(offset), reason="junction classifier failed"))
            continue
        details = [dict(start_mm=x, end_mm=y, length_mm=round(y-x, 6),
                        radius_mm=r, diameter_mm=round(2*r, 6)) for x, y, r in joined]
        dia = [s["diameter_mm"] for s in details]
        info["status"] = "AXIAL_PASSAGE"
        bores.append(dict(axis=name, offset=list(offset), stages=joined, stage_details=details,
                          diameter_mm=dia[0] if len(dia)==1 else dia, open=["low", "high"],
                          kind="through" if len(dia)==1 else "stepped_through", intersecting=True))
        flags[:] = [f for f in flags if not (f.get("axis")==name and f.get("offset")==list(offset)
                    and f["reason"]=="interrupted or core")]
    return evidence
