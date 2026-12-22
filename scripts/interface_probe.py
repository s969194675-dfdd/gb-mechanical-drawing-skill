"""Instance contact/overlap, cylindrical pairing, placement and view evidence."""
from OCP.BRepExtrema import BRepExtrema_DistShapeShape
import step_views as sv
from itertools import combinations


def interfaces(rows,shapes):
    results=[]
    for i,j in combinations(range(len(rows)),2):
        a,b=shapes[i],shapes[j]
        dist=BRepExtrema_DistShapeShape(a,b)
        sv.require(dist.IsDone(),'distance failure')
        gap=dist.Value()
        volume=0.
        if gap<=1e-5:
            common=sv.BRepAlgoAPI_Common(a,b)
            sv.require(common.IsDone(),'common failed')
            mass=sv.GProp_GProps()
            sv.BRepGProp.VolumeProperties_s(common.Shape(),mass)
            volume=abs(mass.Mass())
        matches=set()
        for u in sv.cylinders(a):
            for v in sv.cylinders(b):
                if u['inside']==v['inside']:continue
                k=max(range(3),key=lambda t:abs(u['axis'][t]))
                if min(abs(v['axis'][k]),abs(u['axis'][k]))<.999999:continue
                if any(abs(u['origin'][m]-v['origin'][m])>1e-5 for m in range(3) if m!=k):continue
                length=min(u['bounds'][k+3],v['bounds'][k+3])-max(u['bounds'][k],v['bounds'][k])
                if length<=1e-5:continue
                hole,pin=(u,v) if u['inside'] else (v,u)
                matches.add(('XYZ'[k],hole['r']*2,pin['r']*2,round(2*(hole['r']-pin['r']),6),round(length,6)))
        if matches or gap<1e-5:
            results.append(dict(paths=[rows[i]['path'],rows[j]['path']],gap=round(gap,6),
                                common_mm3=round(volume,6),coaxial_candidates=sorted(matches)))
    return results
