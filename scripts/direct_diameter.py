"""Direct, non-foreshortened diameter measurements on a 1:1 model-space sheet.
Compare expected circle, native dimension endpoints, actual dimension-block graphics
and plotted triangles. A shelf leader by itself cannot satisfy this check.
"""
from _common import print_json
import argparse
import json
import math
from pathlib import Path
import re
import drawing_profile as dp
import sheet_normalize as sn
from dimension_values import diameter_text
from print_coverage import Ink, visible
from drawing_io import open_pdf, pdf_paths
from sheet_scan import audit, get, xy, blocks

EPS=.01
PLOT=.20
MULT_RE=r'(?:×|\\U\+00[Dd]7)'
DIAM_RE=r'(?:[∅ØΦ⌀φ]|%%[cC]|\\U\+(?:2205|00[Dd]8|03[Aa]6|2300|03[Cc]6))'
SINGLE_MTEXT_RE=re.compile(r'(?:[∅ØΦ⌀φ]|%%c)(\d+(?:\.\d+)?)')
GROUP_OVERRIDE_RE=re.compile(rf'([1-9]\d*){MULT_RE}{DIAM_RE}?<>')
GROUP_MTEXT_RE=re.compile(rf'([1-9]\d*){MULT_RE}{DIAM_RE}(\d+(?:\.\d+)?)')


def _parse_target(item):
    if not isinstance(item,(list,tuple)) or len(item) not in (3,4):
        raise ValueError('invalid target')
    if len(item)==3:
        x,y,d=item
        count=None
    else:
        x,y,d,count=item
        if isinstance(count,bool) or not isinstance(count,int) or count<2:
            raise ValueError('invalid group count')
    if (any(isinstance(v,bool) or not isinstance(v,(int,float)) or not math.isfinite(v) for v in (x,y,d))
            or not d>0):
        raise ValueError('invalid target')
    return x,y,d,count


def _dxf_float(value):
    try:
        return float(value)
    except (TypeError,ValueError):
        return math.nan


def _override_ok(value,count):
    if not isinstance(value,str):
        return False
    value = re.sub(r"(?<=>)(?:[A-HJ-NP-Za-hj-np-z]\d{1,2}|±\d+(?:\.\d+)?)$", "", diameter_text(value))
    if count is None:
        return value in ('','<>','%%c<>')
    m=GROUP_OVERRIDE_RE.fullmatch(value)
    return bool(m and int(m.group(1))==count)


def _mtext_ok(text,d,count):
    if len(text)!=1 or not isinstance(text[0],str):
        return False
    text = [re.sub(r"(?<=\d)(?:[A-HJ-NP-Za-hj-np-z]\d{1,2}|±\d+(?:\.\d+)?)$", "", diameter_text(text[0]))]
    if count is None:
        m=SINGLE_MTEXT_RE.fullmatch(text[0])
        return bool(m and abs(float(m.group(1))-d)<=EPS)
    m=GROUP_MTEXT_RE.fullmatch(text[0])
    return bool(m and int(m.group(1))==count and abs(float(m.group(2))-d)<=EPS)


def graphic(pdf, pdf_document=None):
    arrows,lines=[],[]
    with open_pdf(pdf, pdf_document) as doc:
        if len(doc)!=1: raise ValueError('single-page PDF required')
        page=doc[0]
        ink = Ink(page)
        def millimeters(pt):
            pt = pt * page.rotation_matrix
            return (pt.x*25.4/72, (page.rect.height-pt.y)*25.4/72)
        for p in pdf_paths(page):
            edges=[(millimeters(s[1]),millimeters(s[2])) for s in p['items'] if s[0]=='l']
            if visible(p,'fill') and len(edges) in (3, 4) and len(p['items'])==len(edges):
                if not all(a[1]==b[0] for a,b in zip(edges,edges[1:]+edges[:1])):
                    continue
                points=[e[0] for e in edges]
                if len(points)==4:
                    # Some exporters truncate the tip to a very short flat.
                    i=min(range(4),key=lambda k:math.dist(*edges[k]))
                    a,b=edges[i]
                    if math.dist(a,b)>.05:
                        continue
                    points=[tuple((x+y)/2 for x,y in zip(a,b)), points[(i+2)%4], points[(i+3)%4]]
                if len(points)==3 and ink.at(tuple(sum(axis)/3 for axis in zip(*points))):
                    arrows.append(points)
            elif visible(p,'stroke') and p.get('dashes') in ('[] 0',None):
                for a,b in edges:
                    if all(ink.at(tuple(x+(y-x)*u for x,y in zip(a,b))) for u in (.2,.5,.8)):
                        lines.append((a,b))
    return arrows,lines


def marked(points,tip,opposite,tol):
    """Apex on the rim, short base normal to diameter, triangle not a hairline."""
    if len(points)!=3:return False
    i=min(range(3),key=lambda k:math.dist(points[k],tip))
    if math.dist(points[i],tip)>tol:return False
    a,b=[p for k,p in enumerate(points) if k!=i]
    dx,dy=(opposite[0]-tip[0],opposite[1]-tip[1])
    norm=math.hypot(dx,dy)
    if norm<=2*tol:return False
    ux,uy=dx/norm,dy/norm
    mid=((a[0]+b[0])/2-tip[0],(a[1]+b[1])/2-tip[1])
    return (.25<=math.dist(a,b)<=2 and 1<=math.hypot(*mid)<=5 and
            abs((a[0]-b[0])*ux+(a[1]-b[1])*uy)<=tol+.01 and
            abs(mid[0]*uy-mid[1]*ux)<=tol+.01)


def heads(triangles,a,b,tol):
    return [sum(marked(tri,pt,other,tol) for tri in triangles) for pt,other in ((a,b),(b,a))]


def spans(lines,a,b,tol):
    length=math.dist(a,b)
    if not length>tol:return False
    ux,uy=(b[0]-a[0])/length,(b[1]-a[1])/length
    for u,v in lines:
        if max(abs((x-a[0])*uy-(y-a[1])*ux) for x,y in (u,v))>tol:continue
        t=sorted((x-a[0])*ux+(y-a[1])*uy for x,y in (u,v))
        if t[0]<=tol and t[1]>=length-tol:return True
    return False


def _direction_ok(triangles, lines, a, b, tol):
    """Allow two outside heads only with actual outboard extension strokes."""
    signs = []
    for tip, opposite in ((a, b), (b, a)):
        head = next((tri for tri in triangles if marked(tri, tip, opposite, tol)), None)
        if not head:
            return False
        base = sorted(head, key=lambda p: math.dist(tip, p))[1:]
        mid = tuple((u+v)/2 for u, v in zip(*base))
        inward = sum((u-v)*(w-v) for u,v,w in zip(mid,tip,opposite)) > 0
        signs.append(inward)
        if not inward:
            # Use the full diameter for the direction. Extrapolating a short
            # rounded PDF arrow base magnifies sub-pixel angular errors.
            d = math.dist(opposite, tip)
            extra = tuple(m + (x-y)/d for m,x,y in zip(mid,tip,opposite))
            if not spans(lines, mid, extra, tol):
                return False
    return signs[0] == signs[1]


def check(path,expected,*,scale=1,profile=None, layout_name=None, normalized=None, pdf_document=None):
    return _check(path,expected,scale=scale,profile=profile,layout_name=layout_name,
                  normalized=normalized,pdf_document=pdf_document)


def _check(path,expected,*,scale,profile,normalized,pdf_document,layout_name=None,pitch=None):
    path=Path(path)
    if (isinstance(scale,bool) or not isinstance(scale,(int,float))
            or not (scale>0 and math.isfinite(scale)) or not expected
            or isinstance(expected,(str,bytes,dict))):
        raise ValueError('supply expected [x,y,real diameter] or [x,y,real diameter,count] for all direct circular dimensions')
    targets=[_parse_target(item) for item in expected]
    if not targets:
        raise ValueError('supply expected [x,y,real diameter] or [x,y,real diameter,count] for all direct circular dimensions')
    norm_dxf = normalized.checked() if normalized is not None else sn.prepare_dxf(path, layout_name=layout_name)
    tables,entities,defs=norm_dxf.tables,norm_dxf.entities,norm_dxf.blocks
    ltab=dp.parse_layer_table(tables)
    prof=dp.bind_profile(profile,tables,entities)
    triangles,lines=graphic(path.with_suffix('.pdf'),pdf_document)
    source=[e['tags'] for e in entities if e['kind']=='CIRCLE' and prof.entity_has_role(e,'contour',layer_table=ltab)]
    dims=[e['tags'] for e in entities if e['kind']=='DIMENSION' and int(get(e['tags'],70))&15==3]
    rows=[]
    for x,y,d,count in targets:
        center=(x,y)
        r=d*scale/2
        errors=[]
        # A pitch circle is construction geometry, never a physical contour.
        # Only the round-part adapter supplies a separately verified circle.
        pool = [pitch] if pitch and math.dist(xy(pitch),center)<=EPS and abs(float(get(pitch,40))-r)<=EPS else source
        circles=[t for t in pool if math.dist(xy(t),center)<=EPS and abs(float(get(t,40))-r)<=EPS]
        if len(circles)!=1 or any(int(get(t,i,0)) or not ltab.get(get(t,8,'0'),{}).get('printable',True)
                                   for t in circles for i in (60,67)):
            errors.append('MOUTH')
        def matches(t):
            u,v=xy(t),xy(t,15)
            return (math.dist(((u[0]+v[0])/2,(u[1]+v[1])/2),center)<=EPS
                    and abs(math.dist(u,v)-2*r)<=EPS)
        hits=[t for t in dims if matches(t)]
        row=dict(center=center,diameter=d,errors=errors)
        if count is not None:row['count']=count
        rows.append(row)
        if len(hits)!=1:
            errors.append('DIAMETER_ENTITY')
            continue
        t=hits[0]
        dims.remove(t)
        handle=get(t,5)
        a,b=xy(t),xy(t,15)
        if (not _override_ok(get(t,1),count) or not abs(_dxf_float(get(t,42,'nan'))-d)<=EPS
                or int(get(t,60,0)) or int(get(t,67,0)) or not prof.entity_has_role({'kind':'DIMENSION','tags':t},'dimension',layer_table=ltab)):
            errors.append('DIMENSION_VALUE')
        inside=defs.get(get(t,2),[])
        parts=lambda k:[e['tags'] for e in inside if e['kind']==k and not int(get(e['tags'],60,0))]
        solids=[[xy(v,n) for n in (10,11,12)] for v in parts('SOLID')]
        strokes=[(xy(v),xy(v,11)) for v in parts('LINE')]
        text=[get(v,1) for v in parts('MTEXT')]
        if not _mtext_ok(text,d,count):
            errors.append('DIAMETER_TEXT')
        dh,ph=heads(solids,a,b,EPS),heads(triangles,a,b,PLOT)
        if not _direction_ok(solids, strokes, a, b, EPS) or not _direction_ok(triangles, lines, a, b, PLOT):
            errors.append('ARROW_DIRECTION')
        if dh!=[1,1] or len(solids)!=2:errors.append('DXF_ARROWS')
        if ph!=[1,1]:errors.append('PDF_ARROWS')
        if not spans(strokes,a,b,EPS):errors.append('DXF_SPAN')
        if not spans(lines,a,b,PLOT):errors.append('PDF_SPAN')
        text_hits=dp.extract_text_geometry_collisions(
            entities,defs,prof,obstacle_roles=('contour','hidden'),inset=0.15,only_dim_handles={handle},layer_table=ltab
        )
        if text_hits:
            errors.append('TEXT_COLLISION')
            row['text_collisions']=text_hits
        row.update(handle=handle,ends=[a,b],block_arrows=dh,printed_arrows=ph,text=text)
    out=dict(status='REVIEW' if dims or prof.is_partial or any(r['errors'] for r in rows) else 'PASS_DIRECT',
             profile=prof.name,profile_status=prof.profile_status,
             checks=rows,unmatched=[get(t,5) for t in dims])
    if norm_dxf.normalized:
        out['normalization']=norm_dxf.summary()
    return out


if __name__=='__main__':
    try:
        cli=argparse.ArgumentParser(description=__doc__)
        cli.add_argument('dxf',type=Path)
        cli.add_argument('expected',help='JSON array of [paper X, paper Y, real diameter] or [paper X, paper Y, real diameter, count]')
        cli.add_argument('--scale',type=float,default=1.)
        dp.add_profile_args(cli)
        a=cli.parse_args()
        out=check(a.dxf,json.loads(a.expected),scale=a.scale,profile=dp.profile_from_args(a),layout_name=a.layout_name)
        print_json(out)
        raise SystemExit(int(out['status']!='PASS_DIRECT'))
    except (OSError, ValueError, RuntimeError, TypeError, KeyError, IndexError) as exc:
        print_json({"status": "UNVERIFIED", "reason": str(exc)})
        raise SystemExit(2)
