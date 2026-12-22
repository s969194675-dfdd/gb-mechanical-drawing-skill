"""Candidate projection and plane selection for machined plates, in model mm."""
from _common import read_json as _read_json
import argparse
import json
import math
from pathlib import Path
from view_rank import select_views

AXES='XYZ'


def num(v):
    if type(v) not in (int,float) or not math.isfinite(v):
        raise ValueError('finite real geometry required')
    return v


def decode(part):
    """Positive viewing direction points into the workpiece. Negative views mirror U."""
    stock=list(map(num,part['stock']))
    if len(stock)!=3 or min(stock)<=0 or not part['holes']:
        raise ValueError('stock and bores required')
    axis=part['holes'][0]['axis']
    if axis not in [s+a for s in '+-' for a in AXES]:
        raise ValueError('unsupported direction')
    i=AXES.index(axis[1])
    u,v=(i-1)%3,(i+1)%3
    width,height,thick=stock[u],stock[v],stock[i]
    nx,ny=map(num,part.get('notch',[0,0]))
    if not (0<=nx<width and 0<=ny<height and bool(nx)==bool(ny)):
        raise ValueError('invalid upper-right step')
    bores=[]
    for hole in part['holes']:
        pt=list(map(num,hole['entry']))
        if (len(pt)!=3 or hole['axis']!=axis or pt[i]!=(0 if axis[0]=='+' else thick)):
            raise ValueError('only parallel normal bores from one face supported')
        x=pt[u] if axis[0]=='+' else width-pt[u]
        y=pt[v]
        r=num(hole['diameter'])/2
        depth=num(hole['depth'])
        ds,level=map(num,hole.get('seat',[0,0]))
        outer=ds/2 if ds else r
        if (not (0<depth<=thick and r>0 and 0<=level<depth)
                or (('seat' in hole) and not (outer>r and level>0))
                or min(x,width-x,y,height-y)<=outer
                or math.hypot(max(width-nx-x,0),max(height-ny-y,0))<=outer):
            raise ValueError('invalid bore, depth, step or counterbore')
        bores.append(dict(x=x,y=y,r=r,end=depth,outer=outer,level=level))
    bores.sort(key=lambda b:b['x'])
    if any(math.hypot(a['x']-b['x'],a['y']-b['y'])<=a['outer']+b['outer']
           for j,a in enumerate(bores) for b in bores[:j]):
        raise ValueError('intersecting bores require review')
    return axis,width,height,thick,nx,ny,bores


def choose(part, *, max_area=50000, budget=100000):
    axis,w,h,d,nx,ny,bores=decode(part)
    needs=['profile','thickness']
    for j,b in enumerate(bores):
        needs += ['opening'+str(j),'span'+str(j)]
        if b['end']<d: needs+=['bottom'+str(j)]
        if b['level']: needs+=['shoulder'+str(j)]
    intr=[f for f in needs if f.startswith(('shoulder','bottom'))]
    candidates=[]
    cuts={}
    def add(name,kind,slot,covers,area,cost,depends=()):
        candidates.append(dict(id=name,kind=kind,slot=slot,covers=covers,area=area,
                               penalty=cost,requires=list(depends)))
    for sign in '+-':
        for j,a in enumerate(AXES):
            direction=sign+a
            face=direction[1]==axis[1]
            visible=['profile'] if face else ['thickness']
            if face:
                visible+=['opening'+str(q) for q,b in enumerate(bores)
                          if direction==axis or (b['end']==d and not b['level'])]
            add(direction,'main','main',visible,math.prod(part['stock'])/part['stock'][j],
                0 if direction==axis else 2 if face else 6)
    # Each side projection requires an axial main view. Transverse positions in
    # the front view determine the cutting planes, including the offset jogs.
    for orient,run,level,length,span in [('top','x','y',w,h),('side','y','x',h,w)]:
        seq=sorted(enumerate(bores),key=lambda pair:pair[1][run])
        bounds=[(b[run]-b['outer'],b[run]+b['outer']) for _,b in seq]
        gaps=[(a[1],b[0]) for a,b in zip(bounds,bounds[1:])]
        separate=all(hi-lo>=2 for lo,hi in gaps)
        visible=['thickness']+['span'+str(j) for j,b in seq]
        if not separate:
            continue
        area=length*d
        cost=0 if orient=='top' else 2
        add(orient+'-plain','plain',orient,visible,area,cost+len(bores),[axis])
        for plane in sorted({b[level] for _,b in seq}):
            hits=[j for j,b in seq if b[level]==plane]
            # Off-axis cuts through another opening would be partial chords.
            if any(abs(b[level]-plane)<=b['outer'] for j,b in seq if j not in hits):
                continue
            ident=orient+'-full-'+str(plane)
            cover=['thickness']+[f for f in needs if f.startswith(('span','bottom','shoulder'))
                                  and any(f in (f'span{j}',f'bottom{j}',f'shoulder{j}') for j in hits)]
            add(ident,'full',orient,cover,area,cost+4,[axis])
            cuts[ident]=dict(levels=[plane],jogs=[],hits=hits)
        levels=[b[level] for _,b in seq]
        if len(set(levels))>1:
            points=[(lo+hi)/2 for lo,hi in gaps]
            jogs=[(x,y,z) for x,y,z in zip(points,levels,levels[1:]) if y!=z]
            ident=orient+'-offset'
            add(ident,'offset',orient,visible+intr,area,cost+6+len(jogs),[axis])
            cuts[ident]=dict(levels=levels,jogs=jogs,hits=[j for j,_ in seq])
    rank=select_views(needs,candidates,max_views=3,max_area=max_area,budget=budget)
    rank.update(required=needs,candidates=candidates,
                cuts={k:v for k,v in cuts.items() if k in rank['chosen']})
    return rank


if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('spec',type=Path)
    args=ap.parse_args()
    try:
        results=[dict(code=p['code'],**choose(p)) for p in _read_json(args.spec)]
    except (KeyError,TypeError,ValueError,OSError) as e:
        ap.error(str(e))
    print(json.dumps(results,ensure_ascii=False,indent=2))
    raise SystemExit(int(any(r['status']!='OK' for r in results)))

