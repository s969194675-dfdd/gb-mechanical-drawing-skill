"""Read-only GB/T template discovery from DXF entities, dimension blocks and their print PDF."""
from _common import drawing_no, print_json, strict_json, sha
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
import drawing_profile as dp
import sheet_normalize as sn
from release_gate import title_candidates, verified_title
from drawing_io import blocks as blocks, with_blocks, open_pdf, read_sheet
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
    return dp.entity_curve(kind, t, strict=True)


def label(t):
    return dp.clean_mtext_label(t)


def envelope(t, *, kind='MTEXT'):
    """Approximate one GB SHX text box, not an exact glyph outline."""
    txt=label(t)
    if not txt:
        return None
    if kind=='MTEXT':
        h=float(get(t,40))
        pos=int(get(t,71,5))-1
        if not (0<=pos<9 and h>0):
            raise ValueError('invalid MTEXT attachment')
    return dp.text_envelope(t, kind=kind)


def discover(entities, profile=None, *, layer_table=None):
    prof=dp.resolve_profile(profile)
    thick_boxes=[]
    thin_boxes=[]
    for e in entities:
        t=e['tags']
        if int(get(t,67,0)) or int(get(t,60,0)):
            continue
        ly=get(t,8)
        is_ft=prof.entity_has_role(e,'frame_thick',layer_table=layer_table)
        is_fn=(prof.entity_has_role(e,'frame_thin',layer_table=layer_table)
               or prof.entity_has_role(e,'paper_edge',layer_table=layer_table)
               or prof.is_paper_edge_layer(ly))
        if e['kind']=='LWPOLYLINE' and (is_ft or is_fn):
            pts=vertices(t)
            if len(pts)==5 and pts[0]==pts[-1]:
                p=Polygon(pts)
                if p.is_valid and p.area>0 and abs(p.area-p.envelope.area)<1e-5:
                    if is_ft:
                        thick_boxes.append(p)
                    if is_fn:
                        thin_boxes.append(p)
    if len(thick_boxes) < 2 or not thin_boxes:
        raise ValueError('cannot identify drawing frame/title block')
    page=max(thin_boxes,key=lambda p:p.area)
    frame,title=sorted(thick_boxes,key=lambda p:-p.area)[:2]
    a,b,w,h=page.bounds
    paper=audit.detect_paper(w-a,h-b)
    if (not paper or abs(a)+abs(b)>1e-5 or not page.covers(frame) or not frame.covers(title)
            or abs(title.bounds[2]-frame.bounds[2])+abs(title.bounds[1]-frame.bounds[1])>.5):
        raise ValueError('incompatible sheet template')
    expected=audit.PAPER_DIMS[paper]
    if max(abs(v-u) for v,u in zip(frame.bounds,(expected[2],expected[3],w-expected[3],h-expected[3])))>.5:
        raise ValueError('unexpected margins')
    x0,y0,x1,y1=title.bounds
    columns={}
    for e in entities:
        t=e['tags']
        if e['kind']=='LINE' and prof.entity_has_role(e,'frame_thick',layer_table=layer_table):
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


def load_native_receipt(path):
    """An explicit file cannot silently turn into an estimate."""
    native = strict_json(path)
    if not isinstance(native, dict) or not isinstance(native.get("sheets"), list):
        raise ValueError("invalid native receipt")
    return native


def native_boxes(path, code, ents, native):
    """Validate one matching readback and its complete model-space MTEXT evidence."""
    printed = path.with_suffix(".pdf")
    # Older training sessions store a short exercise key, e.g. P01.
    def matches(key):
        return isinstance(key, str) and (code == key or (
            re.fullmatch(r"[A-Z][0-9]+", key) and drawing_no(key) == code))
    rows=[r for r in native['sheets'] if matches(r['code'])]
    if len(rows)!=1 or rows[0]['readonly_reopen'] is not True:
        raise ValueError('missing or ambiguous native record')
    r=rows[0]
    for candidate in (path,printed,path.with_suffix('.dwg')):
        if sha(candidate)!=r['sha256'][candidate.name]:
            raise ValueError('stale native record: '+candidate.name)
    boxes=r['labels']
    expected=[e['tags'] for e in ents if e['kind']=='MTEXT' and not int(get(e['tags'],67,0))]
    if (not isinstance(boxes,dict) or not boxes or len(boxes)!=len(expected)
            or set(boxes)!={get(t,5) for t in expected}):
        raise ValueError('incomplete native MTEXT set')
    for t in expected:
        rect=boxes[get(t,5)]
        if not isinstance(rect,list) or len(rect)!=4 or not all(
                type(v) in (float,int) and math.isfinite(v) for v in rect):
            raise ValueError('invalid native text bounds')
        x0,y0,x1,y1=rect
        if not (x0<x1 and y0<y1):
            raise ValueError('invalid native text bounds')
        if not box(*rect).buffer(.05).covers(Point(xy(t))):
            raise ValueError('native bounds disagree with insertion point')
    return boxes


def recognize(path, *, need_pdf=True, native=None, parsed_blocks=None, profile=None, layout_name=None, normalized=None, pdf_document=None):
    path=Path(path)
    if path.suffix.lower()!='.dxf':
        raise ValueError('expected a DXF file')
    if normalized is None:
        if parsed_blocks is None:
            parsed,definitions,bbases=read_sheet(path)
        else:
            parsed,definitions=parsed_blocks
            bbases=sn.read_block_bases(path) if (path.is_file() and definitions) else {}
        tables,ents=parsed
        expand_all=profile not in (None,'gb_skill') and not (
            isinstance(profile,dp.DrawingProfile) and profile.is_default_gb_skill
        )
        normalized=sn.normalize_parsed(tables,ents,definitions,block_bases=bbases,
                                       expand_all_inserts=expand_all,layout_name=layout_name)
    norm_dxf=normalized.checked()
    tables,ents,definitions=norm_dxf.tables,norm_dxf.entities,norm_dxf.blocks
    parsed=(tables,ents)
    ltab=dp.parse_layer_table(tables)
    prof=dp.bind_profile(profile,tables,ents)
    paper,frame,title,bom=discover(ents,profile=prof,layer_table=ltab)
    printed=path.with_suffix('.pdf')
    if need_pdf:
        with open_pdf(printed,pdf_document) as pdf:
            if len(pdf)!=1 or audit.detect_paper(pdf[0].rect.width*25.4/72,pdf[0].rect.height*25.4/72)!=paper:
                raise ValueError('paper and PDF disagree')
            a,b=title_candidates(path,printed,paper,parsed_dxf=parsed,pdf_document=pdf,profile=prof)
        code=verified_title(a,b,prof)
    elif prof.is_default_gb_skill:
        a,_=title_candidates(path,None,paper,parsed_dxf=parsed,profile=prof)
        code=verified_title(a,None,prof)
    else:
        tx0,ty0,tx1,ty1=title.bounds
        dn_col_x=tx0+(tx1-tx0)*0.65
        entries=[]
        for e in ents:
            t=e['tags']
            if int(get(t,60,0)) or int(get(t,67,0)):
                continue
            if e['kind'] in ('MTEXT','TEXT'):
                pt_xy=xy(t,11) if (e['kind']=='TEXT' and (int(get(t,72,0)) or int(get(t,73,0))) and get(t,11)!='') else xy(t)
                if title.covers(Point(pt_xy)):
                    in_col=pt_xy[0]>=dn_col_x
                    for hit_code,has_pref in dp.extract_drawing_no_matches(prof,label(t),search=not prof.is_default_gb_skill):
                        entries.append((hit_code,has_pref,in_col))
        a=dp.select_drawing_no_candidates(entries)
        if len(a)!=1:
            raise ValueError('missing or ambiguous title')
        code=a[0]
    boxes = {} if native is None else native_boxes(path, code, ents, native)
    assembly=bool(bom is not None and any(prof.entity_has_role(e,'balloon',layer_table=ltab) for e in ents))
    if not prof.match_drawing_no(code) or (prof.is_default_gb_skill and re.search(r'(?:^|-)A\d+$',code) and not assembly):
        raise ValueError('unrecognized drawing number or missing assembly evidence')
    objs,labels,missing,view_bounds,insert_views=[],{},Counter(),[],[]
    counts=Counter()
    table_text=[]
    icon_circles=Counter(xy(e['tags']) for e in ents if e['kind']=='CIRCLE'
                         and prof.entity_has_role(e,'frame_thin',layer_table=ltab) and title.contains(Point(xy(e['tags']))))

    circles=[(xy(e["tags"]),float(get(e["tags"],40))) for e in ents
             if e["kind"]=="CIRCLE" and prof.entity_has_role(e,"contour",layer_table=ltab)
             and not int(get(e["tags"],60,0)) and not int(get(e["tags"],67,0))]

    def add(key,role,geom,owner=None,content='',diameter=None):
        if geom is None or geom.is_empty or not geom.is_valid:
            missing['invalid_'+role]+=1
            return
        item=dict(id=key,kind=role,geom=geom)
        if owner:
            item['owner']=owner
        if diameter is not None:
            item["diameter"]=diameter
        objs.append(item)
        if content:
            labels[key]=content[:48]

    add('@title','zone',title)
    if bom is not None:
        add('@bom','zone',bom)
    for e in ents:
        t=e['tags']
        ly=get(t,8)
        h=get(t,5)
        kind=e['kind']
        if int(get(t,67,0)) or int(get(t,60,0)):
            missing['hidden_or_paperspace']+=1
            continue
        if prof.is_frame_entity(e,layer_table=ltab) or (prof.is_exempt_layer(ly) and not prof.entity_role_rules):
            continue
        if kind in ('MTEXT','TEXT'):
            pt_xy=xy(t,11) if (kind=='TEXT' and (int(get(t,72,0)) or int(get(t,73,0))) and get(t,11)!='') else xy(t)
            p=Point(pt_xy)
            in_table=title.covers(p) or (bom is not None and bom.covers(p))
            if in_table and prof.entity_has_role(e,'text_notes',layer_table=ltab) and (title.covers(p) or assembly):
                counts['table_labels']+=1
                table_text.append(h)
            if kind=='MTEXT' and h in boxes:
                geom=box(*boxes[h])
            else:
                geom=envelope(t,kind=kind)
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
                    dim_type=int(get(t,70,0)) & 15
                    angle=math.radians(float(get(t,50,0)))
                    if dim_type in (1,3,4):
                        first,second=(13,14) if dim_type==1 else (10,15)
                        if all(get(t,k)!='' for k in (first,second,first+10,second+10)):
                            a0,b0=xy(t,first),xy(t,second)
                            if math.dist(a0,b0)<1e-7:
                                missing["dimension_direction"]+=1
                            angle=math.atan2(b0[1]-a0[1],b0[0]-a0[0])
                        else:
                            missing["dimension_direction"]+=1
                    (x,y),(u,v)=g.coords
                    axial=abs((u-x)*math.sin(angle)-(v-y)*math.cos(angle))<1e-5
                    # Extensions may legitimately cross. Keep them for text intrusion tests.
                    diameter=None
                    if axial and dim_type==3 and all(get(t,k)!='' for k in (10,20,15,25)):
                        mid=tuple((p+q)/2 for p,q in zip(a0,b0))
                        rad=math.dist(a0,b0)/2
                        if any(math.dist(mid,c)<1e-5 and abs(rad-r)<1e-5 for c,r in circles):
                            diameter=(mid,rad)
                    add(name,'rail' if axial else 'outline',g,h,diameter=diameter)
                    counts['rail_lines' if axial else 'extension_lines']+=1
                elif part['kind']=='ARC':
                    add(name,'rail',curve('ARC',st),h)
                elif part['kind'] not in ('POINT','SOLID'):
                    missing['DIM_'+part['kind']]+=1
            continue
        if kind=='INSERT':
            block=get(t,2)
            records=definitions.get(block,[])
            if not records or not prof.layer_has_role(ly,'contour') or float(get(t,50,0))!=0 or int(get(t,70,1))!=1 or int(get(t,71,1))!=1:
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
        if prof.entity_has_role(e,'center',layer_table=ltab) and kind=='LINE' and title.contains(g) and any(
                n==2 and g.distance(Point(center))<1e-6 for center,n in icon_circles.items()):
            counts['projection_icon_axes']+=1
            continue
        if prof.entity_has_role(e,'contour',layer_table=ltab):
            view_bounds.append(g.bounds)
        role='leader' if (prof.entity_has_role(e,'dimension',layer_table=ltab) or prof.entity_has_role(e,'balloon',layer_table=ltab)) and kind=='LINE' else 'outline'
        add(h,role,g)
    views=merge_views(view_bounds)+insert_views
    if counts['dimensions'] and not any(o['kind']=='rail' for o in objs):
        missing['no_dimension_rails']+=1
    if not views:
        raise ValueError('no supported views')
    counts['oblique_leader_segments']=sum(
        e['kind']=='LINE'
        and (prof.entity_has_role(e,'dimension',layer_table=ltab) or prof.entity_has_role(e,'balloon',layer_table=ltab))
        and abs(xy(e['tags'])[1]-xy(e['tags'],11)[1])>1e-6
        and abs(xy(e['tags'])[0]-xy(e['tags'],11)[0])>1e-6
        for e in ents
    )
    un_roles=prof.unaudited_roles(ents,mode='assembly' if assembly else 'part',layer_table=ltab)
    meta=dict(drawing_no=code,paper=paper,mode='assembly' if assembly else 'part',
              profile=prof.summary(),profile_status=prof.profile_status,unaudited_roles=un_roles,
              pdf_checked=need_pdf,native_labels=len(boxes),frame=list(frame.bounds),title=list(title.bounds),
              bom=list(bom.bounds) if bom is not None else None,views=views,counts=dict(counts),
              extracted=dict(Counter(o['kind'] for o in objs)),unhandled=dict(missing))
    if norm_dxf.normalized:
        meta['normalization']=norm_dxf.summary()
    return meta,objs,labels,set(table_text)

def inspect_sheet(path, *, layout=False, native=None, parsed_blocks=None, profile=None, layout_name=None, normalized=None, pdf_document=None):
    meta,objects,labels,table_text=recognize(path,native=native,parsed_blocks=parsed_blocks,profile=profile,layout_name=layout_name,
        normalized=normalized,pdf_document=pdf_document)
    by_id={o['id']:o for o in objects}
    frame=box(*meta['frame'])
    zones=[o for o in objects if o['kind']=='zone']
    issues=[]
    for hit in conflicts(objects,meta['frame']):
        if hit['rule']=='ZONE' and (hit['a'] in table_text or hit['b'] in table_text):
            continue  # table fields occupy their own template; text vs text still checked
        if hit["rule"]=="CROSS":
            left,right=by_id[hit["a"]],by_id[hit["b"]]
            if "diameter" in left and "diameter" in right:
                (c1,r1),(c2,r2)=left["diameter"],right["diameter"]
                contact=left["geom"].intersection(right["geom"])
                # Two distinct, verified concentric diameter rails must meet at
                # the common centre. Never exempt overlap or off-centre hits.
                if (abs(r1-r2)>1e-5 and math.dist(c1,c2)<1e-5 and contact.geom_type=="Point"
                        and contact.distance(Point(c1))<1e-5):
                    continue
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
    is_partial_prof = meta.get('profile_status') == 'PARTIAL_AUTO_PROFILE'
    meta.update(status='REVIEW' if issues else ('PARTIAL' if (meta['unhandled'] or is_partial_prof) else 'CLEAR_SCOPED'),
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


def run(source, *, layout=False, html_path=None, native=None, profile=None, layout_name=None):
    prof=profile if profile=='auto' else dp.resolve_profile(profile)
    prof_label='auto' if prof=='auto' else prof.name
    source=Path(source)
    inputs=sorted(source.glob('*.dxf')) if source.is_dir() else [source]
    if not inputs:
        raise ValueError('no DXF drawings')
    results=[]
    for path in inputs:
        try:
            r=inspect_sheet(path,layout=layout,native=native,profile=prof,layout_name=layout_name)
        except (KeyError, ValueError, OSError, TypeError, RuntimeError, IndexError, ArithmeticError, ImportError, GEOSException) as exc:
            r=dict(status='UNVERIFIED',reason=str(exc))
        results.append((path,r))
    if html_path is not None:
        html_review(html_path,results)
    status=Counter(row['status'] for _,row in results)
    return dict(status='UNVERIFIED' if status['UNVERIFIED'] else
                ('REVIEW' if status['REVIEW'] or status['PARTIAL'] else 'CLEAR_SCOPED'),
                profile=prof_label,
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
    dp.add_profile_args(ap)
    args=ap.parse_args()
    try:
        prof=dp.profile_from_args(args)
        try:
            native=load_native_receipt(args.native_receipt) if args.native_receipt else None
        except (OSError, ValueError, RecursionError) as exc:
            print_json(dict(status="UNVERIFIED", checked=0, sheets={}, reason=str(exc)))
            raise SystemExit(2) from None
        data=run(args.source,layout=args.layout,html_path=args.html,native=native,profile=prof,layout_name=args.layout_name)
    except (OSError,ValueError) as exc:
        ap.error(str(exc))
    if args.summary:
        data['sheets']={k:{n:v for n,v in row.items() if n in
            ('status','drawing_no','paper','mode','profile','unaudited_roles','reason','unhandled','findings')} for k,row in data['sheets'].items()}
    print_json(data)
    raise SystemExit({'CLEAR_SCOPED':0,'REVIEW':1,'UNVERIFIED':2}[data['status']])
