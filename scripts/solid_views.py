"""Rank review views for a prismatic stock with analytic cuts and measured CAD sections.
This is a sampling tool for choosing review material, not hidden-line removal.
"""
from _common import read_json as _read_json
import argparse
import json
import math
from pathlib import Path
import numpy as np
from section_paths import inspect
from solid_intervals import compile_solid, AmbiguousCut
from view_rank import select_views


def unpack(part):
    cuts=[]
    while part['kind']=='difference':
        cuts.append(part['right'])
        part=part['left']
    if part['kind']!='box' or not cuts or any(c['kind'] not in ('box','cylinder','sphere') for c in cuts):
        raise ValueError('expected box minus analytic cutters')
    return part,list(reversed(cuts))


def contains(tool,points):
    if tool['kind']=='box':
        return ((points>tool['lo']) & (points<tool['hi'])).all(axis=-1)
    if tool['kind']=='sphere':
        return np.linalg.norm(points-tool['center'],axis=-1)<tool['radius']
    vec=np.subtract(tool['b'],tool['a'])
    delta=points-tool['a']
    t=(delta@vec)/np.dot(vec,vec)
    dist=np.linalg.norm(delta-t[...,None]*vec,axis=-1)
    return (t>0)&(t<1)&(dist<tool['radius'])


def rank_solid(part,sections,grid=60,max_views=6):
    probe=compile_solid(part)
    base,tools=unpack(part)
    lo,hi=map(np.array,(base['lo'],base['hi']))
    size=hi-lo
    if type(grid)!=int or not 12<=grid<=256:raise ValueError('invalid face sample count')
    targets=['shape']
    ids=[f"{i+1}-{t['kind']}" for i,t in enumerate(tools)]
    for name,t in zip(ids,tools):
        targets.append(name+'-opening')
        if t['kind']!='box':targets.append(name+'-axial')
    options=[]
    samples={}
    unit=(np.arange(grid)+.5)/grid
    for axis in range(3):
        axes=[j for j in range(3) if j!=axis]
        u,v=axes
        for sign in (1,-1):
            name=('+' if sign>0 else '-')+'XYZ'[axis]
            points=np.empty((grid,grid,3))
            points[:,:,axis]=(lo[axis] if sign>0 else hi[axis])+sign*min(size)*1e-6
            points[:,:,u]=lo[u]+unit[None,:]*size[u]
            points[:,:,v]=lo[v]+unit[:,None]*size[v]
            masks=[contains(t,points) for t in tools]
            stack=np.sum(masks,axis=0)
            counts={q:int((m&(stack==1)).sum()) for q,m in zip(ids,masks)}
            samples[name]=counts
            hits=[k+'-opening' for k,n in counts.items() if n>=4]
            for kind in ('main','plain'):
                options.append(dict(id=name+'/'+kind,kind=kind,slot='axis'+str(axis),
                    covers=hits+(['shape'] if kind=='main' else []),area=float(size[u]*size[v]),
                    penalty=2*len(tools)-len(hits)*(2 if kind=='main' else 1),requires=[]))
    checks={}
    for cut in sections:
        label=cut['label']
        rec=inspect(cut,probe)
        normal=np.cross(cut['right'],cut['up'])
        hits=[]
        for name,t in zip(ids,tools):
            if t['kind']=='box': continue
            points=[t['center']] if t['kind']=='sphere' else [t['a'],t['b']]
            if any(abs(np.dot(np.subtract(p,cut['origin']),normal))>1e-5 for p in points):continue
            # The plane must carry intact material on both sides of at least
            # one central section of the tool, not merely contain its axis.
            if t['kind']=='sphere':
                v=np.array(cut['right'],dtype=float)
                centers=[np.array(t['center'])+np.array(cut['up'])*k*t['radius'] for k in (0,-.25,.25,-.5,.5)]
            else:
                axis=np.subtract(t['b'],t['a'])
                v=np.cross(normal,axis)
                v/=np.linalg.norm(v)
                centers=[np.array(t['a'])+axis*k for k in np.linspace(.02,.98,49)]
            r=t['radius']
            for c in centers:
                if not ((lo<c)&(c<hi)).all():continue
                if t['kind']=='sphere': r=math.sqrt(t['radius']**2-math.dist(c,t['center'])**2)
                try: intervals=probe(c.tolist(),v.tolist())
                except AmbiguousCut:continue
                if (any(abs(b+r)<1e-5 for a,b in intervals)
                        and any(abs(a-r)<1e-5 for a,b in intervals)):
                    hits.append(name+'-axial')
                    break
        checks[label]=dict(eligible=hits,readback=rec)
        if hits:
            options.append(dict(id='cut/'+label,kind='full',slot='cut/'+label,covers=hits,
                                area=float(cut['area']),penalty=3,requires=[]))
    res=select_views(targets,options,max_views=max_views,max_area=1e9)
    return dict(scope='review shortlist only',required=targets,views=res,samples=samples,
                cuts=checks,candidates=options,grid=grid)


if __name__=='__main__':
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('solid',type=Path)
    cli.add_argument('native',type=Path)
    cli.add_argument('--grid',type=int,default=60)
    args=cli.parse_args()
    result=rank_solid(_read_json(args.solid),
                      _read_json(args.native)['sections'],args.grid)
    print(json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False))
    raise SystemExit(int(result['views']['status']!='OK'))

