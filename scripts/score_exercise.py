"""Score first-angle plate exercises from frozen independent keys and actual CAD evidence."""
from _common import read_json as _read_json, sha, drawing_no
import argparse
import json
import math
import re
from pathlib import Path
import fitz
from paired_views import compare, traces, design, close, audit, get, EPS
from sheet_scan import inspect_sheet, recognize
from blank_sheet import unique, load_answer, prepare, task_info
from sheet_layout import plan, readback





def read(p):
    return _read_json(p, object_pairs_hook=unique)


def keys(root, digest):
    seal = root/'seal.json'
    if sha(seal) != digest:
        raise ValueError("different question seal")
    hashes = read(seal)
    cases = read(root/'key.json')
    names = {'public/'+k["code"]+'.txt' for k in cases}
    if (not names or len(names)!=len(cases) or set(hashes)!=names|{'key.json','criteria.txt'}
            or any(not re.fullmatch('N[0-9]{2,3}', k["code"]) for k in cases)
            or any(sha(root/p)!=h for p,h in hashes.items())):
        raise ValueError("unexpected or changed questions")
    return cases


def expected(key):
    (x,y,right,up),(_,bottom,_,back) = design(key)
    pts = dict(L=[1,False,x,bottom,right,bottom,-1],
               H=[0,True,x,y,x,up,-1], T=[1,True,right,bottom,right,back,1])
    for i,(cx,cy,r,end,text) in enumerate(key['bores'],1):
        pts['X'+str(i)] = [0,False,x if i==1 else right,up,cx,cy+r+3,1]
    pts['Z'] = [0,True,right,up,cx+r+3,cy,1]
    if set(pts)!=set(key['sizes']):
        raise ValueError("incomplete key")
    for name,(_,vert,x1,y1,x2,y2,_) in pts.items():
        length = abs(y2-y1 if vert else x2-x1)/key['scale']
        if abs(key['sizes'][name]-length) > EPS:
            raise ValueError("inconsistent design and key")
    return pts


def print_axes(pdf, key):
    """Measure actual crossing dash lengths using vectorized monochrome PDF strokes."""
    with fitz.open(pdf) as doc:
        page = doc[0]
        sx,sy = 297/page.rect.width,210/page.rect.height
        lines = [(a.x*sx,210-a.y*sy,b.x*sx,210-b.y*sy) for p in page.get_drawings()
                 if p.get('dashes') in (None,'[] 0') for s in p['items'] if s[0]=='l'
                 for a,b in [s[1:]]]
    results=[]
    for cx,cy,r,*_ in key["bores"]:
        lengths=[]
        for axis,mid,z in ((0,cx,cy),(1,cy,cx)):
            spans=[]
            for s in lines:
                a,b=sorted((s[axis],s[axis+2]))
                if max(abs(s[i]-z) for i in (1-axis,3-axis))>.16 or a<mid-r-3.25 or b>mid+r+3.25:
                    continue
                if a<mid-.1 and b>mid+.1:
                    spans.append(b-a)
            lengths.append(round(spans[0],3) if len(spans)==1 else None)
        results.append(dict(center=[cx,cy], stroke_mm=lengths,
                       long_cross=all(v is not None and .20*(2*r+6)<v<.60*(2*r+6) for v in lengths)))
    return results


def dimension_issues(key, answer, row, meta, labels, entities):
    issues=[]
    base=expected(key)
    coords={n:v for n,*v in answer["dims"]}
    emitted={p["id"]:p for p in row["layout"]["placements"]}
    native={h:(k,val,f,over) for h,k,val,f,over in row['dims']}
    dxf={get(e['tags'],5):e['tags'] for e in entities if e['kind']=='DIMENSION'}
    if (len(answer['dims'])!=len(base) or set(coords)!=set(base) or set(emitted)!=set(base)
            or len(row['dims'])!=len(base) or meta['counts'].get('dimensions')!=len(base)
            or set(native)!=set(dxf) or len(native)!=len(base)):
        return ["dimension count or identity"]
    for name, template in base.items():
        if not close(coords[name],template):
            issues.append(name+" datum, view or direction")
        h=emitted[name]["handle"]
        kind,v,scale,override=native[h]
        values=[value for ident,value in labels.items() if ident.startswith(h+'/')]
        if (kind!='AcDbRotatedDimension' or abs(v-key["sizes"][name])>EPS
                or abs(scale-1/key["scale"])>1e-6 or override not in ('','<>')
                or get(dxf[h],1) not in ('','<>') or len(values)!=1
                or not abs(float(values[0])-key["sizes"][name])<=EPS):
            issues.append(name+" measurement, scale, override or block value")
    return issues


def leader_issues(key, answer, layout, meta):
    errors=[]
    leaders=layout['callouts']
    if (len(leaders)!=len(key['bores']) or len(answer['notes'])!=len(leaders)
            or meta['counts'].get('oblique_leader_segments')!=len(leaders)):
        return ["leader count"]
    for i,((x,y,r,end,txt),note,p) in enumerate(zip(key['bores'],answer['notes'],leaders),1):
        a,b=p['tip']
        u,v=p['bend']
        if (not close(note[:3],(x,y,r)) or txt!=note[3] or txt!=p['text']
                or not abs(math.hypot(a-x,b-y)-r)<=EPS or
                not abs((a-x)*(v-y)-(b-y)*(u-x))<=EPS or (a-x)*(u-a)+(b-y)*(v-b)<=0):
            errors.append("bore "+str(i)+" label or tip")
    return errors

def grade_sheet(root, folder, key, native, reviews):
    code=key['code']
    ratio,denom=task_info(root/'public',code)
    path=root/'answers'/(code+'.txt')
    answer=load_answer(path)
    row,=[r for r in native['sheets'] if r['code']==code]
    if row['answer_sha256']!=sha(path) or not abs(denom*key['scale']-1)<1e-7:
        raise ValueError("answer or scale mismatch")
    dxf,=folder.glob(drawing_no(code)+'_*.dxf')
    pdf=dxf.with_suffix('.pdf')
    meta=inspect_sheet(dxf, native=native)
    _,_,labels,table=recognize(dxf)
    parsed=audit.parse_dxf(dxf)
    layout=row['layout']
    check=compare(traces(parsed),key)
    cfg=prepare(answer)
    replay=plan(**cfg)
    report={k:[] for k in 'ABCDEF'}
    for problem in check['issues']:
        report['A' if problem['group']=='outline' else 'B'].append(problem)
    report['C']+=dimension_issues(key,answer,row,meta,labels,parsed[1])
    report['D']+=leader_issues(key,answer,layout,meta)
    if layout['status']!='OK' or replay['status']!='OK' or layout['chosen']!=replay['chosen']:
        report['E'].append('layout incomplete or changed')
    for name in ('placements','callouts'):
        for a,b in zip(layout[name],replay[name],strict=True):
            if any(a[k]!=v for k,v in b.items()):
                report['E'].append('replay mismatch '+a['id'])
    for msg in readback(parsed[1], cfg['requests'],layout,denom):
        report['D' if msg.startswith('bore') else 'C'].append(msg)
    if meta['status']!='CLEAR_SCOPED':
        report['E'].append({'findings':meta['findings'],'unhandled':meta['unhandled']})
    if (meta['drawing_no']!=drawing_no(code) or meta['paper']!='A4' or not meta['pdf_checked']
            or ratio not in [labels[t] for t in table] or row['readonly_reopen'] is not True):
        report['F'].append('sheet identity, scale, paper or reopening')
    strokes=print_axes(pdf,key)
    if not all(t['long_cross'] for t in strokes):
        report['F'].append('short or indeterminate printed center stroke')
    review=reviews.get(code, {})
    if review.get('sha256')!=sha(pdf) or review.get('accepted') is not True:
        report['F'].append('visual review not accepted or missing')
    return dict(code=code,passed=not any(report.values()),issues=report,features=check['links'],
                printed_crosses=strokes,answer_sha256=sha(path),dimensions=row['dims'],
                rank={p['id']:p['rank'] for p in layout['placements']+layout['callouts']},
                layout_attempts=replay['explored'],visual=review)


def grade(root, folder, digest):
    batch=keys(root,digest)
    results=[]
    native=read(folder/'native_readback.json') if (folder/'native_readback.json').exists() else {'sheets':[]}
    reviews=read(folder/'visual.json') if (folder/'visual.json').exists() else {}
    for key in batch:
        try:
            results.append(grade_sheet(root,folder,key,native,reviews))
        except (KeyError, ValueError, TypeError, IndexError, OSError, RuntimeError, OverflowError) as e:
            results.append(dict(code=key['code'],passed=False,error=type(e).__name__+' '+str(e)))
    return dict(passed=sum(r['passed'] for r in results), total=len(batch), sheets=results,
                seal=digest,groups={k:sum(k in r.get("issues",{}) and not r['issues'][k] for r in results)
                for k in 'ABCDEF'})


if __name__=='__main__':
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("batch",type=Path)
    cli.add_argument("native",type=Path)
    cli.add_argument("--seal",required=True)
    args=cli.parse_args()
    try:
        result=grade(args.batch,args.native,args.seal)
    except (OSError,TypeError,KeyError,ValueError) as e:
        cli.error(str(e))
    print(json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False))
    raise SystemExit(int(result["passed"]!=result["total"]))

