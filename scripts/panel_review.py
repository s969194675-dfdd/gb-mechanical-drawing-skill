"""Independent review of a restricted first-angle plate drawing. No CAD writes."""
from _common import read_json as _read_json, sha as sha, drawing_no
from shapely.geometry import Polygon, LineString, box
from shapely.ops import unary_union
from section_review import _linear_loop
from direct_diameter import check, heads, graphic
from sheet_scan import audit, get, xy, blocks, vertices, inspect_sheet





def read(p):
    return _read_json(p)


def numbers(values):
    return sorted(round(float(v),5) for v in values)


def segment(a,b):
    return sorted((tuple(round(v,5) for v in p) for p in (a,b)))


def expected_fill(key):
    w,h,d=key['size']
    return box(76,58,76+w,58+d).difference(unary_union([box(*a) for a in key['removed']]))


def inspect(path,key,receipt,source):
    code=key['code']
    native,=[r for r in receipt['sheets'] if r['code']==code]
    if native['source_sha256']!=source: raise ValueError('design changed')
    meta=inspect_sheet(path,native=receipt)
    items=audit.parse_dxf(path)[1]
    tags=lambda kind,layer:[e['tags'] for e in items if e['kind']==kind and get(e['tags'],8).startswith(layer)]
    flags=set()
    def require(ok,label):
        if not ok:flags.add(label)
    require(meta['drawing_no']==drawing_no(code) and meta['paper']=='A4','IDENTITY')
    require(not meta['unhandled'],'UNSUPPORTED')
    if meta['findings']:
        handles=set(native['layout']['diameters'])
        known=all(f['rule'] in ('TEXT_LINE','TEXT_TEXT','CROSS','OVERLAP')
                  and any(f[k].split('/')[0] in handles for k in ('a','b')) for f in meta['findings'])
        flags.add('DIAMETER_LAYOUT' if known else 'LAYOUT')
    require(native['layout']['kind']==key['kind'] and native['layout']['main']==key['main'],'PLAN')
    circles=sorted(tuple(round(v,5) for v in [*xy(t),2*float(get(t,40))]) for t in tags('CIRCLE','01'))
    require(circles==sorted(map(tuple,key['diameters'])),'BORE_SOURCE')
    # Concentric pilot diameters are read across the cut, not counted twice.
    mouths={}
    for x,y,dia in key['diameters']:
        mouths[x,y]=max(dia,mouths.get((x,y),0))
    direct=[[x,y,dia] for (x,y),dia in mouths.items()]
    from score_exercise import print_axes
    printed=print_axes(path.with_suffix('.pdf'),dict(bores=[[x,y,v/2] for x,y,v in direct]))
    require(all(c['long_cross'] for c in printed),'CENTER_STROKE')
    diam=check(path,direct)
    require(not diam['unmatched'],'UNEXPECTED_DIAMETER')
    for info in diam['checks']:flags.update(info['errors'])
    linear=tags('DIMENSION','07')
    expected=numbers(key['measure']+[dia for x,y,dia in key['diameters']])
    require(numbers([r[2] for r in native['dims']])==expected and
            numbers([get(t,42) for t in linear])==expected,'VALUE')
    require(all(r[1] in ('AcDbRotatedDimension','AcDbDiametricDimension') and
                abs(r[3]-1)<1e-7 and r[4] in ('','%%c<>') for r in native['dims']),'OVERRIDE')
    require({get(t,5) for t in linear}=={r[0] for r in native['dims']},'DIM_ID')
    pilots=[(x,dia) for x,y,dia in key['diameters'] if dia<mouths[x,y]]
    signed=[t for t in linear if get(t,1)]
    require(len(signed)==len(pilots),'SECTION_DIAMETER')
    for x,dia in pilots:
        ref=[t for t in signed if get(t,1)=='%%c<>' and abs(float(get(t,42))-dia)<.01
             and segment(xy(t,13),xy(t,14))==segment((x-dia/2,58+key['size'][2]),(x+dia/2,58+key['size'][2]))]
        if len(ref)!=1:
            flags.add('SECTION_DIAMETER')
            continue
        t=ref[0]
        a,b=(x-dia/2,xy(t)[1]),(x+dia/2,xy(t)[1])
        sub=blocks(path)[get(t,2)]
        solids=[[xy(e['tags'],i) for i in (10,11,12)] for e in sub if e['kind']=='SOLID']
        require(heads(solids,a,b,.01)==[1,1] and heads(graphic(path.with_suffix('.pdf'))[0],a,b,.20)==[1,1],
                'SECTION_ARROWS')
    seen=sorted(segment(xy(t),xy(t,11)) for t in tags('LINE','03'))
    require(seen==sorted(segment(q[:2],q[2:]) for q in key['hidden']),'HIDDEN_WALL')
    w,h,d=key['size']
    lower=box(76,58,76+w,58+d)
    loops=[vertices(t) for t in tags('LWPOLYLINE','01')]
    shapes=[Polygon(p) for p in loops if len(p)>3 and p[0]==p[-1]]
    require(any(p.equals(lower) for p in shapes),'PLAN_OUTLINE')
    upper=box(76,116,76+w,116+h)
    if key.get('notch'):
        nx,ny=key['notch']
        upper=upper.difference(box(76+w-nx,116+h-ny,76+w,116+h))
        require(any(segment(xy(t),xy(t,11))==segment((76+w-nx,58),(76+w-nx,58+d)) for t in tags('LINE','01')),'NOTCH')
    require(any(p.equals(upper) for p in shapes),'FRONT_OUTLINE')
    regions=[Polygon(_linear_loop(t)) for t in tags('HATCH','06')]
    total=sum(p.area for p in regions)
    require(abs(sum(r[1] for r in native['hatches'])-total)<.01,'NATIVE_FILL')
    if key['kind']=='plain':
        require(not regions,'UNEXPECTED_FILL')
    else:
        target=expected_fill(key)
        require(abs(target.area-key['material'])<.01,'BAD_KEY')
        actual=unary_union(regions)
        require(actual.difference(target).area<.01 and abs(total-actual.area)<.01,'WRONG_FILL')
        require(target.difference(actual).area<.01,'FILL')
        # Check exposed material boundaries independently of hatch paths.
        strokes=[LineString([xy(t),xy(t,11)]) for t in tags('LINE','01')]
        linework=unary_union(strokes+[lower.boundary])
        require(target.boundary.difference(linework.buffer(.005)).length<.01,'CUT_WALL')
        row=sorted(direct)
        expected_marks=[(42,row[0][1],-1),(219,row[-1][1],1)]
        geometry=[segment(xy(t),xy(t,11)) for t in tags('LINE','01')]
        for x,y,s in expected_marks:
            require(segment((x,y),(x+s*4.5,y)) in geometry,'CUT_ENDS')
        letters=[get(t,1) for t in tags('MTEXT','10')]
        require(letters.count('A')==2 and letters.count('A-A')==1,'CUT_LABEL')
        if key['kind']=='offset':
            for a,b in zip(row,row[1:]):
                if a[1]==b[1]: continue
                mid=(a[0]+a[2]/2+b[0]-b[2]/2)/2
                sign=1 if b[1]>a[1] else -1
                require(b[0]-b[2]/2>a[0]+a[2]/2+1.99,'JOG_CLEARANCE')
                for y,turn in ((a[1],sign),(b[1],-sign)):
                    require(any(len(p)==3 and abs(p[1][0]-mid)<.01 and abs(p[1][1]-y)<.01
                               and abs(p[2][0]-mid)<.01 and abs(p[0][1]-y)<.01
                               and (p[2][1]-y)*turn>0 for loop in loops for p in (loop,loop[::-1])),'JOG')
        else:
            axes=unary_union([LineString([xy(t),xy(t,11)]) for t in tags('LINE','04')])
            if len(row)>1:
                require(LineString([row[0][:2],row[-1][:2]]).difference(axes.buffer(.01)).length<.01,'ROW_AXIS')
    return dict(code=code,status='REVIEW' if flags else 'PASS_SCOPED',issues=sorted(flags),
                diameter=diam,section_diameters=pilots,measured_area=round(total,4),plan=native['layout'],
                native_dims=len(native['dims']),findings=meta['findings'],sha256=native['sha256'])

