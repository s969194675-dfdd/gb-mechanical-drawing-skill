"""Find complete straight bores using actual STEP solid occupancy, in local mm."""
from collections import defaultdict
from pathlib import Path
import math
if __name__ == "__main__":
    from _common import require_ocp_cli
    require_ocp_cli()

import ocp_core as sv
from OCP.TopAbs import TopAbs_IN,TopAbs_OUT
from bore_stack import classify
from OCP.IntCurvesFace import IntCurvesFace_ShapeIntersector
from OCP.gp import gp_Dir, gp_Lin
from OCP.Standard import Standard_Failure


def _open_channel(intersector, classifier, axis, offset, z, sign, end, radius, reach, trace):
    """Reject axial material beyond a cylinder, including a recessed drill tip.

    Two eccentric probes avoid relying on a singular cone apex. If the
    surrounding wall ends with the cylinder, require evidence of a lateral
    exit before discounting a remote wall across a cavity. An enlarged blind
    recess can also have an entirely clear lip.
    """
    clearance = min(.002, radius/1000)
    clear_lip = True
    for i in range(12):
        phi = (i+.371)*math.tau/12
        lip = [offset[0] + (radius+clearance)*math.cos(phi),
               offset[1] + (radius+clearance)*math.sin(phi)]
        lip.insert(axis, z+sign*clearance)
        classifier.Perform(sv.gp_Pnt(*lip), 1e-7)
        if classifier.State() != TopAbs_OUT:
            clear_lip = False
            break
    direction = [0., 0., 0.]
    direction[axis] = sign
    span = abs(end-z) + .001

    def lateral_exit():
        if not clear_lip:
            return False
        point = list(offset)
        point.insert(axis, z+sign*clearance)
        origin = sv.gp_Pnt(*point)
        classifier.Perform(origin, 1e-7)
        if classifier.State() != TopAbs_OUT:
            return False
        # A clear ray beyond the bounding box is sufficient evidence.
        # Enclosed or crooked cavities without one remain unverified.
        distances = []
        for i in range(24):
            angle = i*math.tau/24
            vec = [math.cos(angle), math.sin(angle)]
            vec.insert(axis, 0.)
            intersector.Perform(gp_Lin(origin, gp_Dir(*vec)), 0., reach)
            if not intersector.IsDone():
                return False
            if not intersector.NbPnt():
                return True
            distances.append(min(intersector.WParameter(k) for k in range(1, intersector.NbPnt()+1)))
        trace.update(lateral_range_mm=[round(min(distances), 6), round(max(distances), 6)],
                     evidence="WIDE_CAVITY_CANDIDATE" if max(distances) > 3*radius else "RECESS_OR_CAVITY")
        return False

    for frac in (0., .17, -.17):
        origin = [offset[0]+radius*frac, offset[1]+radius*frac*.31]
        origin.insert(axis, z)
        ray = gp_Lin(sv.gp_Pnt(*origin), gp_Dir(*direction))
        intersector.Perform(ray, 0., span)
        if not intersector.IsDone():
            return False
        cuts = sorted([0., span] + [intersector.WParameter(i)
                                    for i in range(1, intersector.NbPnt()+1)])
        for left, right in zip(cuts, cuts[1:]):
            if right-left <= 2e-7:
                continue
            pt = origin.copy()
            pt[axis] += sign*(left+right)*.5
            classifier.Perform(sv.gp_Pnt(*pt), 1e-7)
            if classifier.State() != TopAbs_OUT:
                return lateral_exit()
    return True


def _intervals(ray, axis, point, limits):
    """Return alternating transverse crossings only. Unknowns need the classifier."""
    from OCP.IntCurveSurface import IntCurveSurface_In, IntCurveSurface_Out
    start = limits[axis] - 1.
    origin = list(point)
    origin[axis] = start
    direction = [0., 0., 0.]
    direction[axis] = 1.
    try:
        ray.Perform(gp_Lin(sv.gp_Pnt(*origin), gp_Dir(*direction)),
                    0., limits[axis+3] - start + 1.)
        if not ray.IsDone() or not ray.NbPnt() or ray.NbPnt() % 2:
            return None
        cuts = []
        for i in range(1, ray.NbPnt()+1):
            expected = IntCurveSurface_In if i % 2 else IntCurveSurface_Out
            z = start + ray.WParameter(i)
            if (ray.State(i) != TopAbs_IN or ray.Transition(i) != expected
                    or not math.isfinite(z) or (cuts and z-cuts[-1] <= 1e-5)):
                return None
            cuts.append(z)
        return cuts
    except (RuntimeError, Standard_Failure):
        return None


def inspect(body):
    groups=defaultdict(float)
    stacks=defaultdict(list)
    flags=[]
    for c in sv.cylinders(body):
        if not c['inside']:continue
        idx=max(range(3),key=lambda i:abs(c['axis'][i]))
        if abs(c['axis'][idx])<.9999999:
            flags.append(dict(reason='inclined',face=c));continue
        offset=tuple(c['origin'][i] for i in range(3) if i!=idx)
        groups[idx,offset,c['bounds'][idx],c['bounds'][idx+3],c['r']]+=c['angle']
    limits = sv.bounds(body, precise=True)
    reach = math.dist(limits[:3], limits[3:]) + 1.
    intersector = IntCurvesFace_ShapeIntersector()
    intersector.Load(body, 1e-7)
    classifier=sv.BRepClass3d_SolidClassifier(body)
    failed = set()
    for (axis,offset,lo,hi,r),total in sorted(groups.items()):
        key=dict(axis='XYZ'[axis],offset=list(offset),low=lo,high=hi,
                 radius=r,radius_mm=round(r,6),diameter_mm=round(2*r,6))
        if abs(total-2*math.pi)>.00001:
            flags.append(dict(**key,reason='partial wall',angle=round(total,6),
                              angle_deg=round(math.degrees(total),3)));continue
        step=min(.002,(hi-lo)/1000,r/1000)
        rays = {}
        def state(z,dr=0,phi=0):
            p=[offset[0]+dr*math.cos(phi),offset[1]+dr*math.sin(phi)]
            p.insert(axis,z)
            if dr:
                key = dr, phi
                if key not in rays:
                    rays[key] = _intervals(intersector, axis, p, limits)
                cuts = rays[key]
                if cuts and all(abs(q-z) > 1e-5 for q in cuts):
                    return TopAbs_IN if sum(q < z for q in cuts) % 2 else TopAbs_OUT
            classifier.Perform(sv.gp_Pnt(*p),1e-7)
            return classifier.State()
        # A full 360-degree surface may still have an interrupted wall or central boss.
        try:
            if step<1e-5 or any(state(z)!=TopAbs_OUT or any(
                state(z,r-step,t)!=TopAbs_OUT or state(z,r+step,t)!=TopAbs_IN
                for t in [math.tau*(j+.371)/12 for j in range(12)])
                for z in (lo+step,lo+(hi-lo)*.5,hi-step)):
                flags.append(dict(**key,reason='interrupted or core'));continue
            blocked=[state(z) for z in (lo-step,hi+step)]
        except (RuntimeError, Standard_Failure):
            failed.add((axis, offset))
            flags.append(dict(**key, reason="solid classifier failed"))
            continue
        if any(q not in (TopAbs_IN,TopAbs_OUT) for q in blocked):
            flags.append(dict(**key,reason='ambiguous termination'));continue
        stacks[axis,offset].append([lo,hi,r,*[q==TopAbs_IN for q in blocked]])
    out=[]
    for (axis,offset),rows in sorted(stacks.items()):
        if (axis, offset) in failed:
            continue
        try:
            for rec in classify(rows):
                # Test complete open ends, never internal shoulders of stepped bores.
                uncertain = False
                for side in rec["open"]:
                    stage = rec["stages"][0 if side == "low" else -1]
                    sign = -1 if side == "low" else 1
                    trace = {}
                    z = stage[0 if sign < 0 else 1]
                    end = limits[axis if sign < 0 else axis+3]
                    if sign*(end-z) < 1e-6:
                        continue
                    try:
                        clear = _open_channel(intersector, classifier, axis, offset, z, sign, end, stage[2], reach, trace)
                    except (RuntimeError, Standard_Failure):
                        clear = False
                        trace["evidence"] = "CHANNEL_CHECK_FAILED"
                    if not clear:
                        flags.append(dict(axis='XYZ'[axis], offset=list(offset), side=side,
                                          stages=rec["stages"], reason="unverified axial termination", **trace))
                        uncertain = True
                if uncertain:
                    continue
                stage_details=[
                    dict(start_mm=round(s[0],6),end_mm=round(s[1],6),
                         length_mm=round(s[1]-s[0],6),radius_mm=round(s[2],6),
                         diameter_mm=round(2*s[2],6))
                    for s in rec['stages']
                ]
                diam=stage_details[0]['diameter_mm'] if len(stage_details)==1 else [d['diameter_mm'] for d in stage_details]
                out.append(dict(axis='XYZ'[axis],offset=list(offset),
                                diameter_mm=diam,stage_details=stage_details,**rec))
        except ValueError:
            flags.append(dict(axis='XYZ'[axis],offset=list(offset),reason='cannot link',rows=rows))
    from bore_connectivity import inspect_passages
    reliable = {k: v for k, v in groups.items() if k[:2] not in failed}
    connections = inspect_passages(body, reliable, limits, classifier, out, flags)
    return dict(bores=out, review=flags, connections=connections)


def inventory(path):
    return inspect(sv.shape(Path(path)))


if __name__=='__main__':
    import argparse,json
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('step')
    import sys
    args = ap.parse_args()
    try:
        print(json.dumps(inventory(args.step),ensure_ascii=False,indent=2,allow_nan=False))
    except (ValueError, RuntimeError, OSError, Standard_Failure) as exc:
        print(json.dumps(dict(status="UNVERIFIED", reason=str(exc) or type(exc).__name__,
                              next_step="check STEP readability and single-solid geometry")), file=sys.stderr)
        raise SystemExit(2)
