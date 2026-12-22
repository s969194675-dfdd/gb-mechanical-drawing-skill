"""Independent synthetic conflict holdout. No production scanner imports in make or grade."""
from _common import read_json as _read_json, sha
import argparse
from collections import Counter
import json
from pathlib import Path
import random
import secrets

RULES = ('TEXT_TEXT', 'TEXT_LINE', 'CROSS', 'OVERLAP', 'ZONE', 'FRAME')
INSTRUCTION = """Classify each anonymous paper-space geometry case independently. Frame [0,0,100,100].
T=text rectangle, Z=forbidden rectangle, L=leader segment, R=dimension segment, O=outline segment.
Each row [id,type,x1,y1,x2,y2] is a rectangle's opposite corners or line endpoints.
Report all and only these conflicts: TEXT_TEXT overlapping text interiors; TEXT_LINE any L/R/O through text interior;
CROSS proper interior crossing of two L/R segments; OVERLAP collinear overlap of L/R by more than 0.15;
ZONE T/L/R entering forbidden interior; FRAME T/L/R outside frame. End touch alone is allowed.
Outline crossing a leader alone is allowed. Text and zone edges use 0.15 mm inward allowance.
Output a single JSON object mapping every case ID to a list of [rule,id1,id2] including [] when clean.
Use [FRAME,id,""] for frame violations. No analysis or formatting."""


def read(path):
    def strict(pairs):
        obj = dict(pairs)
        if len(obj) != len(pairs):
            raise ValueError('duplicate JSON key')
        return obj
    return _read_json(path, object_pairs_hook=strict)


def save(path, obj):
    with path.open('x', encoding='utf8') as f:
        json.dump(obj, f, ensure_ascii=False, separators=(',',':'))





def crowded(rng):
    """Construct mixed scenes. Score via rational clipping and integer orientations, no GEOS."""
    from fractions import Fraction
    def cross(a,b,c):
        return (b[0]-a[0])*(c[1]-a[1])-(b[1]-a[1])*(c[0]-a[0])
    def enters(line,rect):
        low,high=Fraction(0),Fraction(1)
        for i in range(2):
            x,d=line[i],line[i+2]-line[i]
            l,h=rect[i]+Fraction(3,20),rect[i+2]-Fraction(3,20)
            if not d:
                if not l<x<h:
                    return False
            else:
                a,b=(l-x)/d,(h-x)/d
                low,high=max(low,min(a,b)),min(high,max(a,b))
        return low<high
    def collides(a,b,pad):
        return all(min(a[i+2],b[i+2])-max(a[i],b[i])>pad for i in (0,1))
    result={}
    while len(result)<14:
        items=[]
        for kind in 'TTZ':
            x,y=rng.randint(9,70),rng.randint(9,70)
            items.append((kind,x,y,x+rng.randint(14,23),y+rng.randint(9,18)))
        for kind in 'LRLO':
            items.append((kind,rng.randint(1,33),rng.randint(2,95),rng.randint(66,99),rng.randint(2,95)))
        events=[]
        for i,(kind,*a) in enumerate(items):
            for j,(other,*b) in enumerate(items[:i]):
                if i<3:
                    if collides(a,b,.3 if kind=='T' else .15):
                        events.append((0 if kind=='T' else 4,i,j))
                elif j<3:
                    if (other!='Z' or kind!='O') and enters(a,b):
                        events.append((1 if other=='T' else 4,i,j))
                elif kind!='O':
                    p,q,r,s=a[:2],a[2:],b[:2],b[2:]
                    vals=[cross(p,q,r),cross(p,q,s),cross(r,s,p),cross(r,s,q)]
                    if not any(vals):
                        break
                    if vals[0]*vals[1]<0 and vals[2]*vals[3]<0:
                        events.append((2,i,j))
            else:
                continue
            break
        else:
            cid=secrets.token_hex(3)
            names=rng.sample('abcdefghjkmnpqrstu',len(items))
            rows=[[names[i],*it] for i,it in enumerate(items)]
            rng.shuffle(rows)
            result[cid]=(rows,[[RULES[k],names[i],names[j]] for k,i,j in events])
    return result


def create(out, dense=False):
    # Events specified by construction, without using the detector as an oracle.
    out.mkdir(parents=True, exist_ok=False)
    (out/'public').mkdir()
    (out/'private').mkdir()
    rng = random.Random(secrets.randbits(128))
    templates = [
        ([('T',5,10,17,16),('T',13,11,25,15)], [(0,0,1)]),
        ([('L',2,8,20,18),('T',7,10,14,16)], [(1,0,1)]),
        ([('L',1,2,20,20),('R',2,19,18,1)], [(2,0,1)]),
        ([('R',2,5,18,5),('L',8,5,24,5)], [(3,0,1)]),
        ([('Z',4,4,12,12),('R',1,8,20,8)], [(4,0,1)]),
        ([('L',1,2,21,18),('O',1,18,21,2)], []),
        ([('T',1,3,10,8),('O',1,3,16,3)], []),
        ([('L',1,1,14,14),('R',14,14,22,2)], []),
        ([('Z',4,10,18,18),('T',8,13,15,19)], [(4,0,1)]),
        ([('T',6,6,12,12),('O',1,9,21,9),('R',19,8,19,13)], [(1,0,1)]),
        ([('T',6,5,16,15),('L',1,1,21,21),('R',1,21,21,1)], [(1,0,1),(1,0,2),(2,1,2)]),
        ([('L',2,2,9,9),('L',6,6,17,17),('Z',11,10,19,23)], [(3,0,1),(4,1,2)]),
        ([('L',0,0,24,0),('L',24,0,26,0),('T',4,3,18,8)], []),
        ([('T',3,3,8,8),('Z',10,10,23,23),('R',4,20,9,20)], []),
        ([('T',2,2,11,6),('T',13,2,22,6),('L',1,4,25,4)], [(1,0,2),(1,1,2)])]
    tasks, key = {}, {}
    for rep in range(2):
        for j,(items, events) in enumerate(templates + [([('L',1,1,16,11),('T',22,1,26,6)], [(5,0,-1)])]):
            cid = secrets.token_hex(3)
            if cid in tasks:
                raise ValueError('duplicate id; make a new batch')
            scale = rng.choice((1,2))
            x0, y0 = rng.randint(4,38), rng.randint(4,38)
            if j==len(templates):
                x0 = -4
            names = rng.sample('abcdefghjkmnpqrstu',len(items))
            rows = []
            for ident, (kind,x,y,u,v) in zip(names,items):
                a,b,c,d = x0+scale*x,y0+scale*y,x0+scale*u,y0+scale*v
                if rep:
                    a,b,c,d = b,a,d,c
                if kind in 'LRO' and rng.randrange(2):
                    a,b,c,d = c,d,a,b
                rows.append([ident,kind,a,b,c,d])
            rng.shuffle(rows)
            tasks[cid]=rows
            key[cid]=[[RULES[rule],names[a],names[b] if b>=0 else ''] for rule,a,b in events]
    if dense:
        group=crowded(rng)
        tasks={c:v[0] for c,v in group.items()}
        key={c:v[1] for c,v in group.items()}
    public = {'instructions':INSTRUCTION,'cases':dict(sorted(tasks.items()))}
    q, k = out/'public/cases.json', out/'private/truth.json'
    save(q,public)
    save(k,key)
    commitment = dict(cases_sha256=sha(q),truth_sha256=sha(k),count=len(tasks))
    save(out/'commitment.json',commitment)
    return commitment


def predict(public):
    from collision_index import conflicts
    from shapely.geometry import box, LineString
    answers = {}
    for cid,rows in read(public)['cases'].items():
        objects = []
        for name,kind,x,y,u,v in rows:
            shape = box(x,y,u,v) if kind in 'TZ' else LineString([(x,y),(u,v)])
            objects.append(dict(id=name,kind=dict(T='text',L='leader',Z='zone',O='outline',R='rail')[kind],geom=shape))
        hits = conflicts(objects,[0,0,100,100])
        answers[cid] = [[e['rule'],e['a'],e['b']] for e in hits]
    return answers


def normalize(rows, labels):
    if not isinstance(rows,list):
        raise ValueError('answers must be arrays')
    clean = set()
    for row in rows:
        if not isinstance(row,list) or len(row)!=3 or not all(isinstance(t,str) for t in row):
            raise ValueError('expected [rule,a,b]')
        r,a,b = row
        if r not in RULES or a not in labels or a==b or (b!='' if r=='FRAME' else b not in labels):
            raise ValueError('unknown rule or entity')
        clean.add((r,a,b) if r=='FRAME' else (r,*sorted((a,b))))
    if len(clean)!=len(rows):
        raise ValueError('duplicate finding')
    return clean


def grade(folder, answers):
    q,k=folder/'public/cases.json',folder/'private/truth.json'
    seal=read(folder/'commitment.json')
    if sha(q)!=seal['cases_sha256'] or sha(k)!=seal['truth_sha256']:
        raise ValueError('sealed dataset changed')
    tasks,key,got=read(q)['cases'],read(k),read(answers)
    if not isinstance(got,dict) or set(got)-set(tasks) or not tasks or set(tasks)!=set(key) or len(key)!=seal['count']:
        raise ValueError('question set mismatch')
    errors,missing=[],[]
    stats={r:Counter(tp=0,fp=0,fn=0) for r in RULES}
    correct=clean=clean_ok=0
    for cid,rows in tasks.items():
        labels={o[0] for o in rows}
        expected=normalize(key[cid],labels)
        actual=normalize(got.get(cid,[]),labels)
        if cid not in got:
            missing.append(cid)
        elif expected==actual:
            correct+=1
            clean_ok+=int(not expected)
        else:
            errors.append(cid)
        clean+=int(not expected)
        for name,items in [('tp',expected & actual),('fp',actual-expected),('fn',expected-actual)]:
            for rule,a,b in items:
                stats[rule][name]+=1
    tp,fp,fn=(sum(t[name] for t in stats.values()) for name in ('tp','fp','fn'))
    return dict(status='COMPLETE' if not missing else 'INCOMPLETE',correct=correct,cases=len(tasks),
                clean=clean,clean_correct=clean_ok,missing=missing,incorrect=errors,tp=tp,fp=fp,fn=fn,
                precision=tp/(tp+fp) if tp+fp else None,recall=tp/(tp+fn) if tp+fn else None,
                f1=2*tp/(2*tp+fp+fn) if 2*tp+fp+fn else None,per_rule=stats,
                prediction_sha256=sha(answers),commitment=seal)


if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__)
    sub=ap.add_subparsers(dest='action',required=True)
    mk=sub.add_parser('make')
    mk.add_argument('batch',type=Path)
    mk.add_argument('--dense',action='store_true')
    sub.add_parser('predict').add_argument('public',type=Path)
    g=sub.add_parser('grade')
    g.add_argument('batch',type=Path)
    g.add_argument('answers',type=Path)
    args=ap.parse_args()
    try:
        if args.action=='make':
            result=create(args.batch,args.dense)
        elif args.action=='predict':
            result=predict(args.public)
        else:
            result=grade(args.batch,args.answers)
    except (ValueError,KeyError,TypeError,OSError) as exc:
        ap.error(str(exc))
    print(json.dumps(result,ensure_ascii=False))
    if args.action=='grade' and result['correct']!=result['cases']:
        raise SystemExit(1)
