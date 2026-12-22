"""Compare projected geometry, native dimensions, diameter graphics and cut material.
Use an independently pinned STEP file, the final DXF/PDF/DWG and the read-only receipt.
"""
from _common import read_json as _read_json, drawing_no
import argparse
import json
import math
from pathlib import Path
from shapely.geometry import LineString, Point, Polygon
from shapely.ops import unary_union
from shapely.affinity import translate
from sheet_scan import inspect_sheet, get, xy, blocks, audit
from direct_diameter import check as check_diameter
from dimension_network import audit as network
from solid_probe import hatch_region

EPS=.01

def need(ok,msg):
    if not ok:raise ValueError(msg)

def design(model):
    """Independent feature graph in model coordinates, no drawing handles."""
    w,d,h=model['size']
    axes=dict(X={'left':0,'right':w},Y={'near':0,'far':d},Z={'bottom':0,'top':h})
    rows=[]
    def edge(axis,a,b,name):
        rows.append(dict(id=name,axis=axis,a=a,b=b,value=axes[axis][b]-axes[axis][a]))
    for axis,name in zip('XYZ',('width','depth','height')):
        edge(axis,*axes[axis],name)
    for axis,col in [('X',0),('Z' if model['axis']=='Y' else 'Y',1)]:
        previous=next(iter(axes[axis]))
        for index,pos in enumerate(sorted({pt[col] for pt in model['holes']}),1):
            node=f'{axis}.hole.{index}'
            axes[axis][node]=pos
            edge(axis,previous,node,node)
            previous=node
    if model['kind']=='guide':
        a,b,c,e=model['shoulders']
        axes['X'].update(L=a,I=b,J=c,R=e)
        axes['Z'].update(flange=model['through'],floor=model['floor'])
        for u,v,name in [('left','L','shoulder_offset'),('L','R','rib_width'),
                         ('L','I','slot_offset'),('I','J','slot_width')]:
            edge('X',u,v,name)
        edge('Z','bottom','flange','base_thickness')
        edge('Z','floor','top','slot_depth')
    axes['D']={'minus':0,'plus':model['holes'][0][2]*2}
    edge('D','minus','plus','drill_diameter')
    for stations in axes.values():
        positions=sorted(stations.values())
        need(all(b-a>2*EPS for a,b in zip(positions,positions[1:])),'ambiguous stations')
    return axes,rows


def features(model,loc):
    k,x,y,z=(loc[q] for q in ('scale','x','y0','z0'))
    circles=[]
    lines={'01':[],'03':[]}
    shapes=[]
    def tr(p,b):return x+k*p[0],b+k*p[1]
    sec=model.get('section')
    for b,v in [(z,sec['projection'] if sec else model['front']),(y,model['plan'])]:
        for key,layer in [('lines','01'),('hidden','03')]:
            for p,q in v[key]:
                lines[layer].append(LineString([tr(p,b),tr(q,b)]))
        for a,c,r in v['circles']:circles.append((*tr((a,c),b),r*k))
    if sec:
        for loop in sec['loops']:
            shell,*holes=[[tr(p,z) for p in ring] for ring in loop]
            shapes.append(Polygon(shell,holes))
        for p,delta in [(x-32,-5.5),(x+k*model['size'][0]+7,5.5)]:
            b=y+k*sec['y']
            lines['01'].append(LineString([(p,b),(p+delta,b)]))
    return lines,circles,shapes


def compare_regions(ents,targets,row):
    actual={get(e['tags'],5):hatch_region(e['tags']) for e in ents if e['kind']=='HATCH'}
    native=dict(row['hatches'])
    need(len(targets)==len(actual)==len(native) and actual.keys()==native.keys(),'hatch count')
    for handle,g in actual.items():
        need(abs(native[handle]-g.area)<.01,'native hatch mismatch')
    remaining=list(actual.values())
    errors=[]
    for wanted in targets:
        i=min(range(len(remaining)),key=lambda j:wanted.symmetric_difference(remaining[j]).area)
        got=remaining.pop(i)
        errors.append(wanted.symmetric_difference(got).area)
        need(errors[-1]<.01 and len(got.interiors)==len(wanted.interiors),'material mismatch')
    return dict(count=len(actual),holes=sum(len(g.interiors) for g in targets),
                paper_area=sum(g.area for g in targets),max_difference=max(errors,default=0))


def projections(model,loc,ents,row):
    lines,circles,expected=features(model,loc)
    def tags(kind,layer):
        return [e['tags'] for e in ents if e['kind']==kind and get(e['tags'],8).startswith(layer)]
    anchors=[]
    for layer in ('01','03','04'):
        actual=[LineString([xy(t),xy(t,11)]) for t in tags('LINE',layer)]
        if layer!='04':
            a=unary_union(actual)
            b=unary_union(lines[layer])
            need(len(actual)==len(lines[layer]) and abs(a.length-b.length)<EPS and
                 (a.is_empty and b.is_empty or a.hausdorff_distance(b)<EPS),'edge mismatch '+layer)
        if layer!='03':anchors.extend(actual)
    actual=sorted([(*xy(t),float(get(t,40))) for t in tags('CIRCLE','01')])
    need(len(actual)==len(circles) and all(math.dist(a,b)<EPS for a,b in zip(actual,sorted(circles))),
         'hole projection mismatch')
    for x,y,r in actual:
        for j in (0,1):
            p=[x,y];q=[x,y]
            p[j]-=r+2
            q[j]+=r+2
            need(any(LineString([xy(t),xy(t,11)]).buffer(.01).covers(LineString([p,q]))
                     for t in tags('LINE','04')),'missing centerline')
    for e in ents:
        t=e['tags']
        if e['kind'] in ['LINE','CIRCLE','HATCH','DIMENSION']:
            need(not any(int(get(t,i,0)) for i in [60,67]),'invisible or layout geometry')
    return unary_union(anchors),dict(mouths=len(actual),visible=len(lines['01']),hidden=len(lines['03']),
                                   hatch=compare_regions(ents,expected,row))


def grade(model,loc,ents,path,row):
    axes,required=design(model)
    anchors,geometry=projections(model,loc,ents,row)
    k,x,y,z=(loc[q] for q in ('scale','x','y0','z0'))
    defs=blocks(path)
    actual={h:(kind,value,scale,text) for h,kind,value,scale,text in row['dims']}
    mapped=[]
    unmapped=[]
    dia=[]
    for e in ents:
        if e['kind']!='DIMENSION':continue
        t=e['tags']
        h=get(t,5)
        try:
            kind=int(get(t,70))&15
            need(kind in (0,3) and get(t,8).startswith('07'),'unsupported dimension')
            obj,value,mult,override=actual.pop(h)
            need(obj==('AcDbRotatedDimension' if kind==0 else 'AcDbDiametricDimension')
                 and abs(mult-1/k)<1e-6 and abs(value-float(get(t,42)))<EPS
                 and override==get(t,1),'DWG/DXF or scale mismatch')
            if kind==3:
                a,b=xy(t),xy(t,15)
                center=[(u+v)/2 for u,v in zip(a,b)]
                count=len(model['holes'])
                matches=[p for p in features(model,loc)[1] if math.dist(center,p[:2])<EPS]
                need(len(matches)==1,'unbound diameter')
                dia.append([*matches[0][:2],2*matches[0][2]/k]+([count] if count>1 else []))
                mapped.append(dict(id=h,axis='D',a='minus',b='plus',value=value,reference=False))
                continue
            angle=float(get(t,50,0))%180
            need(min(angle,abs(angle-90),180-angle)<.001,'not orthogonal')
            vertical=abs(angle-90)<.001
            a,b=xy(t,13),xy(t,14)
            need(max(anchors.distance(Point(p)) for p in (a,b))<EPS,'detached endpoint')
            _,depth,height=model['size']
            origins=[(axis,o) for axis,o,r in [('Y',y,depth),('Z',z,height)]
                     if all(o-4<=p[1]<=o+k*r+4 for p in (a,b))]
            need(len(origins)==1,'ambiguous view')
            axis,o=origins[0] if vertical else ('X',x)
            u,v=[(p[int(vertical)]-o)/k for p in (a,b)]
            def station(pos):
                hit=[key for key,t in axes[axis].items() if abs(t-pos)<EPS]
                need(len(hit)==1,'unbound station')
                return hit[0]
            left,right=station(u),station(v)
            need(left!=right and abs(abs(v-u)-value)<EPS,'non-geometric value')
            texts=[get(part['tags'],1) for part in defs[get(t,2)] if part['kind']=='MTEXT'
                   and not int(get(part['tags'],60,0))]
            ref=override=='(<>)'
            need(override in ('','<>','(<>)') and len(texts)==1,'manual override or missing block')
            label=texts[0]
            if ref:
                need(label.startswith('(') and label.endswith(')'),'reference formatting')
                label=label[1:-1]
            need(abs(float(label)-value)<EPS,'wrong dimension text')
            mapped.append(dict(id=h,axis=axis,a=left,b=right,value=math.copysign(value,v-u),reference=ref))
        except (ValueError,TypeError,KeyError) as exc:
            unmapped.append([h,str(exc)])
    diameter=check_diameter(path,dia,scale=k) if dia else dict(status='MISSING')
    graph=network(required,mapped)
    ok=not (actual or unmapped) and graph['status']=='PASS' and diameter['status']=='PASS_DIRECT'
    return dict(geometry=geometry,graph=graph,expected=required,observed=mapped,
                unmatched=unmapped,native_only=list(actual),diameter=diameter,complete=ok)


def check_oblique(folder,ents,row):
    from section_paths import inspect,reconstruct
    from solid_intervals import compile_solid
    node=Path(__file__).resolve().parents[1]/'references/fixtures/n05_solid.json'
    probe=compile_solid(_read_json(node))
    cases=json.loads((folder/'native_sections.json').read_text('utf8'))['sections']
    need([c['label'] for c in cases]==['AX','NORMAL','T36','POCKET'],'section identity')
    want=[([38,0,24],[.6,0,.8],[0,1,0]),([38,0,24],[.8,0,-.6],[0,1,0]),
          ([0,0,36],[1,0,0],[0,.96,.28]),([0,-15,0],[1,0,0],[0,0,1])]
    targets=[]
    facts=[]
    for c,(x,y),frame in zip(cases,[(94,157),(221,157),(94,77),(221,77)],want,strict=True):
        need(all(math.dist(c[t],v)<1e-6 for t,v in zip(('origin','right','up'),frame)),'wrong plane')
        facts.append(inspect(c,probe))
        g=reconstruct(c)
        l,b,r,t=g.bounds
        targets.extend(translate(p,x-(l+r)/2,y-(b+t)/2) for p in g.geoms)
    need(facts==row['layout']['checks'],'native evidence differs')
    return dict(checks=facts,hatch=compare_regions(ents,targets,row),scope='MATERIAL_ONLY')


def review(folder,code,source):
    from step_views import extract,sha
    from solid_sheets import plan
    native=json.loads((folder/'native_readback.json').read_text('utf8'))
    row,=[s for s in native['sheets'] if s['code']==code]
    need(row['readonly_reopen'] and row['source_sha256']==sha(source),'source identity')
    path,=folder.glob(drawing_no(code)+'_*.dxf')
    for ext in ('.dwg','.dxf','.pdf'):
        f=path.with_suffix(ext)
        need(row['sha256'][f.name]==sha(f),'changed '+ext)
    result=inspect_sheet(path,native=native)
    ok=result['status']=='CLEAR_SCOPED'
    ents=audit.parse_dxf(path)[1]
    if code=='N18':
        need(row['source_sha256']=='5f52a514db24831e05a43d4ea859151712e9c90d6f718b959a2b6314a303c578','training model')
        details=check_oblique(folder,ents,row)
    else:
        m=extract(source)
        need(json.loads((folder/(code+'.json')).read_text('utf8'))==json.loads(json.dumps(m)),
             'derived projection changed')
        loc=plan(m)
        need(all(row['layout'][k]==v for k,v in loc.items()),'unexpected registration')
        details=grade(m,loc,ents,path,row)
        ok=ok and details['complete']
    return dict(status=('PASS_SECTION' if code=='N18' else 'PASS_GEOMETRY') if ok else 'REVIEW',
                drawing=code,source=source.name,scan=result,**details)


def main():
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('folder',type=Path)
    cli.add_argument('code')
    cli.add_argument('source',type=Path)
    args=cli.parse_args()
    try:
        result=review(args.folder,args.code,args.source)
        print(json.dumps(result,ensure_ascii=False,allow_nan=False,indent=2))
        return int(result['status']=='REVIEW')
    except (OSError,TypeError,ValueError,KeyError,IndexError,ArithmeticError,ImportError,RuntimeError) as e:
        print(json.dumps(dict(status='UNVERIFIED',message=str(e)),ensure_ascii=False))
        return 2

if __name__=='__main__':
    raise SystemExit(main())
