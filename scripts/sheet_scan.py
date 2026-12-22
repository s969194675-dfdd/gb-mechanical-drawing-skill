"""Read-only GB/T template discovery from DXF entities, dimension blocks and their print PDF."""
from _common import read_json as _read_json, sha
import argparse
from collections import Counter
import json
import math
from pathlib import Path
import re

import fitz
from shapely import affinity
from shapely.geometry import box, LineString, Point, Polygon
from shapely.ops import unary_union
from shapely.errors import GEOSException


import audit_gb_drawing as audit
from release_gate import title_candidates
from drawing_io import blocks as blocks, with_blocks, open_pdf
from collision_index import conflicts


def get(tags, k, default=''):
    return audit.get_tag(tags, k, default)


def xy(tags, k=10):
    return (float(get(tags,k,0)),float(get(tags,k+10,0)))


def vertices(t):
    xs=[float(v) for k,v in t if k==10]
    ys=[float(v) for k,v in t if k==20]
    pts=list(zip(xs,ys,strict=True))
    if int(get(t,70,0)) & 1 and pts and pts[-1]!=pts[0]:
        pts.append(pts[0])
    return pts


def curve(kind,t):
    if kind=='LINE':
        return LineString([xy(t),xy(t,11)])
    if kind=='LWPOLYLINE':
        if any(float(v)!=0 for k,v in t if k==42):
            return None
        pts=vertices(t)
        return LineString(pts) if len(pts)>1 else None
    if kind=='SPLINE':
        from scipy.interpolate import BSpline
        import numpy as np
        d=int(get(t,71))
        knots=[float(v) for k,v in t if k==40]
        pts=list(zip([float(v) for k,v in t if k==10],[float(v) for k,v in t if k==20], strict=True))
        if not 1<=d<=5 or len(knots)!=len(pts)+d+1 or any(k==41 for k,v in t) or len(pts)>4096:
            return None
        spline=BSpline(knots,pts,d,extrapolate=False)
        q=np.unique(knots[d:-d])
        param=np.unique(np.concatenate([np.linspace(a,b,17) for a,b in zip(q,q[1:])]))
        return LineString(spline(param))
    if kind not in ('CIRCLE','ARC'):
        return None
    x,y=xy(t)
    r=float(get(t,40))
    if not r>0 or not math.isfinite(r):
        raise ValueError('invalid arc radius')
    a,b=(0,360) if kind=='CIRCLE' else (float(get(t,50)),float(get(t,51)))
    if b<=a:
        b+=360
    if not 0 < b-a <= 360:
        raise ValueError('invalid arc sweep')
    n=max(8,math.ceil(math.radians(b-a)*math.sqrt(r/.08)))
    if n>20000:
        raise ValueError('curve sampling budget')
    return LineString([(x+r*math.cos(p),y+r*math.sin(p)) for i in range(n+1)
                       for p in [math.radians(a+(b-a)*i/n)]])


def label(t):
    text=''.join(v for k,v in t if k in (3,1))
    text=re.sub(r'\\U\+([0-9A-Fa-f]{4})',lambda m: chr(int(m[1],16)),text)
    text=re.sub(r'\\[WTQHAFCf][^;]*;', '', text)
    return re.sub('%%[cCdDpP]','Ø',text).replace('{','').replace('}','').strip()


def envelope(t):
    """Approximate one GB SHX text box, not an exact glyph outline."""
    x,y=xy(t)
    txt=label(t)
    if not txt:
        return None
    h=float(get(t,40))
    pos=int(get(t,71,5))-1
    if not (0<=pos<9 and h>0):
        raise ValueError('invalid MTEXT attachment')
    rows=txt.split('\\P')
    # \S upper^ lower; has stacked, scaled fields. Never count escape bytes as ink.
    def width(row):
        def plain(s):
            # Approximate GB_FS advances from the AutoCAD practice sheet.
            def advance(ch):
                if ch in '1.:,;。，“”':
                    return .22
                if ch.isspace():
                    return .30
                return .51 if ord(ch)>255 else .40
            return sum(map(advance,s))
        total=0.
        end=0
        for m in re.finditer(r'\\S([^;]*);',row):
            total+=plain(row[end:m.start()])+.714*max(plain(s.strip()) for s in re.split(r'[\^/#]',m[1]))
            end=m.end()
        return total+plain(row[end:])
    w=max(width(r) for r in rows)*h
    w=max(w,.3*h)
    height=h*((1.52 if '\\S' in txt else 1)+1.55*(len(rows)-1))
    left=x-(pos%3)*w/2
    low=y-(2-pos//3)*height/2
    shape=box(left,low,left+w,low+height)
    angle=math.degrees(math.atan2(*xy(t,11)[::-1])) if get(t,11)!='' else float(get(t,50,0))
    return affinity.rotate(shape,angle,origin=(x,y))


def discover(entities):
    groups={'11':[],'12':[]}
    for e in entities:
        t=e['tags']
        layer=get(t,8)[:2]
        if e['kind']=='LWPOLYLINE' and layer in groups:
            pts=vertices(t)
            if len(pts)==5 and pts[0]==pts[-1]:
                p=Polygon(pts)
                if p.is_valid and p.area>0 and abs(p.area-p.envelope.area)<1e-5:
                    groups[layer].append(p)
    if len(groups['11']) < 2 or not groups['12']:
        raise ValueError('cannot identify drawing frame/title block')
    page=max(groups['12'],key=lambda p:p.area)
    frame,title=sorted(groups['11'],key=lambda p:-p.area)[:2]
    a,b,w,h=page.bounds
    paper=audit.detect_paper(w-a,h-b)
    if (not paper or abs(a)+abs(b)>1e-5 or not page.covers(frame) or not frame.covers(title)
            or abs(title.bounds[2]-frame.bounds[2])+abs(title.bounds[1]-frame.bounds[1])>.01):
        raise ValueError('incompatible sheet template')
    expected=audit.PAPER_DIMS[paper]
    if max(abs(v-u) for v,u in zip(frame.bounds,(expected[2],expected[3],w-expected[3],h-expected[3])))>.1:
        raise ValueError('unexpected margins')
    x0,y0,x1,y1=title.bounds
    columns={}
    for e in entities:
        t=e['tags']
        if e['kind']=='LINE' and get(t,8).startswith('11'):
            (x,y),(u,v)=xy(t),xy(t,11)
            if abs(x-u)<1e-6 and abs(min(y,v)-y1)<1e-6 and x in (x0,x1):
                columns[x]=max(y,v)
    bom=None
    if len(columns)==2 and abs(columns[x0]-columns[x1])<.01:
        bom=box(x0,y1,x1,columns[x0])
    return paper,frame,title,bom


def merge_views(view_boxes):
    """Approximate candidate view envelopes by grouping nested or adjacent contour extents."""
    boxes=[box(*b) for b in view_boxes if b[0]<b[2] and b[1]<b[3]]
    # Single strokes can form an external boundary even without a closed polyline.
    boxes.extend(box(b[0]-.001,b[1]-.001,b[2]+.001,b[3]+.001)
                 for b in view_boxes if b[0]==b[2] or b[1]==b[3])
    for _ in range(5):
        if not boxes:
            return []
        union=unary_union([b.buffer(.25,quad_segs=1,join_style='mitre') for b in boxes])
        bounds=[(x+.25,y+.25,u-.25,v-.25) for p in getattr(union,'geoms',[union])
                for x,y,u,v in [p.bounds]]
        if len(bounds)==len(boxes):
            break
        boxes=[box(*b) for b in bounds]
    return sorted([[round(n,3) for n in b] for b in bounds if b[2]-b[0]>=4 and b[3]-b[1]>=4])


def recognize(path, *, need_pdf=True, native=None, parsed_blocks=None):
    path=Path(path)
    if path.suffix.lower()!='.dxf':
        raise ValueError('expected a DXF file')
    parsed,definitions=with_blocks(path) if parsed_blocks is None else parsed_blocks
    ents=parsed[1]
    paper,frame,title,bom=discover(ents)
    printed=path.with_suffix('.pdf')
    if need_pdf:
        with open_pdf(printed) as pdf:
            if len(pdf)!=1 or audit.detect_paper(pdf[0].rect.width*25.4/72,pdf[0].rect.height*25.4/72)!=paper:
                raise ValueError('paper and PDF disagree')
            a,b=title_candidates(path,printed,paper,parsed_dxf=parsed,pdf_document=pdf)
        if len(a)!=1 or a!=b:
            raise ValueError('title not unique or print identity mismatch')
        code=a[0]
    else:
        a=[label(e['tags']) for e in ents if e['kind']=='MTEXT' and title.covers(Point(xy(e['tags'])))
           and re.fullmatch(r'[A-Z][A-Z0-9]{0,15}-[A-Z]\d+',label(e['tags']))]
        if len(a)!=1:
            raise ValueError('missing or ambiguous title')
        code=a[0]
    boxes={}
    if native is not None:
        rows=[r for r in native['sheets'] if code == r['code'] or code.endswith('-'+r['code'])]
        if len(rows)!=1 or rows[0]['readonly_reopen'] is not True:
            raise ValueError('missing or ambiguous native record')
        r=rows[0]
        for candidate in (path,printed,path.with_suffix('.dwg')):
            if sha(candidate)!=r['sha256'][candidate.name]:
                raise ValueError('stale native record: '+candidate.name)
        boxes=r['labels']
        expected={get(e['tags'],5) for e in ents if e['kind']=='MTEXT' and not int(get(e['tags'],67,0))}
        if not boxes or set(boxes)!=expected:
            raise ValueError('incomplete native MTEXT set')
    assembly=bool(bom is not None and any(get(e['tags'],8).startswith('13') for e in ents))
    if not re.fullmatch(r'[A-Z][A-Z0-9]{0,15}-[A-Z]\d+',code) or (re.search(r'(?:^|-)A\d+$',code) and not assembly):
        raise ValueError('unrecognized drawing number or missing assembly evidence')
    objs,labels,missing,view_bounds,insert_views=[],{},Counter(),[],[]
    counts=Counter()
    table_text=[]
    icon_circles=Counter(xy(e['tags']) for e in ents if e['kind']=='CIRCLE'
                         and get(e['tags'],8).startswith('12') and title.contains(Point(xy(e['tags']))))

    def add(key,role,geom,owner=None,content=''):
        if geom is None or geom.is_empty or not geom.is_valid:
            missing['invalid_'+role]+=1
            return
        item=dict(id=key,kind=role,geom=geom)
        if owner:
            item['owner']=owner
        objs.append(item)
        if content:
            labels[key]=content[:48]

    add('@title','zone',title)
    if bom is not None:
        add('@bom','zone',bom)
    for e in ents:
        t=e['tags']
        layer=get(t,8)[:2]
        h=get(t,5)
        kind=e['kind']
        if int(get(t,67,0)) or int(get(t,60,0)):
            missing['hidden_or_paperspace']+=1
            continue
        if layer in ('11','12'):
            continue
        if kind=='MTEXT':
            p=Point(xy(t))
            in_table=title.covers(p) or (bom is not None and bom.covers(p))
            if in_table and layer=='10' and (title.covers(p) or assembly):
                counts['table_labels']+=1
                table_text.append(h)
            if h in boxes:
                x0,y0,x1,y1=boxes[h]
                if not (all(math.isfinite(v) for v in boxes[h]) and x0<x1 and y0<y1):
                    raise ValueError('invalid native text bounds')
                geom=box(x0,y0,x1,y1)
                if not geom.buffer(.05).covers(Point(xy(t))):
                    raise ValueError('native bounds disagree with insertion point')
            else:
                geom=envelope(t)
            add(h,'text',geom,content=label(t))
            continue
        if kind=='DIMENSION':
            counts['dimensions']+=1
            sub=definitions.get(get(t,2),[])
            if not sub:
                missing['dimension_block']+=1
            for part in sub:
                st=part['tags']
                name=h+'/'+get(st,5)
                if part['kind']=='MTEXT':
                    add(name,'text',envelope(st),h,label(st))
                elif part['kind']=='LINE':
                    g=curve('LINE',st)
                    angle=math.radians(float(get(t,50,0)))
                    (x,y),(u,v)=g.coords
                    axial=abs((u-x)*math.sin(angle)-(v-y)*math.cos(angle))<1e-5
                    # Extensions may legitimately cross. Keep them for text intrusion tests.
                    add(name,'rail' if axial else 'outline',g,h)
                    counts['rail_lines' if axial else 'extension_lines']+=1
                elif part['kind']=='ARC':
                    add(name,'rail',curve('ARC',st),h)
                elif part['kind'] not in ('POINT','SOLID'):
                    missing['DIM_'+part['kind']]+=1
            continue
        if kind=='INSERT':
            block=get(t,2)
            records=definitions.get(block,[])
            if not records or not layer=='01' or float(get(t,50,0))!=0 or int(get(t,70,1))!=1 or int(get(t,71,1))!=1:
                missing['unexpanded_insert']+=1
                continue
            sx,sy,dx,dy=float(get(t,41,1)),float(get(t,42,1)),*xy(t)
            bounds=[]
            for part in records:
                st=part['tags']
                g=curve(part['kind'],st)
                if g is None:
                    missing['INSERT_'+part['kind']]+=1
                    continue
                counts['insert_'+part['kind']]+=1
                g=affinity.affine_transform(g,[sx,0,0,sy,dx,dy])
                add(h+'/'+get(st,5),'outline',g)
                bounds.append(g.bounds)
            if bounds:
                insert_views.append([min(b[0] for b in bounds),min(b[1] for b in bounds),
                                     max(b[2] for b in bounds),max(b[3] for b in bounds)])
            continue
        if kind in ('HATCH','SOLID','POINT'):
            counts[kind.lower()]+=1
            continue
        g=curve(kind,t)
        if g is None:
            missing[kind]+=1
            continue
        if layer=='04' and kind=='LINE' and title.contains(g) and any(
                n==2 and g.distance(Point(center))<1e-6 for center,n in icon_circles.items()):
            counts['projection_icon_axes']+=1
            continue
        if layer=='01':
            view_bounds.append(g.bounds)
        role='leader' if layer in ('07','13') and kind=='LINE' else 'outline'
        add(h,role,g)
    views=merge_views(view_bounds)+insert_views
    if counts['dimensions'] and not any(o['kind']=='rail' for o in objs):
        missing['no_dimension_rails']+=1
    if not views:
        raise ValueError('no supported views')
    counts['oblique_leader_segments']=sum(e['kind']=='LINE' and get(e['tags'],8).startswith(('07','13'))
                              and abs(xy(e['tags'])[1]-xy(e['tags'],11)[1])>1e-6
                              and abs(xy(e['tags'])[0]-xy(e['tags'],11)[0])>1e-6 for e in ents)
    meta=dict(drawing_no=code,paper=paper,mode='assembly' if assembly else 'part',
              pdf_checked=need_pdf,native_labels=len(boxes),frame=list(frame.bounds),title=list(title.bounds),
              bom=list(bom.bounds) if bom is not None else None,views=views,counts=dict(counts),
              extracted=dict(Counter(o['kind'] for o in objs)),unhandled=dict(missing))
    return meta,objs,labels,set(table_text)

def inspect_sheet(path, *, layout=False, native=None, parsed_blocks=None):
    meta,objects,labels,table_text=recognize(path,native=native,parsed_blocks=parsed_blocks)
    by_id={o['id']:o for o in objects}
    frame=box(*meta['frame'])
    zones=[o for o in objects if o['kind']=='zone']
    issues=[]
    for hit in conflicts(objects,meta['frame']):
        if hit['rule']=='ZONE' and (hit['a'] in table_text or hit['b'] in table_text):
            continue  # table fields occupy their own template; text vs text still checked
        issues.append(hit)
    inner=[(z['id'],z['geom'].buffer(-.15)) for z in zones]
    outer=frame.buffer(1e-5)
    for obj in objects:
        if obj['kind']!='outline':
            continue
        geom=obj['geom']
        if not outer.covers(geom):
            issues.append(dict(rule='FRAME',a=obj['id'],b=''))
        for zid,z in inner:
            if geom.intersects(z):
                issues.append(dict(rule='ZONE',a=obj['id'],b=zid))
    for hit in issues:
        a,b=hit['a'],hit['b']
        geom=by_id[a]['geom']
        contact=geom.intersection(by_id[b]['geom']) if b else geom.difference(frame)
        center=contact.centroid
        if contact.is_empty or not contact.buffer(.01).covers(center):
            center=(geom if contact.is_empty else contact).representative_point()
        hit['xy_mm']=[round(center.x,3),round(center.y,3)]
        if hit['rule']=='OVERLAP':
            hit['overlap_mm']=round(contact.length,5)
            hit['segments_mm']=[[[round(x,4),round(y,4)] for x,y in by_id[k]['geom'].coords]
                                for k in (a,b)]
        hit['labels']={h:labels[h] for h in (a,b) if h in labels}
    meta.update(status='REVIEW' if issues else ('PARTIAL' if meta['unhandled'] else 'CLEAR_SCOPED'),
                findings=issues)
    if layout:
        meta['layout_hint']=dict(frame=meta['frame'],views=meta['views'],
                                 obstacles=[list(z['geom'].bounds) for z in zones]+
                                           [list(o['geom'].bounds) for o in objects
                                            if o['kind']=='text' and o['id'] not in table_text])
    return meta


def html_review(path, results):
    """Write a new, offline-only review page with local PDF clips, never annotate source PDFs."""
    import html
    import base64
    def esc(v):
        return html.escape(str(v))
    names=dict(TEXT_TEXT='文字重叠',TEXT_LINE='线穿过文字',CROSS='标注线交叉',OVERLAP='标注线重合',
               ZONE='侵入标题栏或明细栏',FRAME='越出内图框')
    parts=['''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>图面冲突复核</title>
<style>body{font:16px/1.65 "Microsoft YaHei",sans-serif;margin:3em auto;max-width:1120px;color:#20334a;padding:0 22px}
header{border-top:5px solid #17696c}h1{margin:.6em 0}section{border-top:1px solid #d8e3e9;padding:1em 0}
h2{margin:0}article{background:#f5f7fa;padding:16px;border-radius:6px;break-inside:avoid}
div{display:grid;grid-template-columns:repeat(auto-fit,minmax(275px,1fr));gap:14px}
img{width:100%;display:block;margin:10px 0}strong{color:#a23b1c}small{color:#496174}p{max-width:78ch}</style>
<header><h1>图面冲突复核</h1><p>纸面坐标从左下起算，单位 mm。放大图取自原 PDF，关闭批注。
文字框为估算，需结合实际墨迹复查。未报告冲突仅表示已覆盖的规则没有命中。</p></header>''']
    for src, rec in results:
        parts.append('<section><h2>'+esc(rec.get('drawing_no',src.name))+'</h2>')
        if 'reason' in rec:
            parts.append('<strong>证据不足 · '+esc(rec['reason'])+'</strong></section>')
            continue
        parts.append('<p>'+esc(rec['paper'])+' · '+str(len(rec['views']))+' 个候选视图区 · '+
                     str(len(rec['findings']))+' 处待看 · '+esc(rec['status'])+'</p>')
        if rec.get('native_labels'):
            parts.append('<p>已按图纸指纹校验原生多行文字范围，共 '+str(rec['native_labels'])+' 项。</p>')
        if rec['unhandled']:
            parts.append('<p>未覆盖 '+esc(rec['unhandled'])+'</p>')
        parts.append('<div>')
        with fitz.open(src.with_suffix('.pdf')) as doc:
            page=doc[0]
            w,h=audit.PAPER_DIMS[rec['paper']][:2]
            for f in rec['findings']:
                x,y=f['xy_mm']
                cx,cy=x*page.rect.width/w,(1-y/h)*page.rect.height
                crop=fitz.Rect(cx-52,cy-32,cx+52,cy+32) & page.rect
                parts.append('<article><strong>'+names[f['rule']]+'</strong> · '+esc(f['rule']))
                if not crop.is_empty:
                    pix=page.get_pixmap(dpi=330,clip=crop,annots=False)
                    encoded=base64.b64encode(pix.tobytes('png')).decode('ascii')
                    parts.append('<img alt="待复核位置" src="data:image/png;base64,'+encoded+'">')
                if f['rule']=='OVERLAP':
                    parts.append('<p>两个实体重合 '+str(f['overlap_mm'])+' mm，打印时重合部分只显示一条线。</p>')
                    for handle,coords in zip((f['a'],f['b']),f['segments_mm']):
                        parts.append('<small>'+esc(handle)+' · '+esc(coords[0])+' → '+esc(coords[-1])+'</small><br>')
                parts.append('<small>('+str(x)+', '+str(y)+') · '+esc(f['a'])+' '+esc(f['b'])+'</small></article>')
        parts.append('</div></section>')
    with Path(path).open('x',encoding='utf8') as f:
        f.write(''.join(parts)+'</html>')


def run(source, *, layout=False, html_path=None,native=None):
    source=Path(source)
    inputs=sorted(source.glob('*.dxf')) if source.is_dir() else [source]
    if not inputs:
        raise ValueError('no DXF drawings')
    results=[]
    for path in inputs:
        try:
            r=inspect_sheet(path,layout=layout,native=native)
        except (KeyError, ValueError, OSError, TypeError, RuntimeError, IndexError, ArithmeticError, ImportError, GEOSException) as exc:
            r=dict(status='UNVERIFIED',reason=str(exc))
        results.append((path,r))
    if html_path is not None:
        html_review(html_path,results)
    status=Counter(row['status'] for _,row in results)
    return dict(status='UNVERIFIED' if status['UNVERIFIED'] else
                ('REVIEW' if status['REVIEW'] or status['PARTIAL'] else 'CLEAR_SCOPED'),
                checked=len(inputs),states=dict(status),
                rules=dict(Counter(f['rule'] for _,row in results for f in row.get('findings',[]))),
                sheets={p.name:r for p,r in results})


if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('source',type=Path,help='A DXF with matching PDF, or a flat directory')
    ap.add_argument('--layout',action='store_true',help='include candidate view and existing text zones')
    ap.add_argument('--html',type=Path,help='create a new local evidence page')
    ap.add_argument('--native-receipt',type=Path,help='optional trusted native MTEXT bounds for this matched DWG/DXF/PDF set')
    ap.add_argument('--summary',action='store_true')
    args=ap.parse_args()
    try:
        native=_read_json(args.native_receipt) if args.native_receipt else None
        data=run(args.source,layout=args.layout,html_path=args.html,native=native)
    except (OSError,ValueError) as exc:
        ap.error(str(exc))
    if args.summary:
        data['sheets']={k:{n:v for n,v in row.items() if n in
            ('status','drawing_no','paper','mode','reason','unhandled','findings')} for k,row in data['sheets'].items()}
    print(json.dumps(data,ensure_ascii=False,allow_nan=False,indent=2))
    raise SystemExit({'CLEAR_SCOPED':0,'REVIEW':1,'UNVERIFIED':2}[data['status']])
