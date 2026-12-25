"""Find complete straight bores using actual STEP solid occupancy, in local mm."""
from collections import defaultdict
from pathlib import Path
import math
import step_views as sv
from OCP.TopAbs import TopAbs_IN,TopAbs_OUT
from bore_stack import classify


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
    classifier=sv.BRepClass3d_SolidClassifier(body)
    for (axis,offset,lo,hi,r),total in sorted(groups.items()):
        key=dict(axis='XYZ'[axis],offset=list(offset),low=lo,high=hi,
                 radius=r,radius_mm=round(r,6),diameter_mm=round(2*r,6))
        if abs(total-2*math.pi)>.00001:
            flags.append(dict(**key,reason='partial wall',angle=round(total,6),
                              angle_deg=round(math.degrees(total),3)));continue
        step=min(.002,(hi-lo)/1000,r/1000)
        def state(z,dr=0,phi=0):
            p=[offset[0]+dr*math.cos(phi),offset[1]+dr*math.sin(phi)]
            p.insert(axis,z)
            classifier.Perform(sv.gp_Pnt(*p),1e-7)
            return classifier.State()
        # A full 360-degree surface may still have an interrupted wall or central boss.
        if step<1e-5 or any(state(z)!=TopAbs_OUT or any(
            state(z,r-step,t)!=TopAbs_OUT or state(z,r+step,t)!=TopAbs_IN
            for t in [math.tau*(j+.371)/12 for j in range(12)])
            for z in (lo+step,lo+(hi-lo)*.5,hi-step)):
            flags.append(dict(**key,reason='interrupted or core'));continue
        blocked=[state(z) for z in (lo-step,hi+step)]
        if any(q not in (TopAbs_IN,TopAbs_OUT) for q in blocked):
            flags.append(dict(**key,reason='ambiguous termination'));continue
        stacks[axis,offset].append([lo,hi,r,*[q==TopAbs_IN for q in blocked]])
    out=[]
    for (axis,offset),rows in sorted(stacks.items()):
        try:
            for rec in classify(rows):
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
    return dict(bores=out,review=flags)


def inventory(path):
    return inspect(sv.shape(Path(path)))


if __name__=='__main__':
    import argparse,json
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('step')
    print(json.dumps(inventory(ap.parse_args().step),ensure_ascii=False,indent=2))
